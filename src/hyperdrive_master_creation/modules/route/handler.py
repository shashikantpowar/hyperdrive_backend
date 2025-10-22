from .service import RouteService, RouteNotFound
from app_config.session import session_scope
from datetime import datetime
from utils.helper import error_response, success_response, snake_to_camel_case
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3
import requests
import traceback

GOOGLE_MAPS_API_KEY = secrets.GOOGLE_MAPS_API_KEY


def create_route(**kwargs):
    """
    Expected body (JSON):
    {
        "contractId": 1223,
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
    payload = kwargs.get("payload")
    start_date = datetime.strptime(payload.get("start_date"), "%Y-%m-%d").date()
    end_date = datetime.strptime(payload.get("end_date"), "%Y-%m-%d").date()

    if start_date > end_date:
        return error_response(
            400,
            error="Invalid date range. Start date cannot be after end date",
        )

    with session_scope() as s:
        service = RouteService(s, 381260)

    try:
        res, status_code = service.create(payload)
        msg = "Route created successfully."
        return success_response(status_code=status_code, msg=msg, result=res)
    except RouteNotFound as e:
        msg = str(e)
        return error_response(status_code=404, error=msg)
    except Exception as e:
        print("🐍 File: route/handler.py | Line: 40 | create_route ~ e",e)
        msg = "Something went wrong while creating the route."
        return error_response(status_code=500, error=msg)

def list_routes(**kwargs):
    """
    List all routes with filters, pagination, and sorting.

    Query params:
      - pageSize: int (default 10)
      - page: int (default 1)
      - search: str (search by route_name)
      - contractId: int
      - freightMethod: str
      - dcCity: str
      - isActive: bool
      - startDate: str (YYYY-MM-DD)
      - endDate: str (YYYY-MM-DD)
      - sortBy: str (any column)
      - sortOrder: str ('asc' / 'desc')
    """
    params = (kwargs.get("params") or {})
    limit = int(params.get("pageSize", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")

    try:
        with session_scope() as s:
            svc = RouteService(s, 421523)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)
    except Exception as e:
        print("🐍 File: route/handler.py | list_routes | Exception:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Failed to fetch route list")
    

def update_route(**kwargs):
    """
    Expected body (JSON):
    {
        "routeId": 40512,
        "routeName": "Mumbai–Pune Express Route",
        "tollCost": 175.5,
        "frequency": ["Mon", "Wed", "Fri"],
        "startDate": "2025-12-31",
        "endDate": "2026-12-30",
        "isActive": true,
        "stops": [
            {"loc": "1594", "distancePrev": 0, "timePrev": "0m"},
            {"loc": "1601", "distancePrev": 40.2, "timePrev": "55m"},
            {"loc": "1108", "distancePrev": 54.0, "timePrev": "1h 15m"}
        ]
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    try:
        with session_scope() as s:
            svc = RouteService(s,  381260)
            res, status_code = svc.update(payload)
            msg = "Route updated successfully."
            return success_response(status_code=status_code, msg=msg, result=res)

    except RouteNotFound as e:
        msg = str(e)
        return error_response(status_code=404, error=msg)
    except Exception as e:
        print("🐍 File: route/handler.py | update_route ~ e", e)
        traceback.print_exc()
        msg = "Something went wrong while updating the route."
        return error_response(status_code=500, error=msg)
    

#     payload = kwargs.get("payload")
#     key = payload.get("key")
#     content_type = payload.get("content_type")
#     lambda_ = boto3.client("lambda")
#     fn_arn = "docuverse_uat_v2" 

#     payload = {
#         "version": "2.0",
#         "routeKey": "$default",
#         "rawPath": "/getPreSignedPostUrl",
#         "headers": {"content-type": "application/json"},
#         "requestContext": {"http": {"method": "POST"}},
#         "body": json.dumps({"key": key, "contentType": content_type}),
#         "isBase64Encoded": False,
#     }

#     response = lambda_.invoke(
#         FunctionName=fn_arn,
#         InvocationType="RequestResponse", 
#         Payload=json.dumps(payload).encode("utf-8"),
#     )

#     payload_bytes = response["Payload"].read()
#     payload_str = payload_bytes.decode("utf-8")

#     try:
#         payload = json.loads(payload_str)
#     except json.JSONDecodeError:
#         payload = payload_str    
    
#     print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload)
#     if payload.get("statusCode") == 200:
#         url = payload.get("body").get("result")
#     else:
#         url = None
    
#     return success_response(
#         status_code=200,
#         result=url
#     )    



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

def calculate_route_estimates(**kwargs):
    """
    Expected body:
    {
        "stops": [1594, 1601, 1108]
    }

    Returns:
    {
        "estimatedKm": 94.2,
        "estimatedTime": 120,
        "stops": [
            {"loc": "1594", "distancePrev": 0, "timePrev": 0},
            {"loc": "1601", "distancePrev": 35.8, "timePrev": 45},
            {"loc": "1108", "distancePrev": 58.4, "timePrev": 75}
        ]
    }
    """
    try:
        body = kwargs.get("payload", {})
        stops = body.get("stops", [])
        if not stops or len(stops) < 2:
            return error_response(status_code=400, error="At least two stops are required")

        with session_scope() as s:
            sql = text(f"""
                SELECT loc, latitude, longitude
                FROM {secrets.MASTER_SCHEMA}.loc
                WHERE loc = ANY(:stop_ids)
            """)
            rows = s.execute(sql, {"stop_ids": stops}).mappings().all()
            location_map = {row["loc"]: (row["latitude"], row["longitude"]) for row in rows}

        missing = [s for s in stops if s not in location_map]
        if missing:
            return error_response(status_code=404, error=f"Coordinates not found for stops: {missing}")

        coords = [f"{lat},{lon}" for lat, lon in [location_map[s] for s in stops]]
        print("🐍 File: route/handler.py | Line: 185 | calculate_route_estimates ~ coords",coords)

        total_km = 0.0
        total_min = 0
        stop_results = []

        for i in range(len(coords)):
            if i == 0:
                stop_results.append({"loc": str(stops[i]), "distancePrev": 0, "timePrev": 0})
                continue

            origin = coords[i - 1]
            destination = coords[i]
            url = (
                f"https://maps.googleapis.com/maps/api/distancematrix/json?"
                f"origins={origin}&destinations={destination}&key={GOOGLE_MAPS_API_KEY}"
            )

            res = requests.get(url)
            data = res.json()

            if data.get("status") != "OK":
                raise Exception(f"Distance Matrix API error: {data.get('status')}")

            element = data["rows"][0]["elements"][0]
            if element.get("status") != "OK":
                raise Exception(f"Error for {origin} → {destination}: {element.get('status')}")

            distance_km = element["distance"]["value"] / 1000.0
            duration_min = element["duration"]["value"] / 60.0

            total_km += distance_km
            total_min += duration_min

            stop_results.append({
                "loc": str(stops[i]),
                "distancePrev": round(distance_km, 2),
                "timePrev": round(duration_min)
            })

        result = {
            "estimatedKm": round(total_km, 2),
            "estimatedTime": round(total_min),
            "stops": stop_results,
            "formattedEstimatedTime": format_duration(total_min),
        }

        return success_response(
            status_code=200,
            msg="Route distance & time calculated successfully.",
            result=result
        )

    except Exception as e:
        print("🐍 File: route/handler.py | calculate_route_estimates | Exception:", e)
        traceback.print_exc()
        msg = "Failed to calculate route estimates."
        return error_response(status_code=500, error=msg)