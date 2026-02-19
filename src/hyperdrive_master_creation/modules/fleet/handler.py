from .service import FleetService, FleetNotFound, FleetInActive, PayloadDifference, PayloadInvalid
from app_config.session import session_scope
import traceback
from app_config.secrets import secrets
import boto3
from utils.http_response import success_response, error_response
from utils.openAI import extract_rc_id_from_gemini, extract_vehicle_details_from_gemini
import requests
import base64
import time
import os
from sqlalchemy import text
import json
from datetime import datetime, timedelta, timezone
from utils.constants import (
 VEHICLE_VIEW, VEHICLE_WRITE, 
)
from modules.auth.authentication import require_scope_or_location
from modules.contract.handler import query_suppliers
from utils.helper import get_dc_cities_for_locations, log_third_party_request, log_third_party_response
import time

@require_scope_or_location([VEHICLE_WRITE], module="Vehicle Management")
def create_fleet(**kwargs):
    """
    Expected body:
    {
        "vehicleNum": "MH12AB3456",
        "vendorId": 2201,
        "vehicleType": "Truck 10T",
        "payloadWt": 10.0,
        "payloadVol": 22.5,
        "lengthFt": 24.0,
        "widthFt": 8.0,
        "heightFt": 8.5,
        "volumeCft": 1632.0,
        "kmType": "per_km",
        "gpsProvider": "MapMyIndia",
        "gpsDeviceNumber": "GPS-1001",
        "isGpsEnabled": true,
        "manufacYear": 2022,
        "regDate": "2022-06-15"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")
    user_id = kwargs.get("token_data").get("employee_id")
    vehicle_num = payload.get("vehicle_num")
    vendor_id = payload.get("vendor_id")    
    try:
        with session_scope() as s:
            existing = s.execute(
                text(f"""
                    SELECT fm.fleet_id, fm.vehicle_num, fm.vendor_id, ms.sup_name AS vendor_name
                    FROM {secrets.SCHEMA}.fleet_mast fm
                    INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms ON ms.supplier = fm.vendor_id
                    WHERE fm.vehicle_num = :vehicle_num
                    AND fm.vendor_id = :vendor_id
                    AND COALESCE(fm.is_active, true)
                    LIMIT 1
                """),
                {"vehicle_num": vehicle_num, "vendor_id": vendor_id}
            ).mappings().first()

            if existing:
                vendor_name = existing.get("vendor_name", vendor_id)
                return error_response(status_code=500, error=f"Active fleet already exists for vehicle '{vehicle_num} nd vendor '{vendor_name}'. Please deactivate the existing record before creating a new one.'")
                # raise Exception(
                #     f"Active fleet already exists for vehicle '{vehicle_num}' "
                #     f"and vendor '{vendor_name}'. Please deactivate the existing record before creating a new one."
                # )
            vendor_rows, _ = query_suppliers(s, vendor_id=payload.get("vendor_id"), limit=1, offset=0)
            payload["vendor_name"] = vendor_rows[0]["sup_name"] if vendor_rows else ""
            svc = FleetService(s, user_id)
            res, status_code = svc.create(payload)
            return success_response(status_code=status_code, msg="Fleet created successfully.", result=res)
    except FleetInActive as e:
        return error_response(status_code=500, error=f"RC status for vehicle is UNKNOWN. Only ACTIVE vehicles can be added.")
    except PayloadInvalid as e:
        return error_response(status_code=500, error=f"Invalid or missing weight values — all weights must be positive.")
    except PayloadDifference as e:
        #             f"Invalid payload: {payload_wt} MT. It must be within 25% of (Gross - Unladen) = {diff:.2f} MT "
        # f"(allowed range: {min_allowed:.2f} – {max_allowed:.2f} MT)."
        return error_response(status_code=500, error=f"Invalid payload: It must be within 25% of (Gross - Unladen)")
    

    except Exception as e:
        print("🐍 fleet/handler.py | create_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while creating the fleet.")

@require_scope_or_location([VEHICLE_WRITE], module="Vehicle Management")
def update_fleet(**kwargs):
    """
    Handles fleet update — triggers approval flow.
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")
    user_id = token_data.get("employee_id")
    vehicle_num = payload.get("vehicle_num")
    vendor_id = payload.get("vendor_id")
    is_active = payload.get("is_active", True)
    
    if not payload or not payload.get("fleet_id"):
        return error_response(status_code=400, error="Missing 'fleet_id' in payload.")

    try:
        with session_scope() as s:

            if is_active:
                existing = s.execute(
                    text(f"""
                        SELECT fm.fleet_id, fm.vehicle_num, fm.vendor_id, ms.sup_name AS vendor_name
                        FROM {secrets.SCHEMA}.fleet_mast fm
                        INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms ON ms.supplier = fm.vendor_id
                        WHERE fm.vehicle_num = :vehicle_num
                        AND fm.vendor_id = :vendor_id
                        AND COALESCE(fm.is_active, true)
                        AND fm.fleet_id <> :fleet_id
                        LIMIT 1
                    """),
                    {
                        "vehicle_num": vehicle_num,
                        "vendor_id": vendor_id,
                        "fleet_id": payload.get("fleet_id")
                    }
                ).mappings().first()

                if existing:
                    vendor_name = existing.get("vendor_name", vendor_id)
                    raise Exception(
                        f"Another active fleet already exists for vehicle '{vehicle_num}' "
                        f"and vendor '{vendor_name}'. Please deactivate it before activating this one."
                    )        
            svc = FleetService(s, user_id)
            res, status_code = svc.update(payload)

            if status_code == 202:
                return success_response(status_code=status_code, msg="Approval request raised for fleet update.", result=res)
            elif status_code == 200:
                return success_response(status_code=status_code, msg="Fleet updated successfully.", result=res)
            else:
                return error_response(status_code=status_code, error=res["error"])
            

    except Exception as e:
        print("🐍 fleet/handler.py | update_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while updating the fleet.")

