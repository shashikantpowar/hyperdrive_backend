from .service import RateService, RateNotFound
from app_config.session import session_scope
from utils.helper import snake_to_camel_case
from utils.http_response import success_response, error_response
from datetime import datetime
import traceback
from sqlalchemy import text
from app_config.secrets import secrets
from sqlalchemy.exc import IntegrityError
from utils.constants import (
    WRITE_CONTRACT, VIEW_CONTRACT, 
    WRITE_RATE, VIEW_RATE,
    WRITE_VEHICLE, VIEW_VEHICLE,
    WRITE_ROUTE, VIEW_ROUTE,
    APPROVE_CONTRACT, APPROVE_RATE, APPROVE_ROUTE, APPROVE_VEHICLE)
from modules.auth.authentication import require_scope


@require_scope([WRITE_RATE])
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
    try:
        with session_scope() as s:
            svc = RateService(s, user_id)
            res, status = svc.create(payload)
            if status != 200:
                return error_response(status_code=status, error=res.get("error"))
            return success_response(status_code=200, msg="Rate created successfully.", result=res)
    except Exception as e:
        print("🐍 rate/handler.py | create_rate:", e)
        return error_response(status_code=500, error="Unexpected error while creating rate.")

# @require_scope([WRITE_RATE])
# def update_rate(**kwargs):
#     """
#     Expected body:
#     {
#         "rateId": 901,
#         "tripRate": 18500.0,
#         "perKmRate": 46.0,
#         "effectiveTo": "2026-12-31"
#     }
#     """
#     token_data = kwargs.get("token_data")
#     payload = kwargs.get("payload")
#     try:
#         with session_scope() as s:
#             svc = RateService(s, 381260)
#             res, status = svc.update(payload)
#             if status != 200:
#                 return error_response(status_code=status, error=res.get("error"))
#             return success_response(status_code=200, msg="Rate updated successfully.", result=res)
#     except Exception as e:
#         print("🐍 rate/handler.py | update_rate:", e)
#         return error_response(status_code=500, error="Unexpected error while updating rate.")

@require_scope([WRITE_RATE])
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

@require_scope([VIEW_RATE, WRITE_RATE])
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
    try:
        with session_scope() as s:
            svc = RateService(s, user_id)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)

    except Exception as e:
        print("🐍 rate/handler.py | list_rates:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while fetching rates.")
