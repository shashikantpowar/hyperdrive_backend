from .service import RouteService, RouteAlreadyExist, RouteNameAlreadyExist, SameRouteError, InvalidRoute, ConsecutiveStopsError
from app_config.session import session_scope
from datetime import datetime
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import requests
import traceback
from utils.constants import (
ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
)
from modules.auth.authentication import require_scope_or_location
from utils.helper import get_dc_cities_for_locations, log_third_party_request, log_third_party_response
import json


GOOGLE_MAPS_API_KEY = secrets.GOOGLE_MAPS_API_KEY


@require_scope_or_location([ROUTE_WRITE], module="Route Management")
def create_route(**kwargs):
    """
    Expected body (JSON):
    {
        "routeName": "test",
        "stops": ["1594", "1108"],
        "estimatedKm": 110.22,
        "tollCost": 110,
        "frequency": ["M", "T"],
        "startDate": "2025-12-31",
        "endDate": "2025-12-31"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload") or {}
    user_id = token_data.get("employee_id")
    allowed = kwargs.get("_allowed_locations")
    
    try:
        stops = payload.get("stops", [])
        if not stops or len(stops) < 2:
            return error_response(
                status_code=400,
                error="At least two stops are required to create a route."
            )
            
        if allowed is not None:
             allowed_set = set(map(str, allowed))
             source_stop = str(stops[0]["loc"]) if isinstance(stops[0], dict) else str(stops[0])
             if source_stop not in allowed_set:
                  return error_response(status_code=403, error="Forbidden: You do not have permission to create routes from this source location.")

        start_date = datetime.strptime(payload.get("effective_from"), "%Y-%m-%d").date()
        end_date = datetime.strptime(payload.get("effective_to"), "%Y-%m-%d").date()

        if start_date > end_date:
            return error_response(
                status_code=400,
                error="Invalid date range. Start date cannot be after end date."
            )

        route_name = payload.get("route_name").strip()
        with session_scope() as s:
            if route_name:
                duplicate_sql = text(f"""
                    SELECT route_id FROM {secrets.SCHEMA}.route_mast
                    WHERE route_name = :route_name
                    LIMIT 1
                """)

                existing = s.execute(duplicate_sql, {"route_name": route_name}).mappings().first()
                if existing:
                    return error_response(
                        status_code=409,
                        error=f"Route name '{route_name}' already exists. Please use a different name."
                    )
            service = RouteService(s, user_id)
            res, status_code = service.create(payload)

            if status_code == 200:
                return success_response(
                    status_code=200,
                    msg="Route created successfully.",
                    result=res
                )
            return error_response(
                status_code=status_code,
                error="Unexpected status code from RouteService."
            )

    except ValueError as e:
        return error_response(status_code=400, error=f"Invalid date format: {e}")

    except RouteNameAlreadyExist as e:
        return error_response(status_code=400, error= f"Route name '{payload.get('route_name')}' already exists. Please use a different name")

    except RouteAlreadyExist as e:
        return error_response(status_code=400, error= f"Overlapping route: A route with this exact sequence of stops already exists for the selected date range.")
    
    except SameRouteError as e:
        return error_response(status_code=400, error= f"For a 2-stop route, Source and sink cannot be the same.")

    except InvalidRoute as e:
        return error_response(status_code=400, error= f"At least two stops are required to create a route.")

    except ConsecutiveStopsError as e:
        return error_response(status_code=400, error="Consecutive duplicate stops are not allowed.")

    except Exception as e:
        print("🐍 File: route/handler.py | create_route | Exception:", e)
        traceback.print_exc()

        # Custom handling for duplicate store/subset validation
        if "subset of store sequence already exists" in str(e).lower():
            return error_response(
                status_code=409,
                error="Route creation failed: A route with the same or subset of stores already exists."
            )

        return error_response(status_code=500, error="Something went wrong while creating the route.")

@require_scope_or_location([ROUTE_VIEW, ROUTE_WRITE],module="Route Management")
def list_routes(**kwargs):
    """
    List all routes with filters, pagination, and sorting.
    """
    params = (kwargs.get("params") or {})
    limit = int(params.get("page_size", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")
    user_id = kwargs.get("token_data").get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")
    try:
        with session_scope() as s:
            dc_city_list_payload = get_dc_cities_for_locations(s, allowed_locations)
            if dc_city_list_payload:
                params["dc_city_list"] = dc_city_list_payload
                        
            svc = RouteService(s, user_id)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)
    except Exception as e:
        print("🐍 File: route/handler.py | list_routes | Exception:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Failed to fetch route list")


@require_scope_or_location([ROUTE_WRITE], module="Route Management")
def update_route(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")
    user_id = token_data.get("employee_id")
    allowed = kwargs.get("_allowed_locations")

    if not payload or not payload.get("route_id"):
        return error_response(status_code=400, error="Missing 'route_id' in payload.")

    try:
        with session_scope() as s:
            
            if allowed is not None:
                 # Get the current source stop of the route
                 route_source_q = text(f"""
                      SELECT loc 
                      FROM {secrets.SCHEMA}.store_sequence_mast 
                      WHERE route_id = :rid AND sequence_order = 1
                 """)
                 source_row = s.execute(route_source_q, {"rid": payload["route_id"]}).mappings().first()
                 current_source = str(source_row["loc"]) if source_row else None
                 
                 allowed_set = set(map(str, allowed))
                 if current_source and current_source not in allowed_set:
                      return error_response(status_code=403, error="Forbidden: You do not have permission to update this route.")
            
            if "stops" in payload and allowed is not None:
                 stops = payload["stops"]
                 if stops:
                     new_source_stop = str(stops[0]["loc"]) if isinstance(stops[0], dict) else str(stops[0])
                     if str(new_source_stop) not in set(map(str, allowed)):
                           return error_response(status_code=403, error="Forbidden: You do not have permission for the new source stop.")


            if "route_name" in payload and payload.get("route_name").strip():
                new_name = payload["route_name"].strip()
                check_sql = text(f"""
                    SELECT route_id
                    FROM {secrets.SCHEMA}.route_mast
                    WHERE route_name = :name
                    AND route_id <> :rid
                    LIMIT 1
                """)

                existing_name = s.execute(check_sql, {
                    "name": new_name,
                    "rid": payload["route_id"]
                }).mappings().first()

                if existing_name:
                    return error_response(
                        status_code=409,
                        error=f"Route name '{new_name}' already exists. Please choose a different name."
                    )
            svc = RouteService(s, user_id)
            res, status = svc.update(payload)

            if status in [200, 202]:
                msg = (
                    "Approval request raised for route update."
                    if status == 202
                    else "Route updated successfully."
                )
                return success_response(status_code=status, msg=msg, result=res)

            return error_response(status_code=status, error=res.get("error"))


    except Exception as e:
        print("🐍 route/handler.py | update_route:", e)
        traceback.print_exc()

        if "overlap" in str(e).lower():
            return error_response(
                status_code=409,
                error="Update failed: Another active route already exists for the overlapping date range."
            )
        if isinstance(e, ConsecutiveStopsError):
             return error_response(status_code=400, error="Consecutive duplicate stops are not allowed")
             
        return error_response(status_code=500, error="Unexpected error while updating route.")

def format_duration(minutes: float) -> str:
    """
    Convert total minutes into 'Xh Ym' format.
    Examples:
        45 → '45m'
        120 → '2h'
        155 → '2h 35m'
    """
    total_minutes = int(round(minutes))
    hours = total_minutes // 60
    mins = total_minutes % 60

    if hours > 0 and mins > 0:
        return f"{hours}h {mins}m"
    elif hours > 0:
        return f"{hours}h"
    else:
        return f"{mins}m"

def _get_latlong_for_loc(s, loc_id: int) -> tuple[float, float]:
    """
    Adjust column names if your master table differs.
    """
    q = text(f"""
        SELECT
            latitude  AS lat,
            longitude AS lon
        FROM {secrets.MASTER_SCHEMA}.loc
        WHERE loc = :loc
        LIMIT 1
    """)
    row = s.execute(q, {"loc": loc_id}).mappings().first()
    if not row:
        raise ValueError(f"Unknown loc {loc_id} (missing coordinates)")
    return float(row["lat"]), float(row["lon"])

def _fetch_google_distance(session, from_lat: float, from_lon: float, to_lat: float, to_lon: float) -> tuple[float, int, dict]:
    """
    Calls Google Directions API and returns (distance_km, duration_min, raw_json).
    """
    api_key = secrets.GOOGLE_MAPS_API_KEY

    url = "https://maps.googleapis.com/maps/api/directions/json"
    params = {
        "origin": f"{from_lat},{from_lon}",
        "destination": f"{to_lat},{to_lon}",
        "mode": "driving",
        "key": api_key,
    }
    
    log_id = log_third_party_request(session, 'GoogleMaps', 'route_handler', 'System', params)

    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        
        if log_id: log_third_party_response(session, log_id, data)

        if data.get("status") != "OK" or not data.get("routes"):
            raise RuntimeError(f"Google Directions error: {data.get('status')}: {data.get('error_message')}")

        leg = data["routes"][0]["legs"][0]
        meters  = leg["distance"]["value"]
        seconds = leg["duration"]["value"]
        km = round(meters / 1000.0, 2)
        minutes = round(seconds / 60.0)

        return km, minutes, data
    except Exception as e:
        if log_id: log_third_party_response(session, log_id, {"error": str(e)})
        raise e

def _cache_all_stop_combinations(stops: list[int | dict]):
    """
    For all pairs (i, j), i != j
    compute & store distance in distance_matrix.
    """
    clean_stops = []
    seen = set()
    for s in stops:
        loc_id = int(s["loc"]) if isinstance(s, dict) else int(s)
        if loc_id not in seen:
            clean_stops.append(loc_id)
            seen.add(loc_id)
    
    n = len(clean_stops)
    if n < 2:
        return

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            
            from_loc = clean_stops[i]
            to_loc   = clean_stops[j]
            
            try:
                with session_scope() as s:
                    _get_or_fetch_distance(s, from_loc, to_loc)
            except Exception as e:
                print(f"⚠️ Error caching {from_loc}->{to_loc}: {e}")
                continue

def _get_or_fetch_distance(s, from_loc: int, to_loc: int) -> tuple[float, int]:

    sel = text(f"""
        SELECT distance_google AS distance_km, duration_google AS duration_min
        FROM {secrets.SCHEMA}.distance_matrix
        WHERE from_loc = :from_loc AND to_loc = :to_loc
        LIMIT 1
    """)
    row = s.execute(sel, {"from_loc": from_loc, "to_loc": to_loc}).mappings().first()
    if row and row.get("distance_km") is not None:
        return float(row["distance_km"]), int(row["duration_min"] or 0)

    from_lat, from_lon = _get_latlong_for_loc(s, from_loc)
    to_lat, to_lon     = _get_latlong_for_loc(s, to_loc)

    distance_km, duration_min, raw_json = _fetch_google_distance(s, from_lat, from_lon, to_lat, to_lon)

    upsert = text(f"""
        INSERT INTO {secrets.SCHEMA}.distance_matrix
            (from_loc, to_loc, distance_google, duration_google, from_lat, from_long, to_lat, to_long, updated_at)
        VALUES
            (:from_loc, :to_loc, :distance_km, :duration_min, :from_lat, :from_long, :to_lat, :to_long, NOW())
        ON CONFLICT (from_loc, to_loc)
        DO UPDATE SET
            distance_google = EXCLUDED.distance_google,
            duration_google = EXCLUDED.duration_google,
            from_lat        = EXCLUDED.from_lat,
            from_long       = EXCLUDED.from_long,
            to_lat          = EXCLUDED.to_lat,
            to_long         = EXCLUDED.to_long,
            updated_at      = NOW()
    """)
    s.execute(upsert, {
        "from_loc": from_loc,
        "to_loc": to_loc,
        "distance_km": distance_km,
        "duration_min": duration_min,
        "from_lat": from_lat,
        "from_long": from_lon,
        "to_lat": to_lat,
        "to_long": to_lon,
    })

    return distance_km, duration_min


@require_scope_or_location([ROUTE_WRITE], module="Route Management")
def calculate_route_estimates(**kwargs):
    """
    Body:
    {
        "stops": [1594, 1601, 1108]
    }

    Response:
    {
        "estimatedKm": 94.2,
        "estimatedTime": 120,
        "formattedEstimatedTime": "2h",
        "stops": [
            {"loc": "1594", "distancePrev": 0, "timePrev": 0},
            {"loc": "1601", "distancePrev": 35.8, "timePrev": 45},
            {"loc": "1108", "distancePrev": 58.4, "timePrev": 75}
        ]
    }
    """
    try:
        body = kwargs.get("payload", {}) or {}
        stops = body.get("stops", []) or []
        if not stops or len(stops) < 2:
            return error_response(status_code=400, error="At least two stops are required")

        clean_stops = [int(s["loc"]) if isinstance(s, dict) else int(s) for s in stops]
        
        _cache_all_stop_combinations(stops)

        total_km = 0.0
        total_min = 0
        stop_results = []

        with session_scope() as s:
            for i, loc_id in enumerate(clean_stops):
                if i == 0:
                    stop_results.append({"loc": str(loc_id), "distancePrev": 0, "timePrev": 0})
                    continue

                from_loc = clean_stops[i - 1]
                to_loc   = clean_stops[i]

                distance_km, duration_min = _get_or_fetch_distance(s, from_loc, to_loc)
                total_km  += distance_km
                total_min += duration_min

                stop_results.append({
                    "loc": str(to_loc),
                    "distancePrev": round(distance_km, 2),
                    "timePrev": int(round(duration_min)),
                })

        result = {
            "estimatedKm": round(total_km, 2),
            "estimatedTime": int(round(total_min)),
            "formattedEstimatedTime": format_duration(int(round(total_min))),
            "stops": stop_results,
        }

        return success_response(
            status_code=200,
            msg="Route distance & time calculated successfully.",
            result=result
        )

    except Exception as e:
        print("🐍 calculate_route_estimates | Exception:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Failed to calculate route estimates.")

# @require_scope([VIEW_ROUTE, WRITE_ROUTE, APPROVE_ROUTE])
# def calculate_route_estimates(**kwargs):
#     """
#     Expected body:
#     {
#         "stops": [1594, 1601, 1108]
#     }