@require_scope_or_location([VEHICLE_VIEW, VEHICLE_WRITE], module="Vehicle Management")
def list_fleet(**kwargs):
    """
    Query Params:
    - pageSize
    - page
    - search
    - vendorId
    - vehicleType
    - isActive
    - sortBy
    - sortOrder
    - tripId
    - isBreakdown
    """
    params = kwargs.get("params") or {}
    limit = int(params.get("page_size", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")
    user_id = kwargs.get("token_data").get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")
    try:
        with session_scope() as s:
            svc = FleetService(s, user_id)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)
    except Exception as e:
        print("🐍 fleet/handler.py | list_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while fetching fleet list.")



# def surepass_verification(rc_number: str):
#     """
#     Fetch RC vehicle details from Surepass and upsert into DB.
#     Returns the parsed vehicle_data (dict).
#     """
#     api_url = secrets.SURE_PASS_API
#     headers = {
#         "Content-Type": "application/json",
#         "Authorization": secrets.SURE_PASS_API_KEY
#     }
#     payload = {"id_number": rc_number, "enrich": True}

#     try:
#         response = requests.post(api_url, headers=headers, json=payload, timeout=15)
#         response.raise_for_status()
#         vehicle_data = response.json()
#         print(f"🚘 Surepass response received successfully for {rc_number}")
#     except requests.RequestException as e:
#         raise Exception(f"Surepass API request failed: {e}")

#     with session_scope() as s:
#         upsert_sql = text(f"""
#             INSERT INTO {secrets.SCHEMA}.vehicle_attributes (vehicle_number, vehicle_details)
#             VALUES (:vehicle_number, CAST(:vehicle_details AS jsonb))
#             ON CONFLICT (vehicle_number)
#             DO UPDATE SET
#                 vehicle_details = EXCLUDED.vehicle_details,
#                 updated_at = timezone('Asia/Kolkata', NOW())
#             RETURNING id;
#         """)
#         s.execute(upsert_sql, {
#             "vehicle_number": rc_number,
#             "vehicle_details": json.dumps(vehicle_data)
#         })
#         s.commit()

#     print(f"💾 Vehicle details stored/updated in vehicle_attributes for {rc_number}")
#     return vehicle_data


@require_scope_or_location([VEHICLE_WRITE], module="Vehicle Management")
def refresh_vehicle_status(**kwargs):
    """
    Refresh vehicle details and update activation status.

    Expected payload:
    {
        "vehicle_num": "DL08AB1234"
    }
    """
    payload = kwargs.get("payload", {})
    user_id = kwargs.get("token_data", {}).get("employee_id")
    vehicle_number = payload.get("vehicle_num")

    if not vehicle_number:
        return error_response(status_code=400, error="Missing 'vehicle_num' in payload")

    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    vehicle_data = None
    is_active = True
    reasons = []

    with session_scope() as s:
        check_sql = text(f"""
            SELECT vehicle_details, updated_at
            FROM {secrets.SCHEMA}.vehicle_attributes
            WHERE vehicle_number = :vehicle_number
        """)
        existing = s.execute(check_sql, {"vehicle_number": vehicle_number}).mappings().first()

        if not existing:
            print("⚙️ No existing record found. Fetching from Surepass...")
            vehicle_data = surepass_verification(vehicle_number, user_id=user_id)
        else:
            updated_at = existing["updated_at"]
            age_days = (datetime.now(timezone(timedelta(hours=5, minutes=30))) - updated_at).days
            print(f"📅 Record age: {age_days} days")

            if age_days > 1:
                print("🔄 Refreshing Surepass data...")
                vehicle_data = surepass_verification(vehicle_number, user_id=user_id)
            else:
                print("✅ Using existing vehicle data (recent)")
                vehicle_data = existing["vehicle_details"]

        if isinstance(vehicle_data, str):
            vehicle_data = json.loads(vehicle_data)

        data = vehicle_data.get("data", {}) if vehicle_data else {}

        def parse_date(val):
            if not val:
                return None
            try:
                return datetime.strptime(val, "%Y-%m-%d").date()
            except Exception:
                return None

        rc_status = (data.get("rc_status") or "").upper()
        permit_valid_upto = parse_date(data.get("permit_valid_upto"))
        pucc_upto = parse_date(data.get("pucc_upto"))
        insurance_upto = parse_date(data.get("insurance_upto"))

        if rc_status != "ACTIVE":
            is_active = False
            reasons.append("RC not active")

        if permit_valid_upto and permit_valid_upto < today:
            is_active = False
            reasons.append("Permit expired")
        elif not permit_valid_upto:
            reasons.append("Permit missing")

        if pucc_upto and pucc_upto < today:
            is_active = False
            reasons.append("PUCC expired")
        elif not pucc_upto:
            reasons.append("PUCC missing")

        if insurance_upto and insurance_upto < today:
            is_active = False
            reasons.append("Insurance expired")
        elif not insurance_upto:
            reasons.append("Insurance missing")

        # --- Update fleet_mast ---
        upd = text(f"""
            UPDATE {secrets.SCHEMA}.fleet_mast
            SET is_active = :is_active,
                updated_at = timezone('Asia/Kolkata', NOW())
            WHERE vehicle_num = :vehicle_num
        """)
        s.execute(upd, {
            "is_active": is_active,
            "vehicle_num": vehicle_number
        })
        s.commit()

    # --- Response handling ---
    if not is_active:
        return error_response(
            status_code=400,
            error=f"Vehicle activation failed: {', '.join(reasons)}"
        )

    return success_response(
        status_code=200,
        msg="Vehicle verified and activated successfully",
        result={"vehicle_num": vehicle_number}
    )


def upsert_vehicle_details(rc_number: str, vehicle_data: dict):
    with session_scope() as s:
        s.execute(text(f"""
            INSERT INTO {secrets.SCHEMA}.vehicle_attributes
                (vehicle_number, vehicle_details)
            VALUES
                (:rc, CAST(:data AS jsonb))
            ON CONFLICT (vehicle_number)
            DO UPDATE SET
                vehicle_details = EXCLUDED.vehicle_details,
                updated_at = timezone('Asia/Kolkata', NOW())
        """), {
            "rc": rc_number,
            "data": json.dumps(vehicle_data)
        })
        s.commit()


def normalize_idfy_to_surepass(task: dict) -> dict:
    src = task["result"]["extraction_output"]

    return {
        "data": {
            "rc_number": src.get("registration_number"),
            "owner_name": src.get("owner_name"),
            "father_name": src.get("father_name"),
            "maker_model": src.get("manufacturer_model"),
            "maker_description": src.get("manufacturer"),
            "fuel_type": src.get("fuel_type"),
            "vehicle_category": src.get("vehicle_category"),
            "vehicle_category_description": src.get("vehicle_class"),
            "registration_date": src.get("registration_date"),
            "manufacturing_date_formatted": src.get("m_y_manufacturing"),
            "insurance_upto": src.get("insurance_validity"),
            "insurance_company": src.get("insurance_name"),
            "insurance_policy_number": src.get("insurance_policy_no"),
            "vehicle_engine_number": src.get("engine_number"),
            "vehicle_chasi_number": src.get("chassis_number"),
            "registered_at": src.get("registered_place"),
            "present_address": src.get("current_address"),
            "permanent_address": src.get("permanent_address"),
            "cubic_capacity": src.get("cubic_capacity"),
            "wheelbase": src.get("wheelbase"),
            "seat_capacity": src.get("seating_capacity"),
            "standing_capacity": src.get("standing_capacity"),
            "sleeper_capacity": src.get("sleeper_capacity"),
            "norms_type": src.get("norms_type"),
            "color": src.get("colour"),
            "rc_status": src.get("status_verification"),
            "blacklist_status": src.get("blacklist_status"),
            "financed": src.get("is_financed"),
            "financer": src.get("financer"),
            "permit_number": src.get("permit_no"),
            "permit_type": src.get("permit_type"),
            "permit_valid_upto": src.get("permit_validity_upto"),
            "national_permit_number": src.get("npermit_no"),
            "national_permit_upto": src.get("npermit_upto"),
            "tax_upto": src.get("mv_tax_upto"),
            "fit_up_to": src.get("fitness_upto"),
            "pucc_upto": src.get("puc_valid_upto"),
            "vehicle_gross_weight": str(round(float(src.get("gross_vehicle_weight") or 0) / 1000, 3)),
            "unladen_weight": str(round(float(src.get("unladden_weight") or 0) / 1000, 3)),
            "payload_wt": str(round((float(src.get("gross_vehicle_weight") or 0) - float(src.get("unladden_weight") or 0)) / 1000, 3)),
            "body_type": src.get("body_type"),
            "no_cylinders": src.get("number_of_cylinder"),
            "state": src.get("state"),
            "latest_by": src.get("status_verfy_date"),
            "response_metadata": {
                "masked_engine": False,
                "masked_chassis": False,
                "masked_owner_name": src.get("masked_name", False),
                "source": "idfy"
            }
        },
        "success": True,
        "status_code": 200,
        "message": None,
        "message_code": "success"
    }

def idfy_poll_rc_result(request_id: str, user_id=None, timeout_sec=12):
    start = time.time()
    
    # Log Start of Polling
    try:
        with session_scope() as session:
            log_id = log_third_party_request(session, "Idfy", "PollRC", user_id, {"request_id": request_id})
    except Exception:
        log_id = None

    while time.time() - start < timeout_sec:
        try:
            resp = requests.get(
                f"https://eve.idfy.com/v3/tasks?request_id={request_id}",
                headers={
                    "api-key": secrets.IDFY_API_KEY,
                    "account-id": secrets.IDFY_ACCOUNT_ID
                },
                timeout=10
            )
            if log_id:
                with session_scope() as session:
                    log_third_party_response(session, log_id, {"status_code": resp.status_code, "text": resp.text})
            
            resp.raise_for_status()
            data = resp.json()
            print("🐍 File: fleet/handler.py | Line: 422 | idfy_poll_rc_result ~ data",data)

            if data and data[0]["status"] == "completed":
                # Log success
                if log_id:
                    with session_scope() as session:
                        log_third_party_response(session, log_id, data)
                return data[0]
        except Exception as e:
            print(f"Poll check failed: {e}")
            
        time.sleep(1)
    
    if log_id:
        with session_scope() as session:
            log_third_party_response(session, log_id, {"error": "Timeout"})

    raise Exception("IDfy RC verification timed out")


def idfy_submit_rc_task(rc_number: str, user_id=None) -> str:
    from uuid import uuid4
    payload = {
        "task_id": str(uuid4()),
        "group_id": str(uuid4()),
        "data": {"rc_number": rc_number}
    }
    
    log_id = None
    try:
        with session_scope() as session:
            log_id = log_third_party_request(session, "Idfy", "SubmitRC", user_id, payload)
    except Exception:
        pass

    try:
        resp = requests.post(
            secrets.IDIFY_API_ENDPOINT,
            headers={
                "api-key": secrets.IDFY_API_KEY,
                "account-id": secrets.IDFY_ACCOUNT_ID,
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=10
        )
        resp_data = None
        try:
           resp_data = resp.json()
        except:
           resp_data = str(resp.text)

        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, resp_data)

        resp.raise_for_status()
        print("🐍 File: fleet/handler.py | Line: 448 | idfy_submit_rc_task ~ resp",resp)
        return resp.json()["request_id"]
    except Exception as e:
        if log_id:
             with session_scope() as session:
                log_third_party_response(session, log_id, {"error": str(e)})
        raise e

def surepass_verification(rc_number: str, user_id=None) -> dict:
    
    log_id = None
    payload = {"id_number": rc_number, "enrich": True}
    try:
        with session_scope() as session:
            log_id = log_third_party_request(session, "Surepass", "RCVerification", user_id, payload)
    except Exception:
        pass

    try:
        resp = requests.post(
            secrets.SURE_PASS_API,
            headers={
                "Content-Type": "application/json",
                "Authorization": secrets.SURE_PASS_API_KEY
            },
            json=payload,
            timeout=15
        )
        
        resp_data = None
        try:
           resp_data = resp.json()
        except:
           resp_data = str(resp.text)

        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, resp_data)

        resp.raise_for_status()
        data = resp.json()

        if not data.get("success"):
            raise Exception("Invalid Surepass response")

        if data.get("data"):
            v_data = data["data"]
            gross = float(v_data.get("vehicle_gross_weight") or 0)
            unladen = float(v_data.get("unladen_weight") or 0)
            
            if gross > 100:
                v_data["vehicle_gross_weight"] = str(round(gross / 1000, 3))
                v_data["unladen_weight"] = str(round(unladen / 1000, 3))
                v_data["payload_wt"] = str(round((gross - unladen) / 1000, 3))
            else:
                v_data["payload_wt"] = str(round(gross - unladen, 3))

        upsert_vehicle_details(rc_number, data)
        return data

    except Exception as e:
        if log_id:
             with session_scope() as session:
                log_third_party_response(session, log_id, {"error": str(e)})
        raise e


