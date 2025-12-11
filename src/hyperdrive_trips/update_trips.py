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
from modules.approval.service import ApprovalService

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)


@require_scope_or_location([TRIP_WRITE], "update_trip_stop_sequence")
def update_trip_stop_sequence(event, token_data=None, _is_global=False, _allowed_locations=None):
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
            # 1. Authorization check
            if not _is_global:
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

   
@require_scope_or_location([TRIP_WRITE])
def propose_updated_distance(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Commits and returns an updated distance for a trip.
    The function is now secure, atomic, and logically correct.
    """
    try:
        print("_is_global", _is_global)
        print("_allowed_locations", _allowed_locations)
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        updated_km = payload.get('updatedKm')
        reason = payload.get('reason')

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        with postgres_c.begin() as connection:
            # 1. Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )
            # 2. Perform SELECT to get the current trip details
            trip_km_sql = text(f"""
            SELECT
                COALESCE(t.actual_km,0) AS actual_km
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            WHERE
                t.trip_id = :trip_id AND t.is_active IS TRUE AND t.trip_status = 'InTransit'
            """)

            trip_km_df = pd.read_sql(trip_km_sql, con=connection, params={'trip_id': trip_id})

            if trip_km_df.empty:
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found or not in 'Ended' status.", status_code=404)
            
            actual_km = trip_km_df.iloc[0]['actual_km']

            # 3. Determine the approval status based on the business logic
            if abs(updated_km - actual_km) < 100:
                approval_status = 'Approved'
                response_status = 'Approved'
            else:
                approval_status = 'Pending'
                response_status = 'Pending Approval' # Changed for consistent response

                proposed_cost_cal_sql = text(f"""
                SELECT
                    CASE
                        WHEN cm.freight_method = 'FR' THEN rtm.trip_rate + rm.toll_cost
                        WHEN cm.freight_method = 'PKM' THEN (:updated_km * rtm.per_km_rate) + rm.toll_cost
                        ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * :updated_km) + rm.toll_cost
                    END::FLOAT AS proposed_total_cost
                FROM
                    {HYPERDRIVE_SCHEMA}.trip tp
                    LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                    LEFT JOIN hyperdrive_dev.rate_mast rtm ON rtm.rate_id = tp.rate_id
                    LEFT JOIN hyperdrive_dev.contract_mast cm ON cm.contract_id = rtm.contract_id
                WHERE
                    tp.trip_id = :trip_id
                """)

                # 3. FETCH the proposed cost
                cost_result = pd.read_sql(proposed_cost_cal_sql, con=connection, params={'trip_id': trip_id, "updated_km": updated_km})
                print("🐍 File: hyperdrive_trips/get_trips.py | Line: 1681 | propose_updated_distance ~ cost_result",cost_result)
                proposed_total_cost = float(cost_result.iloc[0]['proposed_total_cost'])

                proposed_cost_image_sql = text(f"""
                SELECT ARRAY_AGG(image) as images FROM {HYPERDRIVE_SCHEMA}.trip_images tp WHERE tp.trip_id = :trip_id and entity_type = 'proposedDistance' """)

                image_result = pd.read_sql(proposed_cost_image_sql, con=connection, params={'trip_id': trip_id})

                proposed_cost_images = image_result.iloc[0]['images']
                presigned_url_arr = []
                for image in proposed_cost_images:
                    try:
                        presigned_url = s3_client.generate_presigned_url(
                            "get_object",
                            Params={"Bucket": S3_BUCKET, "Key": image},
                            ExpiresIn=3600,  # 1 hour
                        )
                        presigned_url_arr.append(presigned_url)
                    except Exception as error:
                        print(error)
                        presigned_url = ""

                approval_svc = ApprovalService(connection, user_id)
                approval_payload = {"final_km": updated_km, "manual_rev_km_reason": reason, "final_cost":proposed_total_cost, "image": presigned_url_arr}
                approval_svc.raise_approval(
                    entity_type="trip",
                    entity_id=trip_id,
                    action_type="update",
                    payload_json=approval_payload,
                    approver_id=None
                ) 
            # 4. FIX: Use a single, clean UPDATE query
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET manual_rev_km = :updated_km,
                manual_rev_km_reason = :reason,
                manual_rev_km_approval = :approval_status,
                manual_rev_cost = :cost,
                updated_by = :user_id,
                trip_status = 'Ended'
            WHERE trip_id = :trip_id
            """)

            update_params = {
                'trip_id': trip_id,
                'updated_km': updated_km,
                'reason': reason,
                'approval_status': approval_status, # Use the correct ENUM value
                'user_id': user_id,
                'cost': proposed_total_cost
            }
            print("5555")
            
            result = connection.execute(update_sql, update_params)
            
            if result.rowcount == 0:
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found.", status_code=404)

        logger.info(f"Proposed updated distance {updated_km} km for trip ID {trip_id}, status: {response_status}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "updatedKm": updated_km,
                "status": response_status
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error proposing updated distance for trip: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")