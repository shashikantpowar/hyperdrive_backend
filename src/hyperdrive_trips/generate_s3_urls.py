import boto3
import logging
import pandas as pd
from sqlalchemy import text
from config import *
from util import snack_to_camel_case
from auth import require_scope_for_any_location, is_user_authorized_for_trip
from utils.constants import (
WRITE_TRIP
)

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

def _error_response(message, status_code, detail=None):
    return {
        'statusCode': status_code,
        'msg': 'error',
        'result': detail or message
    }

def pre_signed_url_post(payload):
    """
    Generate a pre-signed S3 POST URL for uploading a document image.
    This function is now secure and uses a corrected S3 key structure.
    """
    logger.info("Generating presigned URL for image upload...")
    logger.info(f"Payload received: {payload}")

    trip_id = payload.get("trip_id")
    photo_type = payload.get("photo_type")
    content_type = payload.get("content_type")

    if not all([trip_id, photo_type, content_type]):
        return _error_response("Missing required payload parameters: trip_id, photo_type, or content_type", 400)

    try:
        query = text(f"""
            SELECT
                trip_date
            FROM
                {HYPERDRIVE_SCHEMA}.trip
            WHERE
                trip_id = :trip_id
        """)
        
        with postgres_c.begin() as connection:
            result = pd.read_sql_query(query, con=connection, params={'trip_id': trip_id})

        if result.empty:
            return _error_response(f"No trip found for ID {trip_id}", 404)

        trip_date = result['trip_date'].iloc[0]
        logger.info(f"Resolved trip_date: {trip_date}")

    except Exception as e:
        logger.exception("Database error while fetching trip_date")
        return _error_response("Failed to fetch trip_date", 500, str(e))

    ymd_path = trip_date.strftime("%Y/%m/%d")
    final_key = f'{S3_FOLDER}/trips/{ymd_path}/{photo_type}/{trip_id}.jpg'

    try:
        response = s3_client.generate_presigned_post(
            Bucket=S3_BUCKET,
            Key=final_key,
            Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}],
            ExpiresIn=1800  # 30 minutes
        )

        return {
            'statusCode': 200,
            'msg': 'Success',
            'result': response
        }

    except Exception as e:
        logger.exception("S3 presigned URL generation failed")
        return _error_response("Failed to generate presigned URL", 500, str(e))


@require_scope_for_any_location(WRITE_TRIP)
def update_s3_key(event, token_data=None, _allowed_locations=None):
    """
    Updates the S3 file path for a specific photo type after authorizing the user.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        # 1. Extract the payload
        trip_id = payload.get("tripId")
        photo_type = payload.get("photoType")
        s3_key = payload.get("s3Key")

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        # 2. SQL query (plain string for security)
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
            'trip_id': trip_id,
            's3_key': s3_key,
            'photo_type': photo_type,
            'user_id': user_id
        }

        logger.info(f"Updating photo path for trip {trip_id} with key {s3_key}")

        with postgres_c.begin() as connection:
            # 3. Authorization Check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response("Forbidden: You do not have permission to modify this trip.", 403)

            # 4. Execute Update
            result = connection.execute(update_sql, params_db)

            # --- 5. Check rowcount to verify the update occurred ---
            if result.rowcount == 0:
                logger.warning(f"Failed to update S3 key: Trip ID {trip_id} not found.")
                return _error_response("Update failed: Trip ID not found.", 404)

        # 6. Generate pre-signed URL
        presigned_url = None
        try:
            presigned_url = s3_client.generate_presigned_url(
                'get_object',
                Params={'Bucket': S3_BUCKET, 'Key': s3_key},
                ExpiresIn=3600 # 1 hour
            )
        except botocore.exceptions.ClientError as e:
            logger.error(f"Error generating URL for key {s3_key}: {e}")
            # Don't fail the request, just log and return null for the URL
            presigned_url = None

        # 7. Prepare and format the final response
        response_params = {
            'trip_id': trip_id,
            's3_key': s3_key,
            'photo_type': photo_type,
            'presigned_url': presigned_url
        }

        camel_case_result = {snack_to_camel_case(key): value for key, value in response_params.items()}
        
        return {
            'statusCode': 200,
            'msg': 'Success',
            'result': camel_case_result
        }

    except Exception as e:
        logger.error(f"Error updating photo path for trip {str(trip_id)}: {str(e)}", exc_info=True)
        return _error_response("Database update failed.", 500, detail=f"An unexpected error occurred: {str(e)}")