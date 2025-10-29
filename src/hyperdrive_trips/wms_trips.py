import boto3
import json 
from datetime import datetime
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

def get_locs(event):
    """
    Retrieves a list of active locations with optional filtering.
    The function is now secure and uses proper parameterization.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc = query_params.get("loc")
        
        # FIX 1: Initialize params dictionary immediately
        params = {}
        where_clauses = ["l.close_date IS NULL AND l.inactive_date IS NULL AND open_date::DATE < CURRENT_DATE"]
        
        # FIX 2: Apply optional filter using named parameters
        if loc:
            where_clauses.append("l.loc = :loc_param")
            params['loc_param'] = loc

        where_clause_str = " AND ".join(where_clauses)
        
        # FIX 3: Use a plain string for SQL and dynamic WHERE clause
        loc_sql = text(f"""
        SELECT
            l.loc AS loc_code,
            l.loc_name AS loc_name
        FROM
            master.loc l
        WHERE
            {where_clause_str}
        LIMIT 10
        """) 

        logger.info(f"Executing location retrieval query with params: {params}")

        with postgres_c.begin() as connection:
            # FIX 4: Pass params dictionary to pd.read_sql
            locs_df = pd.read_sql(loc_sql, con=connection, params=params)

        if locs_df.empty:
            logger.warning("No active locations found based on criteria.")
            return _error_response("No active locations found", 404)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")