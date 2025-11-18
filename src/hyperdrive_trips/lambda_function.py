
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

logger.info("all imports done")

_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,Authorization",
    "Access-Control-Allow-Methods": "OPTIONS,POST,GET,PUT,PATCH,DELETE",
}

def success_response(
    msg: str = SUCCESS,
    status_code: int = 200,
    result=None,
):
    """
    Function created to provide success response
    """
    return {
        "statusCode": status_code,
        "headers": _CORS,
        "body": json.dumps({"message": msg, "result": result}),
    }    



def error_response(error: str, status_code: int = 400, details: str = ""):
    """
    Function created to provide error response.
    """
    return {
        "statusCode": status_code,
        "headers": _CORS,
        "body": json.dumps({"error": error, "details": details}),
    }  

def _to_proxy_response(resp):
    """
    Accepts:
      - already-proxy dict: {statusCode, headers, body} -> return as-is
      - legacy success_response/error_response dict with keys like:
           {"status_code": 409, "error": "...", "msg": "...", "result": {...}}
      - plain object -> wrap as 200 OK
    """
    if isinstance(resp, dict) and "statusCode" in resp and "body" in resp:
        # assume already proxy-shaped
        # ensure body is str
        if not isinstance(resp["body"], str):
            import json as _json
            resp["body"] = _json.dumps(resp["body"])
        return resp

    # legacy dict
    if isinstance(resp, dict):
        code = resp.get("status_code") or resp.get("statusCode") or 200
        msg = resp.get("msg") or resp.get("message")
        err = resp.get("error")
        result = resp.get("result")

        if int(code) >= 400:
            return error_response(status_code=int(code), error=err or msg or "Request failed", details=result)
        else:
            return success_response(result=result if result is not None else resp, msg=msg or "OK", status=int(code))

    # anything else -> 200 with serialised body
    import json as _json
    return {
        "statusCode": 200,
        "headers": {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET,PUT,PATCH,DELETE",
        },
        "body": _json.dumps(resp),
    }

def response(status_code, result, msg="success"):
    """Standard response format."""
    return {
        "statusCode": status_code,
        "msg": msg,
        "result": result
    }
    
def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'msg': message,
        'result': detail
        }


def get_payload(event):
    """
    Parse and return the JSON payload from the event's body,
    handling both proxy ('body') and non-proxy ('body-json') integrations.
    """
    try:
        # Check for proxy integration first
        if 'body' in event and event['body']:
            return json.loads(event['body'])
        # Fallback to non-proxy integration
        elif 'body-json' in event:
            return event['body-json']
        else:
            return {}
    except Exception as e:
        raise ValueError(f"Error parsing JSON body: {str(e)}")


