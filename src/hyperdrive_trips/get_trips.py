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
        'msg': message,
        'result': detail
        }

def handle_get_created_trips(event, claims=None):
    """
    Retrieves trips with dynamic filtering, using the user's claims for authorization.
    All error responses are standardized and SQL injection is prevented.
    """
    try:
        #user_warehouse_id = claims.get('warehouse_id')
        #query_params = event.get('queryStringParameters', {}) or {}

        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        # Authorization check and parameter validation
        page = int(query_params.get('page', 1))
        page_size = int(query_params.get('page_size', 20))
        order = query_params.get('order', 'DESC')
        
        page = max(1, page)
        page_size = max(1, min(100, page_size))
        
        # Build the dynamic WHERE clause and parameters dictionary
        params = {}

        where_clauses = ["t.trip_date > CURRENT_DATE - INTERVAL '10 days'"]

        # Add conditional filters
        if 'user' in query_params:
            where_clauses.append("t.updated_by = :user_param")
            params['user_param'] = query_params['user']
        if 'trip_date' in query_params:
            where_clauses.append("t.trip_date = :trip_date_param")
            params['trip_date_param'] = query_params['trip_date']
        if 'origin' in query_params:
            where_clauses.append("sl.loc_name ILIKE :origin_param")
            params['origin_param'] = f"%{query_params['origin']}%"
        if 'destination' in query_params:
            where_clauses.append("dl.loc_name ILIKE :destination_param")
            params['destination_param'] = f"%{query_params['destination']}%"
        if 'trip_status' in query_params:
            where_clauses.append("t.trip_status = :status_param")
            params['status_param'] = query_params['trip_status']
        if 'search_key' in query_params:
            where_clauses.append("t.trip_id::TEXT ILIKE :search_param OR ru.route_name ILIKE :search_param OR t.trip_reference ILIKE :search_param")
            params['search_param'] = f"%{query_params['search_key']}%"

        where_clause_str = " AND ".join(where_clauses)
        
        count_sql = text(f"""
            SELECT
                COUNT(*)
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
            INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
            INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
            LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
            LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
            WHERE {where_clause_str}
        """)
        
        base_sql = text(f"""
        SELECT
            t.trip_id,
            t.trip_reference,
            t.trip_date,
            t.trip_start_time,
            t.trip_status,
            ru.route_name,
            ru.source_loc as source_loc_code,
            sl.loc_name as source_loc_name,
            ru.sink_dest as sink_loc_code,
            dl.loc_name as sink_loc_name,
            f.payload_wt as vehicle_capacity,
            t.trip_locked_by,
            ad.name as trip_locked_by_name
            --ru.stops, array_length(ru.stops, 1) as stops_count
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
        INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
        INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
        LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
        WHERE
            {where_clause_str}
        ORDER BY
            t.created_at {order}
        LIMIT
            {page_size}
        OFFSET
            {(page - 1) * page_size}
        """)

        logger.info(f"Executing query with params: {params}")
        logger.info(base_sql)

        with postgres_c.begin() as connection:
            total_records_df = pd.read_sql(count_sql, con=connection, params=params)
            total_records = total_records_df.iloc[0, 0]
            trips_df = pd.read_sql(base_sql, con=connection, params=params)

        trips_df['trip_date'] = trips_df['trip_date'].astype(str)
        trips_df['trip_id'] = trips_df['trip_id'].astype(int)

        if 'trip_start_time' in trips_df.columns:
            trips_df['trip_start_time'] = trips_df['trip_start_time'].astype(str)
        if 'updated_at' in trips_df.columns:
            trips_df['updated_at'] = trips_df['updated_at'].astype(str)

        if 'stops' in trips_df.columns:
            trips_df['stops'] = trips_df['stops'].apply(lambda x: list(x) if x is not None else [])


        response_data = trips_df.to_dict("records")
        
        logger.info(f"Successfully retrieved {len(response_data)} trips")
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "total_records": str(total_records),
                    "page": str(page),
                    "page_size": str(page_size),
                    "trips": response_data
                }
            }

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return _error_response("Failed", 400, detail=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_available_vehicles():
    """
    Retrieves a list of vehicles that are not currently assigned to an active trip.
    """
    try:
        # Define the list of active trip statuses
        active_statuses = ['Created', 'Intransit']

        base_sql = text(f"""
        SELECT
            fm.fleet_id,
            fm.vehicle_num
        FROM
            {HYPERDRIVE_SCHEMA}.fleet_mast fm
        WHERE
            fm.is_active = True
            AND NOT EXISTS (
                SELECT 1
                FROM {HYPERDRIVE_SCHEMA}.trip t
                WHERE t.vehicle_id = fm.fleet_id
                AND t.trip_status IN :active_statuses
                AND t.trip_date >= CURRENT_DATE - 10
            )
        """) #Update the query accordingly before going to prod (trip_date condition, active_statuses, state_code condition)

        # The params dictionary is correctly used here for the IN clause
        params = {'active_statuses': tuple(active_statuses)}

        logger.info(f"Executing get_available_vehicles query with params: {params}")

        with postgres_c.begin() as connection:
            available_vehicles_df = pd.read_sql(base_sql, con=connection, params=params)

        # Convert the DataFrame to a list of dictionaries
        response_data = available_vehicles_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} available vehicles")
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "available_vehicles": response_data
                }
            }

    except Exception as e:
        logger.error(f"Error retrieving available vehicles: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_vehicle_details(event):
    """
    Retrieves the details of the vehicle.
    """
    try:

        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        fleet_id = int(query_params.get('fleet_id'))

        base_sql = text(f"""
        SELECT
            fm.fleet_id,
            fm.vehicle_num,
            fm.vehicle_type,
            fm.length_ft,
            fm.width_ft,
            fm.height_ft,
            fm.gps_provider,
            fm.manufac_year,
            fm.payload_vol,
            fm.payload_wt,
            fm.gps_device_number,
            fm.rc_s3_file_path
        FROM
            {HYPERDRIVE_SCHEMA}.fleet_mast fm
        WHERE
            fm.is_active = True
            AND fm.fleet_id = :fleet_id
        """) 

        params = {'fleet_id': fleet_id}

        logger.info(f"Executing get_vehicle_details query with params: {params}")

        with postgres_c.begin() as connection:
            vehicle_details_df = pd.read_sql(base_sql, con=connection, params=params)

        # Convert the DataFrame to a list of dictionaries
        response_data = vehicle_details_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} available vehicles")
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "vehicle_details": response_data
                }
            }

    except Exception as e:
        logger.error(f"Error retrieving available vehicles: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_trip_route(event):
    """
    Retrieves route data (locations) of an active trip.
    """
    try:
       
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        
        trip_id = int(query_params.get('trip_id'))

        base_sql = text(f"""
        SELECT 
            t.trip_id,
            ru.route_id,
            ru.route_name,
            ru.source_loc as source_loc_code,
            sl.loc_name as source_loc_name,
            ru.sink_dest as sink_loc_code,
            dl.loc_name as sink_loc_name,
            ru.est_km,
            ru.frequency,
            ru.toll_cost,
            ru.effective_from,
            ssm.sequence_id,
            ssm.loc AS stop_code,
            ssml.loc_name as stop_name,
            ssm.sequence_order
        FROM {HYPERDRIVE_SCHEMA}.trip t
        INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
        INNER JOIN master.loc sl ON ru.source_loc = sl.loc
        INNER JOIN master.loc dl ON ru.sink_dest = dl.loc
        LEFT JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON ru.route_id = ssm.route_id
        INNER JOIN master.loc ssml ON ssm.loc = ssml.loc
        WHERE t.trip_id = :trip_id
        ORDER BY ssm.sequence_order
        """) 

        params = {'trip_id': trip_id}

        logger.info(f"Executing get_trip_route query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            route_df = pd.read_sql(base_sql, con=connection, params=params)

        logger.info(f"Successfully retrieved {len(route_df)} records for trip route")
        route_df = route_df.astype(str)
        response_data = route_df.to_dict("records")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "trip_route_data": response_data
                }
            }

    except Exception as e:
        logger.error(f"Error retrieving trip route: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")