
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

def response(status_code, result, msg="success"):
    """Standard response format."""
    return {
        "statusCode": status_code,
        "body": json.dumps({
            "msg": msg,
            "result": result
        })
    }


def auth_token(token):
    """Authenticate the JWT token and return the decoded user info if valid."""
    try:
        if token.startswith("Bearer "):
            token = token[len("Bearer "):]

        decoded_token = jwt.decode(token, JWT_SECRET_KEY, algorithms=['HS256'])

        if 'exp' in decoded_token:
            expiration_date = datetime.utcfromtimestamp(decoded_token['exp'])
            if expiration_date < datetime.utcnow():
                return {"msg": "error", "message": "Token has expired."}

        return {
            "msg": "success",
            "message": "Token is active",
            "user_info": {
                "user_id": decoded_token.get('user_id'),
                "firstname": decoded_token.get('firstname'),
                "lastname": decoded_token.get('lastname'),
                "role": decoded_token.get('role'),
                "scopes": decoded_token.get('scopes', [])
            }
        }
    except jwt.ExpiredSignatureError:
        return {"msg": "error", "message": "Token has expired."}
    except jwt.InvalidTokenError:
        return {"msg": "error", "message": "Invalid token."}
    except Exception as e:
        return {"msg": "error", "message": str(e)}


def get_payload(event):
    """Parse and return the JSON payload from the event's body."""
    try:
        return json.loads(event.get('body', '{}'))
    except Exception as e:
        raise ValueError(f"Error parsing JSON body: {str(e)}")


def main(event, context):
    logger.info("Event received: %s", event)

    # Extract token from headers
    headers = event.get('headers', {})
    token = headers.get('authorization') or headers.get('Authorization', '')
    auth_res = auth_token(token)

    # logger.info("Auth result: %s", auth_res)
    # if auth_res.get('msg') != 'success':
    #     return response(401, "Session expired or invalid. Please login again.", "error")

    raw_path = event.get('path')
    logger.info("Routing path: %s", raw_path)

    try:
        # payload = get_payload(event)
        # logger.info("Payload: %s", payload)

        if raw_path == '/v1/trips': # rename to get_new_projects
            #return get_trips.handle_get_created_trips(event)
            try:
                query_params = event.get('queryStringParameters', {}) or {}
                #user_id = auth_res['user_info']['user_id']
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
                    "status": query_params.get("status", ""),
                }

                # Validate using AWS Lambda Powertools
                validate(event=params, schema=schemas.TRIPS)
                return get_trips.handle_get_created_trips(event)

            except SchemaValidationError as exception:
                return response(500, 'error', str(exception))
            except Exception as exception:
                return response(500, 'error', str(exception))

        if raw_path == '/signedUrl':
            validate(event=payload, schema=schemas.PRE_SIGNED_URL_POST)
            # return generate_s3_urls.pre_signed_url_post(payload)
            if 'ddr_read' in auth_res.get('user_info', {}).get('scopes', []):
                user_id = auth_res['user_info']['user_id']
                return generate_s3_urls.pre_signed_url_post(payload)
            else:
                return response(401, 'error', 'Unauthorized access')

        elif raw_path == '/request_aadhaar_otp_surepass':
            validate(event=payload, schema=schemas.REQUEST_AADHAAR_OTP)
            # return request_aadhaar_otp_surepass(payload)
            if 'ddr_write' in auth_res.get('user_info', {}).get('scopes', []):
                user_id = auth_res['user_info']['user_id']
                return request_aadhaar_otp_surepass(payload)
            else:
                return response(401, 'error', 'Unauthorized access')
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
