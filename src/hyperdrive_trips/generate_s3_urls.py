import boto3
import logging
import pandas as pd
import json
import mimetypes
from io import BytesIO
from sqlalchemy import text
from config import *
from utils.funcs import *
from auth import require_scope_for_any_location, is_user_authorized_for_trip, require_scope, require_scope_or_location
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from utils.http_response import *

import sys
if HYPERDRIVE_SCHEMA == 'hyperdrive':
    sys.path.append('/mnt/hyperdrive/python3-11')
else:
    sys.path.append('/mnt/hyperdrive-uat/python3-11')

import google.generativeai as genai
# Logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# S3 and Postgres setup
session = boto3.session.Session()
s3_client = boto3.client("s3", region_name="ap-south-1")

def validate_padlock_image(s3_key, trip_id, action="padlock"):
    """
    Common function to extract padlock number using AI and validate it against the database.
    Returns (extracted_text, error_response_dict)
    """
    try:
        logger.info("Initiating AI scan for padlock image using S3 Key: %s", s3_key)
        
        file_obj = BytesIO()
        s3_client.download_fileobj(S3_BUCKET, s3_key, file_obj)
        file_obj.seek(0)
        image_data = file_obj.read()

        genai.configure(api_key=GEMINI_API_KEY)
        model = genai.GenerativeModel("models/gemini-2.0-flash")

        if action == "padlock":
            prompt = "Extract the large, bold number printed directly on the center of the black padlock face. Return ONLY the number. Ignore the numbers on the white sticker at the bottom. If you cannot find the number return 'not found'"
            # prompt = "Extract the large, bold, numeric identifier printed on the black padlock face. It is critical to capture ALL digits from left to right, including those on the extreme edges. Return ONLY the full number. Ignore any numbers on the white QR/barcode sticker. If you cannot find the number return 'not found'"

        elif action == "vehicle":
            prompt = """You are an OCR system specialized in Indian vehicle registration plates.
                        Indian vehicle registration format:
                        - 2 letters (State Code)
                        - 2 digits (RTO Code)
                        - 1–2 letters (Series)
                        - 1–4 digits (Number)

                        Examples:
                        MH12AB1234
                        KL07CA0001
                        DL01AA9999

                        TASK:
                        Extract the Indian vehicle registration number from the provided image.

                        STRICT RULES:
                        1. Return ONLY valid JSON.
                        2. Do NOT include markdown.
                        3. Do NOT include explanation.
                        4. Remove all spaces.
                        5. Convert all letters to UPPERCASE.
                        6. The vehicle number MUST match this regex:
                        ^[A-Z]{2}[0-9]{2}[A-Z]{1,2}[0-9]{1,4}$
                        7. If multiple numbers are visible, return the most prominent valid one.
                        8. If no valid vehicle number is found, set vehicle_number to null and confidence to "LOW".

                        OUTPUT FORMAT (STRICT):

                        {
                        "vehicle_number": "STRING or null",
                        "confidence": "HIGH | MEDIUM | LOW"
                        }
                        """
        
        mime_type, _ = mimetypes.guess_type(s3_key)
        if not mime_type:
            mime_type = "image/jpeg"

        response = model.generate_content([
            {'mime_type': mime_type, 'data': image_data},
            prompt
        ])
        
        raw_text = response.text.strip()
        logger.info("AI scan raw result: %s", raw_text)

        if action == "padlock":
            if raw_text == "not found":
                return None, error_response(
                    error="Failed. Please scan the padlock image again.",
                    status_code=400,
                    details=""
                )
            extracted_text = raw_text
        elif action == "vehicle":
            import re
            json_text = re.sub(r"^```(?:json)?", "", raw_text.strip())
            json_text = re.sub(r"```$", "", json_text.strip()).strip()
            try:
                parsed_json = json.loads(json_text)
                extracted_text = parsed_json.get("vehicle_number")
                if not extracted_text:
                    return None, error_response(
                        error="Failed. No valid vehicle registration number found in the image.",
                        status_code=400,
                        details=""
                    )
            except Exception as e:
                logger.info(f"Vehicle OCR JSON: {e}")
                return None, error_response(
                    error="Failed. Error parsing vehicle registration details from scan.",
                    status_code=400,
                    details=str(e)
                )

        with postgres_c.begin() as connection:
            if action == "padlock":
                trip_padlock_query = text(f"""
                    SELECT padlock_id
                    FROM {HYPERDRIVE_SCHEMA}.trip
                    WHERE trip_id = :trip_id
                """)
                trip_result = connection.execute(trip_padlock_query, {"trip_id": trip_id}).fetchone()
                
                if not trip_result or not trip_result[0]:
                    logger.info(f"No padlock assigned to trip {trip_id}")
                    return None, error_response(
                        error="Failed",
                        status_code=400,
                        details="No padlock assigned to this trip"
                    )
                
                trip_padlock_id = trip_result[0]
                
                padlock_verify_query = text(f"""
                    SELECT lock_id
                    FROM {HYPERDRIVE_SCHEMA}.padlock_mast
                    WHERE id = :padlock_id AND lock_id = :extracted_lock_id
                """)
                padlock_result = connection.execute(padlock_verify_query, {
                    "padlock_id": trip_padlock_id,
                    "extracted_lock_id": extracted_text
                }).fetchone()
                
                if not padlock_result:
                    logger.info(f"Padlock mismatch: extracted '{extracted_text}' does not match assigned padlock for trip {trip_id}")
                    return None, error_response(
                        error="Failed",
                        status_code=400,
                        details=f"Padlock number mismatch. The scanned padlock '{extracted_text}' does not match the assigned padlock for this trip."
                    )
                
            elif action == "vehicle":
                vehicle_verify_query = text(f"""
                    SELECT fm.vehicle_num
                    FROM {HYPERDRIVE_SCHEMA}.trip t
                    JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
                    WHERE t.trip_id = :trip_id 
                    AND (REPLACE(fm.vehicle_num, ' ', '') = :extracted_veh_num OR REPLACE(fm.vehicle_num, ' ', '') = REPLACE(:extracted_veh_num, ' ', ''))
                """)
                
                veh_result = connection.execute(vehicle_verify_query, {
                    "trip_id": trip_id,
                    "extracted_veh_num": extracted_text
                }).fetchone()
                
                if not veh_result:
                    # Fetch expected vehicle number for better error message
                    expected_query = text(f"""
                        SELECT fm.vehicle_num
                        FROM {HYPERDRIVE_SCHEMA}.trip t
                        JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
                        WHERE t.trip_id = :trip_id
                    """)
                    expected_res = connection.execute(expected_query, {"trip_id": trip_id}).fetchone()
                    expected_num = expected_res[0] if expected_res else "Unknown"
                    
                    logger.info(f"Vehicle mismatch: extracted '{extracted_text}' does not match assigned vehicle '{expected_num}' for trip {trip_id}")
                    return None, error_response(
                        error="Failed",
                        status_code=400,
                        details=f"Vehicle registration mismatch. Scanned: '{extracted_text}', Expected: '{expected_num}'"
                    )

            logger.info(f"{action.capitalize()} validation successful: {extracted_text} matches trip {trip_id}")
            return extracted_text, None

    except Exception as exc:
        logger.info(f"Padlock validation issue: {exc}", exc_info=True)
        return None, error_response(error="Failed", status_code=500, details=f"Padlock validation failed: {str(exc)}")