@require_scope_or_location([VEHICLE_WRITE],module="Vehicle Management")
def verify_vehicle_details(**kwargs):
    """
    Expected payload:
    {
        "s3Key": "uploads/vehicle_rc/RC_ABC123.jpg"
    }

    Returns:
    {
        "rcIdNumber": "DL08AB1234",
        "vehicleDetails": {
            "rc_number": "DL08AB1234",
            "owner_name": "JOHN DOE",
            "maker_model": "TATA ACE GOLD",
            "registration_date": "2019-05-20",
            ...
        }
    }
    """
    payload = kwargs.get("payload", {})
    user_id = kwargs.get("token_data", {}).get("employee_id")
    s3_key = payload.get("key")

    if not s3_key:
        return error_response(status_code=400, error="Missing 's3Key' in request payload.")

    try:
        s3_client = boto3.client("s3", region_name="ap-south-1")
        bucket_name = secrets.HYPERDRIVE_BUCKET
        s3_obj = s3_client.get_object(Bucket=bucket_name, Key=f"{secrets.HYPERDRIVE_FOLDER}/master/{s3_key}")
        image_bytes = s3_obj["Body"].read()
        print(f"✅ Successfully fetched S3 object: {s3_key} ({len(image_bytes)} bytes)")

        image_b64 = base64.b64encode(image_bytes).decode("utf-8")
        gemini_api_key = secrets.GOOGLE_API_KEY
        rc_id_number = extract_rc_id_from_gemini(image_b64, gemini_api_key, input_type="base64", user_id=user_id)

        if not rc_id_number:
            return error_response(status_code=422, error="Failed to extract RC number from image.")
        print(f"🪪 Extracted RC Number: {rc_id_number}")

        with session_scope() as s:
            check_sql = text(f"""
                SELECT vehicle_details, updated_at
                FROM {secrets.SCHEMA}.vehicle_attributes
                WHERE vehicle_number = :vehicle_number
            """)
            existing = s.execute(check_sql, {"vehicle_number": rc_id_number}).mappings().first()

        vehicle_data = None
        refresh = True

        if existing:
            updated_at = existing["updated_at"]
            days_since_update = (datetime.now(timezone.utc) - updated_at).days
            print(f"📅 Existing record found ({days_since_update} days old).")

            if days_since_update < 10:
                vehicle_data = existing["vehicle_details"]
                refresh = False
                print(f"🟢 Using cached vehicle details for {rc_id_number}.")
            else:
                print(f"🔄 Cached data older than 10 days — refreshing from Surepass API.")
        else:
            print("⚪ No cached data found — calling Surepass API.")

        if refresh:
            vehicle_data = None
            
            # 1. Surepass Verification
            try:
                print(f"🚀 Attempting Surepass verification for {rc_id_number}...")
                vehicle_data = surepass_verification(rc_id_number, user_id=user_id)
            except Exception as e:
                print(f"⚠️ Surepass verification failed: {e}")

            # 2. IDfy Verification (Fallback)
            if not vehicle_data:
                try:
                    print(f"🔄 Falling back to IDfy verification for {rc_id_number}...")
                    request_id = idfy_submit_rc_task(rc_id_number, user_id=user_id)
                    idfy_task = idfy_poll_rc_result(request_id, user_id=user_id)
                    vehicle_data = normalize_idfy_to_surepass(idfy_task)
                    if vehicle_data:
                        upsert_vehicle_details(rc_id_number, vehicle_data)
                except Exception as e:
                    print(f"⚠️ IDfy verification failed: {e}")

            # 3. Gemini Extraction (Final Fallback)
            if not vehicle_data:
                try:
                    print(f"🧠 Falling back to Gemini AI extraction for {rc_id_number}...")
                    vehicle_data = extract_vehicle_details_from_gemini(image_b64, gemini_api_key, user_id=user_id)
                    if vehicle_data:
                        # extracted_rc = vehicle_data.get("data", {}).get("rc_number")
                        # if extracted_rc and extracted_rc != rc_id_number:
                        #     print(f"⚠️ Warning: Extracted RC '{extracted_rc}' differs from ID-check '{rc_id_number}'. Using '{rc_id_number}'.")
                        #     vehicle_data["data"]["rc_number"] = rc_id_number
                        
                        upsert_vehicle_details(rc_id_number, vehicle_data)
                except Exception as e:
                    print(f"⚠️ Gemini extraction failed: {e}")

            if not vehicle_data:
                return error_response(status_code=500, error="Failed to verify vehicle details from Surepass, IDfy, and Gemini.")

        result = {
            "rcIdNumber": rc_id_number,
            "vehicleDetails": vehicle_data.get("data", {}) if isinstance(vehicle_data, dict) else vehicle_data
        }

        return success_response(
            status_code=200,
            msg="Vehicle details verified successfully.",
            result=result
        )

    except s3_client.exceptions.NoSuchKey:
        return error_response(status_code=404, error=f"File not found in S3: {s3_key}")

    except requests.exceptions.RequestException as e:
        print(f"❌ Surepass API : {e}")
        return error_response(status_code=502, error="Failed to fetch vehicle details from Surepass API.")

    except Exception as e:
        print("🐍 File: fleet/handler.py | verify_vehicle_details | Exception:", e)
        return error_response(status_code=500, error=f"Failed to verify vehicle details: {e}")


