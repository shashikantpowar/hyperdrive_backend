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
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip, require_scope_or_location


# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)


# @require_scope_for_any_location(TRIP_WRITE)
def update_trip_stop_sequence(event, token_data=None, _allowed_locations=None):
    """
    Updates the sequence order of stops for a specific trip and returns the updated list.
    """
    try:
        payload = get_payload(event)
        trip_id = payload.get('tripId')
        stop_updates = payload.get('stopUpdates', [])

        if not trip_id or not stop_updates:
            return error_response(
                error="Failed", 
                status_code=400, 
                details="Missing required parameters: tripId or stopUpdates."
            )

        with postgres_c.begin() as connection:
            # 1. Authorization Check
            if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                return error_response(
                    error="Failed", 
                    status_code=403, 
                    details="Forbidden: You do not have permission to modify this trip."
                )

            # 2. Validate Trip Status
            status_sql = text(f"SELECT trip_status FROM {HYPERDRIVE_SCHEMA}.trip WHERE trip_id = :trip_id")
            status_res = connection.execute(status_sql, {'trip_id': trip_id}).fetchone()
            
            if not status_res:
                 return error_response(error="Failed", status_code=404, details="Trip not found")
            
            if status_res[0] == 'Ended':
                 return error_response(
                     error="Failed", 
                     status_code=400, 
                     details="Cannot modify sequence: Trip has already Ended."
                )

            # 3. Perform Updates
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET 
                    sequence_order = :new_seq,
                    updated_at = CURRENT_TIMESTAMP,
                    updated_by = :user_id
                WHERE 
                    trip_id = :trip_id 
                    AND loc = :stop_code 
                    AND sequence_order = :current_seq
            """)

            user_id = token_data.get('employee_id') if token_data else 'system'
            updated_count = 0
            successful_updates = [] # List to store details of updated stops

            for update in stop_updates:
                params = {
                    'trip_id': trip_id,
                    'stop_code': update['stopCode'],
                    'current_seq': update['currentSequence'],
                    'new_seq': update['newSequence'],
                    'user_id': user_id
                }
                
                result = connection.execute(update_sql, params)
                if result.rowcount == 0:
                    logger.warning(f"Failed to update sequence for trip {trip_id}, stop {update['stopCode']}, seq {update['currentSequence']}")
                else:
                    updated_count += 1
                    # Record the successful update details
                    successful_updates.append({
                        "stopCode": update['stopCode'],
                        "sequenceOrder": update['newSequence']
                    })
            
            # NEW: Fetch all stops to return the final order with details
            fetch_all_sql = text(f"""
                SELECT 
                    tt.track_id,
                    tt.status,
                    tt.is_active,
                    ml.latitude,
                    tt.loc,
                    ml.loc_name,
                    ml.longitude,
                    tt.nonops_reason,
                    tt.loc_arr_act,
                    tt.sequence_order,
                    tt.loc_dep_act
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                INNER JOIN master.loc ml ON tt.loc = ml.loc
                WHERE tt.trip_id = :trip_id
                AND tt.loc_type = 'stop'
                ORDER BY tt.sequence_order
            """)
            all_stops = connection.execute(fetch_all_sql, {'trip_id': trip_id}).fetchall()
            
            final_sequence = []
            for row in all_stops:
                final_sequence.append({
                    "trackId": row[0],
                    "status": row[1],
                    "isActive": row[2],
                    "latitude": str(row[3]) if row[3] is not None else None,
                    "stopCode": row[4],
                    "stopName": row[5],
                    "longitude": str(row[6]) if row[6] is not None else None,
                    "nonOpsReason": row[7],
                    "arrivalActual": str(row[8]) if row[8] else None,
                    "sequenceOrder": row[9],
                    "departureActual": str(row[10]) if row[10] else None
                })

        logger.info(f"Updated sequence for {updated_count} stops in trip {trip_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "updatedCount": updated_count,
                "updatedStops": successful_updates, # Return the list of updated stops
                "finalSequence": final_sequence
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error updating trip sequence: {str(e)}", exc_info=True)
        return error_response(
            error="Failed", 
            status_code=500, 
            details=f"An unexpected error occurred: {str(e)}"
        )

@require_scope_or_location([TRIP_WRITE])
def update_trip_status(event, token_data, _is_global=False, _allowed_locations=None):
    """
    Updates the status of a trip.
    Validates that a vehicle is assigned before allowing status 'InTransit'.
    """
    try:
        print("_is_global", _is_global)
        print("_allowed_locations", _allowed_locations)
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        status = payload.get('status')
        
        # Extract user_id for audit trail
        user_id = token_data.get('employee_id') if token_data else 'system'

        if not trip_id or not status:
            return error_response("Failed", 400, "Missing required parameters: tripId or status")

        with postgres_c.begin() as connection:
            # Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )
            # 1. Fetch current trip details to validate
            check_sql = text(f"""
                SELECT vehicle_id 
                FROM {HYPERDRIVE_SCHEMA}.trip 
                WHERE trip_id = :trip_id AND is_active IS TRUE
            """)
            
            current_trip = connection.execute(check_sql, {'trip_id': trip_id}).fetchone()

            if not current_trip:
                return error_response("Failed", 404, f"Trip with ID {trip_id} not found.")

            vehicle_id = current_trip[0]

            # 2. Enforce Business Rule: Vehicle Check
            # Check if trying to start transit without a vehicle
            if status == 'InTransit' and not vehicle_id:
                return error_response(
                    error="Failed", 
                    status_code=400, 
                    details="Cannot change status to 'InTransit': No vehicle assigned to this trip."
                )

            # 3. Perform the Update
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET 
                    trip_status = :status,
                    updated_by = :user_id,
                    updated_at = CURRENT_TIMESTAMP
                WHERE trip_id = :trip_id
            """)

            params = {
                'trip_id': trip_id,
                'status': status,
                'user_id': user_id
            }

            connection.execute(update_sql, params)

            # 4. Perform the Update for trip_track
            update_tt_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET
                    loc_arr_act = CURRENT_TIMESTAMP,
                    loc_dep_act = CURRENT_TIMESTAMP,
                    status = 'Completed',
                    updated_by = :user_id,
                    updated_at = CURRENT_TIMESTAMP
                WHERE trip_id = :trip_id
                AND loc_type = 'source'
            """)

            params = {
                'trip_id': trip_id,
                'user_id': user_id
            }

            connection.execute(update_tt_sql, params)

        logger.info(f"Updated trip ID {trip_id} to status '{status}' by user {user_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "tripStatus": status,
                "updatedBy": user_id
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")
    
@require_scope_or_location([TRIP_WRITE])
def update_trip_track(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Marks trip status at a specific stop in a secure and robust manner.
    """
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        loc = payload.get('storeId')
        status = payload.get('status')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )
            # Check the current trip track record
            check_sql = text(f"""
                SELECT tt.loc_arr_act, tt.loc_dep_act, tt.sequence_order
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                WHERE tt.trip_id = :trip_id
                AND tt.loc = :loc
            """)

            current_record = connection.execute(check_sql, {'trip_id': trip_id, 'loc': loc}).fetchone()

            if not current_record:
                return error_response(error="Failed", details=f"Active trip track not found for trip {trip_id}, store {loc}", status_code=404)

            existing_arrival, existing_departure, seq_order = current_record

            # --- DISPATCH BEFORE ARRIVAL CHECK ---
            if status == 'dispatched' and not existing_arrival:
                return error_response(error="Failed", details="Cannot dispatch - arrival must be recorded first.", status_code=400)

            # --- NEW CHECK: PREVENT REPEATED ARRIVALS ---
            if status == 'arrived' and existing_arrival is not None:
                return error_response(error="Failed", details="Arrival for this location has already been recorded.", status_code=409)

            # --- NEW CHECK: PREVENT REPEATED DISPATCH ---
            if status == 'dispatched' and existing_departure is not None:
                return error_response(error="Failed", details="Dispatch for this location has already been recorded.", status_code=409)

            # Check for previous incomplete stops
            if seq_order > 1:
                previous_incomplete_sql = text(f"""
                    SELECT count(*)
                    FROM {HYPERDRIVE_SCHEMA}.trip_track
                    WHERE trip_id = :trip_id
                    AND sequence_order < :sequence_order
                    AND is_active IS TRUE
                    AND NOT (
                        (loc_arr_act IS NOT NULL AND loc_dep_act IS NOT NULL)
                    )
                """)

                incomplete_stops_count = connection.execute(previous_incomplete_sql, {'trip_id': trip_id, 'sequence_order': seq_order}).scalar()

                if incomplete_stops_count and incomplete_stops_count > 0:
                    return error_response(error="Failed", details=f"Cannot update. Previous stops must be completed first.", status_code=400)

            # Check if doc_gen is required from shipment table -- enable once schema access is granted
            # is_doc_gen_req = text(f"""
            #         SELECT count(*)
            #         FROM {TRAN_SCHEMA}.shipment
            #         WHERE from_loc = :loc
            #         AND ship_date::date = CURRENT_DATE
            #     """)

            # doc_get_count = connection.execute(is_doc_gen_req, {'loc': loc}).scalar()

            # if doc_get_count > 0:
            #     return error_response(error="Failed", details=f"Cannot Dispatch. Document generation is required for {loc} before dispatch for current date.", status_code=400)

            params = {
                'trip_id': trip_id,
                'loc': loc,
                'status': status,
                'user_id': user_id
            }

            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET
                    loc_arr_act = CASE WHEN :status = 'arrived' AND loc_arr_act IS NULL THEN CURRENT_TIMESTAMP ELSE loc_arr_act END,
                    loc_dep_act = CASE WHEN :status = 'dispatched' AND loc_dep_act IS NULL THEN CURRENT_TIMESTAMP ELSE loc_dep_act END,
                    status = CASE
                        WHEN :status = 'arrived' THEN 'Arrived'
                        WHEN :status = 'dispatched' THEN 'Completed'
                        ELSE status
                    END,
                    updated_by = :user_id
                WHERE trip_id = :trip_id AND loc = :loc
            """)

            result = connection.execute(update_sql, params)

            if result.rowcount == 0:
                return error_response(error="Failed", details="Failed to update trip status. Trip is already marked Arrived or Dispatched", status_code=500)

            logger.info(f"Updated trip status to '{status}' for trip {trip_id}, store {loc}, sequence {seq_order}")

            res =  {
                "statusCode": 200,
                "msg": "Success",
                "result": {"tripId": trip_id, "storeId": loc, "status": status, "sequenceOrder": seq_order}
            }
            return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error updating trip status: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=str(e))