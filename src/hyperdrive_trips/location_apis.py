import json 
import boto3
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

def get_locations(event, claims=None):
    try:

        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        loc_type = query_params.get('loc_type')

        # Validate the loc_type parameter
        if loc_type not in ['source_loc', 'sink_dest']:
            return _error_response("Invalid 'loc_type' parameter. Must be 'source_loc' or 'sink_dest'.", 400)
            
        # Dynamically select the columns and aliases based on loc_type
        if loc_type == 'source_loc':
            col_sql = "ru.source_loc as loc_code, l.loc_name as loc_name"
            join_condition_sql = "ru.source_loc = l.loc"
        else:
            col_sql = "ru.sink_dest as loc_code, l.loc_name as loc_name"
            join_condition_sql = "ru.sink_dest = l.loc"

        # Build a single, secure query. No f-strings used for parameters.
        base_sql = text(f"""
        SELECT DISTINCT {col_sql}
        FROM hyperdrive_dev.route_mast ru 
        INNER JOIN master.loc l ON {join_condition_sql}
        """)

        logger.info(f"Executing dynamic location query for loc_type: {loc_type}")
        logger.info(base_sql)

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(base_sql, con=connection)

        response_data = locs_df.to_dict("records")
        
        logger.info(f"Successfully retrieved {len(response_data)} locations")
        return {
            "statusCode": 200,
            "body": json.dumps({
                "msg": "Success",
                "result": {
                    "locations": response_data
                }
            })
        }

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return _error_response("Failed", 400, detail=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")