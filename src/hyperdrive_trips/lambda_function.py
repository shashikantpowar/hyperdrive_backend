
import sys
import os
os.environ["LD_LIBRARY_PATH"] = "/opt/lib"

import json
import boto3
from datetime import datetime
import logging
import jwt
from aws_lambda_powertools.utilities.validation import SchemaValidationError, validate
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
from modules.padlock.handler import assign_padlock, open_padlock, update_padlock_status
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


def main(event, context=None):
    logger.info("Event received: %s", event)
    raw_path = event.get("resource")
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

    try:
        if raw_path == '/v1/trips/tripsList':
            #return get_trips.handle_get_created_trips(event)
            try:
                query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
                user_id = token_data.get('employee_id') if token_data else 'system'
                # Extract parameters with defaults
                params = {
                    "page": int(query_params.get("page", 1)),
                    "page_size": int(query_params.get("page_size", 20)),
                    "order": query_params.get("order", "desc").lower(),
                    "user": user_id,
                    "trip_date": query_params.get("trip_date", ""),
                    "origin": query_params.get("origin", ""),
                    "destination": query_params.get("destination", ""),
                    "trip_status": query_params.get("trip_status", ""),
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

        if raw_path == '/v1/trips/vehicleList':
            #payload = get_payload(event)
            #validate(event=payload, schema=schemas.GET_AVAILABLE_VEHICLES)
            return get_trips.get_available_vehicles(event, token_data=token_data)

        if raw_path == '/v1/trips/vehicleDetails':
            return get_trips.get_vehicle_details(event, token_data=token_data)
        
        if raw_path == '/v1/trips/rateDetails':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "rateId": int(query_params.get("rateId"))
            }
            validate(event=params, schema=schemas.RATE_DETAILS)
            return get_trips.get_rate_details(event, token_data=token_data)
        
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

        if raw_path == '/v1/ad_hoc_trips/contracts':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "freightMethod": query_params.get("freightMethod", "")
            }
            validate(event=params, schema=schemas.GET_CONTRACTS)
            return ad_hoc_trips.get_contracts(event, token_data=token_data)

        if raw_path == '/v1/ad_hoc_trips/rates':
            #payload = get_payload(event)
            return ad_hoc_trips.get_rates(event, token_data=token_data)

        if raw_path == '/v1/ad_hoc_trips/vehicles':
            #payload = get_payload(event)
            #validate(event=payload, schema=schemas.ASSIGN_VEHICLE)
            return ad_hoc_trips.get_vehicles()
        
        if raw_path == '/v1/ad_hoc_trips/checkLocInTrips':
            # payload = get_payload(event)
            # validate(event=payload, schema=schemas.CHECK_LOC_IN_TRIPS)
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode"))
            }
            validate(event=params, schema=schemas.CHECK_LOC_IN_TRIPS)
            return ad_hoc_trips.check_loc_in_trips(event, token_data=token_data)

        if raw_path == '/v1/ad_hoc_trips/createAdHocTrip':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.CREATE_AD_HOC_TRIP)
            return ad_hoc_trips.handle_ad_hoc_trip_create(event, token_data=token_data)
        
        if raw_path == '/v1/trips/getTripVehicleDetails':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.GET_AVAILABLE_VEHICLES)
            return get_trips.get_trip_vehicle_details(event, token_data=token_data)

        if raw_path == '/v1/trips/tripProgressDetails':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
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


        if raw_path == '/v1/trips/docGenStatus':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.DOC_GEN_STATUS)
            return get_trips.doc_gen_status(event, token_data=token_data)
        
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
        
        if raw_path == '/v1/trips/docGeneration/bulk':
            payload = get_payload(event)
            req_type = payload.get("documentType")
            mode = payload.get("mode")
            if req_type == "ewayBill":
                if mode == "manual":
                    manual_payload = {"loc": payload.get("fromLoc"), "trip_id": payload.get("tripId")}
                    return eway_bill.generate_manual_ewaybill(manual_payload)                
                return eway_bill.generate_bulk_ewaybills(event, token_data=token_data)
            elif req_type == "taxInvoice":
                return tax_invoice.generate_bulk_tax_invoices(event, token_data=token_data)
            elif req_type == "deliveryChallan":
                return delivery_challan.generate_bulk_dcs(event, token_data=token_data)
            else:
                return error_response(error="Failed", details="Invalid document type", status_code=400)
        
        if raw_path == '/v1/trips/webhook/status':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.TRIP_STATUS_WEBHOOK)
            return webhook_handler.handle_trip_status_webhook(event, token_data=token_data)
        
        if raw_path == '/v1/trips/webhook/docGenStatus':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.DOC_GEN_STATUS_WEBHOOK)
            return webhook_handler.handle_doc_gen_status_webhook(event, token_data=token_data)

        if raw_path == '/v1/trips/assignPadlock':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = assign_padlock(event=payload, token_data=token_data)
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
                "locCodes": loc_codes
            }
            validate(event=params, schema=schemas.LOC_IN_TRIP_VALIDATION)
            if source == 'wmsplus':
                return webhook_handler.validate_locs_in_trip_wms(event, token_data=token_data)
            elif source == 'simplus':
                return webhook_handler.validate_locs_in_trip(event, token_data=token_data)


        if raw_path == '/v1/trips/createBrkdownTrip':
            body = event.get("body")
            json_body = json.loads(body) if body else {}
            payload = {camel_to_snake_case(k): v for k, v in json_body.items()}            
            response = create_brkdown_trip(event=payload, token_data=token_data)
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
    

