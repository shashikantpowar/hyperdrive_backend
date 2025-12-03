import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
import math
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip
from decimal import Decimal
from modules.approval.service import ApprovalService
from ast import literal_eval

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)


def _get_or_fetch_distance(s, from_loc: int, to_loc: int) -> tuple[float, int]:
    sel = text(f"""
        SELECT distance_google AS distance_km, duration_google AS duration_min
        FROM {HYPERDRIVE_SCHEMA}.distance_matrix
        WHERE from_loc = :from_loc AND to_loc = :to_loc
        LIMIT 1
    """)
    row = s.execute(sel, {"from_loc": from_loc, "to_loc": to_loc}).mappings().first()
    if row and row.get("distance_km") is not None:
        return float(row["distance_km"]), int(row["duration_min"] or 0)


def calculate_updated_distance(stops_sorted):

    stops_list = [stop.get("stopCode") for stop in stops_sorted if stop.get("isActive") == True]
    total_min, total_km = 0, 0
    for i, loc_id in enumerate(stops_list):
        if i == 0:
            distance_km = 0 
            duration_min = 0
            continue
        from_loc = int(stops_list[i - 1])
        to_loc   = int(stops_list[i])
        with DBSession() as session:
            distance_km, duration_min = _get_or_fetch_distance(session, from_loc, to_loc)
        total_km  += distance_km
        total_min += duration_min
    return total_km, total_min

@require_scope([TRIP_VIEW])
def handle_get_created_trips(event, token_data=None):
    """
    Retrieves trips with dynamic filtering, using the user's claims for authorization.
    All error responses are standardized and SQL injection is prevented.
    """
    try:
        print("inside handle_get_created_trips")

        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        # Authorization check and parameter validation
        page = int(query_params.get('page', 1))
        page_size = int(query_params.get('page_size', 20))
        order = query_params.get('order', 'DESC')
        print("🐍 File: hyperdrive_trips/get_trips.py | Line: 41 | handle_get_created_trips ~ query_params",query_params)
        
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
            where_clauses.append("sl.loc = :origin_param")
            params['origin_param'] = f"{query_params['origin']}"
            # where_clauses.append("sl.loc_name ILIKE :origin_param")
            # params['origin_param'] = f"%{query_params['origin']}%"
        if 'destination' in query_params:
            where_clauses.append("dl.loc = :destination_param")
            params['destination_param'] = f"{query_params['destination']}"
            # where_clauses.append("dl.loc_name ILIKE :destination_param")
            # params['destination_param'] = f"%{query_params['destination']}%"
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

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "totalRecords": str(total_records),
                    "page": str(page),
                    "pageSize": str(page_size),
                    "trips": response_data
                }
            }

        return to_proxy_response(res)

    except ValueError as ve:
        logger.error(f"Validation error: {str(ve)}")
        return error_response(error="Failed", status_code=400, details=str(ve))

    except Exception as e:
        logger.error(f"Error retrieving trips: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")


@require_scope([TRIP_VIEW])
def get_available_vehicles(event: dict, token_data) -> dict:
    """
    Retrieve a list of vehicles for a given contract.
    `contractId` is mandatory.
    """
    try:
        # Extract query params safely
        query_params = (
            event.get("queryStringParameters")
            or (event.get("params", {}) or {}).get("querystring")
            or {}
        )

        contract_id_raw = query_params.get("contractId")

        if not contract_id_raw:
            return error_response("Failed", 400, details="Missing required parameter: contractId")

        # Validate integer
        try:
            contract_id = int(str(contract_id_raw).strip())
        except (ValueError, TypeError):
            return error_response(
                "Failed",
                400,
                details=f"Invalid contractId: '{contract_id_raw}'. Must be an integer."
            )

        logger.info("Fetching vehicles for contractId=%s", contract_id)

        sql = text(
            f"""
            SELECT
                fm.fleet_id AS value,
                fm.vehicle_num AS label
            FROM {HYPERDRIVE_SCHEMA}.fleet_mast fm
            JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm
              ON fm.vendor_id = cm.vendor_id
            WHERE cm.contract_id = :contract_id
            """
        )

        params = {"contract_id": contract_id}

        with postgres_c.begin() as connection:
            vehicles_df = pd.read_sql(sql, con=connection, params=params)

        if vehicles_df.empty:
            logger.info("No vehicles found for contractId=%s", contract_id)
            return error_response("Failed", 404, details=f"No vehicles found for contractId {contract_id}")

        # Normalize column names
        vehicles_df.columns = [snack_to_camel_case(col) for col in vehicles_df.columns]
        response_data = vehicles_df.to_dict("records")

        logger.info("Retrieved %d vehicles for contractId=%s", len(response_data), contract_id)

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

        return to_proxy_response(res)

    except Exception as exc:
        logger.exception("Error retrieving vehicles for contractId")
        return error_response("Failed", 500, details=str(exc))