@require_scope_or_location([TRIP_WRITE], "presigned url generation")
def pre_signed_url_post(event: dict, token_data=None, _is_global=False, _allowed_locations=None) -> dict:
    """
    Generate a pre-signed S3 POST URL for uploading a document image.
    """
    payload = get_payload(event)
    logger.info("Generating presigned URL for image upload...")
    logger.info("Payload received: %s", payload)

    trip_id = payload.get("trip_id")
    photo_type = payload.get("photo_type")
    content_type = payload.get("content_type")

    # Validate required fields
    if not all([trip_id, photo_type, content_type]):
        return error_response(
            error="Failed",
            status_code=400,
            details="Missing required payload parameters: trip_id, photo_type, or content_type"
        )

    # --- Fetch trip_date ---
    try:
        query = text(
            f"""
            SELECT trip_date
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE trip_id = :trip_id
            """
        )

        with postgres_c.connect() as conn:
            result = pd.read_sql_query(query, con=conn, params={"trip_id": trip_id})

        if result.empty:
            return error_response(
                error="Failed",
                status_code=404,
                details=f"No trip found for ID {trip_id}"
            )

        trip_date = pd.to_datetime(result["trip_date"].iloc[0])
        logger.info("Resolved trip_date: %s", trip_date)

    except Exception as exc:
        logger.exception("Database error while fetching trip_date")
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Error fetching trip_date: {exc}"
        )

    # --- Build S3 key ---
    import uuid
    ymd_path = trip_date.strftime("%Y/%m/%d")
    final_key = f"{S3_FOLDER}/trips/{ymd_path}/{photo_type}/{trip_id}_{uuid.uuid4()}.jpg"

    # --- Generate presigned POST ---
    try:
        response = s3_client.generate_presigned_post(
            Bucket=S3_BUCKET,
            Key=final_key,
            Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}],
            ExpiresIn=1800,  # 30 minutes
        )

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response
        }
        return to_proxy_response(res)


    except Exception as exc:
        logger.exception("S3 presigned URL generation issue")
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to generate presigned URL: {exc}"
        )

