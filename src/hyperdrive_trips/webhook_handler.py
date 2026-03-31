import logging
import json
from sqlalchemy import text
from config import *
from utils.http_response import *
from utils.funcs import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _validate_location(connection, trip_id, from_loc):
    """
    Validates that the location is part of the trip's route.
    Returns True if valid, False otherwise.
    """
    validation_sql = text(f"""
        SELECT 1 
        FROM {HYPERDRIVE_SCHEMA}.trip_track 
        WHERE trip_id = :trip_id 
        AND loc = :from_loc
        LIMIT 1
    """)
    
    result = connection.execute(
        validation_sql, 
        {'trip_id': trip_id, 'from_loc': from_loc}
    ).fetchone()
    
    return result is not None


def _validate_r2d_transition(connection, trip_id):
    """
    Validates that trip is eligible for R2D status transition.
    Returns error_response if validation fails, None if valid.
    """
    validation_sql = text(f"""
        SELECT trip_status, vehicle_id
        FROM {HYPERDRIVE_SCHEMA}.trip
        WHERE trip_id = :trip_id
    """)

    row = connection.execute(validation_sql, {'trip_id': trip_id}).fetchone()

    if not row:
        return error_response(f"Trip {trip_id} not found", 404)

    current_status, vehicle_id = row

    if current_status == "R2D":
        logger.warning(f"Trip {trip_id} is already in 'R2D' state transition.")
        return None

    if current_status != "Assigned":
        logger.warning(f"Webhook failed: Trip {trip_id} is not in 'Assigned' state for R2D transition.")
        return error_response(
            f"Invalid trip status: Trip {trip_id} is not in 'Assigned' state for R2D transition.",
            400
        )
    
    if vehicle_id is None:
        logger.warning(f"Webhook failed: Trip {trip_id} does not have vehicle assigned for R2D transition.")
        return error_response(
            f"Invalid trip: Trip {trip_id} does not have vehicle assigned for R2D transition.",
            400
        )
    
    return None


def _update_status_column(connection, trip_id, status, source, column_name):
    """
    Updates the specified status column (wms_status or simplus_status).
    Returns the result of the execute operation.
    """
    update_sql = text(f"""
        UPDATE {HYPERDRIVE_SCHEMA}.trip
        SET 
            {column_name} = :status,
            updated_by = :source,
            updated_at = timezone('Asia/Kolkata', NOW())
        WHERE trip_id = :trip_id
    """)
    
    return connection.execute(update_sql, {
        'trip_id': trip_id,
        'status': status,
        'source': source
    })


