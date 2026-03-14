import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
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

def _get_or_fetch_distance(s, from_loc: int, to_loc: int) -> tuple[float, int]:
    if from_loc == to_loc:
        return 0, 0
    sel = text(f"""
        SELECT distance_google AS distance_km, duration_google AS duration_min
        FROM {HYPERDRIVE_SCHEMA}.distance_matrix
        WHERE from_loc = :from_loc AND to_loc = :to_loc
        LIMIT 1
    """)
    row = s.execute(sel, {"from_loc": from_loc, "to_loc": to_loc}).mappings().first()
    if row and row.get("distance_km") is not None:
        return float(row["distance_km"]), int(row["duration_min"] or 0)

def calculate_updated_distance(stops_sorted):

    stops_list = [stop.get("stopCode") for stop in stops_sorted if stop.get("isActive") == True]
    total_min, total_km = 0, 0
    for i, loc_id in enumerate(stops_list):
        if i == 0:
            distance_km = 0 
            duration_min = 0
            continue
        from_loc = int(stops_list[i - 1])
        to_loc   = int(stops_list[i])

        with DBSession() as session:
            distance_km, duration_min = _get_or_fetch_distance(session, from_loc, to_loc)
        total_km  += distance_km
        total_min += duration_min
    return total_km, total_min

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
                    updated_at = timezone('Asia/Kolkata', NOW()),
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
                    tt.loc_dep_act,
                    tt.loc_type
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                INNER JOIN master.loc ml ON tt.loc = ml.loc
                WHERE tt.trip_id = :trip_id
                -- AND tt.loc_type = 'stop'
                ORDER BY tt.sequence_order
            """)
            all_stops = connection.execute(fetch_all_sql, {'trip_id': trip_id}).fetchall()
            
            final_sequence = []
            stops = []
            for row in all_stops:
                stops.append({"stopCode":row[4], "isActive":row[2]})
                if row[11] == "stop":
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

            total_km, total_min = calculate_updated_distance(stops)
            
            update_trip_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET nonops_rev_km = :total_km,
                nonops_rev_time = :total_min
                WHERE trip_id = :trip_id
            """)
            
            connection.execute(update_trip_sql, {
                'total_km': total_km,
                'total_min': total_min,
                'trip_id': trip_id
            })

        logger.info(f"Updated Trip {trip_id}: new dist={total_km}km, time={total_min}min")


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
        logger.info(f"Error updating trip sequence: {str(e)}", exc_info=True)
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
        is_coloc = payload.get('isCoLoc', False)
        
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

            # check if it is really coloc trip dispatch
            coloc_sql = text(f"""
                SELECT DISTINCT l.invoicing_loc
                FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                LEFT JOIN master.loc l ON tt.loc = l.loc
                WHERE tt.trip_id = :trip_id
                AND tt.sequence_order IN (1, 2)
            """)

            colo_num = connection.execute(coloc_sql, {'trip_id': trip_id}).fetchall()

            if len(colo_num) != 1:
                is_coloc = False
                
            source_loc_sql = text(f"""
                SELECT loc 
                FROM {HYPERDRIVE_SCHEMA}.trip_track 
                WHERE trip_id = :trip_id AND sequence_order = 1
            """)
            source_loc_res = connection.execute(source_loc_sql, {'trip_id': trip_id}).fetchone()
            trip_source = source_loc_res[0] if source_loc_res else None
            is_limited_loc = (trip_source is not None and int(trip_source) in [833, 342])

            # 3. Perform the Update
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET 
                    trip_status = :status,
                    updated_by = :user_id,
                    updated_at = timezone('Asia/Kolkata', NOW()),
                    trip_start_time = timezone('Asia/Kolkata', NOW())
                WHERE trip_id = :trip_id
            """)

            params = {
                'trip_id': trip_id,
                'status': status,
                'user_id': user_id
            }

            connection.execute(update_sql, params)

            if status == 'InTransit':
                # 4. Perform the Update for trip_track
                if is_coloc:
                    update_tt_sql = text(f"""
                    UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                    SET
                        loc_arr_act = timezone('Asia/Kolkata', NOW()),
                        loc_dep_act = timezone('Asia/Kolkata', NOW()),
                        status = 'Completed',
                        pl_open = CASE 
                                    WHEN :is_limited = TRUE THEN TRUE 
                                    ELSE pl_open 
                                  END,
                        updated_by = :user_id,
                        updated_at = timezone('Asia/Kolkata', NOW())
                    WHERE trip_id = :trip_id
                    AND (loc_type = 'source' OR sequence_order = 2)
                    """)
                    params = {
                        'trip_id': trip_id,
                        'user_id': user_id,
                        'is_limited': is_limited_loc
                    }

                    connection.execute(update_tt_sql, params)

                    
                else:
                    update_tt_sql = text(f"""
                        UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                        SET
                            loc_arr_act = timezone('Asia/Kolkata', NOW()),
                            loc_dep_act = timezone('Asia/Kolkata', NOW()),
                            status = 'Completed',
                            pl_open = TRUE,
                            updated_by = :user_id,
                            updated_at = timezone('Asia/Kolkata', NOW())
                        WHERE trip_id = :trip_id
                        AND loc_type = 'source'
                    """)

                    params = {
                        'trip_id': trip_id,
                        'user_id': user_id
                    }

                    connection.execute(update_tt_sql, params)

                # Check all the trip track records with loc_type = 'FC' and mark their status
                next_fc_sql = text(f"""
                    SELECT tt.track_id, tt.loc_arr_act, tt.loc_dep_act, tt.sequence_order
                    FROM {HYPERDRIVE_SCHEMA}.trip_track tt
                    LEFT JOIN master.loc l ON tt.loc = l.loc
                    WHERE tt.trip_id = :trip_id
                    AND tt.sequence_order > 1
                    AND l.loc_type = 'FC'
                """)

                if_fc_next_records = connection.execute(next_fc_sql, {'trip_id': trip_id}).fetchall()

                if not if_fc_next_records:
                    logger.info(f"No FC loc_type records found for trip {trip_id}")
                else:
                    logger.info(f"Found {len(if_fc_next_records)} FC loc_type record(s) for trip {trip_id}, marking as Completed")

                    # ✅ Update all FC stops to Completed with arrival and departure timestamps
                    update_fc_sql = text(f"""
                        UPDATE {HYPERDRIVE_SCHEMA}.trip_track tt
                        SET
                            loc_arr_act = CASE WHEN loc_arr_act IS NULL THEN timezone('Asia/Kolkata', NOW()) ELSE loc_arr_act END,
                            loc_dep_act = CASE WHEN loc_dep_act IS NULL THEN timezone('Asia/Kolkata', NOW()) ELSE loc_dep_act END,
                            status = 'Completed',
                            updated_by = :user_id,
                            updated_at = timezone('Asia/Kolkata', NOW())
                        FROM master.loc l
                        WHERE tt.loc = l.loc
                        AND tt.trip_id = :trip_id
                        AND tt.sequence_order > 1
                        AND l.loc_type = 'FC'
                    """)

                    connection.execute(update_fc_sql, {'trip_id': trip_id, 'user_id': user_id})
                    logger.info(f"Marked all FC stops as Completed for trip {trip_id}")

                # 5. Calculate and Update Cost
                cost_calc_sql = text(f"""
                    WITH CostCalc AS (
                        SELECT
                            tp.trip_id,
                            CASE
                                WHEN cm.freight_method = 'FR' THEN rtm.trip_rate
                                WHEN cm.freight_method = 'PKM' THEN (COALESCE(tp.rev_km, tp.actual_km) * rtm.per_km_rate)
                                ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * COALESCE(tp.rev_km, tp.actual_km))
                            END::FLOAT AS calculated_actual_cost,
                            CASE
                                WHEN cm.freight_method = 'FR' THEN COALESCE(tp.manual_rev_cost,rtm.trip_rate,0)  + COALESCE(rm.toll_cost, 0)
                                WHEN cm.freight_method = 'PKM' THEN (COALESCE(tp.rev_km, tp.actual_km) * rtm.per_km_rate) + COALESCE(rm.toll_cost, 0)
                                ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * COALESCE(tp.rev_km, tp.actual_km)) + COALESCE(rm.toll_cost, 0)
                            END::FLOAT AS calculated_total_cost
                        FROM
                            {HYPERDRIVE_SCHEMA}.trip tp
                            JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                            JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = tp.contract_id
                            JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON rtm.rate_id = tp.rate_id
                        WHERE
                            tp.trip_id = :trip_id
                    )
                    UPDATE {HYPERDRIVE_SCHEMA}.trip t
                    SET 
                        actual_cost = c.calculated_actual_cost,
                        tot_trip_cost = c.calculated_total_cost,
                        dispatched_by = :user_id
                    FROM CostCalc c
                    WHERE t.trip_id = c.trip_id
                """)
                connection.execute(cost_calc_sql, {'trip_id': trip_id, 'user_id': user_id})
                logger.info(f"Calculated and updated cost for trip {trip_id}")

        logger.info(f"Updated trip ID {trip_id} to status '{status}' by user {user_id}")

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "tripStatus": status,
                "updatedBy": user_id,
                "isColoc": is_coloc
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
        track_id = payload.get('trackId')
        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'
        photo_type = payload.get("photoType")
        s3_key = payload.get("s3Key")
        locked_padlock_s3_download_url = None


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
                AND tt.track_id = :track_id
            """)

            current_record = connection.execute(check_sql, {'trip_id': trip_id, 'track_id': track_id}).fetchone()

            if not current_record:
                return error_response(error="Failed", details=f"Active trip track not found for trip {trip_id}", status_code=404)

            existing_arrival, existing_departure, seq_order = current_record

            ### PADLOCK IMAGE CHECK ###
            trip_image_id = None
            if photo_type in ('lockedPadlock','padlock','stopSeal') and s3_key:
                from generate_s3_urls import validate_padlock_image
                if photo_type == 'stopSeal':
                    pass
                else:
                    extracted_text, err_res = validate_padlock_image(s3_key, trip_id)
                    if err_res:
                        return err_res
                    if s3_key:
                        try:
                            presigned_url = s3_client.generate_presigned_url(
                                'get_object',
                                Params={'Bucket': S3_BUCKET, 'Key': s3_key},
                                ExpiresIn=3600
                            )
                            locked_padlock_s3_download_url = presigned_url
                        except Exception as e:
                            locked_padlock_s3_download_url = None

                insert_sql = text(f"""
                    INSERT INTO {HYPERDRIVE_SCHEMA}.trip_images (image, entity_type, trip_id)
                    VALUES (:s3_key,:photo_type,:trip_id)
                    RETURNING id
                """)
                trip_image_id = connection.execute(insert_sql, {'s3_key': s3_key, 'photo_type': photo_type, 'trip_id': trip_id}).scalar()
            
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
                'track_id': track_id,
                'status': status,
                'user_id': user_id,
                'trip_image_id': trip_image_id
            }

            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET
                    loc_arr_act = CASE WHEN :status = 'arrived' AND loc_arr_act IS NULL THEN timezone('Asia/Kolkata', NOW()) ELSE loc_arr_act END,
                    loc_dep_act = CASE WHEN :status = 'dispatched' AND loc_dep_act IS NULL THEN timezone('Asia/Kolkata', NOW()) ELSE loc_dep_act END,
                    status = CASE
                        WHEN :status = 'arrived' THEN 'Arrived'
                        WHEN :status = 'dispatched' THEN 'Completed'
                        ELSE status
                    END,
                    trip_image_id = COALESCE(:trip_image_id, trip_image_id),
                    updated_by = :user_id
                WHERE trip_id = :trip_id AND track_id = :track_id
            """)

            result = connection.execute(update_sql, params)

            if result.rowcount == 0:
                return error_response(error="Failed", details="Failed to update trip status. Trip is already marked Arrived or Dispatched", status_code=500)

            logger.info(f"Updated trip status to '{status}' for trip {trip_id}, track {track_id}")

            res =  {
                "statusCode": 200,
                "msg": "Success",
                "result": {"tripId": trip_id, "trackId": track_id, "status": status, "tripImageId": trip_image_id, "lockedPadlockS3DownloadUrl": locked_padlock_s3_download_url }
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
        toll_cost = payload.get('tollCost')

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

            trip_km_sql = text(f"""
            SELECT
                COALESCE(t.manual_rev_km, t.nonops_rev_km, t.actual_km,0) AS actual_km, t.route_id
            FROM
                {HYPERDRIVE_SCHEMA}.trip t
            WHERE
                t.trip_id = :trip_id AND t.is_active IS TRUE AND t.trip_status = 'InTransit'
            """)

            trip_km_df = pd.read_sql(trip_km_sql, con=connection, params={'trip_id': trip_id})

            if trip_km_df.empty:
                return error_response(error="Failed", details=f"Trip with ID {trip_id} not found or not in 'Ended' status.", status_code=404)
            
            actual_km = trip_km_df.iloc[0]['actual_km']

            # Use provided toll_cost or fallback to existing trip toll_cost or route toll_cost
            toll_cost_val = toll_cost if toll_cost is not None else 0
            other_charges_val = payload.get('otherCharges') if payload.get('otherCharges') is not None else 0

            proposed_cost_cal_sql = text(f"""
            SELECT
                CASE
                    WHEN cm.freight_method = 'FR' THEN rtm.trip_rate
                    WHEN cm.freight_method = 'PKM' THEN (:updated_km * rtm.per_km_rate)
                    ELSE ((rtm.mg_amount::float / rtm.min_guarantee_km) * :updated_km)
                END::FLOAT AS proposed_freight_cost
            FROM
                {HYPERDRIVE_SCHEMA}.trip tp
                LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                LEFT JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON rtm.rate_id = tp.rate_id
                LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = rtm.contract_id
            WHERE
                tp.trip_id = :trip_id
            """)

            # 3. FETCH the proposed cost
            cost_result = pd.read_sql(proposed_cost_cal_sql, con=connection, params={
                'trip_id': trip_id, 
                "updated_km": updated_km,
                "toll_cost": toll_cost_val,
                "other_charges": other_charges_val
            })
            print("🐍 File: hyperdrive_trips/get_trips.py | Line: 1681 | propose_updated_distance ~ cost_result",cost_result)
            proposed_freight_cost = float(cost_result.iloc[0]['proposed_freight_cost'])

            if (updated_km - actual_km) < 10 and (updated_km - actual_km) < actual_km * 0.05:
                approval_status = 'Approved'
                response_status = 'Approved'
            else:
                approval_status = 'Pending'
                response_status = 'Pending Approval' # Changed for consistent response

                # proposed_cost_image_sql = text(f"""
                # SELECT ARRAY_AGG(image) as images FROM {HYPERDRIVE_SCHEMA}.trip_images tp WHERE tp.trip_id = :trip_id and entity_type = 'proposedDistance' """)

                # image_result = pd.read_sql(proposed_cost_image_sql, con=connection, params={'trip_id': trip_id})

                # proposed_cost_images = image_result.iloc[0]['images']
                # presigned_url_arr = []
                # for image in proposed_cost_images:
                #     try:
                #         presigned_url = s3_client.generate_presigned_url(
                #             "get_object",
                #             Params={"Bucket": S3_BUCKET, "Key": image},
                #             ExpiresIn=3600,  # 1 hour
                #         )
                #         presigned_url_arr.append(presigned_url)
                #     except Exception as error:
                #         print(error)
                #         presigned_url = ""

                # approval_svc = ApprovalService(connection, user_id)
                # approval_payload = {"final_km": updated_km, "manual_rev_km_reason": reason, "final_cost":proposed_total_cost, "image": presigned_url_arr}
                # approval_svc.raise_approval(
                #     entity_type="trip",
                #     entity_id=trip_id,
                #     action_type="update",
                #     payload_json=approval_payload,
                #     approver_id=None
                # ) 
            # 4. FIX: Use a single, clean UPDATE query
            update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET manual_rev_km = :updated_km,
                rev_km = :updated_km,
                manual_rev_km_reason = :reason,
                manual_rev_km_approval = :approval_status,
                manual_rev_cost = :cost,
                updated_by = :user_id,
                tot_trip_cost = CASE WHEN :approval_status = 'Approved' THEN (:cost + :toll_cost + :other_charges) ELSE tot_trip_cost END,
                toll_cost = :toll_cost,
                other_charges = :other_charges
            WHERE trip_id = :trip_id
            """)

            update_params = {
                'trip_id': trip_id,
                'updated_km': updated_km,
                'reason': reason,
                'approval_status': approval_status,
                'user_id': user_id,
                'cost': proposed_freight_cost,
                'toll_cost': toll_cost_val,
                'other_charges': other_charges_val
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
                "msg": f"Proposed updated distance {updated_km} km for trip ID {trip_id}, status: {response_status}"
            }
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.info(f"Error proposing updated distance for trip: {str(e)}")
        return error_response(error="Failed", status_code=500, details=f"An unexpected error occurred: {str(e)}")

@require_scope_or_location([TRIP_WRITE])
def mark_non_ops_trip(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Marks a trip as non-operational (inactive) or reactivates it (active).
    When isActive=False: Sets trip to NonOps status
    When isActive=True: Reactivates trip to its previous operational status
    """
    trip_id = None  # Initialize for error handling
    
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        is_active = payload.get('isActive')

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

            # Check current trip status
            trip_status_check_sql = text("""
                SELECT trip_status, is_active, is_nonops
                FROM {schema}.trip
                WHERE trip_id = :trip_id
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            trip_status_df = pd.read_sql(
                trip_status_check_sql, 
                con=connection, 
                params={'trip_id': trip_id}
            )
            
            if trip_status_df.empty:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Trip with ID {trip_id} not found."
                )
            
            current_status = trip_status_df.iloc[0]['trip_status']
            current_is_active = trip_status_df.iloc[0]['is_active']
            current_is_nonops = trip_status_df.iloc[0]['is_nonops']
            
            # Validate trip can be modified
            if current_status == 'Ended':
                return error_response(
                    error="Failed",
                    status_code=409,
                    details="Trip has already ended. Cannot modify status."
                )
            
            # Check if already in desired state
            if current_is_active == is_active:
                # Check if status matches too
                if (not is_active and current_status == 'NonOps') or (is_active and current_status != 'NonOps'):
                    logger.info(f"Trip {trip_id} is already in requested state: is_active={is_active}")
                    return to_proxy_response({
                        "statusCode": 200,
                        "msg": "Success",
                        "result": {
                            "tripId": trip_id,
                            "isActive": is_active,
                            "tripStatus": current_status,
                            "message": "Trip already in requested state"
                        }
                    })

            # Determine action based on is_active
            if is_active:
                # Reactivating trip - restore to previous operational status
                # Default to 'Created' if we can't determine previous status
                new_status = 'Created'  # Safe default for reactivation
                
                # If trip has vehicle assigned, it should go back to 'Assigned'
                vehicle_check_sql = text("""
                    SELECT vehicle_id
                    FROM {schema}.trip
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                vehicle_result = connection.execute(vehicle_check_sql, {'trip_id': trip_id}).fetchone()
                if vehicle_result and vehicle_result[0]:
                    new_status = 'Assigned'
                
                update_sql = text("""
                    UPDATE {schema}.trip
                    SET 
                        is_active = TRUE,
                        trip_status = :new_status,
                        is_nonops = FALSE,
                        updated_by = :user_id,
                        updated_at = timezone('Asia/Kolkata', NOW())
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                params = {
                    'trip_id': trip_id,
                    'new_status': new_status,
                    'user_id': user_id
                }
                
                action_msg = f"reactivated with status '{new_status}'"
                
            else:
                # Marking as non-ops (inactive)
                update_sql = text("""
                    UPDATE {schema}.trip
                    SET 
                        is_active = FALSE,
                        trip_status = 'NonOps',
                        is_nonops = TRUE,
                        updated_by = :user_id,
                        updated_at = timezone('Asia/Kolkata', NOW())
                    WHERE trip_id = :trip_id
                """.format(schema=HYPERDRIVE_SCHEMA))
                
                params = {
                    'trip_id': trip_id,
                    'user_id': user_id
                }
                
                new_status = 'NonOps'
                action_msg = "marked as non-ops"

            result = connection.execute(update_sql, params)
            
            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=500,
                    details=f"Failed to update trip {trip_id}. Trip may have been modified."
                )

            logger.info(
                f"Successfully {action_msg} trip {trip_id} (is_active={is_active}) by user {user_id}"
            )
        
        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "isActive": is_active,
                "tripStatus": new_status,
                "updatedBy": user_id,
                "action": "reactivated" if is_active else "marked_non_ops"
            }
        })

    except Exception as e:
        logger.error(f"Error updating trip status for trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to update trip status: {str(e)}"
        )
        
@require_scope_or_location([TRIP_WRITE])
def mark_non_ops_route(event, token_data=None, _is_global=False, _allowed_locations=None):
    """Mark a trip route as non-operational with reason and details."""
    trip_id = None  # Initialize for error handling

    try:
        # 1. Extract and validate payload
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        sequence_order = payload.get('sequenceOrder')
        stop_code = payload.get('stopCode')
        reason = payload.get('nonopsReason')
        details = payload.get('nonopsDetails', '')
        is_active = payload.get('isActive')

        # Validate required fields
        required_fields = {
            'tripId': trip_id,
            'sequenceOrder': sequence_order,
            'stopCode': stop_code,
            'nonopsReason': reason,
            'isActive': is_active
        }
        
        missing_fields = [k for k, v in required_fields.items() if v is None]
        if missing_fields:
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Missing required fields: {', '.join(missing_fields)}"
            )

        # Validate is_active is boolean
        if not isinstance(is_active, bool):
            return error_response(
                error="Failed",
                status_code=400,
                details="isActive must be a boolean value"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        # 2. Perform all database operations in a single, atomic transaction
        with postgres_c.begin() as connection:
            # 3. Authorization check - only if user doesn't have global access
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )

            # 4. Get current trip state and validate
            check_sql = text("""
                SELECT trip_status
                FROM {schema}.trip
                WHERE trip_id = :trip_id AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            current_record = connection.execute(check_sql, {'trip_id': trip_id}).fetchone()

            if not current_record:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Active trip not found with ID: {trip_id}"
                )

            trip_status = current_record[0]
            if trip_status not in ('Created', 'Assigned'):
                return error_response(
                    error="Failed",
                    status_code=400,
                    details=f"Non-ops cannot be marked for trip {trip_id}. Trip must be in 'Created', 'Assigned' state, currently '{trip_status}'."
                )

            if is_active is False:
                trip_date_sql = text(f"SELECT trip_date::date FROM {HYPERDRIVE_SCHEMA}.trip WHERE trip_id = :tid")
                trip_date = connection.execute(trip_date_sql, {"tid": trip_id}).scalar()

                track_sql = text(f"""
                    SELECT loc FROM {HYPERDRIVE_SCHEMA}.trip_track 
                    WHERE trip_id = :tid 
                    AND is_active = TRUE 
                    AND NOT (loc = :stop_code AND sequence_order = :sequence_order)
                    ORDER BY sequence_order
                """)
                new_seq = [str(row[0]) for row in connection.execute(track_sql, {
                    "tid": trip_id, 
                    "stop_code": stop_code, 
                    "sequence_order": sequence_order
                }).fetchall()]

                others_sql = text(f"""
                    SELECT t.trip_id, ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) as loc_seq
                    FROM {HYPERDRIVE_SCHEMA}.trip t
                    JOIN {HYPERDRIVE_SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id
                    WHERE t.trip_date::date = :tdate
                    AND t.trip_id != :tid
                    AND t.is_active = TRUE
                    AND t.trip_status IN ('Created', 'Assigned')
                    AND tt.is_active = TRUE
                    GROUP BY t.trip_id
                """)
                others = connection.execute(others_sql, {"tdate": trip_date, "tid": trip_id}).fetchall()
                
                for other_trip_id, other_seq in others:
                    other_seq_str = [str(loc) for loc in other_seq]
                    if other_seq_str == new_seq:
                         return error_response(
                             error="Failed",
                             status_code=400,
                             details="trips already exists with same route"
                         )

            # 5. Update trip track with non-ops information
            update_track_sql = text("""
                UPDATE {schema}.trip_track
                SET
                    is_active = :is_active,
                    nonops_reason = :reason,
                    nonops_details = :details,
                    updated_by = :user_id,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE trip_id = :trip_id 
                  AND loc = :stop_code 
                  AND sequence_order = :sequence_order
            """.format(schema=HYPERDRIVE_SCHEMA))

            track_params = {
                'trip_id': trip_id,
                'stop_code': stop_code,
                'sequence_order': sequence_order,
                'reason': reason if not is_active else None,  # Set to None if is_active is True
                'details': details if not is_active else None,  # Set to None if is_active is True
                'is_active': is_active,
                'user_id': user_id
            }

            result = connection.execute(update_track_sql, track_params)

            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"No matching active trip track found for trip {trip_id}, store {stop_code}, sequence {sequence_order}."
                )

            logger.info(
                f"Successfully marked non-ops for trip {trip_id}, store {stop_code}, "
                f"sequence {sequence_order} by user {user_id}"
            )

            # 6. Recalculate trip distance based on active stops
            all_stops_sql = text(f"""
                SELECT loc, is_active, sequence_order 
                FROM {HYPERDRIVE_SCHEMA}.trip_track 
                WHERE trip_id = :trip_id 
                ORDER BY sequence_order ASC
            """)
            stops_rows = connection.execute(all_stops_sql, {'trip_id': trip_id}).fetchall()
            
            # Convert to list of dicts for the helper function
            stops_list = [{'stopCode': r[0], 'isActive': r[1]} for r in stops_rows]

            total_km, total_min = calculate_updated_distance(stops_list)
            
            # 7. Update the Trip with new distance
            # if total_km >= 0:
            update_trip_sql = text(f"""
                WITH CostCalc AS (
                    SELECT
                        tp.trip_id,
                        COALESCE(tp.manual_rev_km, :total_km) AS calculated_rev_km,
                        CASE
                            WHEN cm.freight_method = 'FR' THEN rtm.trip_rate
                            WHEN cm.freight_method = 'PKM' THEN (COALESCE(tp.manual_rev_km, :total_km) * rtm.per_km_rate)
                            ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * COALESCE(tp.manual_rev_km, :total_km))
                        END::FLOAT AS calculated_actual_cost,
                        CASE
                            WHEN cm.freight_method = 'FR' THEN COALESCE(tp.manual_rev_cost,rtm.trip_rate,0) + COALESCE(tp.toll_cost, rm.toll_cost, 0) + COALESCE(tp.other_charges, 0)
                            WHEN cm.freight_method = 'PKM' THEN (COALESCE(tp.manual_rev_km, :total_km) * rtm.per_km_rate) + COALESCE(tp.toll_cost, rm.toll_cost, 0) + COALESCE(tp.other_charges, 0)
                            ELSE ((rtm.mg_amount / rtm.min_guarantee_km) * COALESCE(tp.manual_rev_km, :total_km)) + COALESCE(tp.toll_cost, rm.toll_cost, 0) + COALESCE(tp.other_charges, 0)
                        END::FLOAT AS calculated_total_cost
                    FROM
                        {HYPERDRIVE_SCHEMA}.trip tp
                        LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast rm ON rm.route_id = tp.route_id
                        LEFT JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON rtm.rate_id = tp.rate_id
                        LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = rtm.contract_id
                    WHERE
                        tp.trip_id = :trip_id
                )
                UPDATE {HYPERDRIVE_SCHEMA}.trip t
                SET nonops_rev_km = :total_km,
                    nonops_rev_time = :total_min,
                    rev_km = c.calculated_rev_km,
                    actual_cost = COALESCE(c.calculated_actual_cost, t.actual_cost),
                    tot_trip_cost = COALESCE(c.calculated_total_cost, t.tot_trip_cost),
                    updated_at = timezone('Asia/Kolkata', NOW())
                FROM CostCalc c
                WHERE t.trip_id = c.trip_id
            """)
            connection.execute(update_trip_sql, {
                'total_km': float(total_km), 
                'trip_id': trip_id, 
                'total_min': total_min
            })
            logger.info(f"Recalculated distance for trip {trip_id}: {total_km} km")

            response_result = {
                "tripId": trip_id,
                "stopCode": stop_code,
                "sequenceOrder": sequence_order,
                "reason": reason,
                "details": details,
                "isActive": is_active,
                "updatedBy": user_id
            }

            return to_proxy_response({
                "statusCode": 200,
                "msg": "Success",
                "result": response_result
            })

    except Exception as e:
        logger.error(f"Error marking non-ops route for trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to mark non-ops route: {str(e)}"
        )


