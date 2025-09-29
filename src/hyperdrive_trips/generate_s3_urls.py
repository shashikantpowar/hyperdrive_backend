import json
import boto3
import logging
import pandas as pd
from sqlalchemy import text
from uuid import uuid4
from config import *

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


def update_s3_key(payload):
    """
    Updates the S3 file path for a specific photo type.
    """

    trip_id = payload.get("tripId")
    photo_type = payload.get("photoType")
    s3_key = payload.get("s3Key")

    try:
        # Secure parameterized query to update the correct column
        update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET
                preload_s3_file_path = CASE WHEN :photo_type = 'preload' THEN :s3_key ELSE preload_s3_file_path END,
                postload_s3_file_path = CASE WHEN :photo_type = 'postload' THEN :s3_key ELSE postload_s3_file_path END
            WHERE
                trip_id = :trip_id
        """)

        params = {
            'trip_id': trip_id,
            's3_key': s3_key,
            'photo_type': photo_type
        }
        
        with postgres_c.begin() as connection:
            connection.execute(update_sql, params)
        
        return {
            'statusCode': 200,
            'msg': 'Success',
            'result': params
        }

    except Exception as e:
        logger.error(f"Failed to update photo path for trip {trip_id}: {str(e)}")
        return _error_response("Database update failed.", 500, detail=str(e))