@require_scope([TRIP_VIEW])
def get_vehicle_details(event, token_data):
    """
    Retrieves the details of a single vehicle in a specific, formatted response.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        fleet_id_str = query_params.get('fleetId')

        if not fleet_id_str:
            return error_response("Failed", 400, details=f"Missing required parameter: fleetId")

        try:
            fleet_id = int(fleet_id_str)
        except ValueError:
            logger.warning(f"Invalid fleetId provided: {fleet_id_str}")
            return error_response("Failed", 400, details=f"Invalid fleetId: '{fleet_id_str}'. Must be a valid number.")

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
            return error_response("Failed", 404, details=f"No vehicle found with ID {fleet_id}")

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

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving vehicle details : {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")


@require_scope([TRIP_VIEW])
def get_trip_route(event, token_data):
    """
    Retrieves route data and returns pre-signed download URLs for photos.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        trip_id_str = query_params.get('trip_id')

        if not trip_id_str:
            return error_response("Failed", 400, details=f"Missing required parameter: trip_id")

        try:
            trip_id = int(trip_id_str)
        except ValueError:
            logger.warning(f"Invalid trip_id provided: {trip_id_str}")
            return error_response("Failed", 400, details=f"Invalid trip_id: '{trip_id_str}'. Must be a valid number.")

        base_sql = text(f"""
            SELECT
                cm.vendor_id,
                s.sup_name AS vendor_name,
                cm.contract_id,
                cm.contract_details,
                t.trip_id,
                t.vehicle_id,
                t.breakdown_vehicle_id,
                t.is_active,
                t.trip_status,
                preload.image AS preload_s3_file_path,
                postload.image AS postload_s3_file_path,
                padlock.image AS padlock_veh_img,
                proposed_distance.image as proposed_distance_img,
                cm.freight_method,
                rm.route_id,
                rm.route_name,
                sloc.loc AS source_loc_code,
                sloc.loc_name AS source_loc_name,
                sloc.latitude AS source_loc_latitude,
                sloc.longitude AS source_loc_longitude,
                cm.dc_city AS dc_name,
                kloc.loc AS sink_loc_code,
                kloc.loc_name AS sink_loc_name,
                kloc.latitude AS sink_loc_latitude,
                kloc.longitude AS sink_loc_longitude,
                est_km,
                frequency,
                rm.toll_cost,
                rm.effective_from,
                case when t.padlock_id is not null then TRUE else FALSE end as padlock_assigned,
                (
                    SELECT json_agg(jsonb_build_object(
                        'trackId', tt.track_id,
                        'stopCode', tt.loc,
                        'stopName', ssml.loc_name,
                        'sequenceOrder', tt.sequence_order,
                        'latitude', ssml.latitude,
                        'longitude', ssml.longitude,
                        'status', tt.status,
                        'isActive', tt.is_active,
                        'nonOpsReason', tt.nonops_reason,
                        'arrivalActual', tt.loc_arr_act,
                        'departureActual', tt.loc_dep_act
                    ) ORDER BY tt.sequence_order)
                    FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                    INNER JOIN master.loc ssml ON tt.loc = ssml.loc
                    WHERE trip_id = :trip_id
                )::TEXT AS stops
            FROM {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images preload  ON preload.trip_id = t.trip_id AND preload.entity_type = 'preload'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images postload ON postload.trip_id = t.trip_id AND postload.entity_type = 'postload'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images padlock ON padlock.trip_id = t.trip_id AND padlock.entity_type = 'padlock'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images proposed_distance ON proposed_distance.trip_id = t.trip_id AND proposed_distance.entity_type = 'proposed_distance'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = t.route_id
            LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = t.contract_id
            LEFT JOIN master.loc sloc ON sloc.loc = rm.source_loc 
            LEFT JOIN master.loc kloc ON kloc.loc = rm.sink_dest 
            LEFT JOIN master.supplier s ON cm.vendor_id = s.supplier
            WHERE t.trip_id = :trip_id
        """)
        params = {'trip_id': trip_id}
        logger.info(f"Executing get_trip_route query for trip_id: {trip_id}")

        with postgres_c.begin() as connection:
            route_df = pd.read_sql(base_sql, con=connection, params=params)

        if route_df.empty:
            return error_response("Failed", 404, details=f"No trip route found for ID {trip_id}")
        
        # --- Generate Pre-signed URLs ---
        # Get the S3 keys from the DataFrame
        preload_key = route_df['preload_s3_file_path'].iloc[0]
        postload_key = route_df['postload_s3_file_path'].iloc[0]
        padlock_key = route_df['padlock_veh_img'].iloc[0]
        proposed_distance_key = route_df['proposed_distance_img'].iloc[0]
        stops =  route_df["stops"].apply(lambda x: json.loads(x) if isinstance(x, str) else x).iloc[0]
        stops_sorted = sorted(stops, key=lambda x: x.get("sequenceOrder", 0))
        stops_list = [stop.get("stopCode") for stop in stops_sorted if stop.get("isActive") == False]
        if stops_list:
            try:
                total_km, total_min = calculate_updated_distance(stops_sorted)
            except Exception as error:
                print(error)
                total_km, total_min = 0, 0
            if total_km != 0:
                route_df['est_km'] = round(total_km, 2)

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
        
        padlock_url = ""
        if padlock_key:
            try:
                padlock_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': padlock_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for postload photo: {e}")

        proposed_distance_url = ""
        if proposed_distance_key:
            try:
                proposed_distance_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': proposed_distance_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for postload photo: {e}")


        # Add the URLs to the DataFrame
        route_df['preload_s3_download_url'] = preload_url
        route_df['postload_s3_download_url'] = postload_url
        route_df['padlock_download_url'] = padlock_url
        route_df['proposed_distance_url'] = proposed_distance_url
        route_df['frequency'] = route_df['frequency'].apply(literal_eval)
        
        route_df['effective_from'] = route_df['effective_from'].astype(str)
        route_df['trip_id'] = route_df['trip_id'].astype(int)
        
        route_df['stops'] = route_df['stops'].apply(lambda x: json.loads(x) if x else [])

        route_df.columns = [snack_to_camel_case(col) for col in route_df.columns]
        response_data = route_df.to_dict("records")[0]
        
        logger.info(f"Successfully retrieved route for trip ID {trip_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving trip route: {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")
    
from decimal import Decimal