# a = eway_bill.generate_manual_ewaybill({"queryStringParameters":{'bolNo': 2001279249}})
# print(a)

# a = main( {'resource': '/v1/trips/endTrip', 'path': '/v1/trips/endTrip', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X3ZpZXciXSwiYWxsQWNjZXNzIjp0cnVlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsicm91dGVfdmlldyIsInJvdXRlX3dyaXRlIl0sIjE2MDEiOlsiY29udHJhY3RfdmlldyIsInJhdGVfdmlldyJdfX0sInNlc3Npb24iOiJmMzZiM2ZmNy0xY2IxLTQ1NGQtOGY1MC1lMTAzNjZmOGQ5YmYiLCJzZXNzaW9uX2lkIjoiNDZhNzhmZjAtMjMzZC00NTM1LWEzNmQtMDU3MmMwYjQ4MzNlIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQ2NzU1NzYsImlhdCI6MTc2NDY3NDY3NiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.Ikyo7CUsvLmAn3mPPfZXoRZYhLjrWocQNaPQZuZneQauZIsOBcXq0EhXcEjbDhjSfsIMZIYt5U2ZOLEultddJEqUWGMTY40eaQGfTa_0PKB4e1R1GbXN7YWkFYaXN8IkzfJbXtCiGFldp5x8jx74S_bJ48IupSA0uCurUyMXZ3ckeDvV1MMH4Ma3OOwMErL6gpLAPpr8YZ9OR0tud8kTIX-KlGsFhbaN43kMOplepgi0jrEWiyUkDxoaZ8Oyzq5PNbkZdmU-GZ6Oq2yVhwMOLghIk4vr4bsyqDmDk_2--LxpvLCRnhO7IRfxMUwx-hSFnsBJqUeVU2G5imMpI_DCse2ZB2ifzji8mIX0Fv7D9R-5Yp5w0T6hr3yyqWBDlnscMHYf6PEPJMniSg-Tbq_K2wYHOgdUAxfzZvGQ4UFqnggVOn3TEqq2On4eoWGJAl8m1NnHjkBP5zoHdAai9ZgyaxlOTGNSrEHLdAwx89K3KGkP9TnW3YOCD_IhajRXhEK2YYtpUpC4AakK5McwWMzOF0xCd-ZI0nRHkIWA3AnnGcITgv1ZlnZ21ohQ6CgWQDWHR-EZ_55SdisMqqwtmUXru_SZ3nbT1t8vRl-_mh9QqIBPJS-eIFBTjLImbFpI4YZKGJGs6j20oX00tarV011YX6zoowAjN0bIGd-jG1Uo_9M',
#                                                                                                             'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'false', 'CloudFront-Is-Mobile-Viewer': 'true', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '136676', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'http://localhost:5173', 'priority': 'u=1, i', 'Referer': 'http://localhost:5173/', 'sec-ch-ua': '"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"', 'sec-ch-ua-mobile': '?1', 'sec-ch-ua-platform': '"Android"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36', 'Via': '2.0 57d2ad4472ab6c6adffdda496034ba22.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'Pmuhf7TXTD7qyWvhNbOOA71wrTdwCYNDabVjxtpJetCbseJVeOVIcg==', 'X-Amzn-Trace-Id': 'Root=1-692ec90a-3163358703fb7aa31a5a854e', 'X-Forwarded-For': '103.88.83.34, 15.158.22.182', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwicHJvZmlsZV91cmkiOiJwcm9maWxlcy9hdmF0YXJzL21hbGVfYXZhdGFyXzMucG5nIiwiZGlzcGxheV9uYW1lIjoiQW51cmFnIFJhamFuIFNvbmthciIsInBlcm1pc3Npb25zIjp7InJlc291cmNlcyI6WyJjb250cmFjdF92aWV3Il0sImFsbEFjY2VzcyI6dHJ1ZSwibG9jYXRpb25QZXJtaXNzaW9ucyI6eyIxNTk0IjpbInJvdXRlX3ZpZXciLCJyb3V0ZV93cml0ZSJdLCIxNjAxIjpbImNvbnRyYWN0X3ZpZXciLCJyYXRlX3ZpZXciXX19LCJhdWQiOiJmbGVldF91YXQiLCJzZXNzaW9uX2lkIjoiYzQzMTE2MWQtOWQwYS00NjMwLWE5ODktMjUwZjk5NzQ2MGRjIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQ3NTk4OTEsImlhdCI6MTc2NDY3MzQ5MSwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.PBIGSwUOel_gJ0j2oOH3N3ZjAeYrXEPmNQv5aTEZVWzAsFIkS596nQtPBGQ0b44wzkP8lLfMTwd8NfXTri1z1u1rnxsEx6_hmEGekzehdHGK9xr7L2hvTHiTDDMbv4a0NLl5sOiwJZ03egVdUHgMyDakvqPw59yXkwi0yN6snaKRL_4OiBhmst02XNiyc2hPeBYqgdSoab8EX_L4AVrGrPz3lnZauW15QNB7Y_qm3MJcLlTosGu2A6deOfD2DNcHsC-uu7xn0UeGfdzwbs3-IoUDQ5xR-BGb77qkXFTuHE324JIJE9Flf501RUB9ipAYb5Mqg8tiO2u-LxsZtZR4M7FZy7lf14RuznSnNX4aorjj8vAa7IeiHwkfYuRtAh8lJga2Dny7vWkW2KH15xWDrlh0J4st3zwgolwAnqWbpNx9O8NoOeWoG_HpUMR7bVkVO1eDAg-1ekiqbADUXhHnCfQipjueiesXFSnD7eVtzcgPFajOBxyp9Xtp5RsNkQPvfD0w1nts7K3O6NE4ipTj7PrIItvyyMtYQyNKh99AKVcwmsrsEfY1Us482QsnXnzXPs0_JWB-485wVS9W_WmFGukMukpZvZc74HnpVfC3aVlN3r9mSANQrQt-9LXIicVktse5iSmx9SVkyk3L94kPx5IJQGkJ_Fx0DBN_OntN0Ho'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['false'], 'CloudFront-Is-Mobile-Viewer': ['true'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['136676'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['http://localhost:5173'], 'priority': ['u=1, i'], 'Referer': ['http://localhost:5173/'], 'sec-ch-ua': ['"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"'], 'sec-ch-ua-mobile': ['?1'], 'sec-ch-ua-platform': ['"Android"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36'], 'Via': ['2.0 57d2ad4472ab6c6adffdda496034ba22.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['Pmuhf7TXTD7qyWvhNbOOA71wrTdwCYNDabVjxtpJetCbseJVeOVIcg=='], 'X-Amzn-Trace-Id': ['Root=1-692ec90a-3163358703fb7aa31a5a854e'], 'X-Forwarded-For': ['103.88.83.34, 15.158.22.182'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': '3d4zqe', 'resourcePath': '/v1/trips/endTrip', 'httpMethod': 'POST', 'extendedRequestId': 'U9RZxFdMhcwEQQw=', 'requestTime': '02/Dec/2025:11:10:02 +0000', 'path': '/dev/v1/trips/endTrip', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1764673802977, 'requestId': '57e2f579-c1a8-45d7-87d0-8c7cabe085ee', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '103.88.83.34', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'rtvbxo', 'apiId': 'd9a4qpxns5'}, 'body': '{"tripId":101743,"delayReason":"alksnd"}', 'isBase64Encoded': False})
# print(a)



