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

def get_vehicle_gps_data(trip_id):
    """
    Fetches GPS tracking points for a given trip, annotated with location markers.
    """
    with postgres_c.connect() as conn:

        row = conn.execute(text(f"""
            SELECT
                fm.vehicle_num,
                gvm.gps_provider,
                MIN(CASE WHEN tt.loc_type = 'source' THEN tt.loc_dep_act END) AS min_time,
                MAX(CASE WHEN tt.loc_type = 'sink'   THEN tt.loc_arr_act END) AS max_time
            FROM {HYPERDRIVE_SCHEMA}.trip t
            JOIN {HYPERDRIVE_SCHEMA}.fleet_mast fm ON t.vehicle_id = fm.fleet_id
            JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON tt.trip_id = t.trip_id
            JOIN fms_prod.gps_vehicle_master gvm ON gvm.vehicle_num = fm.vehicle_num
            WHERE t.trip_id = :trip_id
            GROUP BY fm.vehicle_num, gvm.gps_provider
        """), {"trip_id": trip_id}).fetchone()

        if not row or not row[1] or not row[2]:
            logger.warning(f"No data found for trip={trip_id}")
            return []

        vehicle_number, gps_provider, min_time, max_time = row

        logger.info(f"Vehicle: {vehicle_number} | GPS Provider: {gps_provider} | Range: {min_time} to {max_time}")

        if max_time:
            gps_rows = conn.execute(text(f"""
                SELECT latitude, longitude, created_at
                FROM fms_prod.gps_{gps_provider}
                WHERE vehicle_number = :vehicle_num
                  AND created_at BETWEEN :min_time AND :max_time
                ORDER BY created_at
            """), {"vehicle_num": vehicle_number, "min_time": min_time, "max_time": max_time}).fetchall()
        else:
            gps_rows = conn.execute(text(f"""
                SELECT latitude, longitude, created_at
                FROM fms_prod.gps_{gps_provider}
                WHERE vehicle_number = :vehicle_num
                  AND created_at >= :min_time
                ORDER BY created_at
            """), {"vehicle_num": vehicle_number, "min_time": min_time}).fetchall()

        loc_rows = conn.execute(text(f"""
            SELECT
                tt.loc_type,
                l.loc_name,
                COALESCE(tt.loc_arr_act, tt.loc_dep_act) AS ref_time
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
            LEFT JOIN master.loc l ON l.loc = tt.loc
            WHERE tt.trip_id = :trip_id
              AND tt.is_active IS TRUE
              AND COALESCE(tt.loc_arr_act, tt.loc_dep_act) IS NOT NULL
            ORDER BY tt.sequence_order
        """), {"trip_id": trip_id}).fetchall()

        def _strip_tz(dt):
            if hasattr(dt, "tzinfo") and dt.tzinfo:
                return dt.replace(tzinfo=None)
            return dt

        normalized = [
            (loc_type, loc_name, _strip_tz(ref_time))
            for loc_type, loc_name, ref_time in loc_rows
        ]
        loc_queue = sorted(normalized, key=lambda r: r[2])
        loc_idx = 0
        gps_data = []
        for gps_row in gps_rows:
            point = {
                'position': [float(gps_row[0]), float(gps_row[1])],
                'timestamp': gps_row[2].isoformat() if hasattr(gps_row[2], 'isoformat') else str(gps_row[2])
            }
            if loc_idx < len(loc_queue) and gps_row[2] >= loc_queue[loc_idx][2]:
                point['locType'] = loc_queue[loc_idx][0]
                point['locName'] = loc_queue[loc_idx][1]
                loc_idx += 1
            gps_data.append(point)

        return gps_data


@require_scope_or_location([TRIP_VIEW], "veh_live_tracking")
def get_live_tracking_data(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves live GPS tracking data for a vehicle on a specific trip.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        trip_id_str = query_params.get('tripId')

        if not trip_id_str:
            return error_response("Failed", 400, details="Missing required parameter: tripId")

        try:
            trip_id = int(trip_id_str)
        except ValueError:
            logger.warning(f"Invalid tripId provided: {trip_id_str}")
            return error_response("Failed", 400, details=f"Invalid tripId: '{trip_id_str}'. Must be a valid number.")

        gps_data = get_vehicle_gps_data(trip_id)

        if not gps_data:
            return error_response("Failed", 404, details=f"No GPS data found for trip {trip_id}")

        logger.info(f"Successfully retrieved {len(gps_data)} GPS points for trip_id: {trip_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": gps_data
        }

        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving live tracking data: {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")
