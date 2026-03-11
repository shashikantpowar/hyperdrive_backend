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

        provider_sql = text(f"""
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
        """)

        logger.info(f"Fetching GPS provider info for trip_id: {trip_id}")

        with postgres_c.connect() as conn:
            provider_df = pd.read_sql(provider_sql, con=conn, params={'trip_id': trip_id})

        if provider_df.empty or pd.isna(provider_df.iloc[0]['gps_provider']) or pd.isna(provider_df.iloc[0]['min_time']):
            logger.warning(f"No GPS provider data found for trip_id={trip_id}")
            return error_response("Failed", 404, details=f"No GPS data found for trip {trip_id}")

        row = provider_df.iloc[0]
        vehicle_number = row['vehicle_num']
        gps_provider = row['gps_provider']
        min_time = row['min_time']
        max_time = row['max_time']

        logger.info(f"Vehicle: {vehicle_number} | GPS Provider: {gps_provider} | Range: {min_time} to {max_time}")

        if pd.notna(max_time):
            gps_sql = text(f"""
                SELECT latitude, longitude, created_at
                FROM fms_prod.gps_{gps_provider}
                WHERE vehicle_number = :vehicle_num
                  AND created_at BETWEEN :min_time AND :max_time
                ORDER BY created_at
            """)
            gps_params = {'vehicle_num': vehicle_number, 'min_time': min_time, 'max_time': max_time}
        else:
            gps_sql = text(f"""
                SELECT latitude, longitude, created_at
                FROM fms_prod.gps_{gps_provider}
                WHERE vehicle_number = :vehicle_num
                  AND created_at >= :min_time
                ORDER BY created_at
            """)
            gps_params = {'vehicle_num': vehicle_number, 'min_time': min_time}

        logger.info(f"Executing GPS data query for vehicle: {vehicle_number}")

        with postgres_c.connect() as conn:
            gps_df = pd.read_sql(gps_sql, con=conn, params=gps_params)

        gps_data = [
            {
                'position': [float(r['latitude']), float(r['longitude'])],
                'timestamp': r['created_at'].isoformat() if hasattr(r['created_at'], 'isoformat') else str(r['created_at'])
            }
            for _, r in gps_df.iterrows()
        ]

        logger.info(f"Successfully retrieved {len(gps_data)} GPS points for vehicle: {vehicle_number}, trip_id: {trip_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": gps_data
        }

        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error retrieving live tracking data: {str(e)}")
        return error_response("Failed", 500, details=f"An unexpected error occurred: {str(e)}")