def list_gps_vendors(**kwargs):
    """
    Return list of gps vendors currently available
    """
    res = {
        "vendors" : ["wheelsEye","alphaTech","compassTransight","fleetx","jtrack","hitecpoint","apmkingstrack","loconav","kttelemetic","navilap","gati","volty","pidge"]
    }
    return success_response(result=res)


@require_scope_or_location([VEHICLE_WRITE], module="Vehicle Management")
def verify_gps_device_status(**kwargs):
    """
    Expected payload:
    {
        "vehicle_num": "MH12AB1234",
        "gps_provider": "fleetx"
    }

    Returns:
    {
        "vehicle_num": "MH12AB1234",
        "gps_provider": "fleetx",
        "status": "active" | "inactive",
        "last_signal_time": "2025-10-16T14:05:23"
    }
    """

    payload = kwargs.get("payload", {})
    vehicle_num = payload.get("vehicle_num")
    gps_provider = (payload.get("gps_provider") or "").lower().strip()
    action_type = payload.get("action_type")
    if not vehicle_num:
        return error_response(status_code=400, error="Missing required field: vehicle_num")

    if secrets.VERIFY_GPS_DEVICE_STATUS.upper() == "TRUE":
        provider_table_map = {
            "wheelseye": {"table": "gps_wheels_eye", "datetime_col": "created_date", "vehicle_num":"vehicle_number"},
            "alphatech": {"table": "gps_alphatech", "datetime_col": "datetime","vehicle_num":"vehicle_no"},
            "compasstransight": {"table": "gps_transight", "datetime_col": "time","vehicle_num":"vehicle"},
            "fleetx": {"table": "gps_fleetx", "datetime_col": "last_updated_at","vehicle_num":"vehicle_number"},
            "jtrack": {"table": "gps_jtrack", "datetime_col": "gps_datetime","vehicle_num":"vehicle_number"},
            "hitecpoint": {"table": "gps_hitecpoint", "datetime_col": "lastdate","vehicle_num":"veh_name"},
            "apmkingstrack": {"table": "gps_apm_kingstrack", "datetime_col": "timestamp","vehicle_num":"plate_no"},
            "loconav": {"table": "gps_loconav", "datetime_col": "location_timestamp","vehicle_num":"vehicle_number"},
            "kttelemetic": {"table": "gps_kttelemetic", "datetime_col": "timestamp","vehicle_num":"vehicle"},
            "navilap": {"table": "gps_navilap", "datetime_col": "timestamp","vehicle_num":"vehicle_no"},
            "gati": {"table": "gps_gati", "datetime_col": "last_update","vehicle_num":"name"},
            "volty": {"table": "gps_volty", "datetime_col": "time","vehicle_num":"regno"},
            "pidge": {"table": "gps_pidge", "datetime_col": "dttime","vehicle_num":"vname"}
        }

        if gps_provider not in provider_table_map:
            return error_response(status_code=400, error=f"Unknown GPS provider '{gps_provider}'")

        provider_info = provider_table_map[gps_provider]
        table_name = provider_info["table"]
        datetime_col = provider_info["datetime_col"]
        vehicle_num_key = provider_info["vehicle_num"]

        try:
            with session_scope() as s:
                q = text(f"""
                    SELECT {datetime_col} 
                    FROM {secrets.FMS_SCHEMA}.{table_name}
                    WHERE {vehicle_num_key} = :vehicle_num
                    ORDER BY {datetime_col} DESC
                    LIMIT 1
                """)
                row = s.execute(q, {"vehicle_num": vehicle_num}).mappings().first()

                if not row or not row.get(datetime_col):
                    return error_response(
                        status_code=400,
                        error=f"No GPS data found for vehicle '{vehicle_num}' in {gps_provider}.",
                    )

                last_signal_time = row[datetime_col]
                if isinstance(last_signal_time, str):
                    last_signal_time = datetime.fromisoformat(last_signal_time)

                current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
                last_signal_date = last_signal_time.date()

                status = "active" if current_date == last_signal_date else "inactive"

                return success_response(
                    status_code=200,
                    msg=f"GPS device is {status}.",
                    result={
                        "vehicleNum": vehicle_num,
                        "gpsProvider": gps_provider,
                        "status": status,
                        "lastSignalTime": last_signal_time.isoformat()
                    }
                )

        except Exception as e:
            print(f"🐍 File: fleet/handler.py | verify_gps_device_status | Exception: {e}")
            return error_response(status_code=500, error=f"Failed to verify GPS device status: {e}")
    else:
        return success_response(
            status_code=200,
            msg=f"GPS device is active.",
            result={
                "vehicleNum": vehicle_num,
                "gpsProvider": gps_provider,
                "status": "active",
                "lastSignalTime": datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat()
            }
        )        