@require_scope_or_location([TRIP_WRITE])
def assign_vehicle(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Assigns vehicle_id and a corresponding rate_id to a trip.
    """
    try:
        payload = get_payload(event)

        trip_id = payload.get('tripId')
        vehicle_id = payload.get('vehicleId')
        contract_id = payload.get('contractId', None)
        vendor_id = payload.get('vendorId')
        driver_ph_no = payload.get('driverPhNo')
        is_market_vehicle = payload.get('isMarketVehicle')

        # Validate required fields
        if trip_id is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: tripId"
            )
        
        if vehicle_id is None:
            return error_response(
                error="Failed",
                status_code=400,
                details="Missing required field: vehicleId"
            )

        # Extract user ID from token data
        user_id = token_data.get('employee_id') if token_data else 'unknown'

        active_statuses = ('R2D', 'InTransit', 'Assigned')

        with postgres_c.begin() as connection:
            # Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )

            # 1. Check if the vehicle exists and is available
            available_check_sql = text("""
                SELECT 1
                FROM {schema}.fleet_mast fm
                WHERE fm.is_active IS TRUE
                  AND fm.fleet_id = :vehicle_id
                  AND NOT EXISTS (
                    SELECT 1
                    FROM {schema}.trip t
                    WHERE t.vehicle_id = fm.fleet_id
                      AND t.is_active IS TRUE
                      AND t.trip_status IN :active_statuses
                      AND t.trip_id != :trip_id
                  )
            """.format(schema=HYPERDRIVE_SCHEMA))

            available_params = {
                'vehicle_id': vehicle_id,
                'trip_id': trip_id,
                'active_statuses': active_statuses
            }
            available_df = pd.read_sql(available_check_sql, con=connection, params=available_params)
            
            if available_df.empty:
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"Vehicle {vehicle_id} is not available or is currently assigned to an active trip."
                )

            # 2. Check if the trip exists and is in a valid state for assignment
            trip_status_check_sql = text("""
                SELECT trip_status, vehicle_id
                FROM {schema}.trip
                WHERE trip_id = :trip_id
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            trip_df = pd.read_sql(trip_status_check_sql, con=connection, params={'trip_id': trip_id})
            
            if trip_df.empty:
                return error_response(
                    error="Failed",
                    status_code=404,
                    details=f"Active trip not found with ID: {trip_id}"
                )
            
            current_status = trip_df.iloc[0]['trip_status']
            current_vehicle_id = trip_df.iloc[0]['vehicle_id']
            
            # Validate trip status
            valid_statuses = ['Created', 'Assigned']
            if current_status not in valid_statuses:
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"Trip is in '{current_status}' state. Vehicle can only be assigned to trips in 'Created' or 'Assigned' state."
                )
            
            # Check if already assigned to the same vehicle
            if current_vehicle_id == vehicle_id:
                logger.info(f"Trip {trip_id} is already assigned to vehicle {vehicle_id}")
                return to_proxy_response({
                    "statusCode": 200,
                    "msg": "Success",
                    "result": {
                        "tripId": trip_id,
                        "vehicleId": vehicle_id,
                        "message": "Trip already assigned to this vehicle"
                    }
                })
                
            # Fetch route_id
            route_id_sql = text("""
            SELECT
                route_id,
                is_adhoc_fr
            FROM
                {schema}.trip
            WHERE trip_id = :trip_id
            """.format(schema=HYPERDRIVE_SCHEMA))

            route_df = pd.read_sql(route_id_sql, con=connection, params={'trip_id': trip_id})
            route_id = int(route_df.iloc[0]['route_id'])
            is_fr = route_df.iloc[0]['is_adhoc_fr']

            # Fetch freight_method
            freight_method = None
            if not is_fr:
                freight_method_sql = text("""
                SELECT
                    cm.freight_method
                FROM
                    {schema}.contract_mast cm
                WHERE contract_id = :contract_id
                """.format(schema=HYPERDRIVE_SCHEMA))

                contract_df = pd.read_sql(freight_method_sql, con=connection, params={'contract_id': contract_id})
                freight_method = contract_df.iloc[0]['freight_method']

            # 3. Fetch the rate_id
            if freight_method == 'FR':
                if not is_fr:
                    rate_id_check_sql = text("""
                    SELECT
                        rate_id
                    FROM
                        {schema}.rate_mast rtm
                        JOIN {schema}.contract_mast cm ON cm.contract_id = rtm.contract_id
                        JOIN {schema}.fleet_mast fm ON fm.vendor_id = cm.vendor_id
                    WHERE
                        cm.contract_id = :contract_id
                        AND fm.payload_wt BETWEEN rtm.payload_capacity_min AND rtm.payload_capacity_max
                        AND CURRENT_DATE BETWEEN rtm.effective_from AND rtm.effective_to
                        AND rtm.trip_rate_route_id = :route_id
                        AND fm.fleet_id = :fleet_id
                    """.format(schema=HYPERDRIVE_SCHEMA))

                    rate_id_check_params = {
                        'contract_id': contract_id,
                        'fleet_id': vehicle_id,
                        'route_id': route_id
                    }
                    print("🐍 File: hyperdrive_trips/get_trips.py | Line: 993 | assign_vehicle ~ rate_id_check_params",rate_id_check_params)

                    rate_df = pd.read_sql(rate_id_check_sql, con=connection, params=rate_id_check_params)
                else:
                    pass
                
            else:
                rate_id_check_sql = text("""
                SELECT
                    rate_id
                FROM
                    {schema}.rate_mast rtm
                    JOIN {schema}.contract_mast cm ON cm.contract_id = rtm.contract_id
                    JOIN {schema}.fleet_mast fm ON fm.vendor_id = cm.vendor_id
                WHERE
                    cm.contract_id = :contract_id
                    AND fm.payload_wt BETWEEN rtm.payload_capacity_min AND rtm.payload_capacity_max
                    AND CURRENT_DATE BETWEEN rtm.effective_from AND rtm.effective_to
                    AND fm.fleet_id = :fleet_id
                """.format(schema=HYPERDRIVE_SCHEMA))

                rate_id_check_params = {
                    'contract_id': contract_id,
                    'fleet_id': vehicle_id
                }
                print("🐍 File: hyperdrive_trips/get_trips.py | Line: 993 | assign_vehicle ~ rate_id_check_params",rate_id_check_params)

                rate_df = pd.read_sql(rate_id_check_sql, con=connection, params=rate_id_check_params)
            
            rate_id = None
            if is_fr or is_market_vehicle:
                pass
            else:
                if rate_df.empty or pd.isna(rate_df.iloc[0]['rate_id']):
                    return error_response(
                        error="Failed",
                        status_code=409,
                        details=f"No valid rate configuration found for vehicle {vehicle_id} and trip {trip_id}. Please verify contract and rate master data."
                    )
                
                rate_id = int(rate_df.iloc[0]['rate_id'])

            # 4. Update the trip record
            update_sql = text("""
                UPDATE {schema}.trip
                SET 
                    vehicle_id = :vehicle_id,
                    trip_status = 'Assigned',
                    rate_id = :rate_id,
                    contract_id = :contract_id,
                    driver_ph_no = :driver_ph_no,
                    updated_by = :user_id,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE trip_id = :trip_id
                  AND is_active IS TRUE
            """.format(schema=HYPERDRIVE_SCHEMA))
            
            update_params = {
                'trip_id': trip_id,
                'vehicle_id': vehicle_id,
                'rate_id': rate_id,
                'vendor_id': vendor_id,
                'contract_id': contract_id,
                'driver_ph_no': driver_ph_no,
                'user_id': user_id
            }
            
            result = connection.execute(update_sql, update_params)
            
            if result.rowcount == 0:
                return error_response(
                    error="Failed",
                    status_code=500,
                    details=f"Failed to update trip {trip_id}. Trip may have been modified by another process."
                )

            logger.info(
                f"Successfully assigned vehicle {vehicle_id} (rate_id: {rate_id}) to trip {trip_id} by user {user_id}"
            )

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "vehicleId": vehicle_id,
                "rateId": rate_id,
                "driverPhNo": driver_ph_no,
                "tripStatus": "Assigned",
                "updatedBy": user_id
            }
        })

    except Exception as e:
        logger.error(f"Error assigning vehicle to trip {trip_id}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to assign vehicle: {str(e)}"
        )

