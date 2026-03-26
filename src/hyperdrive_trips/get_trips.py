import json 
from datetime import datetime, timezone, timedelta
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
import math
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, DRIVER_VIEW, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip, require_scope_or_location
from ast import literal_eval
from modules.approval.service import ApprovalService

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def safe_parse_frequency(value):
    """
    Ensures the output is always a list. 
    Parses JSON strings/literals or wraps single strings in a list.
    """
    if value is None:
        return []
    
    # If it's already a list (unlikely from SQL, but good for safety)
    if isinstance(value, list):
        return value

    if isinstance(value, str):
        try:
            # Try parsing if it looks like a list structure
            if value.startswith('['):
                parsed = json.loads(value.replace("'", '"')) # Ensure double quotes for JSON
                return parsed if isinstance(parsed, list) else [parsed]
            
            # Fallback for Python literals like "['Mon', 'Tue']"
            parsed = literal_eval(value)
            return parsed if isinstance(parsed, list) else [parsed]
        except (ValueError, SyntaxError, json.JSONDecodeError):
            # If it's just a plain string like "ONCE", return ["ONCE"]
            return [value]
            
    # For any other data type (int, float), wrap it in a list
    return [value]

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

@require_scope_or_location([TRIP_VIEW], "handle_get_created_trips")
def handle_get_created_trips(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves trips with dynamic filtering, using the user's claims for authorization.
    All error responses are standardized and SQL injection is prevented.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        # Authorization check and parameter validation
        page = int(query_params.get('page', 1))
        page_size = int(query_params.get('pageSize', 20))
        order = query_params.get('sortOrder', 'DESC')
        print("🐍 File: hyperdrive_trips/get_trips.py | Line: 41 | handle_get_created_trips ~ query_params",query_params)
        
        page = max(1, page)
        page_size = max(1, min(100, page_size))
        
        # Build the dynamic WHERE clause and parameters dictionary
        params = {}

        where_clauses = ["(t.adhoc_approval_status in ('Approved') or adhoc_approval_status is null)"]

        # Add location-based filtering if allowed locations are specified
        if _allowed_locations and len(_allowed_locations) > 0:
            # Convert location strings to integers for trip_track.loc comparison
            location_ints = [int(loc) for loc in _allowed_locations]
            location_placeholders = ', '.join([f':loc_{i}' for i in range(len(location_ints))])
            # Filter trips that have at least one location in trip_track that matches allowed locations
            where_clauses.append(f"EXISTS (SELECT 1 FROM {HYPERDRIVE_SCHEMA}.trip_track tt_filter WHERE tt_filter.trip_id = t.trip_id AND tt_filter.loc IN ({location_placeholders}))")
            # Add parameters for each allowed location
            for i, loc in enumerate(location_ints):
                params[f'loc_{i}'] = loc

        # Add conditional filters
        if 'user' in query_params:
            where_clauses.append("t.updated_by = :user_param")
            params['user_param'] = query_params['user']

        if 'tripDate' in query_params:
            where_clauses.append("t.trip_date = :trip_date_param")
            params['trip_date_param'] = query_params['tripDate']
        else:
            where_clauses.append("t.trip_date > CURRENT_DATE - INTERVAL '30 days'")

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

        if 'tripStatus' in query_params:
            where_clauses.append("t.trip_status = :status_param")
            params['status_param'] = query_params['tripStatus']
        else:
            where_clauses.append("t.trip_status <> 'NonOps'")

        if 'searchKey' in query_params:
            where_clauses.append("(t.trip_id::TEXT ILIKE :search_param OR ru.route_name ILIKE :search_param OR t.trip_reference ILIKE :search_param OR l.loc_name ILIKE :search_param OR l.loc::TEXT ILIKE :search_param)")
            params['search_param'] = f"%{query_params['searchKey']}%"

        where_clause_str = " AND ".join(where_clauses)
        
        count_sql = text(f"""
            SELECT COUNT(DISTINCT t.trip_id)
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON (t.route_id = ru.route_id)
            INNER JOIN master.loc sl ON (ru.source_loc = sl.loc)
            INNER JOIN master.loc dl ON (ru.sink_dest = dl.loc)
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON (t.trip_id = tt.trip_id)
            LEFT JOIN master.ad ad ON (t.trip_locked_by = ad.employeeid)
            LEFT JOIN master.loc l ON (tt.loc = l.loc)
            WHERE {where_clause_str}
        """)
        
        base_sql = text(f"""
            WITH
                cte_wt AS (
                    SELECT
                        trip_id,
                        SUM(d.lpn_qty * i.net_weight)/1000 AS weight
                    FROM
                        {WMS_SCHEMA}.dispatch d
                        LEFT JOIN master.item i ON d.item = i.item
                    WHERE
                        d.create_date > CURRENT_DATE - 1
                    GROUP BY
                        1
                ),
                cte_progress AS (
                    SELECT
                        tt.trip_id,
                        COUNT(DISTINCT CASE WHEN (tt.is_active IS TRUE AND tt.loc_type='stop') THEN tt.loc END) AS total_planned_stops,
                        COUNT(DISTINCT CASE
                            WHEN (tt.loc_arr_act IS NOT NULL) AND tt.is_active IS TRUE
                            THEN tt.loc
                        END) AS completed_stops
                    FROM
                        {HYPERDRIVE_SCHEMA}.trip_track tt
                    WHERE
                        loc_type <> 'source'
                    GROUP BY
                        tt.trip_id
                )
            SELECT
                t.trip_id,
                t.trip_reference,
                t.trip_date,
                t.trip_start_time,
                t.trip_status,
                t.is_adhoc,
                ru.route_name,
                ru.source_loc as source_loc_code,
                sl.loc_name as source_loc_name,
                ru.sink_dest as sink_loc_code,
                dl.loc_name as sink_loc_name,
                t.trip_locked_by,
                ad.name as trip_locked_by_name,
                COALESCE(cp.total_planned_stops, 0) AS stops_count,
                ARRAY_AGG(DISTINCT tt.loc) AS stops,
                -- Calculate non-ops count from trip_track
                COALESCE(COUNT(DISTINCT CASE WHEN (tt.is_active IS FALSE AND tt.loc_type='stop') THEN tt.loc END), 0) AS non_ops_count,
                cw.weight AS dispatch_wt,
                COALESCE((cp.completed_stops::NUMERIC / NULLIF(cp.total_planned_stops+1, 0)::NUMERIC * 100)::INT, 0) AS progress_percentage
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
            LEFT JOIN master.loc l ON (tt.loc = l.loc)
            WHERE
                {where_clause_str}
            GROUP BY
                t.trip_id,
                t.trip_reference,
                t.trip_date,
                t.trip_start_time,
                t.trip_status,
                t.is_adhoc,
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
                t.trip_date {order}
            LIMIT
                {page_size}
            OFFSET
                {(page - 1) * page_size}
        """)

        # logger.info(f"Executing query with params: {params}")
        # logger.info(base_sql)

        with postgres_c.connect() as conn:
            total_records_df = pd.read_sql(count_sql, con=conn, params=params)
            trips_df = pd.read_sql(base_sql, con=conn, params=params)

        total_records = total_records_df.iloc[0, 0]
        # trips_df = pd.read_sql(base_sql, con=postgres_c, params=params)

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

@require_scope_or_location([TRIP_VIEW], "get_vehicle_details")
def get_vehicle_details(event, token_data=None, _is_global=False, _allowed_locations=None):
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

        with postgres_c.connect() as conn:
            vehicle_details_df = pd.read_sql(base_sql, con=conn, params=params)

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

@require_scope_or_location([TRIP_VIEW], "get_trip_route")
def get_trip_route(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves route data and returns pre-signed download URLs for photos.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        trip_id_str = query_params.get('trip_id')

        if not trip_id_str:
            return error_response("Failed", 400, details=f"Missing required parameter: trip_id")

        trip_id = trip_id_str
        
        if not str(trip_id).startswith("DEMO_") and trip_id != "DEMO":
            try:
                trip_id = int(trip_id_str)
            except ValueError:
                logger.warning(f"Invalid trip_id provided: {trip_id_str}")
                return error_response("Failed", 400, details=f"Invalid trip_id: '{trip_id_str}'. Must be a valid number.")

        base_sql = text(f"""
            SELECT
                COALESCE(cm.vendor_id, s1.supplier) as vendor_id,
                COALESCE(s.sup_name, s1.sup_name) AS vendor_name,
                cm.contract_id,
                cm.contract_details,
                t.trip_id,
                t.vehicle_id,
                t.driver_ph_no,
                t.breakdown_vehicle_id,
                t.is_active,
                t.is_adhoc,
                t.trip_status,
                preload.image AS preload_s3_file_path,
                postload.image AS postload_s3_file_path,
                padlock.image AS padlock_veh_img,
                proposed_distance.image as proposed_distance_img,
                vehicle.image as vehicle_img,
                seal.image AS source_seal_image_key,
                coalesce(cm.freight_method, CASE WHEN t.is_adhoc_fr IS TRUE THEN 'FR' ELSE NULL END) as freight_method,
                rm.route_id,
                rm.route_name,
                sloc.loc AS source_loc_code,
                sloc.loc_name AS source_loc_name,
                sloc.latitude AS source_loc_latitude,
                sloc.longitude AS source_loc_longitude,
                sloc.dc_city,
                COALESCE(
                    (   SELECT (
                            6371000 * 2 * ASIN(SQRT(
                                POWER(SIN(RADIANS(ssml.latitude::FLOAT - sloc.latitude::FLOAT) / 2), 2) +
                                COS(RADIANS(sloc.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                                POWER(SIN(RADIANS(ssml.longitude::FLOAT - sloc.longitude::FLOAT) / 2), 2)
                            )) < 100
                        )
                        FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                        LEFT JOIN master.loc ssml ON tt.loc = ssml.loc
                        WHERE tt.trip_id = t.trip_id 
                        AND tt.loc_type IN ('stop', 'breakdown')
                        AND tt.is_active IS TRUE
                        ORDER BY tt.sequence_order ASC
                        LIMIT 1
                    ), 
                    FALSE
                ) AS is_co_loc,
                (
                        SELECT COALESCE(json_agg(DISTINCT loc_code), '[]'::json)
                        FROM (
                            -- 1. Get the Source Location Code (only if a match exists)
                            SELECT sloc.loc AS loc_code
                            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                            LEFT JOIN master.loc ssml ON tt.loc = ssml.loc
                            WHERE tt.trip_id = t.trip_id
                            AND tt.loc_type IN ('stop', 'breakdown')
                            AND (
                                6371000 * 2 * ASIN(SQRT(
                                    POWER(SIN(RADIANS(ssml.latitude::FLOAT - sloc.latitude::FLOAT) / 2), 2) +
                                    COS(RADIANS(sloc.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                                    POWER(SIN(RADIANS(ssml.longitude::FLOAT - sloc.longitude::FLOAT) / 2), 2)
                                ))
                            ) < 100
                            
                            UNION
                            
                            -- 2. Get the Matching Stop Location Codes
                            SELECT tt.loc AS loc_code
                            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                            LEFT JOIN master.loc ssml ON tt.loc = ssml.loc
                            WHERE tt.trip_id = t.trip_id
                            AND tt.loc_type IN ('stop', 'breakdown')
                            AND (
                                6371000 * 2 * ASIN(SQRT(
                                    POWER(SIN(RADIANS(ssml.latitude::FLOAT - sloc.latitude::FLOAT) / 2), 2) +
                                    COS(RADIANS(sloc.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                                    POWER(SIN(RADIANS(ssml.longitude::FLOAT - sloc.longitude::FLOAT) / 2), 2)
                                ))
                            ) < 100
                        ) flat_matches
                    ) AS colocs,
                cm.dc_city AS dc_name,
                kloc.loc AS sink_loc_code,
                kloc.loc_name AS sink_loc_name,
                kloc.latitude AS sink_loc_latitude,
                kloc.longitude AS sink_loc_longitude,
                COALESCE(rev_km, actual_km) AS est_km,
                COALESCE(nonops_rev_time, actual_time, est_time) AS est_time,
                COALESCE(frequency::json, '[]'::json) AS frequency,
                rm.toll_cost,
                rm.effective_from,
                case when t.padlock_id is not null then TRUE else FALSE end as padlock_assigned,
                (
                    SELECT COALESCE(json_agg(jsonb_build_object(
                        'trackId', tt.track_id,
                        'stopCode', tt.loc,
                        'stopName', ssml.loc_name,
                        'sequenceOrder', tt.sequence_order,
                        'latitude', COALESCE(ssml.latitude::text, tt.latitude::text),
                        'longitude', COALESCE(ssml.longitude::text, tt.longitude::text),
                        'status', tt.status,
                        'isActive', tt.is_active,
                        'nonOpsReason', tt.nonops_reason,
                        'arrivalActual', to_char(tt.loc_arr_act, 'YYYY-MM-DD HH24:MI:SS'),
                        'departureActual', to_char(tt.loc_dep_act, 'YYYY-MM-DD HH24:MI:SS')
                    ) ORDER BY tt.sequence_order),'[]'::json)::text
                    FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                    LEFT JOIN master.loc ssml ON tt.loc = ssml.loc
                    WHERE trip_id = :trip_id AND tt.loc_type in ('stop', 'breakdown')
                )::TEXT AS stops,
            (
                SELECT jsonb_object_agg(
                    stop_code::TEXT,
                    jsonb_build_object(
                        'ewayBills', COALESCE(eway_bills, '[]'::jsonb),
                        'taxInvoices', COALESCE(tax_invoices, '[]'::jsonb),
                        'delChallans', COALESCE(del_challans, '[]'::jsonb)
                    )
                )::TEXT
                FROM (
                    SELECT DISTINCT sh.to_loc as stop_code
                    FROM {TRAN_SCHEMA}.shipment sh
                    WHERE sh.trip_id = t.trip_id::VARCHAR
                ) stop_codes
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(DISTINCT jsonb_build_object(
                        'bolNo', sh.bol_no,
                        'fromLoc', sh.from_loc,
                        'stopCode', sh.to_loc,
                        'docType', td.doc_type,
                        'docuverseId', td.docuverse_id,
                        'url', td.docuverse_url,
                        'status', CASE
                                    WHEN td.pdf_status in ('PENDING', 'POSTED') THEN 'Pending'
                                    WHEN td.pdf_status = 'FAILED' THEN 'Failed'
                                    WHEN td.pdf_status = 'SUCCESS' THEN 'Success'
                                    ELSE 'CHECK'
                                 END
                    )) as eway_bills
                    FROM {TRAN_SCHEMA}.shipment sh
                    LEFT JOIN {SSP_SCHEMA}.transfer_doc td ON sh.bol_no = td.request_id
                    WHERE sh.trip_id = t.trip_id::VARCHAR 
                        AND sh.to_loc = stop_codes.stop_code
                        AND td.doc_type = 'EWB'
                ) ewb ON TRUE
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(DISTINCT jsonb_build_object(
                        'bolNo', sh.bol_no,
                        'fromLoc', sh.from_loc,
                        'stopCode', sh.to_loc,
                        'docType', td.doc_type,
                        'docuverseId', td.docuverse_id,
                        'url', td.docuverse_url,
                        'status', CASE
                                    WHEN td.pdf_status in ('PENDING', 'POSTED') THEN 'Pending'
                                    WHEN td.pdf_status = 'FAILED' THEN 'Failed'
                                    WHEN td.pdf_status = 'SUCCESS' THEN 'Success'
                                    ELSE 'CHECK'
                                 END
                    )) as tax_invoices
                    FROM {TRAN_SCHEMA}.shipment sh
                    LEFT JOIN {SSP_SCHEMA}.transfer_doc td ON sh.bol_no = td.request_id
                    WHERE sh.trip_id = t.trip_id::VARCHAR 
                        AND sh.to_loc = stop_codes.stop_code
                        AND td.doc_type = 'INV'
                ) inv ON TRUE
                LEFT JOIN LATERAL (
                    SELECT jsonb_agg(DISTINCT jsonb_build_object(
                        'bolNo', sh.bol_no,
                        'fromLoc', sh.from_loc,
                        'stopCode', sh.to_loc,
                        'docType', td.doc_type,
                        'docuverseId', td.docuverse_id,
                        'url', td.docuverse_url,
                        'status', CASE
                                    WHEN td.pdf_status in ('PENDING', 'POSTED') THEN 'Pending'
                                    WHEN td.pdf_status = 'FAILED' THEN 'Failed'
                                    WHEN td.pdf_status = 'SUCCESS' THEN 'Success'
                                    ELSE 'CHECK'
                                 END
                    )) as del_challans
                    FROM {TRAN_SCHEMA}.shipment sh
                    LEFT JOIN {SSP_SCHEMA}.transfer_doc td ON sh.bol_no = td.request_id
                    WHERE sh.trip_id = t.trip_id::VARCHAR 
                        AND sh.to_loc = stop_codes.stop_code
                        AND td.doc_type = 'DCN'
                ) dcn ON TRUE
            ) AS documents
            FROM {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images preload  ON preload.trip_id = t.trip_id AND preload.entity_type = 'preload'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images postload ON postload.trip_id = t.trip_id AND postload.entity_type = 'postload'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images padlock ON padlock.trip_id = t.trip_id AND padlock.entity_type = 'padlock'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images proposed_distance ON proposed_distance.trip_id = t.trip_id AND proposed_distance.entity_type = 'proposed_distance'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images vehicle ON vehicle.trip_id = t.trip_id AND vehicle.entity_type = 'vehicle'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images seal ON seal.trip_id = t.trip_id AND seal.entity_type = 'sourceSeal'
            LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = t.route_id
            LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = t.contract_id
            LEFT JOIN master.loc sloc ON sloc.loc = rm.source_loc 
            LEFT JOIN master.loc kloc ON kloc.loc = rm.sink_dest 
            LEFT JOIN master.supplier s ON cm.vendor_id = s.supplier
            LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
            LEFT JOIN master.supplier s1 ON fm.vendor_id = s1.supplier
            WHERE t.trip_id = :trip_id
        """)
        params = {'trip_id': trip_id}
        logger.info(f"Executing get_trip_route query for trip_id: {trip_id}")

        with postgres_c.connect() as conn:
            route_df = pd.read_sql(base_sql, con=conn, params=params)

        if route_df.empty:
            return error_response("Failed", 404, details=f"No trip route found for ID {trip_id}")
        
        # --- Generate Pre-signed URLs ---
        # Get the S3 keys from the DataFrame
        preload_key = route_df['preload_s3_file_path'].iloc[0]
        # print("🐍 File: hyperdrive_trips/get_trips.py | Line: 507 | get_trip_route ~ route_df",route_df)
        postload_key = route_df['postload_s3_file_path'].iloc[0]
        padlock_key = route_df['padlock_veh_img'].iloc[0]
        vehicle_key = route_df['vehicle_img'].iloc[0]
        proposed_distance_key = route_df['proposed_distance_img'].iloc[0]
        source_seal_key = route_df['source_seal_image_key'].iloc[0]
        stops =  route_df["stops"].apply(lambda x: json.loads(x) if isinstance(x, str) else x).iloc[0]
        # stops.insert(0,route_df["source_loc_code"])
        # stops.append(route_df["sink_loc_code"])
        # print("🐍 File: hyperdrive_trips/get_trips.py | Line: 516 | get_trip_route ~ stops_list",stops)

        # stops_sorted = sorted(stops, key=lambda x: x.get("sequenceOrder", 0))
        # stops_list = [stop.get("stopCode") for stop in stops_sorted if stop.get("isActive") == False]
        # if stops_list:
        #     try:
        #         total_km, total_min = calculate_updated_distance(stops_sorted)
        #     except Exception as error:
        #         print(error)
        #         total_km, total_min = 0, 0
        #     if total_km != 0:
        #         route_df['est_km'] = round(total_km, 2)
        #         route_df['est_time'] = round(total_min, 2)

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
        
        vehicle_url = ""
        if vehicle_key:
            try:
                vehicle_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': vehicle_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for postload photo: {e}")

        source_seal_url = ""
        if source_seal_key:
            try:
                source_seal_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': source_seal_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for source_seal photo: {e}")

        # Add the URLs to the DataFrame
        route_df['preload_s3_download_url'] = preload_url
        route_df['postload_s3_download_url'] = postload_url
        route_df['padlock_download_url'] = padlock_url
        route_df['proposed_distance_url'] = proposed_distance_url
        route_df['vehicle_download_url'] = vehicle_url
        route_df['source_seal_url'] = source_seal_url
        route_df['frequency'] = route_df['frequency']
        
        route_df['effective_from'] = route_df['effective_from'].astype(str)
        route_df['trip_id'] = route_df['trip_id'].astype(int)
        
        route_df['stops'] = route_df['stops'].apply(lambda x: json.loads(x) if x else [])

        route_df['documents'] = route_df['documents'].apply(lambda x: json.loads(x) if x else [])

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

@require_scope_or_location([TRIP_VIEW], "get_route_details")
def get_route_details(event, token_data=None, _is_global=False, _allowed_locations=None):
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

        with postgres_c.connect() as conn:
            route_details_df = pd.read_sql(base_sql, con=conn, params=params)

        # Check if route exists
        if route_details_df.empty:
            logger.warning(f"No route found for route_id: {route_id}")
            return error_response(
                error="Failed",
                status_code=404,
                details=f"Route not found with ID: {route_id}"
            )
        route_details_df['frequency'] = route_details_df['frequency'].apply(safe_parse_frequency)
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

@require_scope_or_location([TRIP_WRITE,DRIVER_VIEW], "trip_progress_details")
def trip_progress_details(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves the in-transit details of a trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id_str = query_params.get('tripId', '0')
        trip_id = trip_id_str
        if not str(trip_id).startswith("DEMO_") and trip_id != "DEMO":
            try:
                trip_id = int(trip_id_str)
            except ValueError:
                trip_id = 0
        driver_ph_no = query_params.get('driverPhNo', "").strip()

        print("inside tripProgressDetails function.........")

        breakdown_check_ql = text(f"""
        SELECT t.trip_source, 
               t.trip_brkdwn_id
        FROM {HYPERDRIVE_SCHEMA}.trip t
        WHERE t.trip_id = :trip_id
            OR t.driver_ph_no = :driver_ph_no
        ORDER BY t.trip_id DESC
        LIMIT 1""")

        with postgres_c.connect() as conn:
            breakdown_check_df = pd.read_sql(breakdown_check_ql, con=conn, params={"trip_id": trip_id, "driver_ph_no": driver_ph_no})

        # Check if breakdown exists
        if breakdown_check_df['trip_source'].values[0] == 'HD_Breakdown':
            docs_trip_id = breakdown_check_df['trip_brkdwn_id'].values[0]
        else:
            docs_trip_id = trip_id

        # Dynamic SQL query using trip_id
        trip_progress_sql = text(f"""
        WITH
        -- ----------------------------------------------------------------
        -- 1. RESOLVE TRIP
        --    Avoids OR on two columns (kills index usage).
        --    trip_id match takes priority; phone fallback only when no
        --    trip_id match exists. Returns at most 1 row.
        -- ----------------------------------------------------------------
        resolved_trip AS (
            SELECT trip_id
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE trip_id = :trip_id

            UNION ALL

            SELECT trip_id
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE driver_ph_no = :driver_ph_no
              AND NOT EXISTS (
                  SELECT 1
                  FROM {HYPERDRIVE_SCHEMA}.trip
                  WHERE trip_id = :trip_id
              )
            ORDER BY trip_id DESC
            LIMIT 1
        ),

        -- ----------------------------------------------------------------
        -- 2. TRIP PROGRESS
        --    Counts planned vs completed stops for progress percentage.
        -- ----------------------------------------------------------------
        trip_progress AS (
            SELECT
                tt.trip_id,
                COUNT(CASE
                    WHEN tt.is_active IS TRUE AND tt.loc_type = 'stop'
                    THEN tt.loc
                END) AS total_planned_stops,
                COUNT(CASE
                    WHEN tt.loc_arr_act IS NOT NULL AND tt.is_active IS TRUE
                    THEN tt.loc
                END) AS completed_stops
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
            WHERE tt.loc_type <> 'source'
              AND tt.trip_id = (SELECT trip_id FROM resolved_trip)
            GROUP BY tt.trip_id
        ),

        -- ----------------------------------------------------------------
        -- 3. IS_CO_LOC
        --    Take the FIRST stop/breakdown by sequence_order, check whether
        --    its lat/long matches the source location's lat/long.
        -- ----------------------------------------------------------------
is_co_loc_cte AS (
            SELECT
                t.trip_id,
                (
                    6371000 * 2 * ASIN(SQRT(
                        POWER(SIN(RADIANS(first_stop.latitude::FLOAT - sl_src.latitude::FLOAT) / 2), 2) +
                        COS(RADIANS(sl_src.latitude::FLOAT)) * COS(RADIANS(first_stop.latitude::FLOAT)) *
                        POWER(SIN(RADIANS(first_stop.longitude::FLOAT - sl_src.longitude::FLOAT) / 2), 2)
                    )) < 100
                ) AS is_co_loc
            FROM {HYPERDRIVE_SCHEMA}.trip t
            JOIN {HYPERDRIVE_SCHEMA}.route_mast ru
                ON ru.route_id = t.route_id
            JOIN master.loc sl_src
                ON sl_src.loc = ru.source_loc
            JOIN LATERAL (
                SELECT ssml.latitude, ssml.longitude
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt_inner
                LEFT JOIN master.loc ssml ON tt_inner.loc = ssml.loc
                WHERE tt_inner.trip_id = t.trip_id
                  AND tt_inner.loc_type IN ('stop', 'breakdown')
                ORDER BY tt_inner.sequence_order ASC
                LIMIT 1
            ) first_stop ON TRUE
            WHERE t.trip_id = (SELECT trip_id FROM resolved_trip)
        ),

        -- ----------------------------------------------------------------
        -- 4. COLOCS
        --    Returns source loc code + all stop/breakdown loc codes that
        -- ----------------------------------------------------------------
        colocs_cte AS (
            SELECT
                t.trip_id,
                COALESCE(
                    (
                        SELECT json_agg(DISTINCT loc_code)
                        FROM (
                            -- Branch 1: source loc code, included only when
                            -- at least one stop/breakdown shares source coords
                            SELECT sl_src.loc AS loc_code
                            FROM {HYPERDRIVE_SCHEMA}.trip_track tt_inner
                            LEFT JOIN master.loc ssml ON tt_inner.loc = ssml.loc
                            WHERE tt_inner.trip_id = t.trip_id
                              AND tt_inner.loc_type IN ('stop', 'breakdown')
                              AND (
                                6371000 * 2 * ASIN(SQRT(
                                    POWER(SIN(RADIANS(ssml.latitude::FLOAT - sl_src.latitude::FLOAT) / 2), 2) +
                                    COS(RADIANS(sl_src.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                                    POWER(SIN(RADIANS(ssml.longitude::FLOAT - sl_src.longitude::FLOAT) / 2), 2)
                                ))
                              ) < 100

                            UNION

                            -- Branch 2: the stop/breakdown loc codes that
                            -- share source coords
                            SELECT tt_inner.loc AS loc_code
                            FROM {HYPERDRIVE_SCHEMA}.trip_track tt_inner
                            LEFT JOIN master.loc ssml ON tt_inner.loc = ssml.loc
                            WHERE tt_inner.trip_id = t.trip_id
                              AND tt_inner.loc_type IN ('stop', 'breakdown')
                              AND (
                                6371000 * 2 * ASIN(SQRT(
                                    POWER(SIN(RADIANS(ssml.latitude::FLOAT - sl_src.latitude::FLOAT) / 2), 2) +
                                    COS(RADIANS(sl_src.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                                    POWER(SIN(RADIANS(ssml.longitude::FLOAT - sl_src.longitude::FLOAT) / 2), 2)
                                ))
                              ) < 100
                        ) flat_matches
                    ),
                    '[]'::json
                ) AS colocs
            FROM {HYPERDRIVE_SCHEMA}.trip t
            JOIN {HYPERDRIVE_SCHEMA}.route_mast ru
                ON ru.route_id = t.route_id
            JOIN master.loc sl_src
                ON sl_src.loc = ru.source_loc
            WHERE t.trip_id = (SELECT trip_id FROM resolved_trip)
        ),

        -- ----------------------------------------------------------------
        -- 5. DOCS PIVOT
        --    single scan of shipment + transfer_doc, pivoted using
        --    FILTER (WHERE doc_type = '...').
        -- ----------------------------------------------------------------
        docs_pivot AS (
            SELECT
                sh.from_loc AS stop_code,
                jsonb_agg(DISTINCT jsonb_build_object(
                    'bolNo',       sh.bol_no,
                    'fromLoc',     sh.from_loc,
                    'stopCode',    sh.to_loc,
                    'docType',     td.doc_type,
                    'docuverseId', td.docuverse_id,
                    'url',         td.docuverse_url,
                    'status', CASE
                        WHEN td.pdf_status IN ('PENDING', 'POSTED') THEN 'Pending'
                        WHEN td.pdf_status = 'FAILED'               THEN 'Failed'
                        WHEN td.pdf_status = 'SUCCESS'              THEN 'Success'
                        ELSE 'CHECK'
                    END
                )) FILTER (WHERE td.doc_type = 'EWB')        AS eway_bills,

                jsonb_agg(DISTINCT jsonb_build_object(
                    'bolNo',       sh.bol_no,
                    'fromLoc',     sh.from_loc,
                    'stopCode',    sh.to_loc,
                    'docType',     td.doc_type,
                    'docuverseId', td.docuverse_id,
                    'url',         td.docuverse_url,
                    'status', CASE
                        WHEN td.pdf_status IN ('PENDING', 'POSTED') THEN 'Pending'
                        WHEN td.pdf_status = 'FAILED'               THEN 'Failed'
                        WHEN td.pdf_status = 'SUCCESS'              THEN 'Success'
                        ELSE 'CHECK'
                    END
                )) FILTER (WHERE td.doc_type = 'INV')         AS tax_invoices,

                jsonb_agg(DISTINCT jsonb_build_object(
                    'bolNo',       sh.bol_no,
                    'fromLoc',     sh.from_loc,
                    'stopCode',    sh.to_loc,
                    'docType',     td.doc_type,
                    'docuverseId', td.docuverse_id,
                    'url',         td.docuverse_url,
                    'status', CASE
                        WHEN td.pdf_status IN ('PENDING', 'POSTED') THEN 'Pending'
                        WHEN td.pdf_status = 'FAILED'               THEN 'Failed'
                        WHEN td.pdf_status = 'SUCCESS'              THEN 'Success'
                        ELSE 'CHECK'
                    END
                )) FILTER (WHERE td.doc_type = 'DCN')         AS del_challans,

                jsonb_agg(DISTINCT jsonb_build_object(
                    'bolNo',       sh.bol_no,
                    'fromLoc',     sh.from_loc,
                    'stopCode',    sh.to_loc,
                    'docType',     td.doc_type,
                    'docuverseId', td.docuverse_id,
                    'url',         td.docuverse_url,
                    'status', CASE
                        WHEN td.pdf_status IN ('PENDING', 'POSTED') THEN 'Pending'
                        WHEN td.pdf_status = 'FAILED'               THEN 'Failed'
                        WHEN td.pdf_status = 'SUCCESS'              THEN 'Success'
                        ELSE 'CHECK'
                    END
                )) FILTER (WHERE td.doc_type = 'EWB PartB')   AS part_b

            FROM {TRAN_SCHEMA}.shipment sh
            LEFT JOIN {SSP_SCHEMA}.transfer_doc td ON sh.bol_no = td.request_id
            WHERE sh.trip_id = {docs_trip_id}::VARCHAR
            GROUP BY sh.from_loc
        ),

        -- ----------------------------------------------------------------
        -- 6. DOCS AGG
        --    Collapses docs_pivot rows into a single JSONB object keyed
        --    by stop_code, matching the original documents subquery output.
        -- ----------------------------------------------------------------
        docs_agg AS (
            SELECT jsonb_object_agg(
                stop_code,
                jsonb_build_object(
                    'ewayBills',      COALESCE(eway_bills,   '[]'::jsonb),
                    'taxInvoices',    COALESCE(tax_invoices,  '[]'::jsonb),
                    'delChallans',    COALESCE(del_challans,  '[]'::jsonb),
                    'ewayBillsPartB', COALESCE(part_b,        '[]'::jsonb)
                )
            )::TEXT AS documents
            FROM docs_pivot
        )
        -- ----------------------------------------------------------------
        -- MAIN SELECT
        -- ----------------------------------------------------------------
        SELECT
            t.trip_id,
            t.route_id,
            t.rate_id,
            t.trip_status,
            t.is_adhoc_fr,
            to_char(t.trip_start_time, 'YYYY-MM-DD HH24:MI:SS')  AS trip_start_time,
            to_char(t.trip_end_time,   'YYYY-MM-DD HH24:MI:SS')  AS trip_end_time,
            t.vehicle_id,
            t.driver_ph_no,
            t.manual_rev_km,
            COALESCE(supp.supplier, s1.supplier)                  AS vendor_id,
            COALESCE(supp.sup_name, s1.sup_name)                  AS vendor_name,
            cm.contract_id,
            cm.contract_name,
            cm.freight_method,
            ru.source_loc                                         AS source_loc_code,
            sl.loc_name                                           AS source_loc_name,
            sl.latitude                                           AS source_lat,
            sl.longitude                                          AS source_long,
            sl.dc_city,
            seal.image                                            AS source_seal_image_key,
            COALESCE(ic.is_co_loc, FALSE)                         AS is_co_loc,
            cc.colocs                                             AS colocs,
            ru.sink_dest                                          AS sink_loc_code,
            dl.loc_name                                           AS sink_loc_name,
            dl.latitude                                           AS sink_lat,
            dl.longitude                                          AS sink_long,
            CASE
                WHEN t.padlock_id IS NULL     AND tt_in.loc_arr_act IS NOT NULL THEN TRUE
                WHEN t.padlock_id IS NOT NULL AND tt_in.pl_open IS FALSE        THEN FALSE
                WHEN t.padlock_id IS NOT NULL AND tt_in.pl_open IS TRUE         THEN TRUE
            END                                                   AS sink_lock_open,
            tt_in.track_id                                        AS sink_track_id,
            t.actual_km,
            t.actual_cost,
            t.tot_trip_cost,
            t.manual_rev_cost,
            case when t.manual_rev_km_approval = 'Pending' THEN t.rev_km else t.manual_rev_km end as manual_rev_km,
            t.toll_cost,
            t.other_charges,
            t.manual_rev_km_approval,
            COALESCE(t.manual_rev_cost, 0)
                + COALESCE(t.toll_cost, 0)
                + COALESCE(t.other_charges, 0)                    AS total_revised_cost,
            t.padlock_id,
            (t.trip_brkdwn_id IS NOT NULL)                        AS is_breakdown_child_trip,
            t.trip_brkdwn_id,
            brk.breakdown_child_trip_ids,
            (brk.breakdown_child_trip_ids IS NOT NULL)            AS has_breakdown_child_trip,
            CASE
                WHEN brk_loc.loc_arr_act IS NULL THEN TRUE
                ELSE FALSE
            END                                                   AS display_padlock,
            COALESCE(
                (tp.completed_stops::NUMERIC
                    / NULLIF(tp.total_planned_stops + 1, 0)::NUMERIC * 100
                )::INT,
                0
            )                                                     AS progress_percentage,

            (
                SELECT json_agg(jsonb_build_object(
                    'stopCode',                   tt_sub.loc,
                    'stopName',                   loc_detail.loc_name,
                    'sequenceOrder',              tt_sub.sequence_order,
                    'isCompleted',                (tt_sub.loc_dep_act IS NOT NULL),
                    'eta',                        to_char(tt_sub.loc_eta,     'YYYY-MM-DD HH24:MI:SS'),
                    'actualArrivalTime',          to_char(tt_sub.loc_arr_act, 'YYYY-MM-DD HH24:MI:SS'),
                    'actualDepartureTime',        to_char(tt_sub.loc_dep_act, 'YYYY-MM-DD HH24:MI:SS'),
                    'status',                     tt_sub.status,
                    'nonOpsReason',               tt_sub.nonops_reason,
                    'isActive',                   tt_sub.is_active,
                    'lockOpen',                   tt_sub.pl_open,
                    'trackId',                    tt_sub.track_id,
                    'isBreakdownStop',            (tt_sub.loc_type = 'breakdown' AND tt_sub.loc IS NULL),
                    'lat',                        COALESCE(loc_detail.latitude,  tt_sub.latitude::varchar),
                    'long',                       COALESCE(loc_detail.longitude, tt_sub.longitude::varchar),
                    'lockedPadlockS3DownloadUrl', ti.image
                ) ORDER BY tt_sub.sequence_order)
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt_sub
                LEFT JOIN master.loc loc_detail
                    ON tt_sub.loc = loc_detail.loc
                LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images ti
                    ON ti.id = tt_sub.trip_image_id
                WHERE tt_sub.trip_id = t.trip_id
                  AND tt_sub.loc_type IN ('stop', 'breakdown')
            )::TEXT                                               AS stops,
            da.documents

        FROM {HYPERDRIVE_SCHEMA}.trip t

        JOIN resolved_trip rt
            ON t.trip_id = rt.trip_id

        LEFT JOIN (
            SELECT trip_id, pl_open, track_id, loc_arr_act
            FROM {HYPERDRIVE_SCHEMA}.trip_track
            WHERE trip_id = (SELECT trip_id FROM resolved_trip)
              AND loc_type = 'sink'
        ) tt_in ON t.trip_id = tt_in.trip_id

        LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast    ru   ON t.route_id   = ru.route_id
        LEFT JOIN {HYPERDRIVE_SCHEMA}.trip_images   seal ON seal.trip_id = t.trip_id
                                                        AND seal.entity_type = 'sourceSeal'
        LEFT JOIN master.loc                        sl   ON ru.source_loc = sl.loc
        LEFT JOIN master.loc                        dl   ON ru.sink_dest  = dl.loc
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast    fm   ON t.vehicle_id  = fm.fleet_id
        LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm   ON t.contract_id = cm.contract_id
        LEFT JOIN master.supplier                   supp ON cm.vendor_id  = supp.supplier
        LEFT JOIN master.supplier                   s1   ON fm.vendor_id  = s1.supplier
        LEFT JOIN trip_progress                     tp   ON t.trip_id     = tp.trip_id
        LEFT JOIN is_co_loc_cte                     ic   ON t.trip_id     = ic.trip_id
        LEFT JOIN colocs_cte                        cc   ON t.trip_id     = cc.trip_id
        -- Breakdown child trips
        LEFT JOIN LATERAL (
            SELECT array_agg(t2.trip_id ORDER BY t2.trip_id) AS breakdown_child_trip_ids
            FROM {HYPERDRIVE_SCHEMA}.trip t2
            WHERE t2.trip_brkdwn_id = t.trip_id
        ) brk ON TRUE
        -- display_padlock check
        LEFT JOIN LATERAL (
            SELECT loc_arr_act
            FROM {HYPERDRIVE_SCHEMA}.trip_track t3
            WHERE t3.trip_id = ANY(brk.breakdown_child_trip_ids)
              AND lower(t3.loc_type) = 'breakdown'
        ) brk_loc ON TRUE
        LEFT JOIN docs_agg da ON TRUE;
        """)
        #print("🐍 File: hyperdrive_trips/get_trips.py | Line: 1574 | trip_progress_details ~ trip_progress_sql",trip_progress_sql)

        params = {'trip_id': trip_id, 'driver_ph_no': driver_ph_no}
        logger.info(f"Executing trip_progress_sql query for trip_id: {trip_id} or driver_ph_no: {driver_ph_no}")

        with postgres_c.connect() as conn:
            trip_progress_df = pd.read_sql(trip_progress_sql, con=conn, params=params)

        if trip_progress_df.empty:
            logger.warning(f"No trip found for trip_id: {trip_id}")
            if trip_id != 0:
                return error_response(error="Failed", status_code=404, details=f"Trip with ID {trip_id} not found")
            else:
                return error_response(error="Failed", status_code=404, details=f"Trip with driver phone no. {driver_ph_no} not found")

        logger.info(f"Successfully retrieved details for trip_id: {trip_id}")

        trip_stops_sql = text(f"""
            SELECT loc, to_char(loc_dep_act, 'YYYY-MM-DD HH24:MI:SS') as loc_dep_act
            FROM {HYPERDRIVE_SCHEMA}.trip_track t
            where trip_id = :trip_id and is_active = True and loc is not null order by sequence_order;
        """)
        with postgres_c.connect() as conn:
            trip_stops = pd.read_sql(trip_stops_sql, con=conn, params={'trip_id': trip_id})

        print("🐍 File: hyperdrive_trips/get_trips.py | Line: 1595 | trip_progress_details ~ trip_stops",trip_stops)
        
        if trip_stops.empty:
            total_km = 0
            total_min = 0
            behind_schedule = False
        else:
            total_km = 0
            total_min = 0
            behind_schedule = False

            initial_departure_time = trip_stops.loc[0, "loc_dep_act"]
            if initial_departure_time not in ("None", "", None):
                IST = timezone(timedelta(hours=5, minutes=30))
                departure_dt = datetime.fromisoformat(initial_departure_time).replace(tzinfo=IST)

                for i in range(len(trip_stops)):
                    if i == 0:
                        continue
                    from_loc = int(trip_stops.loc[i - 1, "loc"])
                    to_loc   = int(trip_stops.loc[i, "loc"])
                    if from_loc == to_loc:
                        distance_km, duration_min = 0, 0
                    else:
                        with DBSession() as session:
                            distance_km, duration_min = _get_or_fetch_distance(session, from_loc, to_loc)
                        total_km  += distance_km
                        total_min += duration_min + 30 
                
                now = datetime.now(IST)
                minutes_since_departure = (now - departure_dt).total_seconds() / 60.0
                behind_schedule = minutes_since_departure > total_min

        trip_progress_df['stops'] = trip_progress_df['stops'].apply(lambda x: json.loads(x) if x else [])
        trip_progress_df['documents'] = trip_progress_df['documents'].apply(lambda x: json.loads(x) if x else [])
        trip_progress_df['behind_schedule'] = behind_schedule

        source_seal_key = trip_progress_df['source_seal_image_key'].iloc[0]
        source_seal_url = ""
        if source_seal_key:
            try:
                source_seal_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': source_seal_key},
                    ExpiresIn=3600
                )
            except botocore.exceptions.ClientError as e:
                logger.error(f"Error generating URL for source_seal photo: {e}")

        trip_progress_df['source_seal_url'] = source_seal_url
        trip_progress_df.columns = [snack_to_camel_case(col) for col in trip_progress_df.columns]

        response_data = trip_progress_df.to_dict("records")[0]

        if response_data.get('stops'):
            for stop in response_data['stops']:
                s3_key = stop.get('lockedPadlockS3DownloadUrl')
                if s3_key:
                    try:
                        presigned_url = s3_client.generate_presigned_url(
                            'get_object',
                            Params={'Bucket': S3_BUCKET, 'Key': s3_key},
                            ExpiresIn=3600
                        )
                        stop['lockedPadlockS3DownloadUrl'] = presigned_url
                    except Exception as e:
                        stop['lockedPadlockS3DownloadUrl'] = None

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
                WHERE trip_id = :trip_id AND is_active = True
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

            trip_details = text(f"""
            SELECT 
                rev_km::float as manual_rev_km, 
                manual_rev_km_reason, 
                manual_rev_cost::float as manual_rev_cost,
                manual_rev_km_approval,
                toll_cost,
                other_charges
            FROM {HYPERDRIVE_SCHEMA}.trip 
            WHERE trip_id = :trip_id 
            """)

            # Execute and use mappings() to get column names
            trip_res = connection.execute(trip_details, {'trip_id': trip_id}).mappings().fetchone()
            logger.info(f"EndTrip TripDetails: {trip_res}")

            proposed_cost_image_sql = text(f"""
            SELECT ARRAY_AGG(image) as images FROM {HYPERDRIVE_SCHEMA}.trip_images tp WHERE tp.trip_id = :trip_id and entity_type = 'proposedDistance' """)

            image_result = pd.read_sql(proposed_cost_image_sql, con=connection, params={'trip_id': trip_id})

            proposed_cost_images = image_result.iloc[0]['images'] if not image_result.empty else []
            image_array = []
            
            if proposed_cost_images:
                image_array = [img for img in proposed_cost_images if img]

            # Check if approval should be raised
            # Logic: If manual revision values exist AND approval status is Pending
            if trip_res:
                m_km = trip_res.get('manual_rev_km')
                m_cost = trip_res.get('manual_rev_cost')
                app_status = trip_res.get('manual_rev_km_approval')
                
                if app_status and app_status.lower() == 'pending':
                    logger.info(f"Raising approval for Trip {trip_id} (Status: {app_status})")
                    
                    approval_svc = ApprovalService(connection, user_id)
                    approval_payload = {
                        "rev_km": m_km, 
                        "manual_rev_km_reason": trip_res.get('manual_rev_km_reason'), 
                        "manual_rev_cost": m_cost, 
                        "toll_cost": trip_res.get('toll_cost'),
                        "other_charges": trip_res.get('other_charges'),
                        "image": image_array
                    }
                    
                    try:
                        approval_svc.raise_approval(
                            entity_type="trip",
                            entity_id=trip_id,
                            action_type="update",
                            payload_json=approval_payload,
                            approver_id=None
                        )
                    except Exception as ex:
                        logger.info(f"Failed to raise approval for trip {trip_id}: {ex}")
                        return error_response("Failed", 500, f"Error raising approval: {str(ex)}") 

            # 1. UPDATE the trip status
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET trip_status = :status,
            updated_by = :user_id,
            delay_reason = :delay_reason,
            trip_end_time = timezone('Asia/Kolkata', NOW())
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

@require_scope_or_location([TRIP_VIEW], "is_doc_gen_required")
def is_doc_gen_required(event, token_data=None, _is_global=False, _allowed_locations=None):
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
        base_sql = text(f"""
            SELECT DISTINCT shipment, order_no, bol_no, from_loc, to_loc,trip_id
            FROM {TRAN_SCHEMA}.shipment
            WHERE trip_id = :trip_id_param 
            AND from_loc = :loc_param
        """)
        params = {'trip_id_param': trip_id, 'loc_param': int(loc)}
        
        logger.info(f"Executing is_doc_gen_required query for trip_id: {trip_id}")

        with postgres_c.connect() as conn:
            doc_req_df = pd.read_sql(base_sql, con=conn, params=params)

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

@require_scope_or_location([TRIP_VIEW], "fms_vendor_list")
def fms_vendor_list(event: dict, token_data=None, _is_global=False, _allowed_locations=None) -> dict:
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

        with postgres_c.connect() as conn:
            fms_vendor_df = pd.read_sql(sql, con=conn)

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


@require_scope_or_location([TRIP_VIEW], "contracts list")
def contracts(event, token_data=None, _is_global=False, _allowed_locations=None):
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

        with postgres_c.connect() as conn:
            contracts_df = pd.read_sql(base_sql, con=conn, params=params)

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
        return error_response("Failed ", 500, details=str(e))