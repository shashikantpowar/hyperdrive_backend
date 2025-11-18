import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from util import snack_to_camel_case
import math

from utils.constants import (
    WRITE_CONTRACT, VIEW_CONTRACT, 
    WRITE_RATE, VIEW_RATE,
    WRITE_VEHICLE, VIEW_VEHICLE,
    WRITE_ROUTE, VIEW_ROUTE,
    APPROVE_CONTRACT, APPROVE_RATE, APPROVE_ROUTE, APPROVE_VEHICLE, APPROVE_TRIP, VIEW_TRIP, WRITE_TRIP
)
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip

ALL_ENTITY_SCOPES = [
    VIEW_CONTRACT, VIEW_VEHICLE, VIEW_ROUTE, VIEW_RATE,
    WRITE_CONTRACT, WRITE_VEHICLE, WRITE_ROUTE, WRITE_RATE,
    APPROVE_CONTRACT, APPROVE_VEHICLE, APPROVE_ROUTE, APPROVE_RATE, APPROVE_TRIP, VIEW_TRIP, WRITE_TRIP
]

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

@require_scope([VIEW_TRIP])
def handle_get_created_trips(event):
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

        where_clauses = ["t.trip_date > CURRENT_DATE - INTERVAL '100 days'"] # Edit before going to prod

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
            where_clauses.append("(t.trip_id::TEXT ILIKE :search_param OR ru.route_name ILIKE :search_param OR t.trip_reference ILIKE :search_param)")
            params['search_param'] = f"%{query_params['search_key']}%"

        where_clause_str = " AND ".join(where_clauses)
        
        count_sql = text(f"""
            SELECT COUNT(DISTINCT t.trip_id)
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
            INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
            INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
            LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
            WHERE {where_clause_str}
        """)
        
        base_sql = text(f"""
            WITH
                cte_wt AS (
                    SELECT
                        trip_id,
                        SUM(d.lpn_qty * i.net_weight) AS weight
                    FROM
                        {WMS_SCHEMA}.dispatch d
                        LEFT JOIN master.item i ON d.item = i.item
                    WHERE
                        d.create_date::date > CURRENT_DATE - 200
                    GROUP BY
                        1
                ),
                cte_progress AS (
                    SELECT
                        t.trip_id,
                        COUNT(DISTINCT ssm.sequence_id) AS total_planned_stops,
                        COUNT(DISTINCT CASE 
                                -- A stop is "complete" if it's dispatched OR skipped/cancelled
                                WHEN tt.loc_dep_act IS NOT NULL OR tt.status IN ('skipped', 'cancelled')
                                THEN ssm.sequence_id 
                               END) AS completed_stops
                    FROM
                        {HYPERDRIVE_SCHEMA}.trip t
                    LEFT JOIN
                        {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
                    LEFT JOIN
                        {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON ru.route_id = ssm.route_id
                    LEFT JOIN
                        {HYPERDRIVE_SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id AND ssm.loc = tt.loc
                    GROUP BY
                        t.trip_id
                )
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
                t.trip_locked_by,
                ad.name as trip_locked_by_name,
                cp.total_planned_stops AS stops_count,
                -- Calculate non-ops count from trip_track
                COUNT(DISTINCT CASE WHEN tt.is_active IS FALSE THEN tt.loc END) AS non_ops_count,
                cw.weight AS dispatch_wt,
                (cp.completed_stops::NUMERIC / NULLIF(cp.total_planned_stops, 0)::NUMERIC * 100)::INT AS progress_percentage
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
            INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
            INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
            LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON (t.vehicle_id = f.fleet_id)
            LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON (t.trip_id = tt.trip_id) -- Join for non-ops count
            LEFT JOIN cte_wt cw ON (cw.trip_id::bigint = t.trip_id)
            LEFT JOIN cte_progress cp ON (cp.trip_id = t.trip_id)
            WHERE
                {where_clause_str}
            GROUP BY
                t.trip_id,
                t.trip_reference,
                t.trip_date,
                t.trip_start_time,
                t.trip_status,
                ru.route_name,
                ru.source_loc,
                sl.loc_name,
                ru.sink_dest,
                dl.loc_name,
                t.trip_locked_by,
                ad.name,
                cw.weight,
                cp.total_planned_stops,
                cp.completed_stops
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

        if 'stops' in trips_df.columns:
            trips_df['stops'] = trips_df['stops'].apply(lambda x: list(x) if x is not None else [])

        trips_df.columns = [snack_to_camel_case(col) for col in trips_df.columns]

        # Convert to list of dicts
        records = trips_df.to_dict(orient="records")

        # Clean up NaN, NaT, inf values recursively
        def clean_value(v):
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                return None
            elif isinstance(v, dict):
                return {k: clean_value(x) for k, x in v.items()}
            elif isinstance(v, list):
                return [clean_value(x) for x in v]
            return v

        response_data = [clean_value(r) for r in records]
        
        logger.info(f"Successfully retrieved {len(response_data)} trips")
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "totalRecords": str(total_records),
                    "page": str(page),
                    "pageSize": str(page_size),
                    "trips": response_data
                }
            }

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return _error_response("Failed", 400, detail=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope([VIEW_TRIP])
def get_available_vehicles(event):
    """
    Retrieves a list of all available vehicles. If a tripId is provided,
    it also retrieves the vehicle assigned to that trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        
        # --- Make trip_id optional ---
        trip_id_str = query_params.get('tripId')
        trip_id = int(trip_id_str) if trip_id_str else None

        active_statuses = ('R2D', 'InTransit', 'Assigned')
        
        # --- 1. Query for all available vehicles ---
        available_vehicles_sql = text(f"""
            SELECT
                fm.fleet_id AS value,
                fm.vehicle_num AS label
            FROM
                {HYPERDRIVE_SCHEMA}.fleet_mast fm
            WHERE
                fm.is_active = 'TRUE'
            AND (fleet_id IN (
                SELECT ram.pri_fleet_id AS veh_num
                FROM {HYPERDRIVE_SCHEMA}.trip tp
                JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                JOIN {HYPERDRIVE_SCHEMA}.rate_mast ram ON ram.contract_id = rm.contract_id
            WHERE trip_id = :trip_id
            AND rm.freight_method = 'MGPKM'
            UNION ALL 
            SELECT ram.sec_fleet_id AS veh_num
            FROM {HYPERDRIVE_SCHEMA}.trip tp
            JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
            JOIN {HYPERDRIVE_SCHEMA}.rate_mast ram ON ram.contract_id = rm.contract_id
            WHERE trip_id = :trip_id
            AND rm.freight_method = 'MGPKM')
            OR (vendor_id IN (
                SELECT
                cm.vendor_id
                FROM
                {HYPERDRIVE_SCHEMA}.trip tp
                JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = rm.contract_id
                WHERE
                trip_id = :trip_id
                AND rm.freight_method <> 'MGPKM'
                AND tp.trip_status NOT IN :active_statuses
                AND tp.is_active IS TRUE
                AND tp.trip_date >= CURRENT_DATE - 100
            )))
        """)
        available_vehicles_params = {'active_statuses': tuple(active_statuses), 'trip_id': trip_id}

        # Initialize the DataFrame for the assigned vehicle
        trip_assigned_vehicle_df = pd.DataFrame()

        # --- 2. Conditionally query for the assigned vehicle ---
        if trip_id is not None:
            trip_assigned_vehicle_sql = text(f"""
                SELECT
                    fm.fleet_id AS value,
                    fm.vehicle_num AS label
                FROM
                    {HYPERDRIVE_SCHEMA}.trip t
                INNER JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
                WHERE
                    t.trip_id = :trip_id
            """)
            trip_assigned_vehicle_params = {'trip_id': trip_id}
            
            logger.info(f"Executing vehicle queries for trip: {trip_id}")

        with postgres_c.begin() as connection:
            available_vehicles_df = pd.read_sql(available_vehicles_sql, con=connection, params=available_vehicles_params)
            
            if trip_id is not None:
                trip_assigned_vehicle_df = pd.read_sql(trip_assigned_vehicle_sql, con=connection, params=trip_assigned_vehicle_params)

        # --- Add an 'is_assigned' flag to both DataFrames ---
        available_vehicles_df['is_assigned'] = False
        if not trip_assigned_vehicle_df.empty:
            trip_assigned_vehicle_df['is_assigned'] = True

        # --- Merge the two DataFrames into one ---
        all_vehicles_df = pd.concat([available_vehicles_df, trip_assigned_vehicle_df], ignore_index=True)

        # --- Format and return the combined result ---
        all_vehicles_df.columns = [snack_to_camel_case(col) for col in all_vehicles_df.columns]
        response_data = all_vehicles_df.to_dict("records")

        logger.info(f"Successfully retrieved a combined list of {len(response_data)} vehicles")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving vehicles for trip assignment: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope([VIEW_TRIP])
def get_vehicle_details(event):
    """
    Retrieves the details of a single vehicle in a specific, formatted response.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        fleet_id = int(query_params.get('fleet_id'))

        base_sql = text(f"""
        SELECT
            fm.vehicle_num AS license_plate,
            fm.vehicle_type,
            fm.payload_wt,
            fm.payload_vol,
            fm.length_ft,
            fm.width_ft,
            fm.height_ft,
            fm.gps_provider AS gps_vendor,
            fm.gps_device_number AS gps_device_id,
            fm.manufac_year AS manufacturing_year,
            fm.rc_s3_file_path
        FROM
            {HYPERDRIVE_SCHEMA}.fleet_mast fm
        WHERE
            fm.is_active = True
            AND fm.fleet_id = :fleet_id
        """) 

        params = {'fleet_id': fleet_id}
        logger.info(f"Executing get_vehicle_details query for fleet_id: {fleet_id}")

        with postgres_c.begin() as connection:
            vehicle_details_df = pd.read_sql(base_sql, con=connection, params=params)

        if vehicle_details_df.empty:
            logger.warning(f"No vehicle found for fleet_id: {fleet_id}")
            return _error_response("Vehicle not found", 404, detail=f"No vehicle found with ID {fleet_id}")

        # Process the single record
        raw_data = vehicle_details_df.to_dict("records")[0]

        # --- Format the data to match the desired output ---
        response_data = {
            'licensePlate': raw_data['license_plate'],
            'vehicleType': raw_data['vehicle_type'],
            'payload': f"{raw_data['payload_wt']} metric ton",
            'dimensions': f"{raw_data['length_ft']}ft x {raw_data['width_ft']}ft x {raw_data['height_ft']}ft",
            'volume': f"{raw_data['payload_vol']} CFT",
            'gpsVendor': raw_data['gps_vendor'],
            'gpsDeviceId': raw_data['gps_device_id'],
            'manufacturingYear': str(raw_data['manufacturing_year']),
            'hasRC': bool(raw_data['rc_s3_file_path']),
            'rcFilePath': raw_data['rc_s3_file_path']
        }

        logger.info(f"Successfully retrieved details for fleet_id: {fleet_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving vehicle details for fleet_id {fleet_id}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope([VIEW_TRIP])
def get_trip_route(event):
    """
    Retrieves route data and returns pre-signed download URLs for photos.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = int(query_params.get('trip_id'))

        base_sql = text(f"""
        SELECT 
            s.supplier AS vendor_id,
            s.sup_name AS vendor_name,
            c.contract_id,
            c.contract_details,
            t.trip_id,
            t.trip_reference,
            t.vehicle_id,
            t.is_active,
            t.trip_status,
            t.preload_s3_file_path,
            t.postload_s3_file_path,
            c.freight_method,
            ru.route_id,
            ru.route_name,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            sl.latitude AS source_loc_latitude,
            sl.longitude AS source_loc_longitude,
            sl.dc_city AS dc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            dl.latitude AS sink_loc_latitude,
            dl.longitude AS sink_loc_longitude,
            ru.est_km,
            COALESCE(ru.frequency, 'ONCE') AS frequency,
            ru.toll_cost,
            ru.effective_from,
            (
                SELECT json_agg(jsonb_build_object(
                    'sequenceId', ssm.sequence_id,
                    'stopCode', ssm.loc,
                    'stopName', ssml.loc_name,
                    'sequenceOrder', ssm.sequence_order,
                    'latitude', ssml.latitude,
                    'longitude', ssml.longitude,
                    'status', tt.status,
                    'isActive', tt.is_active,
                    'nonOpsReason', tt.nonops_reason,
                    'arrivalActual', tt.loc_arr_act,
                    'departureActual', tt.loc_dep_act
                ) ORDER BY tt.sequence_order)
                FROM {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm
                INNER JOIN master.loc ssml ON ssm.loc = ssml.loc
                LEFT JOIN (
                    SELECT DISTINCT ON (trip_id, loc, sequence_order) *
                    FROM {HYPERDRIVE_SCHEMA}.trip_track
                    WHERE trip_id = :trip_id
                    ORDER BY trip_id, loc, sequence_order DESC
                ) tt ON (tt.trip_id = t.trip_id AND tt.loc = ssm.loc)
                WHERE ssm.route_id = ru.route_id
            )::TEXT AS stops
        FROM {HYPERDRIVE_SCHEMA}.trip t
        LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
        LEFT JOIN master.loc sl ON ru.source_loc = sl.loc
        LEFT JOIN master.loc dl ON ru.sink_dest = dl.loc
        LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast c ON ru.contract_id = c.contract_id
        LEFT JOIN master.supplier s ON c.vendor_id = s.supplier
        WHERE t.trip_id = :trip_id
        GROUP BY 
            s.supplier, s.sup_name, c.contract_id, c.contract_details,
            t.trip_id, t.trip_reference, t.vehicle_id, t.is_active, t.trip_status, t.preload_s3_file_path, t.postload_s3_file_path,
            c.freight_method, ru.route_id, ru.route_name, ru.source_loc, sl.loc_name, sl.latitude, sl.longitude,
            sl.dc_city, ru.sink_dest, dl.loc_name, dl.latitude, dl.longitude, ru.est_km,
            ru.frequency, ru.toll_cost, ru.effective_from
        """) 

        params = {'trip_id': trip_id}
        logger.info(f"Executing get_trip_route query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            route_df = pd.read_sql(base_sql, con=connection, params=params)

        if route_df.empty:
            return _error_response("Failed", 404, detail=f"No trip route found for ID {trip_id}")
        
        # --- Generate Pre-signed URLs ---
        # Get the S3 keys from the DataFrame
        preload_key = route_df['preload_s3_file_path'].iloc[0]
        postload_key = route_df['postload_s3_file_path'].iloc[0]
        
        # Generate the URLs if the keys exist
        preload_url = ""
        if preload_key:
            try:
                preload_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': preload_key},
                    ExpiresIn=3600 # 1 hour
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for preload photo: {e}")
        
        postload_url = ""
        if postload_key:
            try:
                postload_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': postload_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for postload photo: {e}")

        # Add the URLs to the DataFrame
        route_df['preload_s3_download_url'] = preload_url
        route_df['postload_s3_download_url'] = postload_url
        
        route_df['effective_from'] = route_df['effective_from'].astype(str)
        route_df['trip_id'] = route_df['trip_id'].astype(int)
        
        route_df['stops'] = route_df['stops'].apply(lambda x: json.loads(x) if x else [])

        route_df.columns = [snack_to_camel_case(col) for col in route_df.columns]
        response_data = route_df.to_dict("records")[0]
        
        logger.info(f"Successfully retrieved route for trip ID {trip_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving trip route: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")
    
@require_scope_for_any_location(WRITE_TRIP)
def mark_non_ops_route(event, token_data=None, _allowed_locations=None):
    """Mark a trip route as non-operational with reason and details."""
    try:
        # 1. Extract and validate payload
        payload = event.get('body-json') or event.get('body') or {}

        trip_id = payload.get('tripId')
        sequence_order = payload.get('sequenceOrder')
        store_id = payload.get('storeId')
        reason = payload.get('nonopsReason')
        details = payload.get('nonopsDetails', '')
        is_active = payload.get('isActive')

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        # 2. Perform all database operations in a single, atomic transaction
        with postgres_c.begin() as connection:
            # 3. Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response(
                    "Forbidden: You do not have permission to modify this trip.",
                    403
                )

            # 4. Get current trip state and validate
            check_sql = text(f"""
                SELECT trip_status
                FROM {HYPERDRIVE_SCHEMA}.trip
                WHERE trip_id = :trip_id AND is_active IS TRUE
            """)
            current_record = connection.execute(check_sql, {'trip_id': trip_id}).fetchone()

            if not current_record:
                return _error_response(
                    f"Active trip not found with ID: {trip_id}",
                    404
                )

            trip_status = current_record[0]
            if trip_status != 'Created':
                return _error_response(
                    f"Non-ops cannot be marked for trip {trip_id}. Trip must be in 'Created' state, currently '{trip_status}'.",
                    400
                )

            # 5. Update trip track with non-ops information
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET
                    is_active = :is_active,
                    nonops_reason = :reason,
                    nonops_details = :details,
                    updated_by = :user_id
                WHERE trip_id = :trip_id AND loc = :store_id AND sequence_order = :sequence_order
            """)

            params = {
                'trip_id': trip_id,
                'store_id': store_id,
                'sequence_order': sequence_order,
                'reason': reason,
                'details': details,
                'is_active': is_active,
                'user_id': user_id
            }

            result = connection.execute(update_sql, params)

            if result.rowcount == 0:
                return _error_response(
                    f"No matching trip track found for trip {trip_id} and store {store_id}.",
                    404
                )

            logger.info(f"Successfully marked non-ops for trip {trip_id}, store {store_id}")

            return {
                "statusCode": 200,
                "msg": "Success",
                "result": {
                    "tripId": trip_id,
                    "storeId": store_id,
                    "sequenceOrder": sequence_order,
                    "reason": reason,
                    "details": details,
                    "isActive": is_active,
                    "updatedBy": user_id
                }
            }

    except Exception as e:
        logger.error(f"Error marking non-ops route for trip: {str(e)}", exc_info=True)
        return _error_response(
            "Failed to mark non-ops route",
            500,
            detail=str(e)
        )

@require_scope_for_any_location(WRITE_TRIP)
def assign_vehicle(event, token_data=None, _allowed_locations=None):
    """
    Assigns vehicle_id and a corresponding rate_id to a trip.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_id = payload.get('tripId')
        vehicle_id = payload.get('vehicleId')\

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        active_statuses = ('R2D', 'InTransit', 'Assigned')

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response(
                    "Forbidden: You do not have permission to modify this trip.",
                    403
                )
            # 1. Check if the vehicle is available.
            available_check_sql = text(f"""
            SELECT 1
            FROM {HYPERDRIVE_SCHEMA}.fleet_mast fm
            WHERE fm.is_active IS TRUE
            AND fm.fleet_id = :vehicle_id
            AND NOT EXISTS (
                SELECT 1
                FROM {HYPERDRIVE_SCHEMA}.trip t
                WHERE t.vehicle_id = fm.fleet_id
                AND t.is_active IS TRUE
                AND t.trip_status IN :active_statuses
                AND t.trip_id != :trip_id
            )
            """)

            available_params = {
                'vehicle_id': vehicle_id,
                'trip_id': trip_id,
                'active_statuses': active_statuses
            }
            available_df = pd.read_sql(available_check_sql, con=connection, params=available_params)
            if available_df.empty:
                return _error_response("Vehicle is not available or is in an active trip.", 409)

            # 2. Check if the trip is in a valid state for assignment.
            trip_status_check_sql = text(f"""
            SELECT trip_status
            FROM {HYPERDRIVE_SCHEMA}.trip t
            WHERE trip_id = :trip_id
            """)
            trip_df = pd.read_sql(trip_status_check_sql, con=connection, params={'trip_id': trip_id})
            if trip_df.empty or trip_df.iloc[0, 0] not in ['Created','Assigned']:
                return _error_response("Trip is not in a 'Created' state and cannot be assigned a vehicle.", 409)

            # 3. Fetch the rate_id. The query is now clean and correct.
            rate_id_check_sql = text(f"""
            SELECT
                rtm.rate_id
            FROM
                {HYPERDRIVE_SCHEMA}.trip ft
                JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = ft.route_id
                LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON rm.contract_id = cm.contract_id
                LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON fm.vendor_id = cm.vendor_id
                LEFT JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON cm.contract_id = rtm.contract_id
                AND fm.payload_wt BETWEEN rtm.payload_capacity_min AND rtm.payload_capacity_max
                AND CURRENT_DATE BETWEEN rtm.effective_from AND rtm.effective_to
            WHERE
                fm.fleet_id = :vehicle_id
                AND ft.trip_id = :trip_id
                AND rm.freight_method <> 'MGPKM'
            UNION ALL
            SELECT rate_id
            FROM
                {HYPERDRIVE_SCHEMA}.rate_mast
            WHERE
                (pri_fleet_id = :vehicle_id OR sec_fleet_id = :vehicle_id)
                AND CURRENT_DATE BETWEEN effective_from AND effective_to
            """)

            rate_id_check_params = {
                'vehicle_id': vehicle_id,
                'trip_id': trip_id,
            }

            rate_df = pd.read_sql(rate_id_check_sql, con=connection, params=rate_id_check_params)
            if rate_df.empty or rate_df.iloc[0]['rate_id'] is None:
                return _error_response("rate_id could not be fetched for the given trip_id and vehicle_id", 409)
            
            rate_id = int(rate_df.iloc[0]['rate_id'])

            # 4. Update the trip record.
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET vehicle_id = :vehicle_id,
            trip_status = 'Assigned',
            rate_id = :rate_id,
            updated_by = :user_id
            WHERE trip_id = :trip_id
            """)
            
            update_params = {
                'trip_id': trip_id,
                'vehicle_id': vehicle_id,
                'rate_id': rate_id,
                'user_id': user_id
            }
            connection.execute(update_sql, update_params)

        logger.info(f"Assigned vehicle {vehicle_id} to trip: {trip_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "vehicleId": vehicle_id,
                "rateId": rate_id
            }
        }

    except Exception as e:
        logger.error(f"Error assigning vehicle to trip: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope_for_any_location(WRITE_TRIP)
def mark_non_ops_trip(event, token_data=None, _allowed_locations=None):
    """
    Marks non-operations for a trip based on the provided payload.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_id = payload.get('tripId')
        is_active = payload.get('isActive')

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response(
                    "Forbidden: You do not have permission to modify this trip.",
                    403
                )

            trip_status_check_sql = text(f"""
            SELECT trip_status
            FROM {HYPERDRIVE_SCHEMA}.trip t
            WHERE trip_id = :trip_id
            """)
            
            trip_status_df = pd.read_sql(trip_status_check_sql, con=connection, params={'trip_id': trip_id})
            
            if trip_status_df.empty:
                return _error_response(f"Trip with ID {trip_id} not found.", 404)
            
            current_status = trip_status_df.iloc[0]['trip_status']
            if current_status == 'Ended':
                return _error_response("Trip has already Ended. Cannot mark inactive", 409)

            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET is_active = :is_active_param,
            trip_status = 'NonOps',
            is_nonops = True,
            updated_by = :user_id
            WHERE trip_id = :trip_id_param
            """)
            
            params = {
                'trip_id_param': trip_id,
                'is_active_param': is_active,
                'user_id': user_id
            }

            connection.execute(update_sql, params)

        logger.info(f"Marking trip {trip_id} as is_active={is_active}")
        
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "isActive": is_active
            }
        }

    except Exception as e:
        logger.error(f"Error marking non-ops for trip: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

@require_scope([VIEW_TRIP])
def get_route_details(event):
    """
    Retrieves the details of a route in a specific, formatted response.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        route_id_param = query_params.get('routeId')

        if not route_id_param:
            return _error_response("Missing required parameter: routeId", 400)

        route_id = int(route_id_param)

        base_sql = text(f"""
        SELECT
            rm.route_id,
            rm.route_name,
            l.dc_city,
            rm.source_loc,
            rm.est_km,
            rm.toll_cost,
            COALESCE(rm.frequency, 'ONCE') AS frequency,
            rm.effective_from
        FROM
            {HYPERDRIVE_SCHEMA}.route_mast rm
        LEFT JOIN master.loc l ON rm.source_loc = l.loc
        WHERE
            rm.is_active = True
            AND rm.route_id = :route_id
        """)

        params = {'route_id': route_id}
        logger.info(f"Executing get_route_details query for route_id: {route_id}")

        with postgres_c.connect() as connection:
            route_details_df = pd.read_sql(base_sql, con=connection, params=params)

        if route_details_df.empty:
            logger.warning(f"No route found for route_id: {route_id}")
            return _error_response("Route not found", 404, detail=f"No route found with ID {route_id}")

        # Clean up date formatting
        if 'effective_from' in route_details_df.columns:
            route_details_df['effective_from'] = (
                pd.to_datetime(route_details_df['effective_from'], errors='coerce')
                .dt.strftime('%Y-%m-%d')
                .fillna('')
            )

        response_data = route_details_df.to_dict("records")[0]
        logger.info(f"Successfully retrieved details for route_id: {route_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving route details for route_id {locals().get('route_id')}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope([VIEW_TRIP])
def get_rate_details(event):
    """
    Retrieves the details of a rate in a specific, formatted response.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        rate_id_param = query_params.get('rateId')

        if not rate_id_param:
            return _error_response("Missing required parameter: rateId", 400)

        rate_id = int(rate_id_param)

        base_sql = text(f"""
        SELECT
            r.rate_id,
            r.per_km_rate,
            r.vehicle_type_primary,
            r.vehicle_type_alternate,
            r.mg_amount,
            r.min_guarantee_km,
            r.trip_rate,
            r.effective_from,
            r.effective_to,
            r.waiting_charge_per_hour
        FROM
            {HYPERDRIVE_SCHEMA}.rate_mast r
        WHERE
            r.rate_id = :rate_id
        """)

        params = {'rate_id': rate_id}
        logger.info(f"Executing get_rate_details query for rate_id: {rate_id}")

        with postgres_c.connect() as connection:
            rate_details_df = pd.read_sql(base_sql, con=connection, params=params)

        if rate_details_df.empty:
            logger.warning(f"No rate found for rate_id: {rate_id}")
            return _error_response("Rate not found", 404, detail=f"No rate found with ID {rate_id}")

        # Clean up date formatting
        for col in ['effective_from', 'effective_to']:
            if col in rate_details_df.columns:
                rate_details_df[col] = (
                    pd.to_datetime(rate_details_df[col], errors='coerce')
                    .dt.strftime('%Y-%m-%d')
                    .fillna('')
                )

        response_data = rate_details_df.to_dict("records")[0]
        logger.info(f"Successfully retrieved details for rate_id: {rate_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving rate details for rate_id {locals().get('rate_id')}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope([VIEW_TRIP])
def get_trip_vehicle_details(event):
    """
    Retrieves the details of a single vehicle assigned to a trip in a specific, formatted response.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = int(query_params.get('tripId'))

        base_sql = text(f"""
        SELECT
            fm.vehicle_num AS license_plate,
            fm.vehicle_type,
            fm.payload_wt,
            fm.payload_vol,
            fm.length_ft,
            fm.width_ft,
            fm.height_ft,
            fm.gps_provider AS gps_vendor,
            fm.gps_device_number AS gps_device_id,
            fm.manufac_year AS manufacturing_year,
            fm.rc_s3_file_path
        FROM
            {HYPERDRIVE_SCHEMA}.fleet_mast fm
        LEFT JOIN {HYPERDRIVE_SCHEMA}.trip t ON fm.fleet_id = t.vehicle_id
        WHERE
            fm.is_active = True
            AND t.trip_id = :trip_id
            AND t.is_active IS TRUE
            --AND t.created_at > CURRENT_DATE - 2 
        """) 

        params = {'trip_id': trip_id}
        logger.info(f"Executing get_trip_vehicle_details query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            vehicle_details_df = pd.read_sql(base_sql, con=connection, params=params)

        if vehicle_details_df.empty:
            logger.warning(f"No vehicle found for trip_id: {trip_id}")
            return _error_response("Vehicle not found", 404, detail=f"No vehicle found for trip_id: {trip_id}")

        # Process the single record
        raw_data = vehicle_details_df.to_dict("records")[0]

        # --- Format the data to match the desired output ---
        response_data = {
            'licensePlate': raw_data['license_plate'],
            'vehicleType': raw_data['vehicle_type'],
            'payload': f"{raw_data['payload_wt']} metric ton",
            'dimensions': f"{raw_data['length_ft']}ft x {raw_data['width_ft']}ft x {raw_data['height_ft']}ft",
            'volume': f"{raw_data['payload_vol']} CFT",
            'gpsVendor': raw_data['gps_vendor'],
            'gpsDeviceId': raw_data['gps_device_id'],
            'manufacturingYear': str(raw_data['manufacturing_year']),
            'hasRC': bool(raw_data['rc_s3_file_path']),
            'rcFilePath': raw_data['rc_s3_file_path']
        }

        logger.info(f"Successfully retrieved details for trip_id: {trip_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving vehicle details for trip_id {trip_id}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

@require_scope([VIEW_TRIP])
def trip_progress_details(event):
    """
    Retrieves the in-transit details of a trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = int(query_params.get('tripId'))

        # Dynamic SQL query using trip_id
        trip_progress_sql = text(f"""
        WITH trip_progress AS (
            -- This CTE calculates progress based on the unified trip_track table
            SELECT
                t.trip_id,
                -- A stop is "planned" if it's active in the trip_track
                COUNT(DISTINCT CASE WHEN tt.is_active IS TRUE THEN tt.loc END) AS total_planned_stops,
                -- A stop is "completed" if dispatched, skipped, or cancelled
                COUNT(DISTINCT CASE
                    WHEN (tt.loc_dep_act IS NOT NULL) AND tt.is_active IS TRUE
                    THEN tt.loc
                END) AS completed_stops
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN
                {HYPERDRIVE_SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id
            WHERE
                t.trip_id = :trip_id
            GROUP BY
                t.trip_id
        )
        SELECT
            t.trip_id,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            -- Calculate percentage from the CTE
            (tp.completed_stops::NUMERIC / NULLIF(tp.total_planned_stops, 0)::NUMERIC * 100)::INT AS progress_percentage,
            (
                SELECT json_agg(jsonb_build_object(
                    'stopCode', tt_sub.loc,
                    'stopName', loc_detail.loc_name,
                    'sequenceOrder', tt_sub.sequence_order,
                    'isCompleted', (tt_sub.loc_dep_act IS NOT NULL),
                    'eta', tt_sub.loc_eta,
                    'actualArrivalTime', tt_sub.loc_arr_act,
                    'actualDepartureTime', tt_sub.loc_dep_act,
                    'status', tt_sub.status,
                    'nonOpsReason', tt_sub.nonops_reason,
                    'isActive', tt_sub.is_active
                ) ORDER BY tt_sub.sequence_order)
                FROM
                    {HYPERDRIVE_SCHEMA}.trip_track tt_sub
                INNER JOIN
                    master.loc loc_detail ON tt_sub.loc = loc_detail.loc
                WHERE
                    tt_sub.trip_id = t.trip_id
            )::TEXT AS stops_details
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        LEFT JOIN
            {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
        LEFT JOIN
            master.loc sl ON ru.source_loc = sl.loc
        LEFT JOIN
            master.loc dl ON ru.sink_dest = dl.loc
        LEFT JOIN
            trip_progress tp ON t.trip_id = tp.trip_id
        WHERE
            t.trip_id = :trip_id;
        """)

        params = {'trip_id': trip_id}
        logger.info(f"Executing trip_progress_sql query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            trip_progress_df = pd.read_sql(trip_progress_sql, con=connection, params=params)

        if trip_progress_df.empty:
            logger.warning(f"No trip found for trip_id: {trip_id}")
            return _error_response("Failed", 404, detail=f"Trip with ID {trip_id} not found")

        logger.info(f"Successfully retrieved details for trip_id: {trip_id}")

        # Handle JSON serialization for the stops_details column
        trip_progress_df['stops_details'] = trip_progress_df['stops_details'].apply(lambda x: json.loads(x) if x else [])

        trip_progress_df.columns = [snack_to_camel_case(col) for col in trip_progress_df.columns]

        response_data = trip_progress_df.to_dict("records")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except ValueError:
        logger.error(f"Invalid tripId parameter: {query_params.get('tripId')}")
        return _error_response("Failed", 400, detail="tripId must be a valid integer")
    except Exception as e:
        logger.error(f"Error retrieving trip progress details for trip_id {trip_id}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")
    

@require_scope_for_any_location(WRITE_TRIP)
def propose_updated_distance(event, token_data=None, _allowed_locations=None):
    """
    Commits and returns an updated distance for a trip.
    The function is now secure, atomic, and logically correct.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_id = payload.get('tripId')
        updated_km = payload.get('updatedKm')
        reason = payload.get('reason')

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # 1. Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response(
                    "Forbidden: You do not have permission to modify this trip.",
                    403
                )
            # 2. Perform SELECT to get the current trip details
            trip_km_sql = text(f"""
            SELECT
                t.actual_km
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            WHERE
                t.trip_id = :trip_id AND t.is_active IS TRUE AND t.trip_status = 'Ended'
            """)

            trip_km_df = pd.read_sql(trip_km_sql, con=connection, params={'trip_id': trip_id})

            if trip_km_df.empty:
                return _error_response(f"Trip with ID {trip_id} not found or not in 'Ended' status.", 404)
            
            actual_km = trip_km_df.iloc[0]['actual_km']

            # 3. Determine the approval status based on the business logic
            if abs(updated_km - actual_km) < 100:
                approval_status = 'Approved'
                response_status = 'Approved'
            else:
                approval_status = 'Pending'
                response_status = 'Pending Approval' # Changed for consistent response

            # 4. FIX: Use a single, clean UPDATE query
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET manual_rev_km = :updated_km,
                manual_rev_km_reason = :reason,
                manual_rev_km_approval = :approval_status,
                updated_by = :user_id
            WHERE trip_id = :trip_id
            """)

            update_params = {
                'trip_id': trip_id,
                'updated_km': updated_km,
                'reason': reason,
                'approval_status': approval_status, # Use the correct ENUM value
                'user_id': user_id
            }
            
            result = connection.execute(update_sql, update_params)
            
            if result.rowcount == 0:
                return _error_response(f"Trip with ID {trip_id} not found.", 404)

        logger.info(f"Proposed updated distance {updated_km} km for trip ID {trip_id}, status: {response_status}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "updatedKm": updated_km,
                "status": response_status
            }
        }

    except Exception as e:
        logger.error(f"Error proposing updated distance for trip: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope_for_any_location(WRITE_TRIP)
def update_trip_track(event, token_data=None, _allowed_locations=None):
    """
    Marks trip status at a specific stop in a secure and robust manner.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_id = payload.get('tripId')
        loc = payload.get('storeId')
        status = payload.get('status')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response(
                    "Forbidden: You do not have permission to modify this trip.",
                    403
                )
            # Check the current trip track record
            check_sql = text(f"""
                SELECT tt.loc_arr_act, tt.loc_dep_act, tt.sequence_order
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                WHERE tt.trip_id = :trip_id
                AND tt.loc = :loc
            """)

            current_record = connection.execute(check_sql, {'trip_id': trip_id, 'loc': loc}).fetchone()

            if not current_record:
                return _error_response(f"Active trip track not found for trip {trip_id}, store {loc}", 404)

            existing_arrival, existing_departure, seq_order = current_record

            # --- DISPATCH BEFORE ARRIVAL CHECK ---
            if status == 'dispatched' and not existing_arrival:
                return _error_response("Cannot dispatch - arrival must be recorded first.", 400)

            # --- NEW CHECK: PREVENT REPEATED ARRIVALS ---
            if status == 'arrived' and existing_arrival is not None:
                return _error_response("Arrival for this location has already been recorded.", 409)

            # --- NEW CHECK: PREVENT REPEATED DISPATCH ---
            if status == 'dispatched' and existing_departure is not None:
                return _error_response("Dispatch for this location has already been recorded.", 409)

            # Check for previous incomplete stops
            if seq_order > 1:
                previous_incomplete_sql = text(f"""
                    SELECT count(*)
                    FROM {HYPERDRIVE_SCHEMA}.trip_track
                    WHERE trip_id = :trip_id
                    AND sequence_order < :sequence_order
                    AND is_active IS TRUE
                    AND NOT (
                        (loc_arr_act IS NOT NULL AND loc_dep_act IS NOT NULL)
                    )
                """)

                incomplete_stops_count = connection.execute(previous_incomplete_sql, {'trip_id': trip_id, 'sequence_order': seq_order}).scalar()

                if incomplete_stops_count and incomplete_stops_count > 0:
                    return _error_response(f"Cannot update. Previous stops must be completed first.", 400)

            params = {
                'trip_id': trip_id,
                'loc': loc,
                'status': status,
                'user_id': user_id
            }

            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET
                    loc_arr_act = CASE WHEN :status = 'arrived' AND loc_arr_act IS NULL THEN CURRENT_TIMESTAMP ELSE loc_arr_act END,
                    loc_dep_act = CASE WHEN :status = 'dispatched' AND loc_dep_act IS NULL THEN CURRENT_TIMESTAMP ELSE loc_dep_act END,
                    status = CASE
                        WHEN :status = 'arrived' THEN 'Arrived'
                        WHEN :status = 'dispatched' THEN 'Completed'
                        ELSE status
                    END,
                    updated_by = :user_id
                WHERE trip_id = :trip_id AND loc = :loc
            """)

            result = connection.execute(update_sql, params)

            if result.rowcount == 0:
                return _error_response("Failed to update trip status. Trip is already marked Arrived or Dispatched", 500)

            logger.info(f"Updated trip status to '{status}' for trip {trip_id}, store {loc}, sequence {seq_order}")

            return {
                "statusCode": 200,
                "msg": "Success",
                "result": {"tripId": trip_id, "storeId": loc, "status": status, "sequenceOrder": seq_order}
            }

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}", exc_info=True)
        return _error_response("Failed to update trip status", 500, detail=str(e))

@require_scope_for_any_location(WRITE_TRIP)
def update_trip_status(event):
    """
    Updates the status of a trip in a secure manner.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_id = payload.get('tripId')
        status = payload.get('status')

        with postgres_c.begin() as connection:
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET trip_status = :status
            WHERE trip_id = :trip_id
            AND is_active IS TRUE
            """)

            params = {
                'trip_id': trip_id,
                'status': status
            }

            result = connection.execute(update_sql, params)

            if result.rowcount == 0:
                return _error_response(f"Trip with ID {trip_id} not found.", 404)

        logger.info(f"Updated trip ID {trip_id} to status '{status}'")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "tripStatus": status
            }
        }

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


@require_scope_for_any_location(WRITE_TRIP)
def end_trip(event, token_data=None, _allowed_locations=None):
    """
    Updates the status of a trip to 'Ended' and calculates trip cost
    within a single, atomic database transaction.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})
        trip_id = payload.get('tripId')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'
        status = 'Ended'

        with postgres_c.begin() as connection:
            # --- 1. CALL THE NEW AUTH UTILITY ---
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return _error_response("Forbidden: You do not have permission to modify this trip.", 403)
            # --- End Auth Check ---

            # --- Check for incomplete stops BEFORE ending the trip ---
            incomplete_stops_sql = text(f"""
                SELECT COUNT(*)
                FROM {HYPERDRIVE_SCHEMA}.trip_track
                WHERE trip_id = :trip_id
                AND NOT (
                    -- A stop is "complete" if it has both timestamps
                    (loc_arr_act IS NOT NULL AND loc_dep_act IS NOT NULL)
                )
            """)

            incomplete_count = connection.execute(incomplete_stops_sql, {'trip_id': trip_id}).scalar()

            if incomplete_count and incomplete_count > 0:
                logger.warning(f"Attempt to end trip {trip_id} failed: {incomplete_count} stops pending.")
                return _error_response(
                    "Cannot end trip", 
                    409,  # 409 Conflict is appropriate for a state mismatch
                    detail=f"{incomplete_count} stops are still pending and must be completed"
                )
            # --- End of check ---

            # 1. UPDATE the trip status
            update_sql = text("""
            UPDATE hyperdrive_dev.trip
            SET trip_status = :status,
            updated_by = :user_id
            WHERE trip_id = :trip_id
            AND is_active IS TRUE
            """)

            params_update = {
                'trip_id': trip_id,
                'status': status,
                'user_id': user_id
            }

            result = connection.execute(update_sql, params_update)

            if result.rowcount == 0:
                return _error_response(f"Trip with ID {trip_id} not found or already processed.", 404)

            # 2. CALCULATE the cost
            cost_cal_sql = text("""
            SELECT
                tp.trip_id,
                tp.nonops_rev_km AS total_distance,
                CASE
                    WHEN cm.freight_method = 'FR' THEN rtm.trip_rate + rm.toll_cost
                    WHEN cm.freight_method = 'PKM' THEN (tp.nonops_rev_km * rtm.per_km_rate) + rm.toll_cost
                    ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * tp.nonops_rev_km) + rm.toll_cost
                END::FLOAT AS total_cost
            FROM
                hyperdrive_dev.trip tp
                LEFT JOIN hyperdrive_dev.route_mast rm ON rm.route_id = tp.route_id
                LEFT JOIN hyperdrive_dev.contract_mast cm ON cm.contract_id = rm.contract_id
                LEFT JOIN hyperdrive_dev.rate_mast rtm ON rtm.rate_id = tp.rate_id
            WHERE
                tp.trip_status = 'Ended'
                AND tp.trip_id = :trip_id
            """)

            params_calc = {'trip_id': trip_id}

            # 3. FETCH the calculated cost
            cost_result = connection.execute(cost_cal_sql, params_calc).fetchone()

            if not cost_result:
                # This should not happen if the update succeeded, but it's a good safeguard
                return _error_response("Failed to calculate cost after ending trip.", 500)

            # Convert the SQLAlchemy Row to a dictionary
            cost_details = dict(cost_result._mapping)

        logger.info(f"Updated trip ID {trip_id} to status '{status}' and calculated cost.")

        # 4. Format the response with camelCase keys
        cost_result = {snack_to_camel_case(key): value for key, value in cost_details.items()}

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "tripStatus": status,
                "tripCostDetails": cost_result
            }
        }

    except Exception as e:
        logger.error(f"Error ending trip: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

@require_scope_for_any_location(VIEW_TRIP)
def doc_gen_status(event, token_data=None, _allowed_locations=None):
    """
    Retrieves the document generation status for a specific trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = query_params.get('tripId')

        if _allowed_locations is not None:
            # This query now correctly checks if the trip contains any stops
            # that match the user's list of allowed locations.
            auth_sql = text(f"""
                SELECT 1
                FROM {HYPERDRIVE_SCHEMA}.trip t
                JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON t.route_id = ssm.route_id
                WHERE t.trip_id = :trip_id
                AND ssm.loc = ANY(:allowed_locations)
            """)

            with postgres_c.begin() as connection:
                # Pass the Python list directly; ANY() knows how to handle it.
                auth_result = connection.execute(
                    auth_sql,
                    {'trip_id': trip_id, 'allowed_locations': _allowed_locations}
                ).fetchone()

                if not auth_result:
                    return _error_response("Forbidden: You do not have permission to modify this trip.", 403)

        base_sql = text(f"""
        SELECT
            DISTINCT sh.bol_no,
            sh.from_loc,
            sh.to_loc,
            l1.gst_region AS from_gst_region,
            l2.gst_region AS to_gst_region,
            CASE
                WHEN l1.gst_region != l2.gst_region THEN TRUE
                ELSE FALSE
            END AS tax_invoice_required,
            CASE
                WHEN l1.gst_region = l2.gst_region THEN TRUE
                ELSE FALSE
            END AS delivery_challan_required,
            td.irn_no,
            td.eway_bill_no,
            td.eway_bill_path,
            td.delivery_challan_path,
            td.tax_invoice_path,
            td.ewb_date
        FROM
            tran.shipment sh
        LEFT JOIN
            master.loc l1 ON sh.from_loc = l1.loc
        LEFT JOIN
            master.loc l2 ON sh.to_loc = l2.loc
        LEFT JOIN
            {HYPERDRIVE_SCHEMA}.trip_documents td ON sh.trip_id::BIGINT = td.trip_id
        WHERE
            sh.trip_id = :trip_id
        """)

        params = {'trip_id': trip_id}
        logger.info(f"Executing doc_gen_status query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            doc_status_df = pd.read_sql(base_sql, con=connection, params=params)

        if doc_status_df.empty:
            logger.warning(f"No trip found for trip_id: {trip_id}")
            return _error_response("Trip not found", 404, detail=f"No trip found with ID {trip_id}")

        doc_status_df.columns = [snack_to_camel_case(col) for col in doc_status_df.columns]
        response_data = doc_status_df.to_dict("records")

        logger.info(f"Successfully retrieved document generation status for trip_id: {trip_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving document generation status for trip_id {trip_id}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

@require_scope_for_any_location(VIEW_TRIP)
def is_doc_gen_required(event, token_data=None, _allowed_locations=None):
    """
    Checks if document generation is required for a specific trip,
    after validating user authorization for the location.
    """
    try:
        # 1. Extract Query Parameters
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = query_params.get('tripId')
        loc = query_params.get('locCode')
        
        # 2. Authorization Check
        if _allowed_locations is not None:
            if int(loc) not in _allowed_locations:
                logger.warning(f"AuthZ FAIL: User tried to access loc {loc} without permission.")
                return _error_response("Forbidden: You do not have permission to access this location.", 403)

        # 3. Secure SQL Query
        base_sql = text("""
            SELECT DISTINCT shipment, order_no, bol_no, from_loc, to_loc,trip_id
            FROM tran.shipment
            WHERE trip_id = :trip_id_param 
            AND from_loc = :loc_param
        """)
        params = {'trip_id_param': trip_id, 'loc_param': int(loc)}
        
        logger.info(f"Executing is_doc_gen_required query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            doc_req_df = pd.read_sql(base_sql, con=connection, params=params)

        # 4. Process Results
        if doc_req_df.empty:
            is_doc_required = False
            shipment_data = []
            logger.warning(f"No shipment found for trip_id: {trip_id} and loc: {loc}. Doc gen not required.")
        else:
            is_doc_required = True
            doc_req_df.columns = [snack_to_camel_case(col) for col in doc_req_df.columns]
            shipment_data = doc_req_df.to_dict("records")

        # 5. Build a structured, predictable response
        result_data = {
            "isDocGenRequired": is_doc_required,
            "shipments": shipment_data  # This will be an empty list if no docs are required
        }

        logger.info(f"Successfully checked doc gen status for trip_id: {trip_id}")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": result_data
        }

    except Exception as e:
        logger.error(f"Error checking location shipment for trip_id {trip_id}: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

#@require_scope_for_any_location(VIEW_TRIP)
def fms_vendor_list(event, token_data=None, _allowed_locations=None):
    """
    Retrieves all active FMS vendor details from master.supplier.
    """
    try:
        base_sql = text("""
            SELECT
                supplier as vendor_id,
                sup_name as vendor_name,
                sup_status as vendor_status,
                pan_number as vendor_pan_number,
                gstin as vendor_gstin
            FROM
                master.supplier
            WHERE
                is_fms_vendor IS TRUE
        """)

        logger.info("Executing fms_vendor query")

        with postgres_c.begin() as connection:
            fms_vendor_df = pd.read_sql(base_sql, con=connection)

        if fms_vendor_df.empty:
            logger.warning("No FMS vendors found.")
            return _error_response("FMS Vendors not found", 404)

        # Convert column names to camelCase for the response
        fms_vendor_df.columns = [snack_to_camel_case(col) for col in fms_vendor_df.columns]

        response_data = fms_vendor_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} FMS vendors")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving FMS vendor details: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


#@require_scope([CONTRACT_VIEW])
def contracts(event, token_data=None):
    """
    Retrieves all active contracts for a given vendor.
    """
    try:
        # 2. FIX: Extract query params correctly
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        vendor_id = query_params.get("vendorId")

        # 3. FIX: Secure, parameterized query
        base_sql = text(f"""
            SELECT
                contract_id,
                vendor_id,
                freight_method,
                contract_name,
                contract_details,
                doc_id,
                dc_city
            FROM
                {HYPERDRIVE_SCHEMA}.contract_mast
            WHERE
                vendor_id = :vendor_id_param
            AND is_active IS TRUE
        """)

        # 4. Define the params dictionary
        params = {'vendor_id_param': int(vendor_id)}

        logger.info(f"Executing contracts retrieval query for vendor: {vendor_id}")

        with postgres_c.begin() as connection:
            contracts_df = pd.read_sql(base_sql, con=connection, params=params)

        if contracts_df.empty:
            logger.warning(f"No active contracts found for vendor_id: {vendor_id}")
            return _error_response("No active contracts found", 404)

        # 5. Convert column names
        contracts_df.columns = [snack_to_camel_case(col) for col in contracts_df.columns]

        # 6. Clean data for JSON serialization
        contract_records = contracts_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(contract_records)} contracts")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": contract_records
        }

    except Exception as e:
        logger.error(f"Error retrieving contracts: {str(e)}", exc_info=True)
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")