@require_scope_for_any_location(TRIP_WRITE)
def mark_non_ops_route(event, token_data=None, _allowed_locations=None):
    """Mark a trip route as non-operational with reason and details."""
    trip_id = None  # Initialize for error handling
    
    try:
        # 1. Extract and validate payload
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        sequence_order = payload.get('sequenceOrder')
        stop_code = payload.get('stopCode')
        reason = payload.get('nonopsReason')
        details = payload.get('nonopsDetails', '')
        is_active = payload.get('isActive')

        # Validate required fields
        required_fields = {
            'tripId': trip_id,
            'sequenceOrder': sequence_order,
            'stopCode': stop_code,
            'nonopsReason': reason,
            'isActive': is_active
        }
        
        missing_fields = [k for k, v in required_fields.items() if v is None]
        if missing_fields:
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Missing required fields: {', '.join(missing_fields)}"
            )

        # Validate is_active is boolean
        if not isinstance(is_active, bool):
            return error_response(
                error="Failed",
                status_code=400,
                details="isActive must be a boolean value"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        # 2. Perform all database operations in a single, atomic transaction
        with postgres_c.begin() as connection:
            # 3. Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed",
                    status_code=403,
                    details="Forbidden: You do not have permission to modify this trip."
                )

            # 4. Get current trip state and validate
            check_sql = text("""
                SELECT trip_status
                FROM {schema}.trip
                WHERE trip_id = :trip_id AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            current_record = connection.execute(check_sql, {'trip_id': trip_id}).fetchone()

            if not current_record:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Active trip not found with ID: {trip_id}"
                )

            trip_status = current_record[0]
            if trip_status not in ('Created', 'Assigned', 'R2D'):
                return error_response(
                    error="Failed",
                    status_code=400,
                    details=f"Non-ops cannot be marked for trip {trip_id}. Trip must be in 'Created' state, currently '{trip_status}'."
                )
            
            # 5. Fetch previous and next stops
            prev_stop_sql = text("""
                SELECT loc
                FROM {schema}.trip_track
                WHERE trip_id = :trip_id 
                  AND sequence_order = :prev_sequence 
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))

            prev_stop_result = connection.execute(
                prev_stop_sql, 
                {'trip_id': trip_id, 'prev_sequence': sequence_order - 1}
            ).fetchone()
            
            next_stop_sql = text("""
                SELECT loc
                FROM {schema}.trip_track
                WHERE trip_id = :trip_id 
                  AND sequence_order = :next_sequence 
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))

            next_stop_result = connection.execute(
                next_stop_sql, 
                {'trip_id': trip_id, 'next_sequence': sequence_order + 1}
            ).fetchone()
            
            # 6. Calculate distance adjustments only if both prev and next stops exist
            updated_distance = None
            
            if prev_stop_result and next_stop_result:
                prev_stop = prev_stop_result[0]
                next_stop = next_stop_result[0]
                
                # Fetch distance from prev to nonops stop
                prev_nonops_distance_sql = text("""
                    SELECT CAST(distance_google AS NUMERIC)
                    FROM {schema}.distance_matrix
                    WHERE from_loc = :prev_stop AND to_loc = :stop_code
                """.format(schema=HYPERDRIVE_SCHEMA))

                prev_nonops_result = connection.execute(
                    prev_nonops_distance_sql, 
                    {'prev_stop': prev_stop, 'stop_code': stop_code}
                ).fetchone()
                
                # Fetch distance from nonops stop to next
                next_nonops_distance_sql = text("""
                    SELECT CAST(distance_google AS NUMERIC)
                    FROM {schema}.distance_matrix
                    WHERE from_loc = :stop_code AND to_loc = :next_stop
                """.format(schema=HYPERDRIVE_SCHEMA))

                next_nonops_result = connection.execute(
                    next_nonops_distance_sql, 
                    {'stop_code': stop_code, 'next_stop': next_stop}
                ).fetchone()
                
                # Fetch distance from prev to next (direct)
                prev_next_distance_sql = text("""
                    SELECT CAST(distance_google AS NUMERIC)
                    FROM {schema}.distance_matrix
                    WHERE from_loc = :prev_stop AND to_loc = :next_stop
                """.format(schema=HYPERDRIVE_SCHEMA))

                prev_next_result = connection.execute(
                    prev_next_distance_sql, 
                    {'prev_stop': prev_stop, 'next_stop': next_stop}
                ).fetchone()
                
                # Get current trip distance
                trip_distance_sql = text("""
                    SELECT CAST(COALESCE(nonops_rev_km, actual_km, 0) AS NUMERIC) as trip_distance
                    FROM {schema}.trip
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))

                trip_distance_result = connection.execute(
                    trip_distance_sql, 
                    {'trip_id': trip_id}
                ).fetchone()
                
                # Validate all distances are available
                if not prev_nonops_result or not next_nonops_result or not prev_next_result or not trip_distance_result:
                    logger.warning(
                        f"Missing distance data for trip {trip_id}, store {stop_code}. "
                        "Skipping distance calculation."
                    )
                else:
                    # Convert to Decimal for consistent arithmetic
                    prev_nonops_distance = Decimal(str(prev_nonops_result[0] or 0))
                    next_nonops_distance = Decimal(str(next_nonops_result[0] or 0))
                    prev_next_distance = Decimal(str(prev_next_result[0] or 0))
                    trip_distance = Decimal(str(trip_distance_result[0] or 0))
                    
                    # Calculate new distance: remove detour, add direct route
                    if is_active:
                        updated_distance = trip_distance + (prev_nonops_distance + next_nonops_distance) - prev_next_distance
                    else:
                        updated_distance = trip_distance - (prev_nonops_distance + next_nonops_distance) + prev_next_distance
                    
                    logger.info(
                        f"Distance calculation for trip {trip_id}: "
                        f"original={trip_distance}, "
                        f"prev_to_nonops={prev_nonops_distance}, "
                        f"nonops_to_next={next_nonops_distance}, "
                        f"prev_to_next={prev_next_distance}, "
                        f"updated={updated_distance}"
                    )
                
                # Update trip distance if calculated
                if updated_distance is not None:
                    update_trip_sql = text("""
                        UPDATE {schema}.trip
                        SET
                            nonops_rev_km = :updated_distance,
                            updated_by = :user_id
                        WHERE trip_id = :trip_id 
                    """.format(schema=HYPERDRIVE_SCHEMA))

                    connection.execute(update_trip_sql, {
                        'updated_distance': float(updated_distance),  # Convert back to float for DB
                        'trip_id': trip_id,
                        'user_id': user_id
                    })
                    
                    logger.info(f"Successfully updated nonops_rev_km to {updated_distance} for trip {trip_id}")
            else:
                logger.info(
                    f"Skipping distance calculation for trip {trip_id} - "
                    f"prev_stop={'found' if prev_stop_result else 'missing'}, "
                    f"next_stop={'found' if next_stop_result else 'missing'}"
                )

            # 7. Update trip track with non-ops information
            update_track_sql = text("""
                UPDATE {schema}.trip_track
                SET
                    is_active = :is_active,
                    nonops_reason = :reason,
                    nonops_details = :details,
                    updated_by = :user_id,
                    updated_at = NOW()
                WHERE trip_id = :trip_id 
                  AND loc = :stop_code 
                  AND sequence_order = :sequence_order
            """.format(schema=HYPERDRIVE_SCHEMA))

            track_params = {
                'trip_id': trip_id,
                'stop_code': stop_code,
                'sequence_order': sequence_order,
                'reason': reason,
                'details': details,
                'is_active': is_active,
                'user_id': user_id
            }

            result = connection.execute(update_track_sql, track_params)

            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"No matching active trip track found for trip {trip_id}, store {stop_code}, sequence {sequence_order}."
                )

            logger.info(
                f"Successfully marked non-ops for trip {trip_id}, store {stop_code}, "
                f"sequence {sequence_order} by user {user_id}"
            )

            response_result = {
                "tripId": trip_id,
                "stopCode": stop_code,
                "sequenceOrder": sequence_order,
                "reason": reason,
                "details": details,
                "isActive": is_active,
                "updatedBy": user_id
            }
            
            # Add distance info if calculated
            if updated_distance is not None:
                response_result["updatedDistance"] = float(updated_distance)

            return to_proxy_response({
                "statusCode": 200,
                "msg": "Success",
                "result": response_result
            })

    except Exception as e:
        logger.error(f"Error marking non-ops route for trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to mark non-ops route: {str(e)}"
        )