# a = main( {'resource': '/v1/trips/endTrip', 'path': '/v1/trips/endTrip', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X3ZpZXciXSwiYWxsQWNjZXNzIjp0cnVlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsicm91dGVfdmlldyIsInJvdXRlX3dyaXRlIl0sIjE2MDEiOlsiY29udHJhY3RfdmlldyIsInJhdGVfdmlldyJdfX0sInNlc3Npb24iOiJmMzZiM2ZmNy0xY2IxLTQ1NGQtOGY1MC1lMTAzNjZmOGQ5YmYiLCJzZXNzaW9uX2lkIjoiNDZhNzhmZjAtMjMzZC00NTM1LWEzNmQtMDU3MmMwYjQ4MzNlIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQ2NzU1NzYsImlhdCI6MTc2NDY3NDY3NiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.Ikyo7CUsvLmAn3mPPfZXoRZYhLjrWocQNaPQZuZneQauZIsOBcXq0EhXcEjbDhjSfsIMZIYt5U2ZOLEultddJEqUWGMTY40eaQGfTa_0PKB4e1R1GbXN7YWkFYaXN8IkzfJbXtCiGFldp5x8jx74S_bJ48IupSA0uCurUyMXZ3ckeDvV1MMH4Ma3OOwMErL6gpLAPpr8YZ9OR0tud8kTIX-KlGsFhbaN43kMOplepgi0jrEWiyUkDxoaZ8Oyzq5PNbkZdmU-GZ6Oq2yVhwMOLghIk4vr4bsyqDmDk_2--LxpvLCRnhO7IRfxMUwx-hSFnsBJqUeVU2G5imMpI_DCse2ZB2ifzji8mIX0Fv7D9R-5Yp5w0T6hr3yyqWBDlnscMHYf6PEPJMniSg-Tbq_K2wYHOgdUAxfzZvGQ4UFqnggVOn3TEqq2On4eoWGJAl8m1NnHjkBP5zoHdAai9ZgyaxlOTGNSrEHLdAwx89K3KGkP9TnW3YOCD_IhajRXhEK2YYtpUpC4AakK5McwWMzOF0xCd-ZI0nRHkIWA3AnnGcITgv1ZlnZ21ohQ6CgWQDWHR-EZ_55SdisMqqwtmUXru_SZ3nbT1t8vRl-_mh9QqIBPJS-eIFBTjLImbFpI4YZKGJGs6j20oX00tarV011YX6zoowAjN0bIGd-jG1Uo_9M',
#                                                                                                             'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'false', 'CloudFront-Is-Mobile-Viewer': 'true', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '136676', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'http://localhost:5173', 'priority': 'u=1, i', 'Referer': 'http://localhost:5173/', 'sec-ch-ua': '"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"', 'sec-ch-ua-mobile': '?1', 'sec-ch-ua-platform': '"Android"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36', 'Via': '2.0 57d2ad4472ab6c6adffdda496034ba22.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'Pmuhf7TXTD7qyWvhNbOOA71wrTdwCYNDabVjxtpJetCbseJVeOVIcg==', 'X-Amzn-Trace-Id': 'Root=1-692ec90a-3163358703fb7aa31a5a854e', 'X-Forwarded-For': '103.88.83.34, 15.158.22.182', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwicHJvZmlsZV91cmkiOiJwcm9maWxlcy9hdmF0YXJzL21hbGVfYXZhdGFyXzMucG5nIiwiZGlzcGxheV9uYW1lIjoiQW51cmFnIFJhamFuIFNvbmthciIsInBlcm1pc3Npb25zIjp7InJlc291cmNlcyI6WyJjb250cmFjdF92aWV3Il0sImFsbEFjY2VzcyI6dHJ1ZSwibG9jYXRpb25QZXJtaXNzaW9ucyI6eyIxNTk0IjpbInJvdXRlX3ZpZXciLCJyb3V0ZV93cml0ZSJdLCIxNjAxIjpbImNvbnRyYWN0X3ZpZXciLCJyYXRlX3ZpZXciXX19LCJhdWQiOiJmbGVldF91YXQiLCJzZXNzaW9uX2lkIjoiYzQzMTE2MWQtOWQwYS00NjMwLWE5ODktMjUwZjk5NzQ2MGRjIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQ3NTk4OTEsImlhdCI6MTc2NDY3MzQ5MSwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.PBIGSwUOel_gJ0j2oOH3N3ZjAeYrXEPmNQv5aTEZVWzAsFIkS596nQtPBGQ0b44wzkP8lLfMTwd8NfXTri1z1u1rnxsEx6_hmEGekzehdHGK9xr7L2hvTHiTDDMbv4a0NLl5sOiwJZ03egVdUHgMyDakvqPw59yXkwi0yN6snaKRL_4OiBhmst02XNiyc2hPeBYqgdSoab8EX_L4AVrGrPz3lnZauW15QNB7Y_qm3MJcLlTosGu2A6deOfD2DNcHsC-uu7xn0UeGfdzwbs3-IoUDQ5xR-BGb77qkXFTuHE324JIJE9Flf501RUB9ipAYb5Mqg8tiO2u-LxsZtZR4M7FZy7lf14RuznSnNX4aorjj8vAa7IeiHwkfYuRtAh8lJga2Dny7vWkW2KH15xWDrlh0J4st3zwgolwAnqWbpNx9O8NoOeWoG_HpUMR7bVkVO1eDAg-1ekiqbADUXhHnCfQipjueiesXFSnD7eVtzcgPFajOBxyp9Xtp5RsNkQPvfD0w1nts7K3O6NE4ipTj7PrIItvyyMtYQyNKh99AKVcwmsrsEfY1Us482QsnXnzXPs0_JWB-485wVS9W_WmFGukMukpZvZc74HnpVfC3aVlN3r9mSANQrQt-9LXIicVktse5iSmx9SVkyk3L94kPx5IJQGkJ_Fx0DBN_OntN0Ho'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['false'], 'CloudFront-Is-Mobile-Viewer': ['true'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['136676'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['http://localhost:5173'], 'priority': ['u=1, i'], 'Referer': ['http://localhost:5173/'], 'sec-ch-ua': ['"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"'], 'sec-ch-ua-mobile': ['?1'], 'sec-ch-ua-platform': ['"Android"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36'], 'Via': ['2.0 57d2ad4472ab6c6adffdda496034ba22.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['Pmuhf7TXTD7qyWvhNbOOA71wrTdwCYNDabVjxtpJetCbseJVeOVIcg=='], 'X-Amzn-Trace-Id': ['Root=1-692ec90a-3163358703fb7aa31a5a854e'], 'X-Forwarded-For': ['103.88.83.34, 15.158.22.182'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': '3d4zqe', 'resourcePath': '/v1/trips/endTrip', 'httpMethod': 'POST', 'extendedRequestId': 'U9RZxFdMhcwEQQw=', 'requestTime': '02/Dec/2025:11:10:02 +0000', 'path': '/dev/v1/trips/endTrip', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1764673802977, 'requestId': '57e2f579-c1a8-45d7-87d0-8c7cabe085ee', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '103.88.83.34', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Mobile Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'rtvbxo', 'apiId': 'd9a4qpxns5'}, 'body': '{"tripId":101743,"delayReason":"alksnd"}', 'isBase64Encoded': False})
# print(a)