def _update_main_trip_status_if_both_r2d(connection, trip_id, current_source):
    """
    Checks if both wms_status and simplus_status are 'R2D', OR if co-location is False.
    If either condition is met, updates the main trip_status to 'R2D'.
    """
    # Determine which status to check (the opposite of what was just updated)
    other_status_column = 'simplus_status' if current_source == 'wms' else 'wms_status'
    
    check_sql = text(f"""
        SELECT {other_status_column}
        FROM {HYPERDRIVE_SCHEMA}.trip
        WHERE trip_id = :trip_id
    """)

    row = connection.execute(check_sql, {'trip_id': trip_id}).fetchone()

    if not row:
        logger.error(f"Trip {trip_id} not found when checking cross-status")
        return

    other_status = row[0]
    
    # Check co-location status
    check_coloc_sql = text(f"""
        SELECT
            t.trip_id,
            COALESCE(
                (   SELECT (sloc.latitude = ssml.latitude
                            AND sloc.longitude = ssml.longitude)
                    FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                    LEFT JOIN master.loc ssml ON tt.loc = ssml.loc
                    WHERE tt.trip_id = t.trip_id 
                    AND tt.loc_type IN ('stop', 'breakdown')
                    AND tt.is_active IS TRUE
                    ORDER BY tt.sequence_order ASC
                    LIMIT 1
                ), 
                FALSE
            ) AS is_co_loc
        FROM {HYPERDRIVE_SCHEMA}.trip t
        LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = t.route_id
        LEFT JOIN master.loc sloc ON sloc.loc = rm.source_loc 
        LEFT JOIN master.loc kloc ON kloc.loc = rm.sink_dest 
        WHERE t.trip_id = :trip_id
    """)

    coloc_row = connection.execute(check_coloc_sql, {'trip_id': trip_id}).fetchone()

    if not coloc_row:
        logger.error(f"Trip {trip_id} not found when checking co-location status")
        return

    is_co_loc = coloc_row[1]  # Second column is is_co_loc
    
    # Update main trip_status if both systems report R2D OR if co-location is False
    if (other_status == 'R2D' and is_co_loc is True) or (other_status != 'R2D' and is_co_loc is False):   
        reason = "Both systems report R2D" if other_status == 'R2D' else "Co-location check is False"
        logger.info(f"{reason} for trip {trip_id}. Updating main trip_status to R2D.")
        
        update_main_status_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET trip_status = 'R2D'
            WHERE trip_id = :trip_id
            AND trip_status != 'R2D'
        """)
        
        result = connection.execute(update_main_status_sql, {'trip_id': trip_id})
        
        if result.rowcount > 0:
            logger.info(f"Successfully updated main trip_status to R2D for trip {trip_id}")
        else:
            logger.info(f"Trip {trip_id} trip_status was already R2D or not found")
            
def handle_trip_status_webhook(event):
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
        
        # Validate source parameter
        if source not in ['wms', 'simplus']:
            return error_response(f"Invalid source: {source}. Must be 'wms' or 'simplus'", 400)

        logger.info(f"Webhook received: Updating trip {trip_id} to status '{new_status}' for location {from_loc} from source '{source}'")

        # 2. Perform operations in a transaction
        with postgres_c.begin() as connection:
            # Validate location is part of trip route
            if not _validate_location(connection, trip_id, from_loc):
                logger.warning(f"Webhook failed: Location {from_loc} is not part of trip {trip_id}")
                return error_response(
                    f"Invalid fromLoc: Location {from_loc} is not associated with trip {trip_id}", 
                    400
                )

            # Additional validation for R2D status
            if new_status == "R2D":
                validation_error = _validate_r2d_transition(connection, trip_id)
                if validation_error:
                    return validation_error

            # Update the appropriate status column based on source
            status_column = 'wms_status' if source == 'wms' else 'simplus_status'
            result = _update_status_column(connection, trip_id, new_status, source, status_column)
            
            if result.rowcount == 0:
                logger.warning(f"Webhook failed: Trip ID {trip_id} not found for update.")
                return error_response(f"Trip ID {trip_id} not found", 404)

            # Check if both statuses are R2D, then update main trip_status
            if new_status == 'R2D':
                _update_main_trip_status_if_both_r2d(connection, trip_id, source)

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

def validate_locs_in_trip(event, token_data=None, _allowed_locations=None):
    """
    Validates if specific locations are part of a trip's route.
    Input: tripId (int), locCodes (array of integers), fromLoc (int).
    Returns: {
        locCodesResult: { loc_code: boolean } - checks existence only,
        fromLocResult: boolean - true if ALL locCodes come after fromLoc
    }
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
                import json
                loc_codes = json.loads(loc_codes_str) if loc_codes_str else []
            except (json.JSONDecodeError, ValueError):
                try:
                    loc_codes = [int(code.strip()) for code in loc_codes_str.split(',') if code.strip()]
                except ValueError:
                    return error_response("Failed", 400, "locCodes must be a comma-separated list of integers")
        
        if not loc_codes:
            return error_response("Failed", 400, "locCodes cannot be empty")

        # Parse fromLoc
        from_loc_str = query_params.get('fromLoc', '')
        from_loc = int(from_loc_str) if from_loc_str else None

        # Fetch source_loc and all its colocs (locations within 100m of source)
        coloc_check_sql = text(f"""
            SELECT ARRAY_AGG(DISTINCT tt_inner.loc) AS coloc_locs
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt_inner
            LEFT JOIN master.loc ssml ON tt_inner.loc = ssml.loc
            LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = (
                SELECT route_id FROM {HYPERDRIVE_SCHEMA}.trip WHERE trip_id = :trip_id
            )
            LEFT JOIN master.loc sl_src ON sl_src.loc = rm.source_loc
            WHERE tt_inner.trip_id = :trip_id
            AND tt_inner.loc_type IN ('stop', 'breakdown')
            AND (
                6371000 * 2 * ASIN(SQRT(
                    POWER(SIN(RADIANS(ssml.latitude::FLOAT - sl_src.latitude::FLOAT) / 2), 2) +
                    COS(RADIANS(sl_src.latitude::FLOAT)) * COS(RADIANS(ssml.latitude::FLOAT)) *
                    POWER(SIN(RADIANS(ssml.longitude::FLOAT - sl_src.longitude::FLOAT) / 2), 2)
                ))
            ) < 100
        """)

        # Fetch source_loc separately
        source_loc_sql = text(f"""
            SELECT sl_src.loc
            FROM {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = t.route_id
            LEFT JOIN master.loc sl_src ON sl_src.loc = rm.source_loc
            WHERE t.trip_id = :trip_id
        """)

        with postgres_c.begin() as connection:

            source_row = connection.execute(source_loc_sql, {'trip_id': trip_id}).fetchone()
            source_loc = source_row[0] if source_row else None

            coloc_row = connection.execute(coloc_check_sql, {'trip_id': trip_id}).fetchone()
            coloc_locs = coloc_row.coloc_locs if coloc_row and coloc_row.coloc_locs else []

            # All locs considered "at source" = source_loc itself + its colocs
            source_and_colocs = set(coloc_locs) | ({source_loc} if source_loc else set())

            logger.info(f"Source loc: {source_loc}, coloc locs: {coloc_locs} for trip {trip_id}")

            # If fromLoc is source or any of its colocs → Assigned/R2D, else → InTransit
            allowed_statuses = ('Assigned', 'R2D') if from_loc in source_and_colocs else ('InTransit',)

            logger.info(
                f"fromLoc {from_loc} is {'within source/coloc zone' if from_loc in source_and_colocs else 'NOT in source/coloc zone'} "
                f"for trip {trip_id}."
            )

            stops_sql = text(f"""
                SELECT tt.loc, tt.sequence_order
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                LEFT JOIN {HYPERDRIVE_SCHEMA}.trip t ON tt.trip_id = t.trip_id
                WHERE tt.trip_id = :trip_id
                AND t.is_active IS TRUE
                AND t.trip_status IN :statuses
                ORDER BY tt.sequence_order
            """)

            result = connection.execute(
                stops_sql,
                {'trip_id': trip_id, 'statuses': allowed_statuses}
            ).fetchall()
            
            if not result:
                return error_response("Failed", 404, f"No stops found for trip {trip_id}")
            
            # Create a set of valid locations for existence check
            valid_stops = {int(row[0]) for row in result}

            # Create a dict mapping loc to ALL sequence_orders (for duplicate locations)
            from collections import defaultdict
            loc_sequences = defaultdict(list)
            for row in result:
                loc, seq = int(row[0]), int(row[1])
                loc_sequences[loc].append(seq)

        # Step 1: Validate loc_codes existence (irrespective of sequence)
        validation_result = {
            loc: (loc in valid_stops) 
            for loc in loc_codes
        }

        # Step 2: Validate fromLocResult - check if ALL locCodes come after fromLoc
        from_loc_result = True

        if from_loc is not None:
            # First, check if fromLoc exists in the trip
            if from_loc not in valid_stops:
                from_loc_result = False
                logger.warning(f"fromLoc {from_loc} not found in trip {trip_id}")
            else:
                # Get the sequence_order of fromLoc (use minimum if it appears multiple times)
                from_loc_sequence = min(loc_sequences[from_loc])

                # Check if ALL locCodes have at least one occurrence after fromLoc
                for loc in loc_codes:
                    if loc not in valid_stops:
                        # If location doesn't exist in trip, fromLocResult is false
                        from_loc_result = False
                        break

                    # Check if ANY occurrence of this location is after fromLoc
                    if not any(seq > from_loc_sequence for seq in loc_sequences[loc]):
                        from_loc_result = False
                        break

        logger.info(f"Validated {len(loc_codes)} locations for trip {trip_id}" +
                   (f" from location {from_loc}" if from_loc else ""))

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "locCodesResult": validation_result,
                "fromLocResult": from_loc_result
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error validating locations in trip: {str(e)}", exc_info=True)
        return error_response("Failed", 500, str(e))
    