#@require_scope_for_any_location(TRIP_WRITE)
def assign_vehicle(event, token_data=None, _allowed_locations=None):
    """
    Assigns vehicle_id and a corresponding rate_id to a trip.
    """
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        vehicle_id = payload.get('vehicleId')
        contract_id = payload.get('contractId')
        vendor_id = payload.get('vendorId')

        # Validate required fields
        if trip_id is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: tripId"
            )
        
        if vehicle_id is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: vehicleId"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        active_statuses = ('R2D', 'InTransit', 'Assigned')

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed",
                    status_code=403,
                    details="Forbidden: You do not have permission to modify this trip."
                )

            # 1. Check if the vehicle exists and is available
            available_check_sql = text("""
                SELECT 1
                FROM {schema}.fleet_mast fm
                WHERE fm.is_active IS TRUE
                  AND fm.fleet_id = :vehicle_id
                  AND NOT EXISTS (
                    SELECT 1
                    FROM {schema}.trip t
                    WHERE t.vehicle_id = fm.fleet_id
                      AND t.is_active IS TRUE
                      AND t.trip_status IN :active_statuses
                      AND t.trip_id != :trip_id
                  )
            """.format(schema=HYPERDRIVE_SCHEMA))

            available_params = {
                'vehicle_id': vehicle_id,
                'trip_id': trip_id,
                'active_statuses': active_statuses
            }
            available_df = pd.read_sql(available_check_sql, con=connection, params=available_params)
            
            if available_df.empty:
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"Vehicle {vehicle_id} is not available or is currently assigned to an active trip."
                )

            # 2. Check if the trip exists and is in a valid state for assignment
            trip_status_check_sql = text("""
                SELECT trip_status, vehicle_id
                FROM {schema}.trip
                WHERE trip_id = :trip_id
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            trip_df = pd.read_sql(trip_status_check_sql, con=connection, params={'trip_id': trip_id})
            
            if trip_df.empty:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Active trip not found with ID: {trip_id}"
                )
            
            current_status = trip_df.iloc[0]['trip_status']
            current_vehicle_id = trip_df.iloc[0]['vehicle_id']
            
            # Validate trip status
            valid_statuses = ['Created', 'Assigned']
            if current_status not in valid_statuses:
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"Trip is in '{current_status}' state. Vehicle can only be assigned to trips in 'Created' or 'Assigned' state."
                )
            
            # Check if already assigned to the same vehicle
            if current_vehicle_id == vehicle_id:
                logger.info(f"Trip {trip_id} is already assigned to vehicle {vehicle_id}")
                return to_proxy_response({
                    "statusCode": 200,
                    "msg": "Success",
                    "result": {
                        "tripId": trip_id,
                        "vehicleId": vehicle_id,
                        "message": "Trip already assigned to this vehicle"
                    }
                })
                
            # Fetch route_id
            
            route_id_sql = text("""
            SELECT
                route_id
            FROM
                {schema}.trip
            WHERE trip_id = :trip_id
            """.format(schema=HYPERDRIVE_SCHEMA))

            route_df = pd.read_sql(route_id_sql, con=connection, params={'trip_id': trip_id})
            route_id = int(route_df.iloc[0]['route_id'])

            # 3. Fetch the rate_id
            rate_id_check_sql = text("""
                SELECT 
                    rtm.rate_id
                FROM
                    {schema}.trip ft
                    JOIN {schema}.route_mast rm ON rm.route_id = ft.route_id
                    LEFT JOIN {schema}.contract_mast cm ON rm.contract_id = cm.contract_id
                    LEFT JOIN {schema}.fleet_mast fm ON fm.vendor_id = cm.vendor_id
                    LEFT JOIN {schema}.rate_mast rtm ON cm.contract_id = rtm.contract_id
                    AND fm.payload_wt BETWEEN rtm.payload_capacity_min AND rtm.payload_capacity_max
                    AND CURRENT_DATE BETWEEN rtm.effective_from AND rtm.effective_to
                WHERE
                    fm.fleet_id = :vehicle_id
                    AND ft.trip_id = :trip_id
                    AND rm.freight_method <> 'MGPKM'
                UNION ALL
                SELECT rate_id 
                FROM 
                    {schema}.rate_mast 
                WHERE (pri_fleet_id = :vehicle_id OR sec_fleet_id = :vehicle_id)
                AND CURRENT_DATE BETWEEN effective_from AND effective_to;
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            # rate_id_check_sql = text("""
            # SELECT
            #     rtm.rate_id
            # FROM
            #     {schema}.trip t
            #     LEFT JOIN {schema}.contract_mast cm ON cm.contract_id = t.contract_id
            #     LEFT JOIN  {schema}.route_mast rm ON rm.route_id = t.route_id
            #     LEFT JOIN {schema}.fleet_mast fm ON fm.fleet_id = t.vehicle_id
            #     LEFT JOIN {schema}.rate_mast rtm ON rtm.rate_id = t.rate_id
            # WHERE
            #     trip_id = :trip_id
            #     AND t.route_id = :route_id
            #     -- AND t.contract_id = :contract_id
            #     -- AND t.vehicle_id = :vehicle_id
            #     -- AND ((rtm.trip_rate_route_id = t.route_id)
            #     -- OR (fm.payload_wt BETWEEN rtm.payload_capacity_min AND rtm.payload_capacity_max))
            # AND rtm.is_active = 'TRUE'
            # """.format(schema=HYPERDRIVE_SCHEMA))

            rate_id_check_params = {
                'vehicle_id': vehicle_id,
                'trip_id': trip_id,
                'route_id': route_id,
                'contract_id': contract_id
            }
            print("🐍 File: hyperdrive_trips/get_trips.py | Line: 993 | assign_vehicle ~ rate_id_check_params",rate_id_check_params)

            rate_df = pd.read_sql(rate_id_check_sql, con=connection, params=rate_id_check_params)
            
            if rate_df.empty or pd.isna(rate_df.iloc[0]['rate_id']):
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"No valid rate configuration found for vehicle {vehicle_id} and trip {trip_id}. Please verify contract and rate master data."
                )
            
            rate_id = int(rate_df.iloc[0]['rate_id'])

            # 4. Update the trip record
            update_sql = text("""
                UPDATE {schema}.trip
                SET 
                    vehicle_id = :vehicle_id,
                    trip_status = 'Assigned',
                    rate_id = :rate_id,
                    vendor_id = :vendor_id,
                    contract_id = :contract_id,
                    updated_by = :user_id,
                    updated_at = NOW()
                WHERE trip_id = :trip_id
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            update_params = {
                'trip_id': trip_id,
                'vehicle_id': vehicle_id,
                'rate_id': rate_id,
                'vendor_id': vendor_id,
                'contract_id': contract_id,
                'user_id': user_id
            }
            
            result = connection.execute(update_sql, update_params)
            
            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=500,
                    details=f"Failed to update trip {trip_id}. Trip may have been modified by another process."
                )

            logger.info(
                f"Successfully assigned vehicle {vehicle_id} (rate_id: {rate_id}) to trip {trip_id} by user {user_id}"
            )

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "vehicleId": vehicle_id,
                "rateId": rate_id,
                "tripStatus": "Assigned",
                "updatedBy": user_id
            }
        })

    except Exception as e:
        logger.error(f"Error assigning vehicle to trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to assign vehicle: {str(e)}"
        )


@require_scope_for_any_location(TRIP_WRITE)
def mark_non_ops_trip(event, token_data=None, _allowed_locations=None):
    """
    Marks a trip as non-operational (inactive) or reactivates it (active).
    When isActive=False: Sets trip to NonOps status
    When isActive=True: Reactivates trip to its previous operational status
    """
    trip_id = None  # Initialize for error handling
    
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        is_active = payload.get('isActive')

        # Validate required fields
        if trip_id is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: tripId"
            )
        
        if is_active is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: isActive"
            )
        
        # Validate is_active is boolean
        if not isinstance(is_active, bool):
            return error_response(
                error="Failed",
                status_code=400,
                details="isActive must be a boolean value"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed",
                    status_code=403,
                    details="Forbidden: You do not have permission to modify this trip."
                )

            # Check current trip status
            trip_status_check_sql = text("""
                SELECT trip_status, is_active, is_nonops
                FROM {schema}.trip
                WHERE trip_id = :trip_id
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            trip_status_df = pd.read_sql(
                trip_status_check_sql, 
                con=connection, 
                params={'trip_id': trip_id}
            )
            
            if trip_status_df.empty:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Trip with ID {trip_id} not found."
                )
            
            current_status = trip_status_df.iloc[0]['trip_status']
            current_is_active = trip_status_df.iloc[0]['is_active']
            current_is_nonops = trip_status_df.iloc[0]['is_nonops']
            
            # Validate trip can be modified
            if current_status == 'Ended':
                return error_response(
                    error="Failed",
                    status_code=409,
                    details="Trip has already ended. Cannot modify status."
                )
            
            # Check if already in desired state
            if current_is_active == is_active:
                # Check if status matches too
                if (not is_active and current_status == 'NonOps') or (is_active and current_status != 'NonOps'):
                    logger.info(f"Trip {trip_id} is already in requested state: is_active={is_active}")
                    return to_proxy_response({
                        "statusCode": 200,
                        "msg": "Success",
                        "result": {
                            "tripId": trip_id,
                            "isActive": is_active,
                            "tripStatus": current_status,
                            "message": "Trip already in requested state"
                        }
                    })

            # Determine action based on is_active
            if is_active:
                # Reactivating trip - restore to previous operational status
                # Default to 'Created' if we can't determine previous status
                new_status = 'Created'  # Safe default for reactivation
                
                # If trip has vehicle assigned, it should go back to 'Assigned'
                vehicle_check_sql = text("""
                    SELECT vehicle_id
                    FROM {schema}.trip
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                vehicle_result = connection.execute(vehicle_check_sql, {'trip_id': trip_id}).fetchone()
                if vehicle_result and vehicle_result[0]:
                    new_status = 'Assigned'
                
                update_sql = text("""
                    UPDATE {schema}.trip
                    SET 
                        is_active = TRUE,
                        trip_status = :new_status,
                        is_nonops = FALSE,
                        updated_by = :user_id,
                        updated_at = NOW()
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                params = {
                    'trip_id': trip_id,
                    'new_status': new_status,
                    'user_id': user_id
                }
                
                action_msg = f"reactivated with status '{new_status}'"
                
            else:
                # Marking as non-ops (inactive)
                update_sql = text("""
                    UPDATE {schema}.trip
                    SET 
                        is_active = FALSE,
                        trip_status = 'NonOps',
                        is_nonops = TRUE,
                        updated_by = :user_id,
                        updated_at = NOW()
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                params = {
                    'trip_id': trip_id,
                    'user_id': user_id
                }
                
                new_status = 'NonOps'
                action_msg = "marked as non-ops"

            result = connection.execute(update_sql, params)
            
            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=500,
                    details=f"Failed to update trip {trip_id}. Trip may have been modified."
                )

            logger.info(
                f"Successfully {action_msg} trip {trip_id} (is_active={is_active}) by user {user_id}"
            )
        
        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "isActive": is_active,
                "tripStatus": new_status,
                "updatedBy": user_id,
                "action": "reactivated" if is_active else "marked_non_ops"
            }
        })

    except Exception as e:
        logger.error(f"Error updating trip status for trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to update trip status: {str(e)}"
        )


@require_scope([TRIP_VIEW])
def get_route_details(event, token_data):
    """
    Retrieves the details of a route in a specific, formatted response.
    """
    route_id = None  # Initialize for error handling
    
    try:
        # Extract query parameters from different gateway formats
        query_params = event.get('queryStringParameters') or event.get('params', {}).get('querystring') or {}
        route_id_param = query_params.get('routeId')

        # Validate required parameter
        if not route_id_param:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required parameter: routeId"
            )

        # Validate and parse route_id
        try:
            route_id = int(route_id_param)
            if route_id <= 0:
                return error_response(
                    error="Failed",
                    status_code=400,
                    details="routeId must be a positive integer"
                )
        except (ValueError, TypeError):
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Invalid routeId format: {route_id_param}. Must be a valid integer."
            )

        logger.info(f"Fetching route details for route_id: {route_id}")

        # Query route details
        base_sql = text("""
            SELECT
                rm.route_id,
                rm.route_name,
                l.dc_city,
                rm.source_loc,
                rm.est_km,
                rm.toll_cost,
                COALESCE(rm.frequency, 'ONCE') AS frequency,
                rm.effective_from,
                rm.effective_to,
                rm.is_active
            FROM
                {schema}.route_mast rm
            LEFT JOIN master.loc l ON rm.source_loc = l.loc
            WHERE
                rm.route_id = :route_id
        """.format(schema=HYPERDRIVE_SCHEMA))

        params = {'route_id': route_id}

        with postgres_c.connect() as connection:
            route_details_df = pd.read_sql(base_sql, con=connection, params=params)

        # Check if route exists
        if route_details_df.empty:
            logger.warning(f"No route found for route_id: {route_id}")
            return error_response(
                error="Failed",
                status_code=404,
                details=f"Route not found with ID: {route_id}"
            )
        route_details_df['frequency'] = route_details_df['frequency'].apply(literal_eval)
        # Get the route record
        route_record = route_details_df.iloc[0]
        
        # Check if route is active (optional warning, but still return data)
        if not route_record.get('is_active', True):
            logger.info(f"Route {route_id} is inactive but details are being returned")

        # Format dates consistently
        date_columns = ['effective_from', 'effective_to']
        for col in date_columns:
            if col in route_details_df.columns:
                route_details_df[col] = (
                    pd.to_datetime(route_details_df[col], errors='coerce')
                    .dt.strftime('%Y-%m-%d')
                    .where(pd.notna(route_details_df[col]), None)  # Use None instead of empty string
                )

        # Convert to dictionary and clean up
        response_data = route_details_df.to_dict("records")[0]
        
        # Remove internal fields from response if desired
        response_data.pop('is_active', None)  # Remove if you don't want to expose this
        
        # Convert snake_case to camelCase for API response consistency
        camel_case_result = {snack_to_camel_case(k): v for k, v in response_data.items()}

        logger.info(f"Successfully retrieved details for route_id: {route_id}")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": camel_case_result
        })

    except Exception as e:
        logger.error(f"Error retrieving route details for route_id {route_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to retrieve route details: {str(e)}"
        )


@require_scope([TRIP_VIEW])
def get_rate_details(event, token_data):
    """
    Retrieves the details of a rate in a specific, formatted response.
    Optimized for performance and includes robust input validation.
    """
    rate_id = None  # Initialize for use in error logging

    try:
        # --- 1. Input Extraction & Validation ---
        query_params = event.get('queryStringParameters') or event.get('params', {}).get('querystring') or {}
        rate_id_param = query_params.get('rateId')

        if not rate_id_param:
            return error_response(
                error="Failed", status_code=400, details="Missing required parameter: rateId"
            )

        try:
            # Validate and parse route_id
            rate_id = int(rate_id_param)
            if rate_id <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return _error_response(
                error="Failed",
                status_code=400,
                details=f"Invalid rateId format: {rate_id_param}. Must be a positive integer."
            )

        logger.info(f"Fetching rate details for rate_id: {rate_id}")

        # --- 2. Database Query (Direct SQLAlchemy Execution) ---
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
            r.waiting_charge_per_hour,
            r.payload_capacity_min,
            r.payload_capacity_max,
            cm.contract_id,
            cm.freight_method
        FROM
            {HYPERDRIVE_SCHEMA}.rate_mast r
        LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON r.contract_id=cm.contract_id
        WHERE
            r.rate_id = :rate_id
        """)

        params = {'rate_id': rate_id}
        rate_data = None

        with postgres_c.connect() as connection:
            # Fetch a single row directly (lighter than Pandas)
            rate_details_df = pd.read_sql(base_sql, con=connection, params=params)

        # --- 3. Post-Processing & Response ---
        if rate_details_df.empty:
            logger.warning(f"No rate found for rate_id: {rate_id}")
            return error_response(
                error="Failed", status_code=404, details=f"Rate not found with ID: {rate_id}"
            )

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

        camel_case_result = {snack_to_camel_case(k): v for k, v in response_data.items()}

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": camel_case_result
        }
        return to_proxy_response(res)

    except Exception as e:
        # Use exc_info=True for logging the stack trace
        logger.error(f"Error retrieving rate details for rate_id {rate_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"An unexpected error occurred: {str(e)}"
        )


