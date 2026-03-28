
import sys
import os
os.environ["LD_LIBRARY_PATH"] = "/opt/lib"

import json
import boto3
from datetime import datetime
import logging
import jwt
from aws_lambda_powertools.utilities.validation import SchemaValidationError, validate
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
import pandas as pd
from config import *
import schemas
import get_trips
import generate_s3_urls
import location_apis
import ad_hoc_trips
import delivery_challan
import eway_bill
import tax_invoice
import wms_trips
import intermediate_stop_apis
from auth import is_authorized
import veh_live_tracking
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG,SUCCESS
from more_sso import auth_required, init_sso_config, root_auth_required
from utils.http_response import *
from utils.funcs import *
from modules.breakdown.handler import update_trip_breakdown_vehicle, create_brkdown_trip
from modules.padlock.handler import assign_padlock, open_padlock, update_padlock_status, un_assign_padlock, store_padlock_open_log
import update_trips
import webhook_handler
import dispatch
from modules.trips.handler import add_stops

init_sso_config(
 public_key_uri=MORE_SSO_PUBLIC_KEY_URI,
 audience=MORE_SSO_AUDIENCE
)


# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# AWS session
session = boto3.session.Session()
s3 = boto3.resource('s3')

# Helper to run a generation function and extract the clean result
def _execute_and_extract(func, event, token_data):
    try:
        response = func(event, token_data=token_data)
        
        # If response is a proxy response (dict with 'body' string), parse it
        if isinstance(response, dict) and 'body' in response:
            body = json.loads(response['body'])
            return body.get('result', {})
        
        # If response is a raw dict
        return response.get('result', {})
    except Exception as e:
        logger.error(f"Error in parallel execution: {str(e)}")
        return {"error": str(e), "status": "Failed"}