#     Returns:
#     {
#         "estimatedKm": 94.2,
#         "estimatedTime": 120,
#         "stops": [
#             {"loc": "1594", "distancePrev": 0, "timePrev": 0},
#             {"loc": "1601", "distancePrev": 35.8, "timePrev": 45},
#             {"loc": "1108", "distancePrev": 58.4, "timePrev": 75}
#         ]
#     }
#     """

#     try:
#         body = kwargs.get("payload", {})
#         stops = body.get("stops", [])
#         if not stops or len(stops) < 2:
#             return error_response(status_code=400, error="At least two stops are required")

#         total_km = 0.0
#         total_min = 0
#         stop_results = []

#         with session_scope() as s:
#             for i in range(len(stops)):
#                 if i == 0:
#                     stop_results.append({"loc": str(stops[i]), "distancePrev": 0, "timePrev": 0})
#                     continue

#                 from_loc = stops[i - 1]
#                 to_loc = stops[i]

#                 sql = text(f"""
#                     SELECT distance_google AS distance_km, duration_google AS duration_min
#                     FROM {secrets.SCHEMA}.distance_matrix
#                     WHERE from_loc = :from_loc AND to_loc = :to_loc
#                     LIMIT 1
#                 """)

#                 row = s.execute(sql, {"from_loc": from_loc, "to_loc": to_loc}).mappings().first()

#                 # if not row:
#                     # raise Exception(f"⚠️ Missing distance record for {from_loc} → {to_loc}")

#                 distance_km = round((row["distance_km"] / 1000.0), 2) if row and row.get("distance_km") else 0.0
#                 duration_min = round(row.get("duration_min", 0)) if row else 0

#                 total_km += distance_km
#                 total_min += duration_min

#                 stop_results.append({
#                     "loc": str(to_loc),
#                     "distancePrev": round(distance_km, 2),
#                     "timePrev": round(duration_min)
#                 })

#         result = {
#             "estimatedKm": round(total_km, 2),
#             "estimatedTime": round(total_min),
#             "formattedEstimatedTime": format_duration(total_min),
#             "stops": stop_results,
#         }

#         return success_response(
#             status_code=200,
#             msg="Route distance & time calculated successfully.",
#             result=result
#         )

#     except Exception as e:
#         print("🐍 File: route/handler.py | calculate_route_estimates | Exception:", e)
#         traceback.print_exc()
#         return error_response(status_code=500, error="Failed to calculate route estimates.")