@require_scope([TRIP_VIEW])
def get_trip_vehicle_details(event, token_data):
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
            return error_response(error="Failed", status_code=404, details=f"No vehicle found for trip_id: {trip_id}")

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

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving vehicle details for trip_id {trip_id}: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")

@require_scope([TRIP_VIEW])
def trip_progress_details(event, token_data):
    """
    Retrieves the in-transit details of a trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id = int(query_params.get('tripId'))

        print("inside tripProgressDetails funciton.........")

        # Dynamic SQL query using trip_id
        # Remove COALESCE before going to Prod
        trip_progress_sql = text(f"""
        WITH trip_progress AS (
            SELECT
                tt.trip_id,
                COUNT(DISTINCT CASE WHEN tt.is_active IS TRUE THEN tt.loc END) AS total_planned_stops,
                COUNT(DISTINCT CASE
                    WHEN (tt.loc_arr_act IS NOT NULL) AND tt.is_active IS TRUE
                    THEN tt.loc
                END) AS completed_stops
            FROM
                {HYPERDRIVE_SCHEMA}.trip_track tt
            WHERE
                loc_type <> 'source'
                AND tt.trip_id = :trip_id
            GROUP BY
                tt.trip_id
        )
        SELECT
            t.trip_id,
            t.route_id,
            COALESCE(t.rate_id, 300575) as rate_id,
            t.trip_status,
            COALESCE(t.vehicle_id, 10526) as vehicle_id,  -- Remove COALESCE before going to Prod
            COALESCE(supp.sup_name, 'Balaji Transport') as vendor_name,
            COALESCE(cm.contract_id, 21698) as contract_id,
            COALESCE(cm.contract_name, 'Test contract1') as contract_name,
            COALESCE(cm.freight_method, 'MGPKM') as freight_method,
            ru.source_loc AS source_loc_code,
            sl.loc_name AS source_loc_name,
            ru.sink_dest AS sink_loc_code,
            dl.loc_name AS sink_loc_name,
            ---Calculate percentage from the CTE
            COALESCE((tp.completed_stops::NUMERIC / NULLIF(tp.total_planned_stops, 0)::NUMERIC * 100)::INT, 0) AS progress_percentage,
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
                    'isActive', tt_sub.is_active,
                    'lockOpen',tt_sub.pl_open
                ) ORDER BY tt_sub.sequence_order)
                FROM
                    {HYPERDRIVE_SCHEMA}.trip_track tt_sub
                INNER JOIN
                    master.loc loc_detail ON tt_sub.loc = loc_detail.loc
                WHERE
                    tt_sub.trip_id = t.trip_id
            )::TEXT AS stops
        FROM
            {HYPERDRIVE_SCHEMA}.trip t
        LEFT JOIN
            {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
        LEFT JOIN
            master.loc sl ON ru.source_loc = sl.loc
        LEFT JOIN
            master.loc dl ON ru.sink_dest = dl.loc
        LEFT JOIN
            {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
        LEFT JOIN 
            {HYPERDRIVE_SCHEMA}.contract_mast cm ON t.contract_id = cm.contract_id
        LEFT JOIN
            master.supplier supp ON cm.vendor_id = supp.supplier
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
            return error_response(error="Failed", status_code=404, details=f"Trip with ID {trip_id} not found")

        logger.info(f"Successfully retrieved details for trip_id: {trip_id}")

        # Handle JSON serialization for the stops_details column
        trip_progress_df['stops'] = trip_progress_df['stops'].apply(lambda x: json.loads(x) if x else [])

        trip_progress_df.columns = [snack_to_camel_case(col) for col in trip_progress_df.columns]

        response_data = trip_progress_df.to_dict("records")[0]

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }
        return to_proxy_response(res)

    except ValueError:
        logger.error(f"Invalid tripId parameter: {query_params.get('tripId')}")
        return error_response(error="Failed", status_code=400, details="tripId must be a valid integer")
    except Exception as e:
        logger.error(f"Error retrieving trip progress details for trip_id {trip_id}: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")
    

#@require_scope_for_any_location(TRIP_WRITE)
def propose_updated_distance(event, token_data=None, _allowed_locations=None):
    """
    Commits and returns an updated distance for a trip.
    The function is now secure, atomic, and logically correct.
    """
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        updated_km = payload.get('updatedKm')
        reason = payload.get('reason')

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # 1. Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed",
                    details="Forbidden: You do not have permission to modify this trip.",
                    status_code=403
                )
            # 2. Perform SELECT to get the current trip details
            trip_km_sql = text(f"""
            SELECT
                COALESCE(t.actual_km,0) AS actual_km
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            WHERE
                t.trip_id = :trip_id AND t.is_active IS TRUE AND t.trip_status = 'Ended'
            """)

            trip_km_df = pd.read_sql(trip_km_sql, con=connection, params={'trip_id': trip_id})

            if trip_km_df.empty:
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found or not in 'Ended' status.", status_code=404)
            
            actual_km = trip_km_df.iloc[0]['actual_km']

            # 3. Determine the approval status based on the business logic
            if abs(updated_km - actual_km) < 100:
                approval_status = 'Approved'
                response_status = 'Approved'
            else:
                approval_status = 'Pending'
                response_status = 'Pending Approval' # Changed for consistent response

                proposed_cost_cal_sql = text(f"""
                SELECT
                    CASE
                        WHEN cm.freight_method = 'FR' THEN rtm.trip_rate + rm.toll_cost
                        WHEN cm.freight_method = 'PKM' THEN (tp.nonops_rev_km * rtm.per_km_rate) + rm.toll_cost
                        ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * tp.nonops_rev_km) + rm.toll_cost
                    END::FLOAT AS proposed_total_cost
                FROM
                    {HYPERDRIVE_SCHEMA}.trip tp
                    LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                    LEFT JOIN hyperdrive_dev.rate_mast rtm ON rtm.rate_id = tp.rate_id
                    LEFT JOIN hyperdrive_dev.contract_mast cm ON cm.contract_id = rtm.contract_id
                WHERE
                    AND tp.trip_id = :trip_id
                """)

                # 3. FETCH the proposed cost
                cost_result = pd.read_sql(proposed_cost_cal_sql, con=connection, params={'trip_id': trip_id})
                print("🐍 File: hyperdrive_trips/get_trips.py | Line: 1681 | propose_updated_distance ~ cost_result",cost_result)
                proposed_total_cost = cost_result.iloc[0]['proposed_total_cost']

                approval_svc = ApprovalService(connection, user_id)
                approval_payload = {"final_km": updated_km, "manual_rev_km_reason": reason, "final_cost":proposed_total_cost}
                approval_svc.raise_approval(
                    entity_type="trip",
                    entity_id=trip_id,
                    action_type="update",
                    payload_json=approval_payload,
                    approver_id=None
                ) 
            # 4. FIX: Use a single, clean UPDATE query
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET manual_rev_km = :updated_km,
                manual_rev_km_reason = :reason,
                manual_rev_km_approval = :approval_status,
                manual_rev_cost = :cost,
                updated_by = :user_id
            WHERE trip_id = :trip_id
            """)

            update_params = {
                'trip_id': trip_id,
                'updated_km': updated_km,
                'reason': reason,
                'approval_status': approval_status, # Use the correct ENUM value
                'user_id': user_id,
                'cost': proposed_total_cost
            }
            print("5555")
            
            result = connection.execute(update_sql, update_params)
            
            if result.rowcount == 0:
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found.", status_code=404)

        logger.info(f"Proposed updated distance {updated_km} km for trip ID {trip_id}, status: {response_status}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "updatedKm": updated_km,
                "status": response_status
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error proposing updated distance for trip: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")


#@require_scope_for_any_location(TRIP_WRITE)
def update_trip_track(event, token_data=None, _allowed_locations=None):
    """
    Marks trip status at a specific stop in a secure and robust manner.
    """
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        loc = payload.get('storeId')
        status = payload.get('status')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # Authorization check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    details="Forbidden: You do not have permission to modify this trip.",
                    status_code=403,
                    error="Failed"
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
                return error_response(error="Failed", details=f"Active trip track not found for trip {trip_id}, store {loc}", status_code=404)

            existing_arrival, existing_departure, seq_order = current_record

            # --- DISPATCH BEFORE ARRIVAL CHECK ---
            if status == 'dispatched' and not existing_arrival:
                return error_response(error="Failed", details="Cannot dispatch - arrival must be recorded first.", status_code=400)

            # --- NEW CHECK: PREVENT REPEATED ARRIVALS ---
            if status == 'arrived' and existing_arrival is not None:
                return error_response(error="Failed", details="Arrival for this location has already been recorded.", status_code=409)

            # --- NEW CHECK: PREVENT REPEATED DISPATCH ---
            if status == 'dispatched' and existing_departure is not None:
                return error_response(error="Failed", details="Dispatch for this location has already been recorded.", status_code=409)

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
                    return error_response(error="Failed", details=f"Cannot update. Previous stops must be completed first.", status_code=400)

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
                return error_response(error="Failed", details="Failed to update trip status. Trip is already marked Arrived or Dispatched", status_code=500)

            logger.info(f"Updated trip status to '{status}' for trip {trip_id}, store {loc}, sequence {seq_order}")

            res =  {
                "statusCode": 200,
                "msg": "Success",
                "result": {"tripId": trip_id, "storeId": loc, "status": status, "sequenceOrder": seq_order}
            }
            return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=str(e))

#@require_scope_for_any_location(TRIP_WRITE)
def update_trip_status(event, token_data):
    """
    Updates the status of a trip in a secure manner.
    """
    try:
        payload = get_payload(event)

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
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found.", status_code=404)

        logger.info(f"Updated trip ID {trip_id} to status '{status}'")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "tripStatus": status
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")


@require_scope_for_any_location(TRIP_WRITE)
def end_trip(payload, token_data=None, _allowed_locations=None):
    """
    Updates the status of a trip to 'Ended' and calculates trip cost
    within a single, atomic database transaction.
    """
    try:
        trip_id = payload.get('trip_id')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'
        status = 'Ended'
        delay_reason = payload.get('delay_reason', None)

        with postgres_c.begin() as connection:
            # --- 1. CALL THE NEW AUTH UTILITY ---
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response("Forbidden: You do not have permission to modify this trip.", 403)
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
                return error_response(
                    "Cannot end trip", 
                    409,  # 409 Conflict is appropriate for a state mismatch
                    details=f"{incomplete_count} stops are still pending and must be completed"
                )
            # --- End of check ---

            # 1. UPDATE the trip status
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET trip_status = :status,
            updated_by = :user_id,
            delay_reason = :delay_reason
            WHERE trip_id = :trip_id
            AND is_active IS TRUE
            """)

            params_update = {
                'trip_id': trip_id,
                'status': status,
                'user_id': user_id,
                'delay_reason': delay_reason
            }

            result = connection.execute(update_sql, params_update)

            if result.rowcount == 0:
                return error_response(f"Trip with ID {trip_id} not found or already processed.", 404)

            # # 2. CALCULATE the cost
            # cost_cal_sql = text("""
            # SELECT
            #     tp.trip_id,
            #     tp.nonops_rev_km AS total_distance,
            #     CASE
            #         WHEN cm.freight_method = 'FR' THEN rtm.trip_rate + rm.toll_cost
            #         WHEN cm.freight_method = 'PKM' THEN (tp.nonops_rev_km * rtm.per_km_rate) + rm.toll_cost
            #         ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * tp.nonops_rev_km) + rm.toll_cost
            #     END::FLOAT AS total_cost
            # FROM
            #     {HYPERDRIVE_SCHEMA}.trip tp
            #     LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
            #     LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = rm.contract_id
            #     LEFT JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON rtm.rate_id = tp.rate_id
            # WHERE
            #     tp.trip_status = 'Ended'
            #     AND tp.trip_id = :trip_id
            # """)

            # params_calc = {'trip_id': trip_id}

            # # 3. FETCH the calculated cost
            # cost_result = connection.execute(cost_cal_sql, params_calc).fetchone()

            # if not cost_result:
            #     # This should not happen if the update succeeded, but it's a good safeguard
            #     return _error_response("Failed to calculate cost after ending trip.", 500)

            # # Convert the SQLAlchemy Row to a dictionary
            # cost_details = dict(cost_result._mapping)

        # logger.info(f"Updated trip ID {trip_id} to status '{status}' and calculated cost.")

        # 4. Format the response with camelCase keys
        # cost_result = {snack_to_camel_case(key): value for key, value in cost_details.items()}
        result = {"tripId": trip_id,"tripStatus": status}

        return success_response(msg="Success", result=result)
        # return {
        #     "statusCode": 200,
        #     "msg": "Success",
        #     "result": {
        #         "tripId": trip_id,
        #         "tripStatus": status,
        #         # "tripCostDetails": cost_result
        #     }
        # }

    except Exception as e:
        logger.error(f"Error ending trip: {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")

