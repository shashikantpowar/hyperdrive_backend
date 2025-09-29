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
    Retrieves a list of active frieght rates.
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