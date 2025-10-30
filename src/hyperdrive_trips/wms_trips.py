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

def get_trips(event):
    """
    Retrieves a list of active trips with optional filtering.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc = query_params.get("loc")
        
        params = {}
        # Initial condition: must be an active trip status
        where_clauses = ["t.trip_status = 'Created'"] 

        # Apply optional filters
        if loc:
            # Filtering on the JSON string output (ILIKE for case-insensitive partial match)
            where_clauses.append("stops_details ILIKE :loc_param") 
            params['loc_param'] = f"%{loc}%"

        where_clause_str = " AND ".join(where_clauses)
        
        final_sql = f"""
        WITH TripsData AS (
            SELECT
                t.trip_id,
                t.trip_reference,
                t.trip_date,
                t.trip_start_time,
                t.trip_status,
                ru.route_name,
                t.trip_locked_by,
                ad.name AS trip_locked_by_name,
                COUNT(DISTINCT ssm.sequence_id) AS stops_count,
                COUNT(DISTINCT sno.store_nonops_id) AS non_ops_count,
                (
                    SELECT json_agg(jsonb_build_object(
                        'locCode', ssm.loc,
                        'locName', ml.loc_name
                    ) ORDER BY ssm.sequence_order)
                    FROM hyperdrive_dev.store_sequence_mast ssm
                    INNER JOIN master.loc ml ON ssm.loc = ml.loc
                    WHERE ssm.route_id = ru.route_id 
                )::TEXT AS stops_details -- This is the JSON string we filter on
            FROM
                hyperdrive_dev.trip t
            INNER JOIN hyperdrive_dev.route_mast ru ON (t.route_id = ru.route_id)
            LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
            LEFT JOIN hyperdrive_dev.store_sequence_mast ssm ON (ru.route_id = ssm.route_id)
            LEFT JOIN hyperdrive_dev.store_nonops sno ON (sno.trip_id = t.trip_id)
            GROUP BY
                t.trip_id, t.trip_reference, t.trip_date, t.trip_start_time, t.trip_status,
                ru.route_name, t.trip_locked_by, ad.name
        )
        SELECT *
        FROM TripsData
        WHERE {where_clause_str}
        """
        loc_sql = text(final_sql)

        logger.info(f"Executing trips retrieval query with params: {params}")

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection, params=params)

        if locs_df.empty:
            logger.warning("No active trips found based on criteria.")
            return _error_response("No active trips found", 404)

        # Handle JSON serialization for the stops_details column
        locs_df['stops_details'] = locs_df['stops_details'].apply(lambda x: json.loads(x) if x else [])

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]
        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} trips")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")