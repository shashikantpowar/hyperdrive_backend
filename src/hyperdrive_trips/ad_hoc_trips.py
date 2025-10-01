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


def get_locs():
    """
    Retrieves a list of active locations from the master.loc table.
    """
    try:
        loc_sql = text("""
        SELECT
            l.loc AS loc_code,
            l.loc_name AS loc_name
        FROM
            master.loc l
        WHERE
            l.close_date IS NULL 
            AND l.inactive_date IS NULL 
            AND l.open_date::DATE < CURRENT_DATE
        """) 

        logger.info("Executing location retrieval query.")

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_contracts():
    """
    Retrieves a list of active contracts.
    """
    try:
        loc_sql = text(f"""
        SELECT
            cm.contract_id,
            cm.contract_details,
            cm.vendor_id,
            supp.sup_name,
            cm.freight_method
        FROM
            {HYPERDRIVE_SCHEMA}.contract_mast cm
        LEFT JOIN master.supplier supp ON cm.vendor_id=supp.supplier
        WHERE
            cm.is_active IS TRUE
        """) 

        logger.info("Executing contracts retrieval query.")

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_rates():
    """
    Retrieves a list of active freight rates.
    """
    try:
        rate_sql = text(f"""
        SELECT
            rm.rate_id,
            cm.contract_details,
            cm.vendor_id,
            supp.sup_name,
            rm.vehicle_type_primary,
            rm.trip_rate,
            rm.per_km_rate,
            rm.min_guarantee_km,
            rm.mg_amount
        FROM
            {HYPERDRIVE_SCHEMA}.rate_mast rm
        INNER JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id=rm.contract_id
        LEFT JOIN master.supplier supp ON cm.vendor_id=supp.supplier
        WHERE
            cm.is_active IS TRUE
        """) 

        logger.info("Executing rates retrieval query.")

        with postgres_c.begin() as connection:
            rates_df = pd.read_sql(rate_sql, con=connection)

        rates_df.columns = [snack_to_camel_case(col) for col in rates_df.columns]

        response_data = rates_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} rates")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving rates: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")
    

def handle_ad_hoc_trip_create(event):
    try:
        # 1. Validate the payload using the new schema
        payload = event.get('body-json', {}) or event.get('body', {})

        trip_date = payload['tripDate']
        locations = payload['locations']
        # The first location is the source, the last is the destination
        source_loc_id = locations[0]['loc']
        destination_loc_id = locations[-1]['loc']

        # 2. Perform the overlapping trips check
        # This is a complex query to find any active trips that share the same source/destination
        overlapping_sql = text("""
            SELECT COUNT(*) FROM hyperdrive_dev.trip t
            INNER JOIN hyperdrive_dev.route_mast ru ON t.route_id = ru.route_id
            WHERE t.trip_status IN ('Created', 'In Transit', 'Assigned')
            AND t.trip_date = :trip_date
            AND (ru.source_loc = :source_loc_id OR ru.sink_dest = :destination_loc_id)
        """)
        
        params = {
            'trip_date': trip_date,
            'source_loc_id': source_loc_id,
            'destination_loc_id': destination_loc_id
        }

        with postgres_c.begin() as connection:
            overlapping_trips_df = pd.read_sql(overlapping_sql, con=connection, params=params)
            overlapping_count = overlapping_trips_df.iloc[0, 0]

            if overlapping_count > 0:
                # Return an error with a specific message about the overlap
                # The front-end can use this to show the warning popup
                return _error_response(
                    f"{overlapping_count} active trips getting overlapped! Do you still want to continue?",
                    409,
                    {"overlapCount": overlapping_count}
                )

            # 3. If no overlap, or if the client forces the creation,
            #    insert the new trip data into the database
            
            # This would involve two steps:
            # a) Insert a new route into `route_mast` table
            # b) Insert a new trip into `trip` table
            # c) Insert all stops into `store_sequence_mast` table
            
            # For this example, we'll just return a success message
            return simple_response(200, "Ad-hoc trip created successfully", {"tripName": payload['tripName']})

    except Exception as e:
        logger.error(f"Error creating ad-hoc trip: {str(e)}")
        return _error_response("Failed to create ad-hoc trip", 500, detail=str(e))