def main(event, context=None):
    logger.info("Event received: %s", event)
    raw_path = event.get("resource")

    method = event.get("httpMethod") or event.get("requestContext", {}).get("http", {}).get("method")

    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET,POST,PUT,DELETE,OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type,Authorization,X-Requested-With",
        "Access-Control-Max-Age": "86400"  # cache preflight for 24 hrs
    }

    # ✅ Handle preflight
    if method == "OPTIONS":
        return {
            "statusCode": 204,
            "headers": cors_headers,
            "body": ""
        }            
    # Extract token from headers
    print("auth****")
    print(event.get("headers").get("Authorization"))
    token_data = is_authorized(event.get("headers").get("Authorization"))
    print(token_data)
    if not token_data and raw_path not in WMS_PATHS:
            #return _error_response(status_code=401, message=INVALID_TOKEN)
            res = {
                "status_code":401,
                "message": INVALID_TOKEN
            }
            return to_proxy_response(res)

    logger.info("Routing path: %s", raw_path)

    # --- MOCK RESPONSES (DEMO MODE) ---
    query_params = event.get('queryStringParameters', {}) or {}
    body = get_payload(event) if method in ["POST", "PUT"] else {}
    
    trip_id_raw = (
        query_params.get('tripId') or 
        query_params.get('trip_id') or 
        body.get('tripId') or 
        body.get('trip_id') or 
        "0"
    )
    is_demo_mode = False

    try:
        is_demo_mode = str(trip_id_raw).startswith("DEMO_") or query_params.get('mode', '').upper() == 'DEMO' or trip_id_raw == "DEMO"
        if str(trip_id_raw).startswith("DEMO_"):
            trip_id = int(str(trip_id_raw).split('_')[-1])
        elif trip_id_raw == "DEMO":
            trip_id = 0
        else:
            trip_id = int(trip_id_raw)
    except (ValueError, TypeError):
        trip_id = 0

    if is_demo_mode:
        user_id = token_data.get('employee_id')

        import demo_service
        logger.info(f"Demo Mode detected. Trip: {trip_id}, User: {user_id}")
        
        if raw_path == '/v1/trips/tripsList':
            return demo_service.handle_demo_get_trips(trip_id, user_id)
        if raw_path == '/v1/trips/tripRoute':
            return demo_service.handle_demo_get_route(trip_id, user_id)
        if raw_path == '/v1/trips/assignVehicle':
            return demo_service.handle_demo_assign_vehicle(trip_id, user_id, body)
        if raw_path == '/v1/trips/updateTripStatus':
            return demo_service.handle_demo_update_status(trip_id, user_id, body)
        if raw_path == '/v1/trips/updateTripTrack':
            return demo_service.handle_demo_update_track(trip_id, user_id, body)
        if raw_path == '/v1/trips/endTrip':
            return demo_service.handle_demo_end_trip(trip_id, user_id)
        if raw_path == '/v1/trips/tripProgressDetails':
            return demo_service.handle_demo_progress_details(trip_id, user_id)
        if raw_path == '/v1/trips/assignPadlock':
            return demo_service.handle_demo_assign_padlock(trip_id, user_id, body)
        if raw_path == '/v1/trips/unassignPadlock':
            return demo_service.handle_demo_unassign_padlock(trip_id, user_id)
        if raw_path == '/v1/trips/openPadlock':
            return demo_service.handle_demo_open_padlock(trip_id, user_id, body)
        if raw_path == '/v1/trips/updatePadlockStatus':
            return demo_service.handle_demo_update_padlock_status(trip_id, user_id, body)
        if raw_path == '/v1/trips/updateTripBreakdownVehicle':
            return demo_service.handle_demo_update_breakdown_vehicle(trip_id, user_id, body)
        if raw_path == '/v1/trips/createBrkdownTrip':
            return demo_service.handle_demo_create_breakdown_trip(trip_id, user_id, body)
        if raw_path == '/v1/trips/presignedUrl':
            return demo_service.handle_demo_presigned_url(trip_id, user_id, body)
        if raw_path == '/v1/updateS3Key':
            return demo_service.handle_demo_update_s3_key(trip_id, user_id, body)
        if raw_path == '/v1/trips/docGeneration/bulk':
            return demo_service.handle_demo_bulk_doc_generation(trip_id, user_id, body)
        if raw_path == '/v1/trips/proposeUpdatedDistance':
            return demo_service.handle_demo_propose_updated_distance(trip_id, user_id, body)
        if raw_path == '/v1/trips/markNonOps':
            return demo_service.handle_demo_mark_non_ops(trip_id, user_id, body)
        if raw_path == '/v1/trips/addStops':
            return demo_service.handle_demo_add_stops(trip_id, user_id, body)
        if raw_path == '/v1/trips/deleteTripImage':
            return demo_service.handle_demo_delete_trip_image(trip_id, user_id, query_params)
        if raw_path == '/v1/trips/storePadlockOpenLog':
            return demo_service.handle_demo_store_padlock_open_log(trip_id, user_id, body)


    try:
        if raw_path == '/v1/trips/tripsList':
            #return get_trips.handle_get_created_trips(event)
            try:
                query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
                user_id = token_data.get('employee_id') if token_data else 'system'
                # Extract parameters with defaults
                params = {
                    "page": int(query_params.get("page", 1)),
                    "pageSize": int(query_params.get("pageSize", 20)),
                    "sortOrder": query_params.get("sortOrder", "desc").lower(),
                    "user": user_id,
                    "tripDate": query_params.get("tripDate", ""),
                    "origin": query_params.get("origin", ""),
                    "destination": query_params.get("destination", ""),
                    "tripStatus": query_params.get("tripStatus", ""),
                }

                # Validate using AWS Lambda Powertools
                validate(event=params, schema=schemas.TRIPS)
                return get_trips.handle_get_created_trips(event, token_data=token_data)

            except SchemaValidationError as exception:
                return error_response(error="Failed", details=str(exception), status_code=500)
            except Exception as exception:
                return error_response(error="Failed", details=str(exception), status_code=500)

        if raw_path == '/v1/trips/presignedUrl':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.PRE_SIGNED_URL_POST)
            return generate_s3_urls.pre_signed_url_post(event, token_data=token_data)

        if raw_path == '/v1/trips/vehicleDetails':
            return get_trips.get_vehicle_details(event, token_data=token_data)
        
        if raw_path == '/v1/trips/routeDetails':
            return get_trips.get_route_details(event, token_data=token_data)

        if raw_path == '/v1/trips/tripRoute':
            return get_trips.get_trip_route(event, token_data=token_data)

        if raw_path == '/v1/locations':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "loc_type": query_params.get("loc_type")
            }
            validate(event=params, schema=schemas.GET_LOCATIONS)
            return location_apis.get_locations(event, token_data=token_data)

        if raw_path == '/v1/trips/markNonOps':
            print("inside marknonops route")
            payload = get_payload(event)
            req_type = payload.get("type")
            if req_type == 'route':
                validate(event=payload, schema=schemas.MARK_NON_OPS_ROUTE)
                return update_trips.mark_non_ops_route(event, token_data=token_data)
            else:
                validate(event=payload, schema=schemas.MARK_NON_OPS_TRIP)
                return update_trips.mark_non_ops_trip(event, token_data=token_data)

        if raw_path == '/v1/trips/assignVehicle':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.ASSIGN_VEHICLE)
            return update_trips.assign_vehicle(event, token_data=token_data)

        if raw_path == '/v1/updateS3Key':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_S3_KEY)
            return generate_s3_urls.update_s3_key(event, token_data=token_data)

        if raw_path == '/v1/ad_hoc_trips/locations':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "searchKey": query_params.get("searchKey", "")
            }
            validate(event=params, schema=schemas.GET_LOCS)
            return ad_hoc_trips.get_locs(event, token_data=token_data)

        if raw_path == '/v1/trips/tripProgressDetails':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId", 0)),
            "driverPhNo": query_params.get("driverPhNo", "")
            }
            validate(event=params, schema=schemas.TRIP_PROGRESS_DETAILS)
            return get_trips.trip_progress_details(event, token_data=token_data)
        
        if raw_path == '/v1/trips/proposeUpdatedDistance':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.PROPOSE_UPDATED_DISTANCE)
            return update_trips.propose_updated_distance(event, token_data=token_data)

        if raw_path == '/v1/trips/updateTripTrack':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_TRACK)
            return update_trips.update_trip_track(event, token_data=token_data)

        if raw_path == '/v1/trips/updateTripStatus':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_STATUS)
            return update_trips.update_trip_status(event, token_data=token_data)

        if raw_path == '/v1/trips/docGeneration':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "bolNo": int(query_params.get("bolNo")),
            "docType": query_params.get("docType"),
            "mode": query_params.get("mode")
            }
            validate(event=params, schema=schemas.DOC_GENERATION)
            if params.get("docType") == "invoice":
                return tax_invoice.generate_tax_invoice(event, token_data=token_data)
            elif params.get("docType") == "challan":
                return delivery_challan.generate_challan(event, token_data=token_data)
            elif params.get("docType") == "ewaybill":
                if params.get("mode") == "manual":
                    manual_payload = {"loc": query_params.get("loc"), "trip_id": query_params.get("tripId")}
                    return eway_bill.generate_manual_ewaybill(manual_payload)                                    
                else:
                    return eway_bill.generate_ewaybill(event, token_data=token_data)

        if raw_path == '/v1/trips/wms_trips':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "loc": query_params.get("loc")
            }
            app_name = query_params.get("app_name")
            validate(event=params, schema=schemas.WMS_TRIPS)
            if app_name == 'simplus':
                return wms_trips.get_trips(event)
            else:
                return wms_trips.get_trips_wms(event)
        
        if raw_path == '/v1/trips/wms_trip_validate':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.WMS_TRIP_VALIDATE)
            return wms_trips.wms_trip_validate(event)

        if raw_path == '/v1/trips/checkLocShipment':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode")),
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.CHECK_LOC_SHIPMENT)
            return intermediate_stop_apis.check_loc_shipment(event, token_data=token_data)

        if raw_path == '/v1/trips/checkGeoFencing':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode")),
            "userLatitude": float(query_params.get("userLatitude")),
            "userLongitude": float(query_params.get("userLongitude"))
            }
            validate(event=params, schema=schemas.CHECK_GEO_FENCING)
            return intermediate_stop_apis.check_geo_fencing(event, token_data=token_data)

        if raw_path == '/v1/trips/endTrip':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.END_TRIP)
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = get_trips.end_trip(payload, token_data=token_data)
            return to_proxy_response(response)
        
        if raw_path == '/v1/trips/isDocGenRequired':
            return get_trips.is_doc_gen_required(event, token_data=token_data)
        
        if raw_path == '/v1/trips/deleteTripImage':
            return generate_s3_urls.delete_trip_image(event, token_data=token_data)

        if raw_path == '/v1/trips/fmsVendorList':
            return get_trips.fms_vendor_list(event, token_data=token_data)

        if raw_path == '/v1/trips/contracts':
            return get_trips.contracts(event, token_data=token_data)

        if raw_path == '/v1/trips/updateTripBreakdownVehicle':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = update_trip_breakdown_vehicle(event=payload, token_data=token_data)
            return to_proxy_response(response)
        
        if raw_path == '/v1/trips/updateSequence':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_SEQUENCE)
            return update_trips.update_trip_stop_sequence(event, token_data=token_data)

        if raw_path == '/v1/trips/addStops':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}
            response = add_stops(payload=payload, token_data=token_data)
            return to_proxy_response(response)
        
        # if raw_path == '/v1/trips/docGeneration/bulk':
        #     payload = get_payload(event)
        #     req_type = payload.get("documentType")
        #     mode = payload.get("mode")
        #     # Case 1: Generate All Documents
        #     if req_type == "all":
        #         logger.info("Starting parallel generation for ALL document types.")
                
        #         with ThreadPoolExecutor(max_workers=3) as executor:
        #             # Submit tasks
        #             future_ewb = executor.submit(_execute_and_extract, eway_bill.generate_bulk_ewaybills, event, token_data)
        #             future_tax = executor.submit(_execute_and_extract, tax_invoice.generate_bulk_tax_invoices, event, token_data)
        #             future_dc = executor.submit(_execute_and_extract, delivery_challan.generate_bulk_dcs, event, token_data)
                    
        #             # Gather results
        #             results = {
        #                 "ewayBill": future_ewb.result(),
        #                 "taxInvoice": future_tax.result(),
        #                 "deliveryChallan": future_dc.result()
        #             }
                
        #         return to_proxy_response({
        #             "statusCode": 200,
        #             "msg": "Bulk Generation Complete",
        #             "result": results
        #         })
        #     # Case 2: Specific Document Types
        #     if req_type == "ewayBill":
        #         if mode == "manual":
        #             manual_payload = {"loc": payload.get("fromLoc"), "trip_id": payload.get("tripId")}
        #             return eway_bill.generate_manual_ewaybill(manual_payload)                
        #         return eway_bill.generate_bulk_ewaybills(event, token_data=token_data)
        #     elif req_type == "taxInvoice":
        #         return tax_invoice.generate_bulk_tax_invoices(event, token_data=token_data)
        #     elif req_type == "deliveryChallan":
        #         return delivery_challan.generate_bulk_dcs(event, token_data=token_data)
        #     else:
        #         return error_response(error="Failed", details="Invalid document type", status_code=400)

        if raw_path == '/v1/trips/docGeneration/bulk':
            payload = get_payload(event)
            req_type = payload.get("documentType")
            mode = payload.get("mode")
            trip_id = payload.get('tripId')
            from_loc = payload.get('fromLoc')
            
            # Case 1: Generate All Documents
            if req_type == "all":
                logger.info("Starting parallel generation for ALL document types.")
                
                # First, determine which documents to generate based on GSTIN
                try:
                    # Get BOL list and check GSTIN conditions
                    if mode == "retry":
                        bol_sql = text(f"""
                            SELECT DISTINCT s.bol_no, sl.gstin AS seller_gstin, bl.gstin AS buyer_gstin
                            FROM {TRAN_SCHEMA}.shipment s 
                            LEFT JOIN master.loc sl ON s.from_loc = sl.loc
                            LEFT JOIN master.loc bl ON s.to_loc = bl.loc
                            WHERE s.trip_id = :trip_id
                            AND bl.loc_type NOT IN ('SECTOR')
                            AND s.bol_no IS NOT NULL
                        """)                        
                    else:
                        bol_sql = text(f"""
                            SELECT DISTINCT s.bol_no, sl.gstin as seller_gstin, bl.gstin as buyer_gstin
                            FROM {TRAN_SCHEMA}.shipment s
                            LEFT JOIN master.loc sl ON s.from_loc = sl.loc
                            LEFT JOIN master.loc bl ON s.to_loc = bl.loc
                            LEFT JOIN {SSP_SCHEMA}.transfer_doc td ON s.bol_no = td.request_id
                            WHERE s.trip_id = :trip_id
                            AND bl.loc_type NOT IN ('SECTOR')
                            --AND td.pdf_status <> 'SUCCESS'
                            AND s.bol_no IS NOT NULL
                        """)
                    
                    with postgres_c.connect() as connection:
                        bol_df = pd.read_sql(bol_sql, con=connection, params={
                                'trip_id': str(trip_id), 
                                'from_loc': from_loc
                            })
                    
                    if bol_df.empty:
                        return error_response(
                            error="Failed", 
                            status_code=404, 
                            details=f"No shipments found for Trip ID {trip_id}"
                        )

                    # Prepare futures dictionary
                    futures = {}
                    
                    with ThreadPoolExecutor(max_workers=3) as executor:
                        logger.info("generating Eway Bills")
                        futures['ewayBill'] = executor.submit(
                            _execute_and_extract, 
                            eway_bill.generate_bulk_ewaybills, 
                            event, 
                            token_data
                        )
                        
                        logger.info("generating Delivery Challans")
                        futures['deliveryChallan'] = executor.submit(
                            _execute_and_extract, 
                            delivery_challan.generate_bulk_dcs, 
                            event, 
                            token_data
                        )

                        logger.info("generating Tax Invoices")
                        futures['taxInvoice'] = executor.submit(
                            _execute_and_extract, 
                            tax_invoice.generate_bulk_tax_invoices, 
                            event, 
                            token_data
                        )

                        # Gather results
                        results = {key: future.result() for key, future in futures.items()}

                    return to_proxy_response({
                        "statusCode": 200,
                        "msg": "Bulk Generation Complete",
                        "result": results,
                        "metadata": {
                            "sameGstin": "same_gstin",
                            "generatedDocuments": list(results.keys())
                        }
                    })
                    
                except Exception as e:
                    logger.error(f"Error in bulk document generation: {str(e)}", exc_info=True)
                    return error_response(
                        error="Failed", 
                        status_code=500, 
                        details=f"Failed to process bulk documents: {str(e)}"
                    )
        
        if raw_path == '/v1/trips/webhook/status':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.TRIP_STATUS_WEBHOOK)
            return webhook_handler.handle_trip_status_webhook(event)

        if raw_path == '/v1/trips/assignPadlock':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = assign_padlock(event=payload, token_data=token_data)
            return to_proxy_response(response)

        if raw_path == '/v1/trips/unassignPadlock':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = un_assign_padlock(event=payload, token_data=token_data)
            return to_proxy_response(response)

        if raw_path == '/v1/trips/openPadlock':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = open_padlock(event=payload, token_data=token_data)
            return to_proxy_response(response)

        if raw_path == '/v1/trips/updatePadlockStatus':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = update_padlock_status(event=payload, token_data=token_data)
            return to_proxy_response(response)
        
        if raw_path == '/v1/trips/storePadlockOpenLog':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = store_padlock_open_log(event=payload, token_data=token_data)
            return to_proxy_response(response)
        
        if raw_path == '/v1/trips/locInTripValidation':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            loc_codes_str = query_params.get("locCodes")
            source = query_params.get("source")
            try:
                loc_codes = json.loads(loc_codes_str)
            except (json.JSONDecodeError, TypeError):
                loc_codes = []
            params = {
                "tripId": int(query_params.get("tripId")),
                "locCodes": loc_codes,
                "source": source
            }
            validate(event=params, schema=schemas.LOC_IN_TRIP_VALIDATION)
            if source == 'wmsplus':
                return webhook_handler.validate_locs_in_trip_wms(event)
            elif source == 'simplus':
                return webhook_handler.validate_locs_in_trip(event)


        if raw_path == '/v1/trips/createBrkdownTrip':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            auth_token = event.get("headers", {}).get("Authorization")
            response = create_brkdown_trip(event=payload, token_data=token_data, auth_token=auth_token)
            return to_proxy_response(response)
        
        if raw_path == '/v1/trips/addMarketVehicle':
            payload = get_payload(event)
            return update_trips.add_market_vehicle(event, token_data=token_data)

        if raw_path == '/v1/trips/liveTracking':
            return veh_live_tracking.get_live_tracking_data(event, token_data=token_data)
        
        if raw_path == '/v1/trips/unloadedLpnStore':
            return dispatch.unloaded_lpn_store(event, token_data=token_data)

        if raw_path == '/v1/trips/addVehLoading':
            return dispatch.veh_loading_insert(event, token_data=token_data)

        else:
            return error_response(status_code=404, details="Endpoint not found", error="Failed")

    except SchemaValidationError as e:
        logger.error("Schema validation failed: %s", str(e))
        return error_response(status_code=400, details=str(e), error="Failed")

    except ValueError as e:
        logger.error("Invalid payload: %s", str(e))
        return error_response(status_code=400, details=str(e), error="Failed")

    except Exception as e:
        logger.exception("Unhandled exception")
        return error_response(status_code=400, details=str(e), error="Failed")


