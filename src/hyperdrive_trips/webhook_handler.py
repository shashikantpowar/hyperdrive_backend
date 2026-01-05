import logging
import json
from sqlalchemy import text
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

            if new_status == "R2D" :
                # Additional validation for R2D status update
                R2D_val_sql = text(f"""
                    SELECT trip_status, vehicle_id
                    FROM {HYPERDRIVE_SCHEMA}.trip
                    WHERE trip_id = :trip_id
                """)

                current_status_row = connection.execute(
                    R2D_val_sql,
                    {'trip_id': trip_id}
                ).fetchone()

                if not current_status_row:
                     return error_response(f"Trip {trip_id} not found", 404)

                current_status = current_status_row[0]
                vehicle_id = current_status_row[1]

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

            # 3. Update Trip Status
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip
                SET 
                    trip_status = :status,
                    updated_by = :source,
                    updated_at = timezone('Asia/Kolkata', NOW())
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
            AND t.trip_date = (timezone('Asia/Kolkata', NOW()) + interval '1 day')::date
            AND t.is_active is TRUE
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
    
def handle_doc_gen_status_webhook(event, token_data=None):
    try:
        payload = get_payload(event)
        
        # Get and validate required fields
        trip_id = payload.get("tripId")
        document_type = payload.get("documentType")
        bol_no = payload.get("bolNo")
        
        # fields to update for each document type
        update_fields = {
            "ewayBill": {
                "eway_bill_no": payload.get("ewayBillNo"),
                "eway_bill_path": payload.get("ewayBillPath"),
                "eway_bill_status": payload.get("ewayBillStatus"),
                "eway_bill_date": payload.get("ewayBillDate")
            },
            "deliveryChallan": {
                "delivery_challan_path": payload.get("deliveryChallanPath"),
                "dc_status": payload.get("dcStatus")
            },
            "taxInvoice": {
                "tax_invoice_path": payload.get("taxInvoicePath"),
                "tax_invoice_status": payload.get("taxInvoiceStatus"),
                "irn_no": payload.get("irnNo")
            }
        }
        
        # Check if document type is valid
        if document_type not in update_fields:
            return error_response(
                error="Failed", 
                details=f"Invalid document type: {document_type}", 
                status_code=400
            )
        
        # Validate document-specific required fields
        fields = update_fields[document_type]
        missing_fields = [k for k, v in fields.items() if v is None]
        
        if missing_fields:
            return error_response(
                error="Failed",
                status_code=400,
                details=f"Missing required fields for {document_type}: {', '.join(missing_fields)}"
            )
        
        # Build SQL update statement
        fields["updated_by"] = "supertax_webhook"
        
        set_clause = ", ".join([f"{key} = :{key}" for key in fields.keys()])
        
        # Update database
        with postgres_c.begin() as connection:
            update_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_documents
                SET {set_clause}
                WHERE trip_id = :trip_id AND bol_no = :bol_no
            """)
            
            params = {**fields, "trip_id": trip_id, "bol_no": bol_no}
            result = connection.execute(update_sql, params)
            
            if result.rowcount == 0:
                return error_response(
                    error="Failed", 
                    details=f"Trip ID {trip_id} or BOL No {bol_no} not found", 
                    status_code=404
                )
        
        logger.info(f"Updated trip {trip_id} - {document_type}")
        
        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "bolNo": bol_no,
                "status": "Updated",
                "documentType": document_type
            }
        })
        
    except Exception as e:
        logger.error(f"Webhook error: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=str(e))
    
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