@require_scope_or_location([TRIP_WRITE], "update_s3_key")
def update_s3_key(event: dict, token_data=None, _is_global=False, _allowed_locations=None) -> dict:
    """
    Updates the S3 file path for a specific photo type after authorizing the user.
    Expects payload with: tripId, photoType, s3Key
    """
    try:
        # Accept multiple gateway shapes; body may be a parsed dict or a JSON string
        raw_body = event.get("body-json") or event.get("body") or {}
        if isinstance(raw_body, str):
            try:
                payload = json.loads(raw_body)
            except Exception:
                logger.warning("Failed to parse string body as JSON; treating as empty payload")
                payload = {}
        else:
            payload = raw_body or {}

        trip_id = payload.get("tripId")
        photo_type = payload.get("photoType")
        s3_key = payload.get("s3Key")

        # Validate required fields
        if not trip_id or not photo_type or not s3_key:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required payload parameters: tripId, photoType, or s3Key"
            )

        # Extract user id from token_data if present
        user_id = token_data.get("employee_id") if token_data else "unknown"

        response_params = {
            "trip_id": trip_id,
            "s3_key": s3_key,
            "photo_type": photo_type,
        }

        if photo_type == 'padlock':
            extracted_text, err_res = validate_padlock_image(s3_key, trip_id)
            if err_res:
                return err_res
            response_params["extracted_padlock_number"] = extracted_text

        if photo_type == 'proposedDistance':
            with postgres_c.begin() as connection:
                delete_sql = text(f"""
                    DELETE FROM {HYPERDRIVE_SCHEMA}.trip_images WHERE 
                    trip_id =:trip_id AND entity_type = 'proposedDistance'
                """)
                connection.execute(delete_sql, {"trip_id": trip_id})
                connection.commit()
            
        if photo_type == 'vehicle':
            extracted_text, err_res = validate_padlock_image(s3_key, trip_id, action="vehicle")
            if err_res:
                return err_res
            response_params["extracted_vehicle_number"] = extracted_text

        insert_sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip_images (image, entity_type, trip_id)
            VALUES (:s3_key,:photo_type,:trip_id)
        """)
        # update_sql = text("""
        #     UPDATE hyperdrive_dev.trip
        #     SET
        #         preload_s3_file_path = CASE WHEN :photo_type = 'preload' THEN :s3_key ELSE preload_s3_file_path END,
        #         postload_s3_file_path = CASE WHEN :photo_type = 'postload' THEN :s3_key ELSE postload_s3_file_path END,
        #         padlock_veh_img = CASE WHEN :photo_type = 'padlock' THEN :s3_key ELSE padlock_veh_img END,
        #         updated_by = :user_id
        #     WHERE
        #         trip_id = :trip_id
        # """)

        params_db = {
            "trip_id": trip_id,
            "s3_key": s3_key,
            "photo_type": photo_type,
            "user_id": user_id,
        }

        logger.info("Updating photo path for trip_id=%s, photo_type=%s", trip_id, photo_type)

        with postgres_c.begin() as connection:
            # Authorization check (should use the DB connection for any necessary lookups)
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )
            result = connection.execute(insert_sql, params_db)
            # result = connection.execute(update_sql, params_db)

            if getattr(result, "rowcount", 0) == 0:
                logger.warning("Failed to update S3 key: Trip ID %s not found.", trip_id)
                return error_response(
                    error="Failed",
                    status_code=404,
                    details="Update failed: Trip ID not found."
                )

        # Generate presigned GET URL for convenience (best-effort; don't fail on error)
        presigned_url = None
        try:
            presigned_url = s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": S3_BUCKET, "Key": s3_key},
                ExpiresIn=3600,  # 1 hour
            )
        except Exception as exc:
            # Log but don't abort the successful update
            logger.exception("Error generating presigned URL for key %s: %s", s3_key, exc)
            presigned_url = None

        response_params["presigned_url"] = presigned_url

        camel_case_result = {snack_to_camel_case(k): v for k, v in response_params.items()}

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": camel_case_result
        })

    except Exception as exc:
        logger.exception("Error updating photo path for trip %s", payload.get("tripId"))
        return error_response(
            error="Failed",
            status_code=500,
            details=f"An unexpected error occurred: {exc}"
        )