@require_scope_or_location([TRIP_WRITE])
def add_market_vehicle(event, token_data=None, _is_global=False, _allowed_locations=None):
    """
    Adds a market vehicle to fleet_mast.
    """
    logger.info("Adding market vehicle to fleet_mast")
    payload = get_payload(event)
    trip_id = payload.get("tripId")
    vehicle_num = payload.get("vehicleNum")
    vendor_id = payload.get("vendorId")
    vehicle_type = payload.get("vehicleType")
    payload_wt = payload.get("payloadWt")
    volume_cft = payload.get("volumeCft")
    trip_cost = payload.get("tripCost")
    user_id = token_data.get('employee_id') if token_data else None

    try:
        with postgres_c.begin() as connection:
            # Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )

            # Check if the vehicle already exists in fleet_mast
            fleet_check_sql = text(f"""
                SELECT 
                    fleet_id, 
                    vehicle_num,
                    is_active
                FROM {HYPERDRIVE_SCHEMA}.fleet_mast
                WHERE vehicle_num = :vehicle_num
            """)
            fleet_result = connection.execute(
                fleet_check_sql, 
                {"vehicle_num": vehicle_num}
            ).fetchone()
            
            if fleet_result:
                fleet_id = fleet_result[0]
                is_active = fleet_result[2]
                
                logger.warning(f"Vehicle {vehicle_num} already exists in fleet_mast with fleet_id {fleet_id}")
                return error_response(
                    error="Failed",
                    status_code=409,
                    details=f"Vehicle {vehicle_num} already exists in fleet_mast with fleet_id {fleet_id}"
                )
            
            # Insert new market vehicle into fleet_mast
            insert_fleet_sql = text(f"""
                INSERT INTO {HYPERDRIVE_SCHEMA}.fleet_mast (
                    vehicle_num,
                    vendor_id,
                    vehicle_type,
                    payload_wt,
                    volume_cft,
                    is_market_vehicle,
                    gps_device_number,
                    approval_status,
                    is_active,
                    created_at,
                    updated_at,
                    created_by,
                    updated_by
                )
                VALUES (
                    :vehicle_num,
                    :vendor_id,
                    :vehicle_type,
                    :payload_wt,
                    :volume_cft,
                    TRUE,
                    '',
                    'approved',
                    TRUE,
                    timezone('Asia/Kolkata', NOW()),
                    timezone('Asia/Kolkata', NOW()),
                    :user_id,
                    :user_id
                )
                RETURNING fleet_id, vehicle_num
            """)
            
            result = connection.execute(
                insert_fleet_sql,
                {
                    "vehicle_num": vehicle_num,
                    "vehicle_type": vehicle_type,
                    "vendor_id": vendor_id,
                    "payload_wt": payload_wt,
                    "volume_cft": volume_cft,
                    "user_id": user_id
                }
            ).fetchone()
            
            fleet_id = result[0]
            # Insert cost into trip table
            update_trip_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET actual_cost = :trip_cost,
                tot_trip_cost = :trip_cost
                WHERE trip_id = :trip_id
                  AND is_active IS TRUE
            """)

            result = connection.execute(
                update_trip_sql,
                {
                    "trip_cost": trip_cost,
                    "trip_id": trip_id
                }
            )
            logger.info(f"Successfully updated cost for trip_id={trip_id} with trip_cost={trip_cost}")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "fleetId": fleet_id,
                "vehicleNum": vehicle_num,
                "vehicleType": vehicle_type,
                "vendorId": vendor_id,
                "payloadWt": payload_wt,
                "volumeCft": volume_cft,
                "isMarketVehicle": True,
                "isActive": True,
                "addedBy": user_id
            }
        })

    except Exception as e:
        logger.error(f"Error adding market vehicle {vehicle_num}: {str(e)}", exc_info=True)
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to add market vehicle: {str(e)}"
        )