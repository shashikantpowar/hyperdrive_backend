import boto3
import logging
import pandas as pd
from sqlalchemy import text
from config import *
from utils.funcs import *
from auth import require_scope_for_any_location, is_user_authorized_for_trip, require_scope
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from utils.http_response import *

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

@require_scope([TRIP_VIEW])
def pre_signed_url_post(event: dict, token_data=None) -> dict:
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

        with postgres_c.begin() as connection:
            result = pd.read_sql_query(query, con=connection, params={"trip_id": trip_id})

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
    ymd_path = trip_date.strftime("%Y/%m/%d")
    final_key = f"{S3_FOLDER}/trips/{ymd_path}/{photo_type}/{trip_id}.jpg"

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
        logger.exception("S3 presigned URL generation failed")
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to generate presigned URL: {exc}"
        )

@require_scope_for_any_location(TRIP_WRITE)
def update_s3_key(event: dict, token_data: dict | None = None, _allowed_locations: list | None = None) -> dict:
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

        update_sql = text("""
            UPDATE hyperdrive_dev.trip
            SET
                preload_s3_file_path = CASE WHEN :photo_type = 'preload' THEN :s3_key ELSE preload_s3_file_path END,
                postload_s3_file_path = CASE WHEN :photo_type = 'postload' THEN :s3_key ELSE postload_s3_file_path END,
                updated_by = :user_id
            WHERE
                trip_id = :trip_id
        """)

        params_db = {
            "trip_id": trip_id,
            "s3_key": s3_key,
            "photo_type": photo_type,
            "user_id": user_id,
        }

        logger.info("Updating photo path for trip_id=%s, photo_type=%s", trip_id, photo_type)

        with postgres_c.begin() as connection:
            # Authorization check (should use the DB connection for any necessary lookups)
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed",
                    status_code=403,
                    details="Forbidden: You do not have permission to modify this trip."
                )

            result = connection.execute(update_sql, params_db)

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

        response_params = {
            "trip_id": trip_id,
            "s3_key": s3_key,
            "photo_type": photo_type,
            "presigned_url": presigned_url,
        }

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