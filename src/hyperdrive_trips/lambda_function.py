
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
from modules.breakdown.handler import update_trip_breakdown_vehicle
import update_trips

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
        if raw_path == '/v1/trips/tripsList': # rename to get_new_projects
            #return get_trips.handle_get_created_trips(event)
            try:
                print("inside /v1/trips function.....")
                #query_params = event.get('queryStringParameters', {}) or {}
                #user_id = auth_res['user_info']['user_id']
                query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
                user_id = 'admin_user'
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
                return get_trips.mark_non_ops_route(event, token_data=token_data)
            else:
                validate(event=payload, schema=schemas.MARK_NON_OPS_TRIP)
                return get_trips.mark_non_ops_trip(event, token_data=token_data)

        if raw_path == '/v1/trips/assignVehicle':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.ASSIGN_VEHICLE)
            return get_trips.assign_vehicle(event, token_data=token_data)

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
            return get_trips.propose_updated_distance(event, token_data=token_data)

        if raw_path == '/v1/trips/updateTripTrack':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_TRACK)
            return get_trips.update_trip_track(event, token_data=token_data)

        if raw_path == '/v1/trips/updateTripStatus':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_STATUS)
            return get_trips.update_trip_status(event, token_data=token_data)

        if raw_path == '/v1/trips/docGeneration':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "bolNo": int(query_params.get("bolNo")),
            "docType": query_params.get("docType")
            }
            validate(event=params, schema=schemas.DOC_GENERATION)
            if params.get("docType") == "invoice":
                return tax_invoice.generate_tax_invoice(event)
            elif params.get("docType") == "challan":
                return delivery_challan.generate_challan(event)
            elif params.get("docType") == "ewaybill":
                return eway_bill.generate_ewaybill(event)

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
            return get_trips.end_trip(event, token_data=token_data)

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
    