# a = main({'resource': '/v1/trips/docGeneration/bulk', 'path': '/v1/trips/docGeneration/bulk', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwicHJvZmlsZV91cmkiOiJwcm9maWxlcy9hdmF0YXJzL21hbGVfYXZhdGFyXzMucG5nIiwiZGlzcGxheV9uYW1lIjoiQW51cmFnIFJhamFuIFNvbmthciIsInBlcm1pc3Npb25zIjp7InJlc291cmNlcyI6WyJjb250cmFjdF92aWV3Il0sImFsbEFjY2VzcyI6dHJ1ZSwibG9jYXRpb25QZXJtaXNzaW9ucyI6eyIxNTk0IjpbInJvdXRlX3ZpZXciLCJyb3V0ZV93cml0ZSJdLCIxNjAxIjpbImNvbnRyYWN0X3ZpZXciLCJyYXRlX3ZpZXciXX19LCJhdWQiOiJmbGVldF91YXQiLCJzZXNzaW9uX2lkIjoiNzg0MTljMTgtZmVmMy00YTU2LTliMGMtMjgzMTY3N2M5NWY5IiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjYxNDMwNTIsImlhdCI6MTc2NjA1NjY1MiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.ADS57J3_oYt_vhJ-hy-DjcbQLqHk6by5sUG2W-Q5qh_cCfkF3IkphvKwG9jMb8eJ6zDrSTqtzISL9KG53wZdzcUyQBHF9W1_bREt5kiasm5yf0uAbar5aW1YMN26Au8VOTap51l48RuvRxRVRE8OUbRhicWLW6xtwic_iAttc6j5gg6ZUDfBFEV6xwHIyZM2x6S0LcZvobyzWYuNLMYsa4ohgaYrotvTMKGTqCFGIOOnRhTvNMPfJt_-Dx7Jpu2CyfmOzO8OtnmmVBIpQBtT1Qg874Vq_WQ4eUxNfthky1QD2-VI-Mg9BswXdDC2bPKvL5wf1QVHh7Lv2utzrN0dZSIvHwkk_LD7wNJy_8frGBcUSEqcTNIr5rAY2NUbmaL6ysjRtzRHg5mL6N0u7QGE3AWA2HmXM1UmzHf6FQ6a2ime6THpDWybbREY48_CBV9ylvCk7wNeZ_G8S-a5uUlo7Q0wm__OCnWy59LXGYW21mifBGoq4hKmHo9lONod8yiA9zWd65yc5UNakcfxdb1UJK-ZI0iD_lU7PBM9Mb-pJ4AanIsSSAngxgqtKiRpJGXYzSFQnbvJwoZmuT_YzHmxyXfO3yQTIDpgYvJtkGJHsh4MeMNAevUgj1tOvDoSBe0HLnXvSS8xqw1shIBeYEDUUgaYJ3PaIdUB2Vw09YcTprU', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '10029', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'http://localhost:5173', 'priority': 'u=1, i', 'Referer': 'http://localhost:5173/', 'sec-ch-ua': '"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36', 'Via': '2.0 fe9f9e6d9fa2db978534f7ec4b158154.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'U8oKgh99eZ3QP9VGfAtyLD7wbLlQr9MUigDiai9fK_DR8hhwlg04bA==', 'X-Amzn-Trace-Id': 'Root=1-6943e54a-6c130e654678050958854727', 'X-Forwarded-For': '203.92.48.130, 18.68.57.68', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwicHJvZmlsZV91cmkiOiJwcm9maWxlcy9hdmF0YXJzL21hbGVfYXZhdGFyXzMucG5nIiwiZGlzcGxheV9uYW1lIjoiQW51cmFnIFJhamFuIFNvbmthciIsInBlcm1pc3Npb25zIjp7InJlc291cmNlcyI6WyJjb250cmFjdF92aWV3Il0sImFsbEFjY2VzcyI6dHJ1ZSwibG9jYXRpb25QZXJtaXNzaW9ucyI6eyIxNTk0IjpbInJvdXRlX3ZpZXciLCJyb3V0ZV93cml0ZSJdLCIxNjAxIjpbImNvbnRyYWN0X3ZpZXciLCJyYXRlX3ZpZXciXX19LCJhdWQiOiJmbGVldF91YXQiLCJzZXNzaW9uX2lkIjoiNzg0MTljMTgtZmVmMy00YTU2LTliMGMtMjgzMTY3N2M5NWY5IiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjYxNDMwNTIsImlhdCI6MTc2NjA1NjY1MiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.ADS57J3_oYt_vhJ-hy-DjcbQLqHk6by5sUG2W-Q5qh_cCfkF3IkphvKwG9jMb8eJ6zDrSTqtzISL9KG53wZdzcUyQBHF9W1_bREt5kiasm5yf0uAbar5aW1YMN26Au8VOTap51l48RuvRxRVRE8OUbRhicWLW6xtwic_iAttc6j5gg6ZUDfBFEV6xwHIyZM2x6S0LcZvobyzWYuNLMYsa4ohgaYrotvTMKGTqCFGIOOnRhTvNMPfJt_-Dx7Jpu2CyfmOzO8OtnmmVBIpQBtT1Qg874Vq_WQ4eUxNfthky1QD2-VI-Mg9BswXdDC2bPKvL5wf1QVHh7Lv2utzrN0dZSIvHwkk_LD7wNJy_8frGBcUSEqcTNIr5rAY2NUbmaL6ysjRtzRHg5mL6N0u7QGE3AWA2HmXM1UmzHf6FQ6a2ime6THpDWybbREY48_CBV9ylvCk7wNeZ_G8S-a5uUlo7Q0wm__OCnWy59LXGYW21mifBGoq4hKmHo9lONod8yiA9zWd65yc5UNakcfxdb1UJK-ZI0iD_lU7PBM9Mb-pJ4AanIsSSAngxgqtKiRpJGXYzSFQnbvJwoZmuT_YzHmxyXfO3yQTIDpgYvJtkGJHsh4MeMNAevUgj1tOvDoSBe0HLnXvSS8xqw1shIBeYEDUUgaYJ3PaIdUB2Vw09YcTprU'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['10029'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['http://localhost:5173'], 'priority': ['u=1, i'], 'Referer': ['http://localhost:5173/'], 'sec-ch-ua': ['"Not)A;Brand";v="8", "Chromium";v="138", "Google Chrome";v="138"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36'], 'Via': ['2.0 fe9f9e6d9fa2db978534f7ec4b158154.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['U8oKgh99eZ3QP9VGfAtyLD7wbLlQr9MUigDiai9fK_DR8hhwlg04bA=='], 'X-Amzn-Trace-Id': ['Root=1-6943e54a-6c130e654678050958854727'], 'X-Forwarded-For': ['203.92.48.130, 18.68.57.68'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'xctnkn', 'resourcePath': '/v1/trips/docGeneration/bulk', 'httpMethod': 'POST', 'extendedRequestId': 'VyDDpFY_BcwEN7w=', 'requestTime': '18/Dec/2025:11:28:10 +0000', 'path': '/dev/v1/trips/docGeneration/bulk', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1766057290114, 'requestId': '2f7c6cd0-45a6-42fd-a5ce-4abc2394ed00', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '203.92.48.130', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'sl3dbv', 'apiId': 'd9a4qpxns5'}, 'body': '{"tripId":1823758,"fromLoc":171,"documentType":"ewayBill","mode":"manual"}', 'isBase64Encoded': False})
# print(a)
