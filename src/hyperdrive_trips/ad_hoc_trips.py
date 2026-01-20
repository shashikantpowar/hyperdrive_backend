import pandas as pd
from sqlalchemy import text, insert, MetaData
from sqlalchemy.dialects.postgresql import insert as pg_insert
import logging
from config import *
from utils.funcs import *
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip, require_scope_or_location

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# --- Correct SQLAlchemy Setup ---
# 1. Initialize the metadata object
metadata = MetaData()
# 2. Reflect the tables from your database into the metadata object
# Assumes 'postgres_c' is a valid SQLAlchemy engine
metadata.reflect(bind=postgres_c, schema=HYPERDRIVE_SCHEMA)

@require_scope_or_location([TRIP_VIEW], "get_locs")
def get_locs(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves a list of active locations with optional filtering.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        params = {}
        where_clauses = ["l.close_date IS NULL AND l.inactive_date IS NULL AND l.open_date::DATE < CURRENT_DATE AND l.longitude IS NOT NULL AND l.latitude IS NOT NULL"]

        # FIX: Conditionally add WHERE clauses and parameters correctly
        if 'searchKey' in query_params:
            where_clauses.append("(l.loc::TEXT ILIKE :search_key_param OR l.loc_name ILIKE :search_key_param)")
            params['search_key_param'] = f"%{query_params['searchKey']}%"

        where_clause_str = " AND ".join(where_clauses)
        
        # FIX: The SQL query is now a clean string
        loc_sql = text(f"""
        SELECT
            l.loc AS loc_code,
            l.loc_name AS loc_name
        FROM
            master.loc l
        WHERE
            {where_clause_str}
        """) 

        logger.info(f"Executing location retrieval query with params: {params}")
        logger.info(loc_sql)

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection, params=params)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }
        
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")