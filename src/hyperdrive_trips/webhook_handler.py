import logging
import json
from sqlalchemy import text
from datetime import datetime
from config import *
from util import to_proxy_response, error_response, get_payload

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def handle_trip_status_webhook(event, token_data=None):
    """
    Webhook handler to update trip status.
    Note: Webhooks might use API Key auth instead of user tokens, so token_data might be None.
    """
    try:
        payload = get_payload(event)
        
        trip_id = payload.get('tripId')
        new_status = payload.get('newStatus')
        source = payload.get('source', 'webhook')

        if not trip_id or not new_status:
            return error_response("Missing required parameters: tripId or newStatus", 400)

        logger.info(f"Webhook received: Updating trip {trip_id} to status '{new_status}'")

        # Secure parameterized update query
        update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET 
                trip_status = :status,
                updated_by = :source
            WHERE 
                trip_id = :trip_id
        """)
        
        params = {
            'trip_id': trip_id,
            'status': new_status,
            'source': source
        }

        with postgres_c.begin() as connection:
            result = connection.execute(update_sql, params)
            
            if result.rowcount == 0:
                logger.warning(f"Webhook failed: Trip ID {trip_id} not found.")
                return error_response(f"Trip ID {trip_id} not found", 404)

        logger.info(f"Successfully updated trip {trip_id} via webhook.")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "status": "Updated",
                "newStatus": new_status,
                "source": source
            }
        })

    except Exception as e:
        logger.error(f"Error processing trip status webhook: {str(e)}", exc_info=True)
        return error_response("Internal Server Error", 500, str(e))