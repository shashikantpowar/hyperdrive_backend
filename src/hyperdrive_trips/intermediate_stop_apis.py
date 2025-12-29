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
from auth import require_scope_or_location

# Setup logger (assuming setup is complete)
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# --- Define Geo-fence constants ---
# This is your "fence" radius.
# 500 meters is a common default. Adjust as needed.
GEOFENCE_RADIUS_METERS = 500 
EARTH_RADIUS_METERS = 6371000

@require_scope_or_location([TRIP_VIEW], "check_loc_shipment")
def check_loc_shipment(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Checks the existence of active shipments for a given trip and source location.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc = query_params.get("locCode")
        trip_id = query_params.get("tripId")
        
        # 1. Input Validation
        if not trip_id or not loc:
            return error_response(error="Failed", details="Required parameters 'tripId' and 'locCode' are missing.", status_code=400)

        # 2. SECURE SQL Query (No f-strings; use named parameters)
        check_loc_shipment_sql = text(f"""
            SELECT 1 
            FROM {TRAN_SCHEMA}.shipment 
            WHERE trip_id = :trip_id_param 
              AND from_loc = :loc_param 
            LIMIT 1
        """)

        params = {
            'trip_id_param': trip_id,
            'loc_param': loc
        }

        # 3. Database Execution within a Transaction Block
        with postgres_c.begin() as connection:
            result = connection.execute(check_loc_shipment_sql, params)
            
            # Use scalar() for a clean count check
            shipment_exists = result.scalar() is not None

        if not shipment_exists:
            logger.warning(f"No shipment found for trip {trip_id} at location {loc}.")
            res = {
                "statusCode": 200,
                "msg": "Success",
                "result": {
                    "tripId": trip_id,
                    "fromLoc": loc,
                    "shipmentFound": False
                }
            }
            return to_proxy_response(res)

        logger.info(f"Shipment found for trip ID {trip_id} at location {loc}")

        res =  {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "fromLoc": loc,
                "shipmentFound": True
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error checking location shipment: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")

def calculate_haversine_distance(lat1, lon1, lat2, lon2):
    """
    Calculate the distance between two lat/lon points in meters
    using the Haversine formula.
    """
    # Convert latitude and longitude from degrees to radians
    lat1_rad = math.radians(lat1)
    lon1_rad = math.radians(lon1)
    lat2_rad = math.radians(lat2)
    lon2_rad = math.radians(lon2)

    # Haversine formula
    dlon = lon2_rad - lon1_rad
    dlat = lat2_rad - lat1_rad
    a = math.sin(dlat / 2)**2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    distance = EARTH_RADIUS_METERS * c
    return distance

@require_scope_or_location([TRIP_VIEW], "check_geo_fencing")
def check_geo_fencing(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Checks if a given latitude and longitude fall within the geo-fenced area of a location.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})

        loc_code = query_params.get("locCode")
        user_lat_str = query_params.get("userLatitude")
        user_lng_str = query_params.get("userLongitude")

        try:
            user_lat = float(user_lat_str)
            user_lng = float(user_lng_str)
        except ValueError:
            return error_response(error="Failed", details="Invalid 'userLatitude' or 'userLongitude' parameters. Must be valid numbers.", status_code=400)

        # Database Execution
        geo_fencing_sql = text("""
            SELECT latitude, longitude 
            FROM master.loc 
            WHERE loc = :loc_param
        """)

        params = {'loc_param': loc_code}
        
        with postgres_c.begin() as connection:
            result = connection.execute(geo_fencing_sql, params).fetchone()

        if not result:
            return error_response(error="Failed", details=f"Location not found for locCode: {loc_code}", status_code=404)

        db_latitude, db_longitude = float(result[0]), float(result[1])

        # Calculate Distance and Check Fence
        distance = calculate_haversine_distance(user_lat, user_lng, db_latitude, db_longitude)
        
        # Check if the calculated distance is within the defined radius
        is_within_fence = distance <= GEOFENCE_RADIUS_METERS

        logger.info(f"Geo-fencing check for loc {loc_code}: User at ({user_lat}, {user_lng}), "
                    f"DB loc at ({db_latitude}, {db_longitude}). "
                    f"Distance: {distance:.2f}m. Within Fence: {is_within_fence}")

        # Format Response
        base_result = {
            "loc_code": loc_code,
            "location_latitude": db_latitude,
            "location_longitude": db_longitude,
            "user_latitude": user_lat,
            "user_longitude": user_lng,
            "distance_in_meters": round(distance, 2),
            "is_within_fence": is_within_fence
        }
        
        camel_case_result = {snack_to_camel_case(key): value for key, value in base_result.items()}

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": camel_case_result
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error checking geo-fencing: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")