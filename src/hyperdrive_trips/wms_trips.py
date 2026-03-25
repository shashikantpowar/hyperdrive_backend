import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
from utils.http_response import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def get_trips(event):
    """
    Retrieves a list of active trips with optional filtering.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc = query_params.get("loc")
        
        params = {}
        # Initial condition: must be an active trip status
        where_clauses = ["m.trip_status in ('Assigned', 'R2D')"]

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
            t.is_active,
            t.is_adhoc,
            t.vehicle_id as fleet_id,
            f.vehicle_num,
            ru.route_name,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            t.trip_locked_by,
            ad.name AS trip_locked_by_name,
            COUNT(DISTINCT CASE WHEN (tt.is_active IS TRUE AND tt.loc_type='stop') THEN tt.loc END) AS stops_count,
            COUNT(CASE WHEN tt.is_active IS FALSE THEN tt.loc END) AS non_ops_count,
            (
                SELECT json_agg(jsonb_build_object(
                    'locSeq', subtt.sequence_order,
                    'locCode', subtt.loc,
                    'locName', ml.loc_name,
                    'isActive', subtt.is_active,
                    'locType', subtt.loc_type,
                    'nonOpsReason', subtt.nonops_reason
                ) ORDER BY subtt.sequence_order)
                FROM {HYPERDRIVE_SCHEMA}.trip_track subtt
                INNER JOIN master.loc ml ON subtt.loc = ml.loc
                WHERE subtt.trip_id = t.trip_id
                AND subtt.is_active = TRUE
            )::TEXT AS stops_details, 
            ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) AS stops_codes
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
        INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
        INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
        LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON (t.trip_id = tt.trip_id)
        --WHERE t.trip_date = (SELECT MAX(trip_date) FROM {HYPERDRIVE_SCHEMA}.trip) -- Update: Fetch trips only from current date
        WHERE tt.is_active = TRUE
        GROUP BY
            t.trip_id,
            t.trip_reference,
            t.trip_date,
            t.trip_start_time,
            t.trip_status,
            t.is_active,
            t.is_adhoc,
            t.vehicle_id,
            f.vehicle_num,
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
        SELECT m.* from main_q m
        WHERE {where_clause_str}
        """
        trips_sql = text(final_sql)

        logger.info(f"Executing trips retrieval query with params: {params}")

        with postgres_c.connect() as conn:
            trips_df = pd.read_sql(trips_sql, con=conn, params=params)

        if trips_df.empty:
            logger.warning("No active trips found based on criteria.")
            return error_response(error="Failed", details="No active trips found", status_code=404)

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

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")

def get_trips_wms(event):
    """
    Retrieves a list of active trips with optional filtering.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc = query_params.get("loc")
        
        params = {}
        # Initial condition: must be an active trip status
        where_clauses = ["m.trip_status in ('Assigned', 'R2D')"]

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
            t.is_active,
            t.is_adhoc,
            t.vehicle_id as fleet_id,
            f.vehicle_num,
            ru.route_name,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            t.trip_locked_by,
            ad.name AS trip_locked_by_name,
            COUNT(DISTINCT CASE WHEN (tt.is_active IS TRUE AND tt.loc_type='stop') THEN tt.loc END) AS stops_count,
            COUNT(CASE WHEN tt.is_active IS FALSE THEN tt.loc END) AS non_ops_count,
            (
                SELECT json_agg(jsonb_build_object(
                    'locSeq', subtt.sequence_order,
                    'locCode', subtt.loc,
                    'locName', ml.loc_name,
                    'isActive', subtt.is_active,
                    'locType', subtt.loc_type,
                    'nonOpsReason', subtt.nonops_reason
                ) ORDER BY subtt.sequence_order)
                FROM {HYPERDRIVE_SCHEMA}.trip_track subtt
                INNER JOIN master.loc ml ON subtt.loc = ml.loc
                WHERE subtt.trip_id = t.trip_id
                AND subtt.is_active = TRUE
            )::TEXT AS stops_details, 
            ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) AS stops_codes
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
        INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
        INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
        LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON (t.trip_id = tt.trip_id)
        --WHERE t.trip_date = (SELECT MAX(trip_date) FROM {HYPERDRIVE_SCHEMA}.trip) -- Update: Fetch trips only from current date
        WHERE tt.is_active = TRUE
        GROUP BY
            t.trip_id,
            t.trip_reference,
            t.trip_date,
            t.trip_start_time,
            t.trip_status,
            t.is_active,
            t.is_adhoc,
            t.vehicle_id,
            f.vehicle_num,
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
        SELECT m.* from main_q m
        WHERE {where_clause_str}
        """
        trips_sql = text(final_sql)

        logger.info(f"Executing trips retrieval query with params: {params}")

        with postgres_c.connect() as conn:
            trips_df = pd.read_sql(trips_sql, con=conn, params=params)

        if trips_df.empty:
            logger.warning("No active trips found based on criteria.")
            return error_response(error="Failed", details="No active trips found", status_code=404)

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

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")
    
def wms_trip_validate(event):
    """
    Validates if a trip exists, is active, and matches the provided vehicle number.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        trip_id = query_params.get("tripId")
        vehicle_num = query_params.get("vehicleNum")
        
        if not trip_id:
            return error_response(error="Failed", details="tripId parameter is required", status_code=400)
        
        if not vehicle_num:
            return error_response(error="Failed", details="vehicleNum parameter is required", status_code=400)

        # Optimized Single Query
        # Fetches trip existence and the assigned vehicle number in one go
        sql = text(f"""
        SELECT 
            f.vehicle_num as assigned_vehicle_num
        FROM {HYPERDRIVE_SCHEMA}.trip t
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON t.vehicle_id = f.fleet_id
        WHERE t.trip_id = :trip_id AND t.is_active IS TRUE
        LIMIT 1
        """)

        params = {'trip_id': trip_id}

        logger.info(f"Validating WMS trip with trip_id: {trip_id} and vehicle_num: {vehicle_num}")

        with postgres_c.begin() as connection:
            result = connection.execute(sql, params).fetchone()

        trip_exists = result is not None
        assigned_vehicle = result[0] if trip_exists else None
        
        # Check if the provided vehicle matches the assigned one (case-insensitive for robustness)
        is_same_vehicle = (
            trip_exists and 
            assigned_vehicle is not None and 
            assigned_vehicle.lower().strip() == vehicle_num.lower().strip()
        )

        logger.info(f"WMS trip validation result for trip_id {trip_id}: active={trip_exists}, same_vehicle={is_same_vehicle}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "isActive": trip_exists,
                "isSameVehicle": is_same_vehicle,
                "assignedVehicle": assigned_vehicle
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error validating WMS trip: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")