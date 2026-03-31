import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope_or_location

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

@require_scope_or_location([TRIP_VIEW], "get_locations")
def get_locations(event, token_data=None, _is_global=False, _allowed_locations=None):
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
        WHERE t.trip_date > CURRENT_DATE - INTERVAL '5 days'
        AND t.trip_status <> 'NonOps'
        """)

        logger.info(f"Executing dynamic location query for loc_type: {loc_type}")
        logger.info(base_sql)

        with postgres_c.connect() as conn:
            locs_df = pd.read_sql(base_sql, con=conn)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]
        response_data = locs_df.to_dict("records")
        
        logger.info(f"Successfully retrieved {len(response_data)} locations")
        res =  { "statusCode": 200, "msg": "Success", "result": { "locations": response_data } }
        return to_proxy_response(res)

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return error_response(error="Failed", status_code=400, details=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")