# @require_scope_or_location([WRITE_VEHICLE])
# def verify_gps_device_status(**kwargs):
#     """
#     Expected payload:
#     {
#         "vehicle_num": "MH12AB1234",
#         "gps_provider": "fleetx",
#         "action_type": "create" | "update" | "sync"
#     }

#     Behavior:
#     - If action_type = 'create' and gps_provider is provided → check that specific provider table.
#     - Otherwise → search across all provider tables (union query).
#     """
#     payload = kwargs.get("payload", {})
#     vehicle_num = (payload.get("vehicle_num") or "").strip()
#     gps_provider = (payload.get("gps_provider") or "").lower().strip()
#     action_type = payload.get("action_type")
#     if (not vehicle_num) or (not action_type):
#         return error_response(status_code=400, error="Missing required field: vehicle_num or action")

#     provider_table_map = {
#         "wheelseye": {"table": "gps_wheels_eye", "datetime_col": "created_date", "vehicle_num": "vehicle_number"},
#         "alphatech": {"table": "gps_alphatech", "datetime_col": "datetime", "vehicle_num": "vehicle_no"},
#         "compasstransight": {"table": "gps_transight", "datetime_col": "time", "vehicle_num": "vehicle"},
#         "fleetx": {"table": "gps_fleetx", "datetime_col": "last_updated_at", "vehicle_num": "vehicle_number"},
#         "jtrack": {"table": "gps_jtrack", "datetime_col": "gps_datetime", "vehicle_num": "vehicle_number"},
#         "hitecpoint": {"table": "gps_hitecpoint", "datetime_col": "lastdate", "vehicle_num": "veh_name"},
#         "apmkingstrack": {"table": "gps_apm_kingstrack", "datetime_col": "timestamp", "vehicle_num": "plate_no"},
#         "loconav": {"table": "gps_loconav", "datetime_col": "location_timestamp", "vehicle_num": "vehicle_number"},
#         "kttelemetic": {"table": "gps_kttelemetic", "datetime_col": "timestamp", "vehicle_num": "vehicle"},
#         "navilap": {"table": "gps_navilap", "datetime_col": "timestamp", "vehicle_num": "vehicle_no"},
#         "gati": {"table": "gps_gati", "datetime_col": "last_update", "vehicle_num": "name"},
#         "volty": {"table": "gps_volty", "datetime_col": "time", "vehicle_num": "regno"},
#         "pidge": {"table": "gps_pidge", "datetime_col": "dttime", "vehicle_num": "vname"},
#     }

