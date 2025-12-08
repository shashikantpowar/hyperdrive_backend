from .service import TripService, RouteAlreadyExist, RouteNameAlreadyExist, TripSubsetOverlap
from app_config.session import session_scope
from datetime import datetime
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import requests
import traceback
from utils.constants import (
ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE, TRIP_WRITE
)
from modules.auth.authentication import require_scope_or_location
from utils.helper import get_dc_cities_for_locations



@require_scope_or_location([TRIP_WRITE], module="Route Management")
def create_ad_hoc(**kwargs):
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
    try:
        start_date = datetime.strptime(payload.get("effective_from"), "%Y-%m-%d").date()
        end_date = datetime.strptime(payload.get("effective_to"), "%Y-%m-%d").date()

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
                service = TripService(s, user_id)

                result, status = service.create_ad_hoc_trip(payload)
                return success_response(200, "Ad-Hoc Trip Created Successfully", result)


    except ValueError as e:
        return error_response(status_code=400, error=f"Invalid date format: {e}")
    except TripSubsetOverlap as e:
                        return error_response(
                            status_code=409,
                            error="Overlapping active trips found",
                            result=e.conflicts     # exactly what frontend UX requires
                        )
    except RouteNameAlreadyExist as e:
        return error_response(status_code=400, error= f"Route name '{payload.get('route_name')}' already exists. Please use a different name")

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
