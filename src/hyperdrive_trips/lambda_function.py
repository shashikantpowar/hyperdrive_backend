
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
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG,SUCCESS
from more_sso import auth_required, init_sso_config, root_auth_required
from utils.http_response import *
from utils.funcs import *
from modules.breakdown.handler import update_trip_breakdown_vehicle, create_brkdown_trip
from modules.padlock.handler import assign_padlock, open_padlock, update_padlock_status, un_assign_padlock
import update_trips
import webhook_handler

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
            validate(event=params, schema=schemas.WMS_TRIPS)
            return wms_trips.get_trips(event)
        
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
                    bol_sql = text(f"""
                        SELECT DISTINCT s.bol_no, sl.gstin as seller_gstin, bl.gstin as buyer_gstin
                        FROM {TRAN_SCHEMA}.shipment s
                        LEFT JOIN master.loc sl ON s.from_loc = sl.loc
                        LEFT JOIN master.loc bl ON s.to_loc = bl.loc
                        WHERE s.trip_id = :trip_id
                        AND s.from_loc = ANY(:from_loc)
                        AND s.bol_no IS NOT NULL
                    """)
                    
                    with postgres_c.begin() as connection:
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
                    
                    # Check if GSTINs are same or different
                    # Assuming all BOLs in a trip have same from_loc and to_loc
                    seller_gstin = bol_df['seller_gstin'].iloc[0]
                    buyer_gstin = bol_df['buyer_gstin'].iloc[0]
                    
                    same_gstin = (seller_gstin == buyer_gstin)
                    
                    logger.info(f"Trip {trip_id}: Seller GSTIN={seller_gstin}, Buyer GSTIN={buyer_gstin}, Same={same_gstin}")
                    
                    # Prepare futures dictionary
                    futures = {}
                    
                    with ThreadPoolExecutor(max_workers=3) as executor:
                        # Always generate E-way bill
                        futures['ewayBill'] = executor.submit(
                            _execute_and_extract, 
                            eway_bill.generate_bulk_ewaybills, 
                            event, 
                            token_data
                        )
                        
                        # Conditionally generate Tax Invoice OR Delivery Challan
                        if same_gstin:
                            # Same GSTIN -> Generate Delivery Challan only
                            logger.info("Same GSTIN detected - generating Delivery Challan")
                            futures['deliveryChallan'] = executor.submit(
                                _execute_and_extract, 
                                delivery_challan.generate_bulk_dcs, 
                                event, 
                                token_data
                            )
                        else:
                            # Different GSTIN -> Generate Tax Invoice only
                            logger.info("Different GSTIN detected - generating Tax Invoice")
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
                            "sameGstin": same_gstin,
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
    
    finally:
        postgres_c.dispose()  # Cleanup all connections
        print("connection cleaned")
        postgres_c.pool.dispose()