@require_scope_or_location([TRIP_WRITE], "delete_trip_image")
def delete_trip_image(event: dict, token_data=None, _is_global=False, _allowed_locations=None) -> dict:
    """
    Delete a trip image from S3 and update the database to remove the S3 path reference.
    Expects query parameters: tripId, photoType
    """
    trip_id = None  # Initialize for error handling

    try:
        # Extract query parameters
        query_params = event.get('queryStringParameters') or event.get('params', {}).get('querystring') or {}
        
        trip_id_param = query_params.get('tripId')
        photo_type_param = query_params.get('photoType')

        logger.info(f"Processing image deletion request for tripId={trip_id_param}, photoType={photo_type_param}")

        # Validate required parameters
        if not trip_id_param:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required parameter: tripId"
            )

        if not photo_type_param:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required parameter: photoType"
            )

        # Validate and parse trip_id
        try:
            trip_id = int(trip_id_param)
            if trip_id <= 0:
                return error_response(
                    error="Failed",
                    status_code=400,
                    details="tripId must be a positive integer"
                )
        except (ValueError, TypeError):
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Invalid tripId format: {trip_id_param}. Must be a valid integer."
            )

        # Validate photo_type value
        photo_type = str(photo_type_param).strip()
        valid_photo_types = ['preload', 'postload', 'padlock', 'proposedDistance', 'lockedPadlock', 'vehicle']
        if photo_type not in valid_photo_types:
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Invalid photoType. Must be one of: {', '.join(valid_photo_types)}"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        logger.info(f"Deleting {photo_type} image for trip_id={trip_id}, user={user_id}")

        with postgres_c.begin() as connection:
            # Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )

            # Get current S3 path from database
            get_path_sql = text(f"""
                SELECT 
                    t.trip_status,
                    t.is_active,
                    ti.image AS s3_path
                FROM {HYPERDRIVE_SCHEMA}.trip t
                LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images ti
                    ON ti.trip_id = t.trip_id
                AND ti.entity_type = :photo_type
                WHERE t.trip_id = :trip_id
            """)            
            # get_path_sql = text("""
            #     SELECT 
            #         trip_status,
            #         is_active,
            #         CASE 
            #             WHEN :photo_type = 'preload' THEN preload_s3_file_path
            #             WHEN :photo_type = 'postload' THEN postload_s3_file_path
            #             WHEN :photo_type = 'padlock' THEN padlock_veh_img
            #         END as s3_path
            #     FROM {schema}.trip
            #     WHERE trip_id = :trip_id
            # """.format(schema=HYPERDRIVE_SCHEMA))
            
            trip_info = connection.execute(
                get_path_sql, 
                {"trip_id": trip_id, "photo_type": photo_type}
            ).fetchone()
            
            if not trip_info:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Trip with ID {trip_id} not found."
                )

            trip_status, is_active, s3_path = trip_info

            # Check if trip is active
            if not is_active:
                return error_response(
                    error="Failed",
                    status_code=400,
                    details=f"Cannot delete image for inactive trip {trip_id}."
                )

            # Check if image exists
            if not s3_path:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"No {photo_type} image found for trip {trip_id}."
                )

            # Delete from S3
            try:
                s3_client.delete_object(Bucket=S3_BUCKET, Key=s3_path)
                logger.info(f"Successfully deleted S3 object: {s3_path}")
            except Exception as s3_exc:
                logger.warning(f"Failed to delete S3 object {s3_path}: {s3_exc}")
                # Continue with database update even if S3 deletion fails
                # The file might already be deleted or path might be invalid

            # Update database to remove S3 path
            # update_sql = text("""
            #     UPDATE {schema}.trip
            #     SET
            #         preload_s3_file_path = CASE 
            #             WHEN :photo_type = 'preload' THEN NULL 
            #             ELSE preload_s3_file_path 
            #         END,
            #         postload_s3_file_path = CASE 
            #             WHEN :photo_type = 'postload' THEN NULL 
            #             ELSE postload_s3_file_path 
            #         END,
            #         padlock_veh_img = CASE 
            #             WHEN :photo_type = 'padlock' THEN NULL 
            #             ELSE padlock_veh_img 
            #         END,  
            #         updated_by = :user_id,
            #         updated_at = NOW()
            #     WHERE
            #         trip_id = :trip_id
            #         AND is_active IS TRUE
            # """.format(schema=HYPERDRIVE_SCHEMA))

            delete_sql = text(f"""
                DELETE FROM {HYPERDRIVE_SCHEMA}.trip_images
                WHERE trip_id = :trip_id
                AND entity_type = :photo_type
            """)
            result = connection.execute(
                delete_sql,
                {
                    "trip_id": trip_id,
                    "photo_type": photo_type,
                    "user_id": user_id
                }
            )

            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=500,
                    details=f"Failed to update database for trip {trip_id}. Trip may have been modified."
                )

            logger.info(f"Successfully deleted {photo_type} image for trip {trip_id} by user {user_id}")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "photoType": photo_type,
                "deletedS3Path": s3_path,
                "deletedBy": user_id,
                "message": f"{photo_type} image successfully deleted"
            }
        })

    except Exception as exc:
        logger.info(f"Error deleting image for trip {trip_id}: {str(exc)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to delete image: {str(exc)}"
        )