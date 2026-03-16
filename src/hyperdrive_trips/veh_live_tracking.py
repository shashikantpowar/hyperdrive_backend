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

provider_table_map = {
    "wheels_eye":     {"table": "gps_wheels_eye",     "datetime_col": "created_at", "vehicle_num": "vehicle_number", "lat_col": "latitude",   "lng_col": "longitude"},
    "alphatech":      {"table": "gps_alphatech",      "datetime_col": "created_at", "vehicle_num": "vehicle_no",     "lat_col": "latitude",   "lng_col": "longitude"},
    "transight":      {"table": "gps_transight",      "datetime_col": "created_at", "vehicle_num": "vehicle",        "lat_col": "latitude",   "lng_col": "longitude"},
    "fleetx":         {"table": "gps_fleetx",         "datetime_col": "created_at", "vehicle_num": "vehicle_number", "lat_col": "latitude",   "lng_col": "longitude"},
    "jtrack":         {"table": "gps_jtrack",         "datetime_col": "created_at", "vehicle_num": "vehicle_number", "lat_col": "lat_message", "lng_col": "lon_message"},
    "hitecpoint":     {"table": "gps_hitecpoint",     "datetime_col": "created_at", "vehicle_num": "veh_name",       "lat_col": "latitude",   "lng_col": "longitude"},
    "apm_kingstrack": {"table": "gps_apm_kingstrack", "datetime_col": "created_at", "vehicle_num": "plate_no",       "lat_col": "latitude",   "lng_col": "longitude"},
    "loconav":        {"table": "gps_loconav",        "datetime_col": "created_at", "vehicle_num": "vehicle_number", "lat_col": "latitude",   "lng_col": "longitude"},
    "kttelemetic":    {"table": "gps_kttelemetic",    "datetime_col": "created_at", "vehicle_num": "vehicle",        "lat_col": "latitude",   "lng_col": "longitude"},
    "navilap":        {"table": "gps_navilap",        "datetime_col": "created_at", "vehicle_num": "vehicle_no",     "lat_col": "latitude",   "lng_col": "longitude"},
    "gati":           {"table": "gps_gati",           "datetime_col": "created_at", "vehicle_num": "name",           "lat_col": "latitude",   "lng_col": "longitude"},
    "volty":          {"table": "gps_volty",          "datetime_col": "created_at", "vehicle_num": "regno",          "lat_col": "lat",        "lng_col": "lon"},
    "pidge":          {"table": "gps_pidge",          "datetime_col": "created_at", "vehicle_num": "vname",          "lat_col": "lat",        "lng_col": "lngt"},
}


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

        # Guard against unknown GPS providers
        prov = provider_table_map.get(gps_provider)
        if not prov:
            logger.error(f"Unknown GPS provider '{gps_provider}' for trip={trip_id}. Not in provider_table_map.")
            return []

        lat_col = prov["lat_col"]
        lng_col = prov["lng_col"]
        dt_col  = prov["datetime_col"]
        veh_col = prov["vehicle_num"]

        # trip_track timestamps are IST; GPS provider timestamps are UTC.
        # Shift the IST window back by 5:30 to query GPS data in UTC correctly.
        IST_OFFSET = timedelta(hours=5, minutes=30)
        min_time_utc = min_time - IST_OFFSET
        max_time_utc = max_time - IST_OFFSET if max_time else None

        if max_time_utc:
            gps_rows = conn.execute(text(f"""
                SELECT {lat_col}, {lng_col}, {dt_col}
                FROM fms_prod.gps_{gps_provider}
                WHERE {veh_col} = :vehicle_num
                  AND {dt_col} BETWEEN :min_time AND :max_time
                ORDER BY {dt_col}
            """), {"vehicle_num": vehicle_number, "min_time": min_time_utc, "max_time": max_time_utc}).fetchall()
        else:
            gps_rows = conn.execute(text(f"""
                SELECT {lat_col}, {lng_col}, {dt_col}
                FROM fms_prod.gps_{gps_provider}
                WHERE {veh_col} = :vehicle_num
                  AND {dt_col} >= :min_time
                ORDER BY {dt_col}
            """), {"vehicle_num": vehicle_number, "min_time": min_time_utc}).fetchall()

        loc_rows = conn.execute(text(f"""
            SELECT
                tt.loc_type,
                l.loc_name,
                l.latitude,
                l.longitude,
                COALESCE(tt.loc_arr_act, tt.loc_dep_act) AS ref_time
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
            LEFT JOIN master.loc l ON l.loc = tt.loc
            WHERE tt.trip_id = :trip_id
              AND tt.is_active IS TRUE
            ORDER BY tt.sequence_order
        """), {"trip_id": trip_id}).fetchall()

        def _strip_tz(dt):
            if hasattr(dt, "tzinfo") and dt.tzinfo:
                return dt.replace(tzinfo=None)
            return dt

        timed_locs = []
        null_locs  = []
        for loc_type, loc_name, loc_lat, loc_lng, ref_time in loc_rows:
            if ref_time is not None:
                timed_locs.append((loc_type, loc_name, loc_lat, loc_lng, _strip_tz(ref_time)))
            else:
                null_locs.append((loc_type, loc_name, loc_lat, loc_lng))

        loc_queue = sorted(timed_locs, key=lambda r: r[4])
        loc_idx   = 0
        gps_data  = []

        for gps_row in gps_rows:
            gps_ts = _strip_tz(gps_row[2]) + IST_OFFSET  # convert UTC → IST
            if loc_idx < len(loc_queue) and gps_ts >= loc_queue[loc_idx][4]:
                loc_type, loc_name, loc_lat, loc_lng, _ = loc_queue[loc_idx]
                pos = (
                    [float(loc_lat), float(loc_lng)]
                    if loc_lat is not None and loc_lng is not None
                    else [float(gps_row[0]), float(gps_row[1])]
                )
                point = {
                    "position":  pos,
                    "timestamp": gps_ts.isoformat(),
                    "locType":   loc_type,
                    "locName":   loc_name,
                }
                loc_idx += 1
            else:
                point = {
                    "position":  [float(gps_row[0]), float(gps_row[1])],
                    "timestamp": gps_ts.isoformat(),
                }
            gps_data.append(point)

        for loc_type, loc_name, loc_lat, loc_lng in null_locs:
            if loc_lat is not None and loc_lng is not None:
                gps_data.append({
                    "position":  [float(loc_lat), float(loc_lng)],
                    "timestamp": None,
                    "locType":   loc_type,
                    "locName":   loc_name,
                })

        return gps_data


@require_scope_or_location([TRIP_VIEW], "veh_live_tracking")
def get_live_tracking_data(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Retrieves live GPS tracking data for a vehicle on a specific trip.
    """
    try:
        query_params = event.get("queryStringParameters", {}) or event.get("params", {}).get("querystring", {})
        trip_id_str  = query_params.get("tripId")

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
            "msg":        "Success",
            "result":     gps_data,
        }

        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving live tracking data: {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")