# a = main({'resource': '/v1/trips/tripRoute', 'path': '/v1/trips/tripRoute', 'httpMethod': 'GET', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyIsInJvdXRlX3ZpZXciLCJ2ZWhfdmlldyIsInJhdGVfdmlldyIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXX0sInNlc3Npb24iOiIyNzM5NmZjMi05MjFkLTRjYWItYTkzNy02NjcyM2IzMDhmOGUiLCJzZXNzaW9uX2lkIjoiM2YyZWNhMjMtODhjYi00NmU3LTkwYzQtZWFiMDk2Mzk3NTMwIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NzA2Mjk2NzcsImlhdCI6MTc3MDYyODc3NywidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.RNIR5dc9rnotll8fzxYz5LjRmeRGw521_qZGiOnavX4q-sz51CE1XycSSZv5mibWMd-Re72Vp4SquBKMk3iunRYdEUE9GzCrHcfJ2bSZWTF4MP7VHS6xT_iT3zGMS1z3mv2vdOToVwuYwSOW1HBf4lygLKAnUqQ0eSdxYO_KLL7Epeg5Ww1cHP8r_p8UUkyjXA6uoswzoH6_c2WC5jpFottt9gU_bOjnMrS__YUqZJbvs0dZh1rssZ8HoDHb0tLw1MQRI80D1hgilsqDqVRROEwcrt4GEoH5DSj_uc05hDRKcp5aA-kRuJF2kEldxLNIsJDMrktTlerXuR2_TRfKYMEfXd-_2KV1eE4x_JgsNtcHbLTRLi3lfk3Tc5Idk0XoIiGVwcZydZTIzEUPROJJlhE_OyoYlKhC9lfTdnvT8MeckBwHzYX_NqXW96oMlZbTMxKU2vqFvBt9JqYOaOYAYB9D8wNbbu_6vl3juyLQ3JjRSBn9y8OObzQElj-FUpyzXI_j26WQTcuOT5KFXmQ5iRixZdBvIJeiT8WyyDIrxOiOV5muL0-XPjmVRbwVHoEhXumz3Ny-Uhk3vBFsAHHnd14Yk6oVBWe3t6V7L-huZ5oParS-qPohAYwhMCBjUzdW5pp7BSP1I1BXaMQA7mKnP1qiXwEczbD4MhAvfnF4PPE', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'Via': '2.0 d65e11554ad5b192d1f50f3ad4e882f4.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'HTxqCSWzJ5WfK2XVsqDryWe76V6V-48gh7dCD9rNRc8Oobowg_kNew==', 'X-Amzn-Trace-Id': 'Root=1-6989a84d-09b8f0f77d98498108edfb2e', 'X-Forwarded-For': '137.97.217.246, 3.172.94.80', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyIsInJvdXRlX3ZpZXciLCJ2ZWhfdmlldyIsInJhdGVfdmlldyIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXX0sInNlc3Npb24iOiIyNzM5NmZjMi05MjFkLTRjYWItYTkzNy02NjcyM2IzMDhmOGUiLCJzZXNzaW9uX2lkIjoiM2YyZWNhMjMtODhjYi00NmU3LTkwYzQtZWFiMDk2Mzk3NTMwIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NzA2Mjk2NzcsImlhdCI6MTc3MDYyODc3NywidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.RNIR5dc9rnotll8fzxYz5LjRmeRGw521_qZGiOnavX4q-sz51CE1XycSSZv5mibWMd-Re72Vp4SquBKMk3iunRYdEUE9GzCrHcfJ2bSZWTF4MP7VHS6xT_iT3zGMS1z3mv2vdOToVwuYwSOW1HBf4lygLKAnUqQ0eSdxYO_KLL7Epeg5Ww1cHP8r_p8UUkyjXA6uoswzoH6_c2WC5jpFottt9gU_bOjnMrS__YUqZJbvs0dZh1rssZ8HoDHb0tLw1MQRI80D1hgilsqDqVRROEwcrt4GEoH5DSj_uc05hDRKcp5aA-kRuJF2kEldxLNIsJDMrktTlerXuR2_TRfKYMEfXd-_2KV1eE4x_JgsNtcHbLTRLi3lfk3Tc5Idk0XoIiGVwcZydZTIzEUPROJJlhE_OyoYlKhC9lfTdnvT8MeckBwHzYX_NqXW96oMlZbTMxKU2vqFvBt9JqYOaOYAYB9D8wNbbu_6vl3juyLQ3JjRSBn9y8OObzQElj-FUpyzXI_j26WQTcuOT5KFXmQ5iRixZdBvIJeiT8WyyDIrxOiOV5muL0-XPjmVRbwVHoEhXumz3Ny-Uhk3vBFsAHHnd14Yk6oVBWe3t6V7L-huZ5oParS-qPohAYwhMCBjUzdW5pp7BSP1I1BXaMQA7mKnP1qiXwEczbD4MhAvfnF4PPE'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['55836'], 'CloudFront-Viewer-Country': ['IN'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'], 'Via': ['2.0 d65e11554ad5b192d1f50f3ad4e882f4.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['HTxqCSWzJ5WfK2XVsqDryWe76V6V-48gh7dCD9rNRc8Oobowg_kNew=='], 'X-Amzn-Trace-Id': ['Root=1-6989a84d-09b8f0f77d98498108edfb2e'], 'X-Forwarded-For': ['137.97.217.246, 3.172.94.80'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': {'mode': 'demo', 'trip_id': '1'}, 'multiValueQueryStringParameters': {'mode': ['demo'], 'trip_id': ['1']}, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'vmk1bu', 'resourcePath': '/v1/trips/tripRoute', 'httpMethod': 'GET', 'extendedRequestId': 'Ygc8JEwthcwEIYQ=', 'requestTime': '09/Feb/2026:09:26:37 +0000', 'path': '/dev/v1/trips/tripRoute', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1770629197388, 'requestId': 'e2d7284d-fabb-40b9-b15e-62cbf43c9aad', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '137.97.217.246', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'qoyna7', 'apiId': 'd9a4qpxns5'}, 'body': None, 'isBase64Encoded': False})
# print(a)

