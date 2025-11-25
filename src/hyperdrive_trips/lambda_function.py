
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
from modules.padlock.handler import assign_padlock, open_padlock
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
    
# a = main({'resource': '/v1/trips/openPadlock', 'path': '/v1/trips/openPadlock', 'httpMethod': 'POST', 'headers': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X3ZpZXciXSwiYWxsQWNjZXNzIjp0cnVlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsicm91dGVfdmlldyIsInJvdXRlX3dyaXRlIl0sIjE2MDEiOlsiY29udHJhY3RfdmlldyIsInJhdGVfdmlldyJdfX0sInNlc3Npb24iOiIwYWY3NjYxOC04MzNkLTQxNDItODJmNC01OThjZTIxZGNmNGYiLCJzZXNzaW9uX2lkIjoiYjE1ZTg2ODctMWNkYS00MGZlLWJmNjEtMWVkZDBmZjg5MjkxIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQwNzI4NDIsImlhdCI6MTc2NDA3MTk0MiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.RhCF22lkyQEkvxfoy4-_9ET9sDwcdN4VWigY2H0X0_PxYUo81dZ7dJGWwI99qBSfexrGnMFfy4YDkHcp3ljK2xjckLIvA0Z935D5SwDlv_TYlJcN4ftGhwLoZXs8npXQkPhd5HUL5ND_wLE2mPSM3q_v3fex4w8U4W1iealBOIKS2LwwTkIyl0eU44ADmWOO1VF7S5Cwo4YN6H5IstJorwo_3YppPS6sjwOIV9ebkZlI2b3IGL63u8mz0P45GJOA4jwJ38AQOe19EZ4uCYm8tLmdRpdB67WyKrZUjDKWxtpX6_flWTFuT7ytUas2tyZY1-81xwRiRssxyAdrZu9mw1F42FBgAG-jn2bePF3mYJuFIRZneedD70J2itk-F4m0rHxhXIduWtOfHQAxJGgFMrqyjGitC33h1RpOL7eOfl_8DsvGrNfQeYBWP5T2i3pP84TVUlHWZXGcVJNMvVn2LeqKeZN8JnY-8r4rJL3ylnstv_qJxeBVYdQD5F5c9NLcske_2sEtb6AuP6fDkRvqYv-mmPhTDy6yCVp71fqPsy1wPjgecscVSkKAjsw7FBGvdkFtXN4mCI4ygwqO2nrm-B849YWfyoOoxo9Iksubq3EK50zYxBHPcTfZN_MtIQBcZ3jLN9WEmg79gIzBGsMUPY1UjWqPU4IZSuvvzfh3hk0',
#                                                                                                                    'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '10029', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '6dc453f8-2a2a-4678-af4c-3b1cdad19d59', 'User-Agent': 'PostmanRuntime/7.49.1', 'Via': '1.1 7fadec67483932afc5d1809c0659de34.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'QLdA2FpvxSR00lIm-WLRsJFK8Yn3XQ_IQnSt2ZAJTMqKT4FfmH7LzQ==', 'X-Amzn-Trace-Id': 'Root=1-6925953b-70d95ea722c402413f475910', 'X-Forwarded-For': '203.92.48.130, 15.158.22.180', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['*/*'], 'Accept-Encoding': ['gzip, deflate, br'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE3MiI6WyJ0cmlwX3dyaXRlIl0sIjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdfX0sInNlc3Npb24iOiJiMDZiZjA0Yi00ZWZlLTQxZTQtYjNmNS01MDU0Mjk2ZTg2MmEiLCJzZXNzaW9uX2lkIjoiYzM2NzM0MzUtMmFhMy00MzVkLWE1YjAtMjFhOTQ3NmYwZjQ5IiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQwNjM2MTIsImlhdCI6MTc2NDA2MjcxMiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.CDbLtliW0GXjz3VWbKWUWtgz9KiZSCTzVqQeasj43Y68ZOlAACOqtdo3NAK0mYetkIY4afaXh0PeHPjdPhBH5MUYX4uuCjI4sOhVShlJSaqygWbKzzpcVaxuVvQvRMlCoUF_3AEWBgwpimNIwI-nmCIhEsxI0YaVdCje2-7j7LHImpgFGDqrBhxC5lJ572wvGW4l9PYvL6dM0ddPKFAI_QWqG0-PsL-HUf7c_-jnlpSKJPe7OMwwvQYi7c9vq_frTsdV9BrSq5Sw3eoXRnXcSzCt6oiyZm2hrckROtVmqQuYuUXuWyjabkq3f7I6pZccFsGYeTTLdKEpaxTmDyMYobt-RWTJFX9Hqkp1nEJROXAKT5EQIIjewEm9neMkd7pe9t2EdH15rt2rDiSKQlBJvYlkExSVPEW_c1fcwIbKPK6ygPQxQ9HmMs93i8PqDB3K_ixQpJNuWopOUHU5vAtLUKeR0hmJOdwxYjQ3vubJ5ifIWHoSaTfELtB3KMS9fxFs_X-NKEmPxa6MPlTIwxtR6dYEhIH9e3wqnjXtbckw7PUGxXuUhZTOX8AeF8KriwDGpW7EHjEzaptNK4lv7qHAzb4E6N-OSA6Ta5xLb9hSx9sqGRiBsDer7ykksD8qo4UhXccNCMeOQh2zBcL0gMSOMTDeOolrFCeIxYuKPO1tJHU'], 'Cache-Control': ['no-cache'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['10029'], 'CloudFront-Viewer-Country': ['IN'], 'Content-Type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'Postman-Token': ['6dc453f8-2a2a-4678-af4c-3b1cdad19d59'], 'User-Agent': ['PostmanRuntime/7.49.1'], 'Via': ['1.1 7fadec67483932afc5d1809c0659de34.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['QLdA2FpvxSR00lIm-WLRsJFK8Yn3XQ_IQnSt2ZAJTMqKT4FfmH7LzQ=='], 'X-Amzn-Trace-Id': ['Root=1-6925953b-70d95ea722c402413f475910'], 'X-Forwarded-For': ['203.92.48.130, 15.158.22.180'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'jk60n1', 'resourcePath': '/v1/trips/openPadlock', 'httpMethod': 'POST', 'extendedRequestId': 'UmRBVH9dBcwELKA=', 'requestTime': '25/Nov/2025:11:38:35 +0000', 'path': '/dev/v1/trips/openPadlock', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1764070715369, 'requestId': 'c6e683cb-ea42-4886-a5b4-d389f9295e46', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '203.92.48.130', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'PostmanRuntime/7.49.1', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': '2z3zev', 'apiId': 'd9a4qpxns5'}, 'body': '{\n    "tripId": 101629,\n    "loc": 3089,\n    "lat": "12.9645",\n    "lng": "77.71455"\n}', 'isBase64Encoded': False})
# print(a)