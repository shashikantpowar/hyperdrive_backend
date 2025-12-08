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
    Validates that the provided from_loc is part of the trip's route.
    """
    try:
        payload = get_payload(event)
        
        trip_id = payload.get('tripId')
        new_status = payload.get('newStatus')
        from_loc = payload.get('fromLoc')
        source = payload.get('source', 'webhook')

        # 1. Input Validation
        if not all([trip_id, new_status, from_loc]):
            return error_response("Missing required parameters: tripId, newStatus, or fromLoc", 400)

        logger.info(f"Webhook received: Updating trip {trip_id} to status '{new_status}' for location {from_loc}")

        # 2. Perform operations in a transaction
        with postgres_c.begin() as connection:
            validation_sql = text(f"""
                SELECT 1 
                FROM {HYPERDRIVE_SCHEMA}.trip_track 
                WHERE trip_id = :trip_id 
                AND loc = :from_loc
                LIMIT 1
            """)
            
            is_valid_loc = connection.execute(
                validation_sql, 
                {'trip_id': trip_id, 'from_loc': from_loc}
            ).fetchone()

            if not is_valid_loc:
                logger.warning(f"Webhook failed: Location {from_loc} is not part of trip {trip_id}")
                return error_response(
                    f"Invalid fromLoc: Location {from_loc} is not associated with trip {trip_id}", 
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
                "fromLoc": from_loc,
                "source": source
            }
        })

    except Exception as e:
        logger.error(f"Error processing trip status webhook: {str(e)}", exc_info=True)
        return error_response("Internal Server Error", 500, str(e))

#@require_scope_for_any_location(VIEW_TRIP)
def validate_locs_in_trip(event, token_data=None, _allowed_locations=None):
    """
    Validates if specific locations are part of a trip's route.
    Input: tripId (int), locCodes (array of integers).
    Returns: { loc_code: boolean }
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        
        # Get tripId from query params
        trip_id = int(query_params.get('tripId'))
        
        # Get locCodes - it's already parsed as an array in main.py
        loc_codes_str = query_params.get('locCodes', '')
        
        # Check if it's already an array (parsed in main.py) or still a string
        if isinstance(loc_codes_str, list):
            loc_codes = loc_codes_str
        else:
            # Fallback: parse as comma-separated string or JSON array string
            try:
                # Try parsing as JSON first (for "[4065, 171, 667]" format)
                import json
                loc_codes = json.loads(loc_codes_str) if loc_codes_str else []
            except (json.JSONDecodeError, ValueError):
                # Fall back to comma-separated format
                try:
                    loc_codes = [int(code.strip()) for code in loc_codes_str.split(',') if code.strip()]
                except ValueError:
                    return error_response("Failed", 400, "locCodes must be a comma-separated list of integers")
        
        if not loc_codes:
            return error_response("Failed", 400, "locCodes cannot be empty")

        # 1. Fetch ALL actual stops for this trip from trip_track
        sql = text(f"""
            SELECT tt.loc 
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip t ON tt.trip_id = t.trip_id
            WHERE tt.trip_id = :trip_id
            AND t.trip_date = CURRENT_DATE
        """)

        with postgres_c.begin() as connection:
            result = connection.execute(sql, {'trip_id': trip_id}).fetchall()
            
            # Create a set of valid locations for O(1) lookup
            valid_stops = {row[0] for row in result}

        validation_result = {
            loc: (loc in valid_stops) 
            for loc in loc_codes
        }

        logger.info(f"Validated {len(loc_codes)} locations for trip {trip_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": validation_result
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error validating locations in trip: {str(e)}", exc_info=True)
        return error_response("Failed", 500, str(e))