@require_scope_for_any_location(TRIP_VIEW)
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

#@require_scope_for_any_location(TRIP_VIEW)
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
                return error_response(error="Failed", details="Forbidden: You do not have permission to access this location.", status_code=403)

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

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": result_data
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error checking location shipment for trip_id {trip_id}: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")

@require_scope([TRIP_VIEW])
def fms_vendor_list(event: dict, token_data: dict | None = None, _allowed_locations: list | None = None) -> dict:
    """
    Retrieve all active FMS vendor details from master.supplier.

    Returns:
        Proxy response dict (uses to_proxy_response / error_response helpers).
    """
    try:
        sql = text(
            """
            SELECT
                supplier AS vendor_id,
                sup_name AS vendor_name,
                sup_status AS vendor_status,
                pan_number AS vendor_pan_number,
                gstin AS vendor_gstin
            FROM master.supplier
            WHERE is_fms_vendor IS TRUE
            """
        )

        logger.info("Executing FMS vendor query")

        with postgres_c.begin() as connection:
            fms_vendor_df = pd.read_sql(sql, con=connection)

        if fms_vendor_df.empty:
            logger.info("No FMS vendors found.")
            return error_response("Failed", 404, details="No FMS vendors found.")

        # Convert column names to camelCase and serialize
        fms_vendor_df.columns = [snack_to_camel_case(col) for col in fms_vendor_df.columns]
        response_data = fms_vendor_df.to_dict("records")

        logger.info("Successfully retrieved %d FMS vendors", len(response_data))

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": response_data,
        })

    except Exception as exc:
        logger.exception("Error retrieving FMS vendor details")
        return error_response("Failed", 500, details=str(exc))


@require_scope([TRIP_VIEW])
def contracts(event, token_data=None):
    """
    Retrieves all active contracts for a given vendor.
    """
    try:
        # 1. Extract query params correctly
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        vendor_id_str = query_params.get("vendorId")

        # 2. Validate integer conversion ---
        if not vendor_id_str:
            return error_response("Failed", 400, details=f"Missing required parameter: vendorId")

        try:
            vendor_id = int(vendor_id_str)
        except ValueError:
            logger.warning(f"Invalid vendorId provided: {vendor_id_str}")
            return error_response("Failed", 400, details=f"Invalid vendorId: '{vendor_id_str}'. Must be a valid number.")

        # 3. Secure, parameterized query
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
            return error_response("Failed", 404, details=f"No active contracts found")

        # 5. Convert column names
        contracts_df.columns = [snack_to_camel_case(col) for col in contracts_df.columns]

        # 6. Clean data for JSON serialization
        contract_records = contracts_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(contract_records)} contracts")

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": contract_records
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving contracts: {str(e)}", exc_info=True)
        return error_response("Failed", 500, details=str(e))