from .service import RateService
from app_config.session import session_scope
from utils.http_response import success_response, error_response
import traceback
from utils.constants import (
RATE_APPROVE, RATE_VIEW, RATE_WRITE
)
from modules.auth.authentication import require_scope_or_location
from utils.helper import get_dc_cities_for_locations
from sqlalchemy import text
from app_config.secrets import secrets

@require_scope_or_location([RATE_WRITE], module="Rate Management")
def create_rate(**kwargs):
    """
    Expected body (JSON):
    {
        "contractId": 1223,
        "vehicleTypePrimary": "Truck 10T",
        "vehicleTypeAlternate": "Mini Truck",
        "payloadCapacityMin": 5.0,
        "payloadCapacityMax": 10.0,
        "tripRate": 18000.00,
        "tripRateRouteId": 40512,
        "perKmRate": 45.5,
        "minGuaranteeKm": 2000,
        "mgAmount": 90000,
        "waitingChargePerHour": 250.0,
        "effectiveFrom": "2025-11-01",
        "effectiveTo": "2026-10-31",
        "priFleetId": 101,
        "secFleetId": 102
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")
    user_id = token_data.get("employee_id")
    rate_name = payload.get("name").strip()
    try:
        with session_scope() as s:
            if rate_name:
                name_check_sql = text(f"""
                    SELECT rate_id FROM {secrets.SCHEMA}.rate_mast
                    WHERE name = :name
                """)

                existing_name = s.execute(name_check_sql, {"name": rate_name}).mappings().first()
                if existing_name:
                    return error_response(
                        status_code=409,
                        error=f"Rate name '{rate_name}' already exists. Please use a different name."
                    )

            svc = RateService(s, user_id)
            res, status = svc.create(payload)
            if status != 200:
                return error_response(status_code=status, error=res.get("error"))
            return success_response(status_code=200, msg="Rate created successfully.", result=res)
    except Exception as e:
        print("🐍 rate/handler.py | create_rate:", e)
        return error_response(status_code=500, error="Unexpected error while creating rate.")

@require_scope_or_location([RATE_WRITE], module="Rate Management")
def update_rate(**kwargs):
    """
    Update a rate — validates range, overlap, and creates approval request.
    """
    payload = kwargs.get("payload")
    token_data = kwargs.get("token_data")
    user_id = token_data.get("employee_id")
    if not payload or not payload.get("rate_id"):
        return error_response(status_code=400, error="Missing 'rate_id' in payload.")

    try:
        with session_scope() as s:

            if "rate_name" in payload and payload.get("rate_name"):
                new_name = payload["rate_name"].strip()

                name_check = text(f"""
                    SELECT rate_id
                    FROM {secrets.SCHEMA}.rate_mast
                    WHERE name = :name
                    AND rate_id <> :rate_id
                    LIMIT 1
                """)

                with session_scope() as s:
                    existing = s.execute(name_check, {
                        "name": new_name,
                        "rate_id": payload["rate_id"]
                    }).mappings().first()

                    if existing:
                        return error_response(
                            status_code=409,
                            error=f"Rate name '{new_name}' already exists. Please choose another name."
                        )            
            svc = RateService(s, user_id)
            res, status = svc.update(payload)

            if status in [200, 202]:
                msg = (
                    "Approval request raised for rate update."
                    if status == 202
                    else "Rate updated successfully."
                )
                return success_response(status_code=status, msg=msg, result=res)

            return error_response(status_code=status, error=res.get("error"))
    except Exception as e:
        print("🐍 rate/handler.py | update_rate:", e)
        return error_response(status_code=500, error="Unexpected error while updating rate.")

@require_scope_or_location([RATE_VIEW, RATE_WRITE],module="Rate Management")
def list_rates(**kwargs):
    """
    Query Params:
    - pageSize
    - page
    - search
    - contractId
    - vehicleType
    - effectiveFrom
    - effectiveTo
    - sortBy
    - sortOrder
    """
    params = kwargs.get("params") or {}
    limit = int(params.get("pageSize", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")
    user_id = kwargs.get('token_data').get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")

    try:
        with session_scope() as s:
            dc_city_list_payload = get_dc_cities_for_locations(s, allowed_locations)
            if dc_city_list_payload:
                params["dc_city_list"] = dc_city_list_payload

            svc = RateService(s, user_id)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)

    except Exception as e:
        print("🐍 rate/handler.py | list_rates:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while fetching rates.")