# a = main( {'resource': '/v1/trips/assignVehicle', 'path': '/v1/trips/assignVehicle', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X2FwcHJvdmUiLCJ2ZWhfYXBwcm92ZSIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXSwiYWxsQWNjZXNzIjp0cnVlfSwic2Vzc2lvbiI6ImNhYTQ5MzViLWUzZjYtNGQ0ZC05MzlmLWJjZGExZmNhNTkxZCIsInNlc3Npb25faWQiOiI1NDg1MjNhOC1lNWYzLTQxNDgtOTViNi1hY2Y4ZWZjOTdjMmIiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc3MDYzMTg3NCwiaWF0IjoxNzcwNjMwOTc0LCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.YEPQnctPsHfh4UczyD0lFAl6vFbfQFh3f5MbpYA_EZPJlW5UtDBEHDs_cwRSjzp2bRC9dvVWTc-i4RXo9CHLFSOfcRZbnShp70iOuwI3o98__JB2E8D42grzP7ilikd13uKCx8bW1Q0AidlCdWypjIeN1_lZ-oolZfrI3rSmWJmZkwl31rmdEK4Cbkjz7jggusvj2fT8IxjKLG55yAQoCrGIkgSiJKT1va7s96T85R6s6YDLzp7Jr3KfT23taOO1Ks5dKu_3pKj2Xj3sW0q0a59BPmLGaiyrZnaiwQAAbD9nckLqD4R4CVU929dJVHRoO2XObb9nzLQCwKiE4edpmxq0eK_MttGuCz7BX4q74XBnJn_IrVOSm1_oVwJT9Sabqzw53OjRxXriBFLtWXPs3xRkVfT1KSGK-v5LZ6sdNGLhENZlwQzasBUdbMz3pBwNuN1Ejs8wv-ABUQy8vy3KsDJwUVYIzx2XYSe5ouFUXcoGsjN8xWBuoyH0nsAaRXefiIEKOlau_OGV_d8IoIp6DBhsztsDF1_eGDMDIdGnjfPcyLiWvZ44MdwROIPULDYypuMENU6Pg2tDJ229xcCkpn_6zmom2HLPROMD9h-WGT9VD4E3zEDYPK8-RjrcvLDq08P1cwmygBAetenUZx2inrM8RiaFZerIfRN5JhV2-c0', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'Via': '2.0 78a852bbcb97d1f39766bcc9b16d4a88.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'dAr6EyFRe1pSeWU7Z_EOUZnJHY9W6jIagyilufX6h4Z9zR-JFi3FJA==', 'X-Amzn-Trace-Id': 'Root=1-6989b1a3-353477df4bea9aa8468a44a3', 'X-Forwarded-For': '137.97.217.246, 15.158.39.150', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X2FwcHJvdmUiLCJ2ZWhfYXBwcm92ZSIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXSwiYWxsQWNjZXNzIjp0cnVlfSwic2Vzc2lvbiI6ImNhYTQ5MzViLWUzZjYtNGQ0ZC05MzlmLWJjZGExZmNhNTkxZCIsInNlc3Npb25faWQiOiI1NDg1MjNhOC1lNWYzLTQxNDgtOTViNi1hY2Y4ZWZjOTdjMmIiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc3MDYzMTg3NCwiaWF0IjoxNzcwNjMwOTc0LCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.YEPQnctPsHfh4UczyD0lFAl6vFbfQFh3f5MbpYA_EZPJlW5UtDBEHDs_cwRSjzp2bRC9dvVWTc-i4RXo9CHLFSOfcRZbnShp70iOuwI3o98__JB2E8D42grzP7ilikd13uKCx8bW1Q0AidlCdWypjIeN1_lZ-oolZfrI3rSmWJmZkwl31rmdEK4Cbkjz7jggusvj2fT8IxjKLG55yAQoCrGIkgSiJKT1va7s96T85R6s6YDLzp7Jr3KfT23taOO1Ks5dKu_3pKj2Xj3sW0q0a59BPmLGaiyrZnaiwQAAbD9nckLqD4R4CVU929dJVHRoO2XObb9nzLQCwKiE4edpmxq0eK_MttGuCz7BX4q74XBnJn_IrVOSm1_oVwJT9Sabqzw53OjRxXriBFLtWXPs3xRkVfT1KSGK-v5LZ6sdNGLhENZlwQzasBUdbMz3pBwNuN1Ejs8wv-ABUQy8vy3KsDJwUVYIzx2XYSe5ouFUXcoGsjN8xWBuoyH0nsAaRXefiIEKOlau_OGV_d8IoIp6DBhsztsDF1_eGDMDIdGnjfPcyLiWvZ44MdwROIPULDYypuMENU6Pg2tDJ229xcCkpn_6zmom2HLPROMD9h-WGT9VD4E3zEDYPK8-RjrcvLDq08P1cwmygBAetenUZx2inrM8RiaFZerIfRN5JhV2-c0'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['55836'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36'], 'Via': ['2.0 78a852bbcb97d1f39766bcc9b16d4a88.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['dAr6EyFRe1pSeWU7Z_EOUZnJHY9W6jIagyilufX6h4Z9zR-JFi3FJA=='], 'X-Amzn-Trace-Id': ['Root=1-6989b1a3-353477df4bea9aa8468a44a3'], 'X-Forwarded-For': ['137.97.217.246, 15.158.39.150'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': {'mode': 'demo'}, 'multiValueQueryStringParameters': {'mode': ['demo']}, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'ym5apc', 'resourcePath': '/v1/trips/assignVehicle', 'httpMethod': 'POST', 'extendedRequestId': 'YgixpGH7hcwEFKg=', 'requestTime': '09/Feb/2026:10:06:27 +0000', 'path': '/dev/v1/trips/assignVehicle', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1770631587701, 'requestId': '43911047-c888-4c36-88b3-8c1b2b3f2d02', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '137.97.217.246', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'qoyna7', 'apiId': 'd9a4qpxns5'}, 'body': '{"tripId":1,"vehicleId":10559,"contractId":22243,"vendorId":4003868,"driverPhNo":"7738198381"}', 'isBase64Encoded': False})
# print(a)

