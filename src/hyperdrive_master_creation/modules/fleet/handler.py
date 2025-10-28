from .service import FleetService, FleetNotFound
from app_config.session import session_scope
from utils.helper import success_response, error_response
import traceback
from app_config.secrets import secrets
import boto3
from utils.helper import success_response, error_response
from utils.openAI import extract_rc_id_from_gemini
import requests
import base64
from sqlalchemy import text
import json
from datetime import datetime, timedelta, timezone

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

    try:
        with session_scope() as s:
            svc = FleetService(s, 381260)
            res, status_code = svc.create(payload)
            return success_response(status_code=status_code, msg="Fleet created successfully.", result=res)
    except Exception as e:
        print("🐍 fleet/handler.py | create_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while creating the fleet.")


def update_fleet(**kwargs):
    """
    Expected body:
    {
        "fleetId": 3051,
        "vehicleType": "Truck 14T",
        "payloadWt": 14.0,
        "payloadVol": 28.0,
        "isGpsEnabled": true,
        "kmType": "trip_rate",
        "regDate": "2023-02-01"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    try:
        with session_scope() as s:
            svc = FleetService(s, 381260)
            res, status_code = svc.update(payload)
            return success_response(status_code=status_code, msg="Fleet updated successfully.", result=res)
    except FleetNotFound as e:
        return error_response(status_code=404, error=str(e))
    except Exception as e:
        print("🐍 fleet/handler.py | update_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while updating the fleet.")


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
    """
    params = kwargs.get("params") or {}
    limit = int(params.get("pageSize", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")

    try:
        with session_scope() as s:
            svc = FleetService(s, 421523)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)
    except Exception as e:
        print("🐍 fleet/handler.py | list_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Something went wrong while fetching fleet list.")


# def delete_fleet(**kwargs):
#     """
#     Expected body:
#     {
#         "fleetId": 3051,
#         "isActive": false
#     }
#     """
#     token_data = kwargs.get("token_data")
#     payload = kwargs.get("payload")

#     try:
#         with session_scope() as s:
#             svc = FleetService(s, 381260)
#             res, status_code = svc.delete(payload)
#             return success_response(status_code=status_code, msg="Fleet deleted successfully.", result=res)
#     except FleetNotFound as e:
#         return error_response(status_code=404, msg=str(e))
#     except Exception as e:
#         print("🐍 fleet/handler.py | delete_fleet:", e)
#         traceback.print_exc()
#         return error_response(status_code=500, msg="Something went wrong while deleting the fleet.", result={"details": str(e)})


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
    s3_key = payload.get("key")

    if not s3_key:
        return error_response(status_code=400, error="Missing 's3Key' in request payload.")

    try:
        s3_client = boto3.client("s3", region_name="ap-south-1")
        bucket_name = secrets.HYPERDRIVE_BUCKET
        s3_obj = s3_client.get_object(Bucket=bucket_name, Key=f"hyperdrive_uat/master/{s3_key}")
        image_bytes = s3_obj["Body"].read()
        print(f"✅ Successfully fetched S3 object: {s3_key} ({len(image_bytes)} bytes)")

        image_b64 = base64.b64encode(image_bytes).decode("utf-8")
        gemini_api_key = secrets.GOOGLE_API_KEY
        rc_id_number = extract_rc_id_from_gemini(image_b64, gemini_api_key, input_type="base64")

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
        should_refresh = True

        if existing:
            updated_at = existing["updated_at"]
            days_since_update = (datetime.now(timezone.utc) - updated_at).days
            print(f"📅 Existing record found ({days_since_update} days old).")

            if days_since_update < 10:
                vehicle_data = existing["vehicle_details"]
                should_refresh = False
                print(f"🟢 Using cached vehicle details for {rc_id_number}.")
            else:
                print(f"🔄 Cached data older than 10 days — refreshing from Surepass API.")
        else:
            print("⚪ No cached data found — calling Surepass API.")

        # --- Step 4: Fetch from Surepass if needed ---
        if should_refresh:
            api_url = secrets.SURE_PASS_API
            headers = {
                "Content-Type": "application/json",
                "Authorization": secrets.SURE_PASS_API_KEY
            }
            surepass_payload = {"id_number": rc_id_number, "enrich": True}

            response = requests.post(api_url, headers=headers, json=surepass_payload)
            response.raise_for_status()
            vehicle_data = response.json()
            print("🚘 Surepass response received successfully.")

            # --- Step 5: Upsert record in DB ---
            with session_scope() as s:
                upsert_sql = text(f"""
                    INSERT INTO {secrets.SCHEMA}.vehicle_attributes (vehicle_number, vehicle_details)
                    VALUES (:vehicle_number, CAST(:vehicle_details AS jsonb))
                    ON CONFLICT (vehicle_number)
                    DO UPDATE SET
                        vehicle_details = EXCLUDED.vehicle_details,
                        updated_at = NOW()
                    RETURNING id;
                """)

                s.execute(
                    upsert_sql,
                    {
                        "vehicle_number": rc_id_number,
                        "vehicle_details": json.dumps(vehicle_data)
                    }
                )
                s.commit()
                print(f"💾 Vehicle details stored/updated in vehicle_attributes for {rc_id_number}")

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
        print(f"❌ Surepass API error: {e}")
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

    if not vehicle_num or not gps_provider:
        return error_response(status_code=400, error="Missing required fields: vehicle_num or gps_provider")

    if secrets.VERIFY_GPS_DEVICE_STATUS.upper() == "TRUE":
        provider_table_map = {
            "wheelseye": {"table": "gps_wheels_eye", "datetime_col": "created_date"},
            "alphatech": {"table": "gps_alphatech", "datetime_col": "datetime"},
            "compassTransight": {"table": "gps_transight", "datetime_col": "time"},
            "fleetx": {"table": "gps_fleetx", "datetime_col": "last_updated_at"},
            "jtrack": {"table": "gps_jtrack", "datetime_col": "gps_datetime"},
            "hitecpoint": {"table": "gps_hitecpoint", "datetime_col": "lastdate"},
            "apmkingstrack": {"table": "gps_apm_kingstrack", "datetime_col": "timestamp"},
            "loconav": {"table": "gps_loconav", "datetime_col": "location_timestamp"},
            "kttelemetic": {"table": "gps_kttelemetic", "datetime_col": "timestamp"},
            "navilap": {"table": "gps_navilap", "datetime_col": "timestamp"},
            "gati": {"table": "gps_gati", "datetime_col": "last_update"},
            "volty": {"table": "gps_volty", "datetime_col": "time"},
            "pidge": {"table": "gps_pidge", "datetime_col": "dttime"}
        }

        if gps_provider not in provider_table_map:
            return error_response(status_code=400, error=f"Unknown GPS provider '{gps_provider}'")

        provider_info = provider_table_map[gps_provider]
        table_name = provider_info["table"]
        datetime_col = provider_info["datetime_col"]

        try:
            with session_scope() as s:
                q = text(f"""
                    SELECT {datetime_col} 
                    FROM {secrets.FMS_SCHEMA}.{table_name}
                    WHERE vehicle_number = :vehicle_num
                    ORDER BY {datetime_col} DESC
                    LIMIT 1
                """)
                row = s.execute(q, {"vehicle_num": vehicle_num}).mappings().first()

                if not row or not row.get(datetime_col):
                    return success_response(
                        status_code=200,
                        msg=f"No GPS data found for vehicle '{vehicle_num}' in {gps_provider}.",
                        result={
                            "vehicle_num": vehicle_num,
                            "gps_provider": gps_provider,
                            "status": "inactive",
                            "last_signal_time": None
                        }
                    )

                last_signal_time = row[datetime_col]
                if isinstance(last_signal_time, str):
                    last_signal_time = datetime.fromisoformat(last_signal_time)

                current_date = datetime.now().date()
                last_signal_date = last_signal_time.date()

                status = "active" if current_date == last_signal_date else "inactive"

                return success_response(
                    status_code=200,
                    msg=f"GPS device is {status}.",
                    result={
                        "vehicle_num": vehicle_num,
                        "gps_provider": gps_provider,
                        "status": status,
                        "last_signal_time": last_signal_time.isoformat()
                    }
                )

        except Exception as e:
            print(f"🐍 File: fleet/handler.py | verify_gps_device_status | Exception: {e}")
            return error_response(status_code=500, error=f"Failed to verify GPS device status: {e}")
    else:
        return success_response(
            status_code=200,
            msg=f"GPS device is {status}.",
            result={
                "vehicle_num": vehicle_num,
                "gps_provider": gps_provider,
                "status": "active",
                "last_signal_time": datetime.now().isoformat()
            }
        )        
