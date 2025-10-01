import json 
import boto3
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from util import snack_to_camel_case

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
        'msg': message,
        'result': detail
    }

def get_locations(event, claims=None):
    """
    Returns the dict of source_locs and sink_destinations
    """
    try:

        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        loc_type = query_params.get('loc_type')
            
        # Dynamically select the columns and aliases based on loc_type
        if loc_type == 'source_loc':
            col_sql = "ru.source_loc as loc_code, l.loc_name as loc_name"
            ru_join_condition_sql = "ru.route_id = t.route_id"
            loc_join_condition_sql = "ru.source_loc = l.loc"
        else:
            col_sql = "ru.sink_dest as loc_code, l.loc_name as loc_name"
            ru_join_condition_sql = "ru.route_id = t.route_id"
            loc_join_condition_sql = "ru.sink_dest = l.loc"

        # Build a single, secure query. No f-strings used for parameters.
        base_sql = text(f"""
        SELECT DISTINCT {col_sql}
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON {ru_join_condition_sql}
        INNER JOIN master.loc l ON {loc_join_condition_sql}
        """)

        logger.info(f"Executing dynamic location query for loc_type: {loc_type}")
        logger.info(base_sql)

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(base_sql, con=connection)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]
        response_data = locs_df.to_dict("records")
        
        logger.info(f"Successfully retrieved {len(response_data)} locations")
        return { "statusCode": 200, "msg": "Success", "result": { "locations": response_data } }

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return _error_response("Failed", 400, detail=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")