a = main({'resource': '/v1/trips/docGeneration/bulk', 'path': '/v1/trips/docGeneration/bulk', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X2FwcHJvdmUiLCJ2ZWhfYXBwcm92ZSIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXSwiYWxsQWNjZXNzIjp0cnVlfSwic2Vzc2lvbiI6ImNhYTQ5MzViLWUzZjYtNGQ0ZC05MzlmLWJjZGExZmNhNTkxZCIsInNlc3Npb25faWQiOiI0OTY4MDQ0Ni00NjVkLTQ2OWMtOGNhNi0wNzYyMzFhYzE5NzUiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc3MDcxNDIyMywiaWF0IjoxNzcwNzEzMzIzLCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.FJ7XVRgMTIsjn719elp0IuMwSri9d-2K3QyCY3MhWfRgJO-lhQqwVt3RWvquJVCjRb6rx8QFYqNZGvRgaMBKiouYYIskoQXRJ0w9Etj1KDsCaaArQrYy00fiSSOPSSs5yuDLqNkuFSFOEfwxWL-uAdaoJ4xsV0KSFg94iId2GipCBT7c2GkM6JWWvxbx019ZUX0WBoJO4YOWfjnz7DhljEoo_mOA7HvYZZ81bPcDl9Uy7FFLae5491SO2_cc9CucCIbEzxBEynWPi3afMsfTwCxgBfpHWRWb6c13zcvoOHsSsh2V7VWKeBzober0WURb84ETfco1WkVBge3rIVnhAtVM2UKrgYoQCivbO1U5GFN5Npu-lK_jFprbkgatvGW8yK0Us76AoTcdfZ4j8oewiESOIkgPNoc1xWkkPqZCXxxwFqTp3thEP4kWWyYADP2oRzjFDQHPVsDIHpQpS0p_OvN8BNmQksEWWtpLm2lYGSaVpBPjyUyS_opn4sgEKDZ78S_a_E-BPDAW7-j1LasseUAuP57xaPXxwURxCbRCbOL7h5uWG-uNXhoY-Ao3B-fNC9TKRycoIDamqIsChX0_WsNRHWODOVaIj6GdIK9VIJhS5XtzbF-9jlsktTaRNcvls7tsB_itQ1zzOVt6awMJ1_T0yGZ2dQGJ_FYp-ONPluA', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Not(A:Brand";v="8", "Chromium";v="144", "Google Chrome";v="144"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36', 'Via': '2.0 9a663a1ea8d00cf342838c21f771c6e0.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'yPOl9x27Ev5A_I4-sXRDbxhKNL743pXbSAKp1jfcPTK_5Lf8ggQQBQ==', 'X-Amzn-Trace-Id': 'Root=1-698af2f8-4751681b2640aa4c5935b420', 'X-Forwarded-For': '137.97.217.246, 130.176.104.83', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X2FwcHJvdmUiLCJ2ZWhfYXBwcm92ZSIsInRyaXBfdmlldyIsInRyaXBfd3JpdGUiXSwiYWxsQWNjZXNzIjp0cnVlfSwic2Vzc2lvbiI6ImNhYTQ5MzViLWUzZjYtNGQ0ZC05MzlmLWJjZGExZmNhNTkxZCIsInNlc3Npb25faWQiOiI0OTY4MDQ0Ni00NjVkLTQ2OWMtOGNhNi0wNzYyMzFhYzE5NzUiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc3MDcxNDIyMywiaWF0IjoxNzcwNzEzMzIzLCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.FJ7XVRgMTIsjn719elp0IuMwSri9d-2K3QyCY3MhWfRgJO-lhQqwVt3RWvquJVCjRb6rx8QFYqNZGvRgaMBKiouYYIskoQXRJ0w9Etj1KDsCaaArQrYy00fiSSOPSSs5yuDLqNkuFSFOEfwxWL-uAdaoJ4xsV0KSFg94iId2GipCBT7c2GkM6JWWvxbx019ZUX0WBoJO4YOWfjnz7DhljEoo_mOA7HvYZZ81bPcDl9Uy7FFLae5491SO2_cc9CucCIbEzxBEynWPi3afMsfTwCxgBfpHWRWb6c13zcvoOHsSsh2V7VWKeBzober0WURb84ETfco1WkVBge3rIVnhAtVM2UKrgYoQCivbO1U5GFN5Npu-lK_jFprbkgatvGW8yK0Us76AoTcdfZ4j8oewiESOIkgPNoc1xWkkPqZCXxxwFqTp3thEP4kWWyYADP2oRzjFDQHPVsDIHpQpS0p_OvN8BNmQksEWWtpLm2lYGSaVpBPjyUyS_opn4sgEKDZ78S_a_E-BPDAW7-j1LasseUAuP57xaPXxwURxCbRCbOL7h5uWG-uNXhoY-Ao3B-fNC9TKRycoIDamqIsChX0_WsNRHWODOVaIj6GdIK9VIJhS5XtzbF-9jlsktTaRNcvls7tsB_itQ1zzOVt6awMJ1_T0yGZ2dQGJ_FYp-ONPluA'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['55836'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Not(A:Brand";v="8", "Chromium";v="144", "Google Chrome";v="144"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36'], 'Via': ['2.0 9a663a1ea8d00cf342838c21f771c6e0.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['yPOl9x27Ev5A_I4-sXRDbxhKNL743pXbSAKp1jfcPTK_5Lf8ggQQBQ=='], 'X-Amzn-Trace-Id': ['Root=1-698af2f8-4751681b2640aa4c5935b420'], 'X-Forwarded-For': ['137.97.217.246, 130.176.104.83'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': {'mode': 'demo'}, 'multiValueQueryStringParameters': {'mode': ['demo']}, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'xctnkn', 'resourcePath': '/v1/trips/docGeneration/bulk', 'httpMethod': 'POST', 'extendedRequestId': 'Yjrm6H2rhcwESsQ=', 'requestTime': '10/Feb/2026:08:57:28 +0000', 'path': '/dev/v1/trips/docGeneration/bulk', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1770713848655, 'requestId': 'b3190b18-72b6-42ca-93b3-d1d6c767b943', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '137.97.217.246', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'qoyna7', 'apiId': 'd9a4qpxns5'}, 'body': '{"tripId":1,"fromLoc":[501],"documentType":"all","mode":"auto"}', 'isBase64Encoded': False})
print(a)