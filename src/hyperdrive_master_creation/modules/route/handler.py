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
    payload = kwargs.get("payload") or {}

    try:
        start_date = datetime.strptime(payload.get("start_date"), "%Y-%m-%d").date()
        end_date = datetime.strptime(payload.get("end_date"), "%Y-%m-%d").date()

        if start_date > end_date:
            return error_response(
                400,
                error="Invalid date range. Start date cannot be after end date."
            )

        with session_scope() as s:
            overlap_query = text(f"""
                SELECT route_id, route_name, effective_from, effective_to, is_active
                FROM {secrets.SCHEMA}.route_mast
                WHERE contract_id = :contract_id
                  AND is_active = TRUE
                  AND (
                      (:start_date, :end_date) OVERLAPS (effective_from, effective_to)
                  )
                LIMIT 1
            """)

            existing_route = s.execute(overlap_query, {
                "contract_id": payload.get("contract_id"),
                "start_date": start_date,
                "end_date": end_date
            }).mappings().first()

            if existing_route:
                existing = {k: v for k, v in existing_route.items()}
                return success_response(
                    status_code=409,
                    msg="Active route already exists for this contract in the given period.",
                    result=existing
                )

            service = RouteService(s, 381260)
            res, status_code = service.create(payload)

            if status_code == 200:
                return success_response(
                    status_code=200,
                    msg="Route created successfully.",
                    result=res
                )
            else:
                return error_response(
                    status_code=status_code,
                    error="Unexpected status code from RouteService."
                )

    except RouteNotFound as e:
        return error_response(status_code=404, error=str(e))

    except ValueError as e:
        return error_response(status_code=400, error=f"Invalid date format: {e}")

    except Exception as e:
        print("🐍 File: route/handler.py | create_route:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while creating the route.")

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

        total_km = 0.0
        total_min = 0
        stop_results = []

        with session_scope() as s:
            for i in range(len(stops)):
                if i == 0:
                    stop_results.append({"loc": str(stops[i]), "distancePrev": 0, "timePrev": 0})
                    continue

                from_loc = stops[i - 1]
                to_loc = stops[i]

                sql = text(f"""
                    SELECT distance_google AS distance_km, duration_google AS duration_min
                    FROM {secrets.SCHEMA}.distance_matrix
                    WHERE from_loc = :from_loc AND to_loc = :to_loc
                    LIMIT 1
                """)

                row = s.execute(sql, {"from_loc": from_loc, "to_loc": to_loc}).mappings().first()

                # if not row:
                    # raise Exception(f"⚠️ Missing distance record for {from_loc} → {to_loc}")

                distance_km = row["distance_km"] if row else 0.0
                duration_min = row["duration_min"] if row else 0.0

                total_km += distance_km
                total_min += duration_min

                stop_results.append({
                    "loc": str(to_loc),
                    "distancePrev": round(distance_km, 2),
                    "timePrev": round(duration_min)
                })

        result = {
            "estimatedKm": round(total_km, 2),
            "estimatedTime": round(total_min),
            "formattedEstimatedTime": format_duration(total_min),
            "stops": stop_results,
        }

        return success_response(
            status_code=200,
            msg="Route distance & time calculated successfully.",
            result=result
        )

    except Exception as e:
        print("🐍 File: route/handler.py | calculate_route_estimates | Exception:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Failed to calculate route estimates.")
