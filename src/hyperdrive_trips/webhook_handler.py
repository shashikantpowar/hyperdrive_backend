import logging
import json
from sqlalchemy import text
from datetime import datetime
from config import *
from utils.http_response import *
from utils.funcs import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def handle_trip_status_webhook(event, token_data=None):
    """
    Webhook handler to update trip status.
    Validates that the provided source_loc is part of the trip's route.
    """
    try:
        payload = get_payload(event)
        
        trip_id = payload.get('tripId')
        new_status = payload.get('newStatus')
        source_loc = payload.get('sourceLoc')
        source = payload.get('source', 'webhook')

        # 1. Input Validation
        if not all([trip_id, new_status, source_loc]):
            return error_response("Missing required parameters: tripId, newStatus, or sourceLoc", 400)

        logger.info(f"Webhook received: Updating trip {trip_id} to status '{new_status}' for location {source_loc}")

        # 2. Perform operations in a transaction
        with postgres_c.begin() as connection:
            validation_sql = text(f"""
                SELECT 1 
                FROM {HYPERDRIVE_SCHEMA}.trip_track 
                WHERE trip_id = :trip_id 
                AND loc = :source_loc
                LIMIT 1
            """)
            
            is_valid_loc = connection.execute(
                validation_sql, 
                {'trip_id': trip_id, 'source_loc': source_loc}
            ).fetchone()

            if not is_valid_loc:
                logger.warning(f"Webhook failed: Location {source_loc} is not part of trip {trip_id}")
                return error_response(
                    f"Invalid sourceLoc: Location {source_loc} is not associated with trip {trip_id}", 
                    400
                )

            # 3. Update Trip Status
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET 
                    trip_status = :status,
                    updated_by = :source,
                    updated_at = CURRENT_TIMESTAMP
                WHERE 
                    trip_id = :trip_id
            """)
            
            params = {
                'trip_id': trip_id,
                'status': new_status,
                'source': source
            }

            result = connection.execute(update_sql, params)
            
            if result.rowcount == 0:
                logger.warning(f"Webhook failed: Trip ID {trip_id} not found for update.")
                return error_response(f"Trip ID {trip_id} not found", 404)

        logger.info(f"Successfully updated trip {trip_id} via webhook.")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "status": "Updated",
                "newStatus": new_status,
                "sourceLoc": source_loc,
                "source": source
            }
        })

    except Exception as e:
        logger.error(f"Error processing trip status webhook: {str(e)}", exc_info=True)
        return error_response("Internal Server Error", 500, str(e))