#     try:
#         with session_scope() as s:
#             # --- CASE 1: "create" with gps_provider (specific table check)
#             if action_type == "create" and gps_provider:
#                 if gps_provider not in provider_table_map:
#                     return error_response(status_code=400, error=f"Unknown GPS provider '{gps_provider}'")

#                 p = provider_table_map[gps_provider]
#                 q = text(f"""
#                     SELECT {p['datetime_col']} AS last_signal_time
#                     FROM {secrets.FMS_SCHEMA}.{p['table']}
#                     WHERE {p['vehicle_num']} = :vehicle_num
#                     ORDER BY {p['datetime_col']} DESC
#                     LIMIT 1
#                 """)
#                 row = s.execute(q, {"vehicle_num": vehicle_num}).mappings().first()

#                 if not row or not row.get("last_signal_time"):
#                     return error_response(
#                         status_code=404,
#                         error=f"No GPS data found for vehicle '{vehicle_num}' in {gps_provider}."
#                     )

#                 last_signal_time = row["last_signal_time"]
#                 if isinstance(last_signal_time, str):
#                     try:
#                         last_signal_time = datetime.fromisoformat(last_signal_time)
#                     except Exception:
#                         last_signal_time = datetime.strptime(last_signal_time.split(".")[0], "%Y-%m-%d %H:%M:%S")

