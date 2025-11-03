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

    start_date = datetime.strptime(payload.get("effective_from"), "%Y-%m-%d").date()
    end_date = datetime.strptime(payload.get("effective_to"), "%Y-%m-%d").date()

    if start_date > end_date:
        return error_response(
            400,
            error="Invalid date range. Start date cannot be after end date",
        )

    try:
        with session_scope() as s:
            overlap_query = text(f"""
                SELECT rate_id, contract_id, vehicle_type_primary, trip_rate::float, effective_from::varchar, effective_to::varchar
                FROM {secrets.SCHEMA}.rate_mast
                WHERE contract_id = :contract_id
                AND payload_capacity_min = :payload_capacity_min
                AND (
                    (:start_date, :end_date) OVERLAPS (effective_from, effective_to)
                )
                LIMIT 1
            """)
            existing_rate = s.execute(
                overlap_query,
                {
                    "contract_id": payload["contract_id"],
                    "start_date": start_date,
                    "end_date": end_date,
                    "payload_capacity_min": payload.get("payload_capacity_min")
                },
            ).mappings().first()

            if existing_rate:
                existing = {snake_to_camel_case(k): v for k, v in existing_rate.items()}
                print("🐍 File: rate/handler.py | Line: 75 | create_rate ~ existing",existing)
                return success_response(
                    status_code=409,
                    msg="Rate already exists for this contract in the given period.",
                    result=existing,
                )

            # --- Step 2: If no overlap, proceed with creation
            svc = RateService(s, 381260)
            res, status_code = svc.create(payload)

            return success_response(
                status_code=status_code,
                msg="Rate created successfully.",
                result=res,
            )

    except IntegrityError as e:
        print("🧱 IntegrityError in create_rate:", e)
        traceback.print_exc()
        # Optionally handle a known unique constraint name (if any)
        if "uniq_contract_vehicle_type_active_rate" in str(e.orig):
            return error_response(
                status_code=409,
                error="Active rate already exists for this contract and vehicle type.",
            )
        else:
            return error_response(
                status_code=500,
                error="Database constraint violation while creating rate.",
            )

    except Exception as e:
        print("🐍 rate/handler.py | create_rate:", e)
        traceback.print_exc()
        return error_response(
            status_code=500,
            error="Something went wrong while creating the rate.",
        )

@require_scope([WRITE_RATE])
def update_rate(**kwargs):
    """
    Expected body:
    {
        "rateId": 901,
        "tripRate": 18500.0,
        "perKmRate": 46.0,
        "effectiveTo": "2026-12-31"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    try:
        with session_scope() as s:
            svc = RateService(s, 381260)
            res, status_code = svc.update(payload)
            return success_response(status_code=status_code, msg="Rate updated successfully.", result=res)

    except RateNotFound as e:
        return error_response(status_code=404, error=str(e))
    except Exception as e:
        print("🐍 rate/handler.py | update_rate:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while updating the rate.")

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

    try:
        with session_scope() as s:
            svc = RateService(s, 381260)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)

    except Exception as e:
        print("🐍 rate/handler.py | list_rates:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while fetching rates.")
