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
        where_clauses = ["m.trip_status = 'Created'"] 

        # Apply optional filters
        if loc:
            # Filtering on the JSON string output (ILIKE for case-insensitive partial match)
            where_clauses.append("m.stops_details ILIKE :loc_param") 
            params['loc_param'] = f"%{loc}%"

        where_clause_str = " AND ".join(where_clauses)
        
        final_sql = f"""
        with main_q as (   
        SELECT
            t.trip_id,
            t.trip_reference,
            t.trip_date,
            t.trip_start_time,
            t.trip_status,
            ru.route_name,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            t.trip_locked_by,
            ad.name AS trip_locked_by_name,
            COUNT(DISTINCT ssm.sequence_id) AS stops_count,
            COUNT(DISTINCT sno.store_nonops_id) AS non_ops_count,
            (
                SELECT json_agg(jsonb_build_object(
                    'locSeq', ssm.sequence_order,
                    'locCode', ssm.loc,
                    'locName', ml.loc_name
                ) ORDER BY ssm.sequence_order)
                FROM {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm
                INNER JOIN master.loc ml ON ssm.loc = ml.loc
                WHERE ssm.route_id = ru.route_id 
            )::TEXT AS stops_details, 
            ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) AS stops_codes 
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
        INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
        INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
        LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON (ru.route_id = ssm.route_id)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.store_nonops sno ON (sno.trip_id = t.trip_id)
        GROUP BY
            t.trip_id,
            t.trip_reference,
            t.trip_date,
            t.trip_start_time,
            t.trip_status,
            ru.route_name,
            ru.route_id,
            ru.source_loc,
            sl.loc_name,
            ru.sink_dest,
            dl.loc_name,
            t.trip_locked_by,
            ad.name,
            f.payload_wt
        )
        select m.* from main_q m
        where {where_clause_str}
        """
        trips_sql = text(final_sql)

        logger.info(f"Executing trips retrieval query with params: {params}")

        with postgres_c.begin() as connection:
            trips_df = pd.read_sql(trips_sql, con=connection, params=params)

        if trips_df.empty:
            logger.warning("No active trips found based on criteria.")
            return _error_response("No active trips found", 404)

        trips_df['trip_id'] = trips_df['trip_id'].astype(int)
        trips_df['trip_date'] = trips_df['trip_date'].apply(
            lambda x: x.strftime('%Y-%m-%d') if pd.notna(x) else None
        )
        if 'trip_start_time' in trips_df.columns:
            trips_df['trip_start_time'] = trips_df['trip_start_time'].apply(
                lambda x: x.strftime('%Y-%m-%d %H:%M:%S') if pd.notna(x) else None
            )
        if 'updated_at' in trips_df.columns:
            trips_df['updated_at'] = trips_df['updated_at'].apply(
                lambda x: x.strftime('%Y-%m-%d %H:%M:%S') if pd.notna(x) else None
            )

        # Handle JSON serialization for the stops_details column
        trips_df['stops_details'] = trips_df['stops_details'].apply(lambda x: json.loads(x) if x else [])

        trips_df.columns = [snack_to_camel_case(col) for col in trips_df.columns]
        response_data = trips_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} trips")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")