a = main( {'resource': '/v1/trips/updateTripBreakdownVehicle', 'path': '/v1/trips/updateTripBreakdownVehicle', 'httpMethod': 'POST', 'headers': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdLCIzMDg5IjpbInRyaXBfd3JpdGUiXX19LCJzZXNzaW9uIjoiYzRmZTY2ZjEtYjUwNi00MGI2LWEwYzItMTA5NTBiNzA0YTQxIiwic2Vzc2lvbl9pZCI6IjA0MGQyZWNiLWVhODQtNDM3OS04NTIyLTVkODY4ZDcyYjQwZSIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzY0MDU1NzM5LCJpYXQiOjE3NjQwNTQ4MzksInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.OaqlrA7zOEic_EUjjN9wu5eSPSQn52frGNfpnwA-Xm9rT4KM4suRDb-H24CdjVReQM1MeyqcdaELpMSdKT8hpQnhQNNVC8VOxHEm_jpbyHkkYyrpAGPEHpJvROxLF6l6tCKNE3vk3xKoBtNUYn74CPZbwQzT73sEA7Fi2zvU9f70fL7gWvwGL_aCEWqT-1m3nkvdLgsZ25XeIhKE_picPE0Jdrg94NPKXKFVjuhUHLA46LyaeMz2X3RMXndcGYDhem4JHQnMyjjZxYGf_LPAzHiYwxYYb1AOcflYprAl1f4VIKCPFJQlu4qpmT5V_fzX6s2m5BeRBeghmxvFziQxSyUDZqe3YuFuqzeDWW7syGUr_SLmY7Yz69YfvQM2IQE8w9czV_pF5PbAWLcOet5UrDSJCBKi58XVNUNp56mkZbZKx4PpYvew9dBv0WqrhCMkNSGRakRRh0QJK6SfgW8G9KsohQ0nw0jVKvY14D2TOApDBMaUpkKmM2ecHVgCWi674Pm9sQ5iZ17YgJ8DLwESkotDQ1botuyx9EpErm4qTKtL5t0DhfPq7cvMsQflfth7yFh5IngwIldnQBKPeZIZFDb9PZ3pWJ9fvVUaerEhsWRkc3C_LHpzq6XoIBp4_vf2Dsd6jk9P2wAwttBQPkjW_vudo0tYVxVwcTLtcC0v2VE',
                                                                                                                                                  'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '10029', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '9a2b9167-3f42-4c60-8db0-c9e0a7d963b1', 'User-Agent': 'PostmanRuntime/7.49.1', 'Via': '1.1 7fadec67483932afc5d1809c0659de34.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'VDZTCBT_M6hnA11qHHLZ_aldlxUHMxeLViWRj0id7IjzWi06G5izWg==', 'X-Amzn-Trace-Id': 'Root=1-69254c10-4027e317517097df4010da4c', 'X-Forwarded-For': '203.92.48.130, 15.158.22.178', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['*/*'], 'Accept-Encoding': ['gzip, deflate, br'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdfX0sInNlc3Npb24iOiI3MmFhMzg0MS0xZjYyLTQ5NmYtOGIxZS1mZjU3MjNjODUyNjAiLCJzZXNzaW9uX2lkIjoiZGI5YzM4NzAtNDgwMy00NTUzLWJiYTgtNWI2YmQ4YjE0YjRmIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQwNTI2MTUsImlhdCI6MTc2NDA1MTcxNSwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.PujlpouVli2VBdy8kBUjSYWQPjklUuNrEvZKaGTsmBRWYZ_fIA09eOHYFn0Kqefq3Ssf4F4MdR6Q_kYFjAXFbCybaGxvXcZpdjg8dt20XQYDPUghmZlSOVzoRezwP93KJnCxDqHUtbI-B2xSQ5ToHBi6EPwCdKbMqW0OkE3BFSz6wX1WgfbtUnjB8dMUViM_i3xyUGWNGFdc6fFCio0rZ2o3qMXNufy9YQkW1RrBPobuL1fRFaRDqKFdt1N6yXSpWZppFOxileSP_y66jfIVA3TIX0MsTUPSzfu3JMVzFDQn807DrHlWXJJDi6KUyjAh1BQxLbY3V9_-WMjzEQkKr3EspN0f3__3cww_D9SbLD7ujl2S8xWF2-nxZWcQw1hxVp8p4hSxkG0mwkRgV63JkkeaD2tDWpP0xcoEIqKmnm2N_tnIBz3nWX4tdjnvOwVoA7n-nzFhmTlNaLydtbf4dJwJbCB3vNfmuSKUtZ_iMg3J6L-rIkQw-nHNYrZr9Z8qNBoahq3XaIZFap7T3GAHoL4iAuT5KyOz2-HWscy2RLWghA-e6lvtjBhKENtf3nPULclz0zRGoQl4vnMmNIwJ0r5nSv3Vl9pSRRUaXnFTaHb4eYJ4L2EqcO1q-s8pxS9Bh9PuJDetiMOU9rX_yaSFAOJ5xOk3pK37qiYjr57s850'], 'Cache-Control': ['no-cache'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['10029'], 'CloudFront-Viewer-Country': ['IN'], 'Content-Type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'Postman-Token': ['9a2b9167-3f42-4c60-8db0-c9e0a7d963b1'], 'User-Agent': ['PostmanRuntime/7.49.1'], 'Via': ['1.1 7fadec67483932afc5d1809c0659de34.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['VDZTCBT_M6hnA11qHHLZ_aldlxUHMxeLViWRj0id7IjzWi06G5izWg=='], 'X-Amzn-Trace-Id': ['Root=1-69254c10-4027e317517097df4010da4c'], 'X-Forwarded-For': ['203.92.48.130, 15.158.22.178'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'yvzgs2', 'resourcePath': '/v1/trips/updateTripBreakdownVehicle', 'httpMethod': 'POST', 'extendedRequestId': 'UljSlG8chcwETdQ=', 'requestTime': '25/Nov/2025:06:26:24 +0000', 'path': '/dev/v1/trips/updateTripBreakdownVehicle', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1764051984163, 'requestId': 'e9d86d29-8b9e-43d7-a8b9-cee2cba6e3f8', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '203.92.48.130', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'PostmanRuntime/7.49.1', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'txd48y', 'apiId': 'd9a4qpxns5'}, 'body': '{\n    "vehicleId": 10525,\n    "tripId":101560,\n    "action": "assign" \n}', 'isBase64Encoded': False})
print(a)