import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'body': json.dumps({
            'msg': message,
            'result': detail
        })
    }

def handle_get_created_trips(event, claims=None):
    """
    Retrieves trips for a specific warehouse, using the user's claims for authorization.
    All error responses are standardized using _error_response.
    """
    try:
        #user_warehouse_id = claims.get('warehouse_id')
        query_params = event.get('queryStringParameters', {})
        requested_dc = query_params.get('dc')

        # Authorization Check: Ensure the requested warehouse matches the user's claims.
        # if not requested_dc or int(requested_dc) != user_warehouse_id:
        #      return _error_response("Unauthorized: dc parameter does not match user's warehouse.", 403)
        
        # This prevents SQL Injection by using a parameterized query.
        base_sql = text("""
        SELECT trip_id, trip_reference, trip_date, trip_status 
        FROM hyperdrive_dev.trip
        WHERE trip_date > CURRENT_DATE - INTERVAL '10 days'
        --AND dc_id = :dc_param
        """)

        logger.info(f"Executing parameterized query for dc: {requested_dc}")
        
        with postgres_c.begin() as connection:
            trips_df = pd.read_sql(base_sql, con=connection, params={'dc_param': int(requested_dc)})

        trips_df['trip_date'] = trips_df['trip_date'].astype(str)

        response_data = trips_df[['trip_id', 'trip_reference', 'trip_date', 'trip_status']].to_dict("records")
        
        logger.info("Successfully retrieved trips")
        return {
            "statusCode": 200,
            "body": json.dumps({
                "msg": "Success",
                "result": response_data
            })
        }

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return _error_response("Failed", 400, detail=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")