#                 status = "active" if (datetime.now(timezone(timedelta(hours=5, minutes=30))) - last_signal_time).days < 1 else "inactive"
#                 return success_response(
#                     status_code=200,
#                     msg=f"GPS device in {gps_provider} is {status}.",
#                     result={
#                         "vehicleNum": vehicle_num,
#                         "gpsProvider": gps_provider,
#                         "status": status,
#                         "lastSignalTime": last_signal_time.isoformat()
#                     }
#                 )

#             # --- CASE 2: other action_type (search across all providers)
#             else:
#                 union_queries = [
#                     f"SELECT '{provider}' AS provider, {p['datetime_col']}::timestamp AS last_signal_time "
#                     f"FROM {secrets.FMS_SCHEMA}.{p['table']} "
#                     f"WHERE {p['vehicle_num']} = :vehicle_num"
#                     for provider, p in provider_table_map.items()
#                 ]

#                 union_sql = " UNION ALL ".join(union_queries)
#                 final_sql = f"""
#                     SELECT provider, last_signal_time
#                     FROM (
#                         {union_sql}
#                     ) AS combined
#                     WHERE last_signal_time IS NOT NULL
#                     ORDER BY last_signal_time DESC
#                     LIMIT 1
#                 """

#                 row = s.execute(text(final_sql), {"vehicle_num": vehicle_num}).mappings().first()
#                 if not row:
#                     return error_response(status_code=404, error=f"No GPS data found for vehicle '{vehicle_num}' in any provider.")

#                 provider = row["provider"]
#                 last_signal_time = row["last_signal_time"]

#                 if isinstance(last_signal_time, str):
#                     try:
#                         last_signal_time = datetime.fromisoformat(last_signal_time)
#                     except Exception:
#                         last_signal_time = datetime.strptime(last_signal_time.split(".")[0], "%Y-%m-%d %H:%M:%S")

#                 status = "active" if (datetime.now() - last_signal_time).days < 1 else "inactive"

#                 return success_response(
#                     status_code=200,
#                     msg=f"Vehicle found in {provider} (status: {status}).",
#                     result={
#                         "vehicleNum": vehicle_num,
#                         "gpsProvider": provider,
#                         "status": status,
#                         "lastSignalTime": last_signal_time.isoformat()
#                     }
#                 )
#     except Exception as e:
#         print(f"🐍 verify_gps_device_status | Exception: {e}")
#         return error_response(status_code=500, error=f"Failed to verify GPS device status: {e}")