def validate_locs_in_trip_wms(event):
    """
    Validates if the set of provided locCodes matches exactly the set of locations 
    assigned to a trip for the current date.
    Input: tripId (int), locCodes (array of integers).
    Returns: { "isMatch": boolean }
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        
        # Get tripId from query params
        try:
            trip_id = int(query_params.get('tripId'))
        except (ValueError, TypeError):
            return error_response("Failed", 400, "tripId must be a valid integer")
        
        # Get locCodes
        loc_codes_input = query_params.get('locCodes', '')
        loc_codes = []

        # Parse locCodes logic
        if isinstance(loc_codes_input, list):
            loc_codes = loc_codes_input
        else:
            if not loc_codes_input:
                return error_response("Failed", 400, "locCodes cannot be empty")
            try:
                # Try parsing as JSON first (e.g. "[4065, 171]")
                loc_codes = json.loads(loc_codes_input)
                if not isinstance(loc_codes, list):
                    # Handle case where a single number is passed as json
                    loc_codes = [loc_codes]
            except (json.JSONDecodeError, ValueError):
                # Fall back to comma-separated format (e.g. "4065,171")
                try:
                    loc_codes = [int(code.strip()) for code in loc_codes_input.split(',') if code.strip()]
                except ValueError:
                    return error_response("Failed", 400, "locCodes must be a comma-separated list of integers")
        
        if not loc_codes:
            return error_response("Failed", 400, "locCodes list cannot be empty")

        # 1. Fetch ALL actual stops for this trip from trip_track
        # Note: Filtering by (timezone('Asia/Kolkata', NOW()))::date as per your original snippet requirement
        sql = text(f"""
            SELECT tt.loc 
            FROM {HYPERDRIVE_SCHEMA}.trip_track tt
            LEFT JOIN {HYPERDRIVE_SCHEMA}.trip t ON tt.trip_id = t.trip_id
            WHERE tt.trip_id = :trip_id
            AND t.trip_date = (timezone('Asia/Kolkata', NOW()))::date
            AND t.is_active is TRUE
        """)

        with postgres_c.begin() as connection:
            result = connection.execute(sql, {'trip_id': trip_id}).fetchall()
            
            # Create a set of valid locations from DB
            db_stops_set = {int(row[0]) for row in result}

        # 2. Compare the sets
        input_stops_set = {int(x) for x in loc_codes}
        
        # Check if the sets are exactly equal
        is_match = (db_stops_set == input_stops_set)

        logger.info(f"Validated locations for trip {trip_id}. Match: {is_match}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "isMatch": is_match,
                "hyperdriveDbStops": list(db_stops_set),
                "inputStops": list(input_stops_set)
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error validating locations in trip: {str(e)}", exc_info=True)
        return error_response("Failed", 500, str(e))