a = main({'resource': '/v1/trips/assignVehicle', 'path': '/hyperdrive/v1/trips/assignVehicle', 'httpMethod': 'POST', 'headers': {'accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br', 'accept-language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyIiwiam9iX2JhbmQiOiI4IiwiYnVzaW5lc3NfdW5pdCI6IlRlY2ggJiBQcm9kdWN0IiwiZW1haWwiOiJhbnVyYWcuc29ua2FyQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfYXBwcm92ZSIsInZlaF9hcHByb3ZlIiwidHJpcF92aWV3IiwidHJpcF93cml0ZSJdLCJhbGxBY2Nlc3MiOnRydWV9LCJzZXNzaW9uIjoiNDE4YTgwZGEtMDJmMC00NWM4LWIzZTYtZDg2N2I1NTQ2NDhlIiwic2Vzc2lvbl9pZCI6IjYwOWFiMTNjLWM1MWYtNDg4ZC04MGFkLWUyMWM1YjliYjNmYyIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzc0Njg3NDY0LCJpYXQiOjE3NzQ2ODY1NjQsInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.j0JalVqouleNtTEu04oVKstMeQ3e7QkNf75jIwMngy8vC-13Jrzu5aRea1s0ISpfC8zvGDXz6x7Qc8lb-OgLo_yNvPjUjEvcJVDhz_NSXv9TjfAITWgUp67_FgIF2fqUF9hTM0EmUjA4XWcTrjcnTlvXeO0RzSUDoy5XAdpJt6TQahrois129SijIEYmbFUC8z4yuZ_LKy3kuSPZmKz6MJZo_5zf3xVn6e1HKpcy47crVHo6sW5tFnyCrvJp8jgyGCB1luPCC4N8WFcZXVJtJ9usnbBSwkpDcGfqNZQ_6aE1rluJP3kS7xExX_xkTEReY77cn79tkz44n-g4qC3BLIyvMS25qfoLxDyPfzoqs3_FuuzbgLMb6aPLtu1NKo1IwGsPua2XeRWMuYdVSPHATwOJuz9qaFEnJ2pLBAAvNe6HLX5VfST_-fmoql34aahE-MwtJ_slNE9ltjo81rSFONItwZKl1Hybux5Sg7BiHsKxvsoAJgJmJWmNaUC4Ims88WGkbapygcOh1Y59bhfLhIypB7hZcS2MxPUzsDkYQ1JY4ql8f7g8uKzDhlSe9NocZw56U9Y8e5tDk7PspFYDPrdSwBrXodzbytpNlj0uWtG4MT1iqHxRF_JP5cpWPawcqwMfVclbOgy9qT60Z3y2yosZ_n23s_OJox00Ft0G4uc', 'Cache-Control': 'no-cache', 'content-type': 'application/json', 'Host': 'dev.api.more.in', 'origin': 'https://fleet.dev.more.in', 'Postman-Token': '3504973f-c0c0-4fcd-b04b-3208e8ada984', 'priority': 'u=1, i', 'referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'same-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'X-Amzn-Trace-Id': 'Root=1-69c79233-14622dcf5b12882c4af913df', 'X-Forwarded-For': '103.195.248.65', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br'], 'accept-language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyIiwiam9iX2JhbmQiOiI4IiwiYnVzaW5lc3NfdW5pdCI6IlRlY2ggJiBQcm9kdWN0IiwiZW1haWwiOiJhbnVyYWcuc29ua2FyQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfYXBwcm92ZSIsInZlaF9hcHByb3ZlIiwidHJpcF92aWV3IiwidHJpcF93cml0ZSJdLCJhbGxBY2Nlc3MiOnRydWV9LCJzZXNzaW9uIjoiNDE4YTgwZGEtMDJmMC00NWM4LWIzZTYtZDg2N2I1NTQ2NDhlIiwic2Vzc2lvbl9pZCI6IjYwOWFiMTNjLWM1MWYtNDg4ZC04MGFkLWUyMWM1YjliYjNmYyIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzc0Njg3NDY0LCJpYXQiOjE3NzQ2ODY1NjQsInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.j0JalVqouleNtTEu04oVKstMeQ3e7QkNf75jIwMngy8vC-13Jrzu5aRea1s0ISpfC8zvGDXz6x7Qc8lb-OgLo_yNvPjUjEvcJVDhz_NSXv9TjfAITWgUp67_FgIF2fqUF9hTM0EmUjA4XWcTrjcnTlvXeO0RzSUDoy5XAdpJt6TQahrois129SijIEYmbFUC8z4yuZ_LKy3kuSPZmKz6MJZo_5zf3xVn6e1HKpcy47crVHo6sW5tFnyCrvJp8jgyGCB1luPCC4N8WFcZXVJtJ9usnbBSwkpDcGfqNZQ_6aE1rluJP3kS7xExX_xkTEReY77cn79tkz44n-g4qC3BLIyvMS25qfoLxDyPfzoqs3_FuuzbgLMb6aPLtu1NKo1IwGsPua2XeRWMuYdVSPHATwOJuz9qaFEnJ2pLBAAvNe6HLX5VfST_-fmoql34aahE-MwtJ_slNE9ltjo81rSFONItwZKl1Hybux5Sg7BiHsKxvsoAJgJmJWmNaUC4Ims88WGkbapygcOh1Y59bhfLhIypB7hZcS2MxPUzsDkYQ1JY4ql8f7g8uKzDhlSe9NocZw56U9Y8e5tDk7PspFYDPrdSwBrXodzbytpNlj0uWtG4MT1iqHxRF_JP5cpWPawcqwMfVclbOgy9qT60Z3y2yosZ_n23s_OJox00Ft0G4uc'], 'Cache-Control': ['no-cache'], 'content-type': ['application/json'], 'Host': ['dev.api.more.in'], 'origin': ['https://fleet.dev.more.in'], 'Postman-Token': ['3504973f-c0c0-4fcd-b04b-3208e8ada984'], 'priority': ['u=1, i'], 'referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['same-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'], 'X-Amzn-Trace-Id': ['Root=1-69c79233-14622dcf5b12882c4af913df'], 'X-Forwarded-For': ['103.195.248.65'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'ym5apc', 'resourcePath': '/v1/trips/assignVehicle', 'httpMethod': 'POST', 'extendedRequestId': 'a7PIJG4bhcwERdQ=', 'requestTime': '28/Mar/2026:08:32:51 +0000', 'path': '/hyperdrive/v1/trips/assignVehicle', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'dev', 'requestTimeEpoch': 1774686771759, 'requestId': 'e0c70cb7-0d06-4ef8-919e-1483e7c2f2ea', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '103.195.248.65', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'dev.api.more.in', 'deploymentId': 'w5wgpd', 'apiId': 'd9a4qpxns5'}, 'body': '{\n    "tripId": 109019,\n    "vehicleId": 11194,\n    "contractId": 22242,\n    "vendorId": 4003868,\n    "driverPhNo": "7030309447"\n}', 'isBase64Encoded': False})

print(a)