from .service import RouteService, RouteNotFound, RouteAlreadyExist
from app_config.session import session_scope
from datetime import datetime
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3
import requests
import traceback
from utils.constants import (
    WRITE_CONTRACT, VIEW_CONTRACT, 
    WRITE_RATE, VIEW_RATE,
    WRITE_VEHICLE, VIEW_VEHICLE,
    WRITE_ROUTE, VIEW_ROUTE,
    APPROVE_CONTRACT, APPROVE_RATE, APPROVE_ROUTE, APPROVE_VEHICLE)
from modules.auth.authentication import require_scope


GOOGLE_MAPS_API_KEY = secrets.GOOGLE_MAPS_API_KEY


@require_scope([WRITE_ROUTE])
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

    try:
        start_date = datetime.strptime(payload.get("start_date"), "%Y-%m-%d").date()
        end_date = datetime.strptime(payload.get("end_date"), "%Y-%m-%d").date()

        if start_date > end_date:
            return error_response(
                status_code=400,
                error="Invalid date range. Start date cannot be after end date."
            )

        stops = payload.get("stops", [])
        if not stops or len(stops) < 2:
            return error_response(
                status_code=400,
                error="At least two stops are required to create a route."
            )

        with session_scope() as s:
            overlap_query = text(f"""
                SELECT route_id, route_name, effective_from, effective_to
                FROM {secrets.SCHEMA}.route_mast
                WHERE is_active = TRUE
                AND (
                    (:start_date, :end_date) OVERLAPS (effective_from, effective_to)
                )
                LIMIT 1
            """)

            existing_route = s.execute(overlap_query, {
                "start_date": start_date,
                "end_date": end_date
            }).mappings().first()

            if existing_route:
                existing = {k: v for k, v in existing_route.items()}
                return error_response(
                    status_code=409,
                    error="Active route already exists for overlapping effective date range.",
                    # details=existing
                )

            service = RouteService(s, 381260)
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

    except RouteAlreadyExist as e:
        return error_response(status_code=400, error= f"Route with same or subset of stores already exists.")
    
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

@require_scope([VIEW_ROUTE, WRITE_ROUTE])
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


@require_scope([WRITE_ROUTE])
def update_route(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    if not payload or not payload.get("route_id"):
        return error_response(status_code=400, error="Missing 'route_id' in payload.")

    try:
        with session_scope() as s:
            svc = RouteService(s, 381260)
            res, status = svc.update(payload)

            msg = (
                "Approval request raised for route update."
                if status == 202
                else "Route updated successfully."
            )
            return success_response(status_code=status, msg=msg, result=res)

    except Exception as e:
        print("🐍 route/handler.py | update_route:", e)
        traceback.print_exc()

        if "overlap" in str(e).lower():
            return error_response(
                status_code=409,
                error="Update failed: Another active route already exists for the overlapping date range."
            )
        return error_response(status_code=500, error="Unexpected error while updating route.")
        
# @require_scope([WRITE_ROUTE])
# def update_route(**kwargs):
#     token_data = kwargs.get("token_data")
#     payload = kwargs.get("payload")

#     try:
#         with session_scope() as s:
#             svc = RouteService(s, 381260)
#             res, status_code = svc.update(payload)
#             return success_response(status_code=status_code, msg="Route updated successfully.", result=res)

#     except RouteNotFound as e:
#         return error_response(status_code=404, error=str(e))

#     except Exception as e:
#         print("🐍 route/handler.py | update_route:", e)
#         traceback.print_exc()

#         if "overlapping date range" in str(e).lower():
#             return error_response(
#                 status_code=409,
#                 error="Update failed: Another active route already exists for the overlapping date range."
#             )

#         return error_response(status_code=500, error="Something went wrong while updating the route.")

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

@require_scope([VIEW_ROUTE, WRITE_ROUTE, APPROVE_ROUTE])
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

                distance_km = round((row["distance_km"] / 1000.0), 2) if row and row.get("distance_km") else 0.0
                duration_min = round(row.get("duration_min", 0)) if row else 0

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