def main(event, context):
    logger.info("Event received: %s", event)
    raw_path = event["context"]["resource-path"]
    # Extract token from headers
    print("auth****")
    print(event.get('params').get('header').get('Authorization'))
    token_data = is_authorized(event.get('params').get('header').get('Authorization'))
    print(token_data)
    if not token_data and raw_path not in WMS_PATHS:
            #return _error_response(status_code=401, message=INVALID_TOKEN)
            res = {
                "status_code":401,
                "message": INVALID_TOKEN
            }
            return _to_proxy_response(res)

    logger.info("Routing path: %s", raw_path)

    try:
        if raw_path == '/v1/trips': # rename to get_new_projects
            #return get_trips.handle_get_created_trips(event)
            try:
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
                return get_trips.handle_get_created_trips(event)

            except SchemaValidationError as exception:
                return _error_response(message=str(exception), status_code=500)
            except Exception as exception:
                return _error_response(message=str(exception), status_code=500)

        if raw_path == '/v1/trips/presigned_url':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.PRE_SIGNED_URL_POST)
            return generate_s3_urls.pre_signed_url_post(payload)

        if raw_path == '/v1/trips/vehicle_list':
            #payload = get_payload(event)
            #validate(event=payload, schema=schemas.GET_AVAILABLE_VEHICLES)
            return get_trips.get_available_vehicles(event)

        if raw_path == '/v1/trips/vehicle_details':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "fleet_id": int(query_params.get("fleet_id"))
            }
            validate(event=params, schema=schemas.VEHICLE_DETAILS)
            return get_trips.get_vehicle_details(event)
        
        if raw_path == '/v1/trips/rate_details':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "rateId": int(query_params.get("rateId"))
            }
            validate(event=params, schema=schemas.RATE_DETAILS)
            return get_trips.get_rate_details(event)
        
        if raw_path == '/v1/trips/route_details':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "routeId": int(query_params.get("routeId"))
            }
            validate(event=params, schema=schemas.ROUTE_DETAILS)
            return get_trips.get_route_details(event)

        if raw_path == '/v1/trips/trip_route':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "trip_id": int(query_params.get("trip_id"))
            }
            validate(event=params, schema=schemas.TRIP_ROUTE)
            return get_trips.get_trip_route(event)

        if raw_path == '/v1/locations':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "loc_type": query_params.get("loc_type")
            }
            validate(event=params, schema=schemas.GET_LOCATIONS)
            return location_apis.get_locations(event)

        if raw_path == '/v1/trips/mark_non_ops':
            payload = get_payload(event)
            req_type = payload.get('type')
            if req_type == 'route':
                validate(event=payload, schema=schemas.MARK_NON_OPS_ROUTE)
                return get_trips.mark_non_ops_route(event, token_data=token_data)
            else:
                validate(event=payload, schema=schemas.MARK_NON_OPS_TRIP)
                return get_trips.mark_non_ops_trip(event, token_data=token_data)

        if raw_path == '/v1/trips/assign_vehicle':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.ASSIGN_VEHICLE)
            return get_trips.assign_vehicle(event, token_data=token_data)

        if raw_path == '/v1/update_s3_key':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_S3_KEY)
            return generate_s3_urls.update_s3_key(event, token_data=token_data)

        if raw_path == '/v1/ad_hoc_trips/locations':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "searchKey": query_params.get("searchKey", "")
            }
            validate(event=params, schema=schemas.GET_LOCS)
            return ad_hoc_trips.get_locs(event)

        if raw_path == '/v1/ad_hoc_trips/contracts':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
                "freightMethod": query_params.get("freightMethod", "")
            }
            validate(event=params, schema=schemas.GET_CONTRACTS)
            return ad_hoc_trips.get_contracts(event)

        if raw_path == '/v1/ad_hoc_trips/rates':
            #payload = get_payload(event)
            return ad_hoc_trips.get_rates(event)

        if raw_path == '/v1/ad_hoc_trips/vehicles':
            #payload = get_payload(event)
            #validate(event=payload, schema=schemas.ASSIGN_VEHICLE)
            return ad_hoc_trips.get_vehicles()
        
        if raw_path == '/v1/ad_hoc_trips/check_loc_in_trips':
            # payload = get_payload(event)
            # validate(event=payload, schema=schemas.CHECK_LOC_IN_TRIPS)
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode"))
            }
            validate(event=params, schema=schemas.CHECK_LOC_IN_TRIPS)
            return ad_hoc_trips.check_loc_in_trips(event)

        if raw_path == '/v1/ad_hoc_trips/create_ad_hoc_trip':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.CREATE_AD_HOC_TRIP)
            return ad_hoc_trips.handle_ad_hoc_trip_create(event)
        
        if raw_path == '/v1/trips/get_trip_vehicle_details':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.GET_AVAILABLE_VEHICLES)
            return get_trips.get_trip_vehicle_details(event)

        if raw_path == '/v1/trips/trip_progress_details':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.TRIP_PROGRESS_DETAILS)
            return get_trips.trip_progress_details(event)
        
        if raw_path == '/v1/trips/propose_updated_distance':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.PROPOSE_UPDATED_DISTANCE)
            return get_trips.propose_updated_distance(event, token_data=token_data)

        if raw_path == '/v1/trips/update_trip_track':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_TRACK)
            return get_trips.update_trip_track(event, token_data=token_data)

        if raw_path == '/v1/trips/update_trip_status':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.UPDATE_TRIP_STATUS)
            return get_trips.update_trip_status(event)

        if raw_path == '/v1/trips/doc_generation':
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

        if raw_path == '/v1/trips/check_loc_shipment':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode")),
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.CHECK_LOC_SHIPMENT)
            return intermediate_stop_apis.check_loc_shipment(event)

        if raw_path == '/v1/trips/check_geo_fencing':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "locCode": int(query_params.get("locCode")),
            "userLatitude": float(query_params.get("userLatitude")),
            "userLongitude": float(query_params.get("userLongitude"))
            }
            validate(event=params, schema=schemas.CHECK_GEO_FENCING)
            return intermediate_stop_apis.check_geo_fencing(event)

        if raw_path == '/v1/trips/end_trip':
            payload = get_payload(event)
            validate(event=payload, schema=schemas.END_TRIP)
            return get_trips.end_trip(event, token_data=token_data)

        if raw_path == '/v1/trips/doc_gen_status':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": int(query_params.get("tripId"))
            }
            validate(event=params, schema=schemas.DOC_GEN_STATUS)
            return get_trips.doc_gen_status(event, token_data=token_data)
        
        if raw_path == '/v1/trips/is_doc_gen_required':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "tripId": query_params.get("tripId"),
            "locCode": query_params.get("locCode")
            }
            validate(event=params, schema=schemas.IS_DOC_GEN_REQUIRED)
            return get_trips.is_doc_gen_required(event, token_data=token_data)

        if raw_path == '/v1/trips/fms_vendor_list':
            return get_trips.fms_vendor_list(event, token_data=token_data)

        if raw_path == '/v1/trips/contracts':
            query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
            params = {
            "vendorId": int(query_params.get("vendorId"))
            }
            validate(event=params, schema=schemas.SUPPLIER_CONTRACTS)
            return get_trips.contracts(event, token_data=token_data)

        else:
            return response(404, "Endpoint not found", "error")

    except SchemaValidationError as e:
        logger.error("Schema validation failed: %s", str(e))
        return response(400, str(e), "error")

    except ValueError as e:
        logger.error("Invalid payload: %s", str(e))
        return response(400, str(e), "error")

    except Exception as e:
        logger.exception("Unhandled exception")
        return response(500, str(e), "error")