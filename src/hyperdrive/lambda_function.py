import json
import logging
from datetime import datetime

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def simple_response(status_code, message, data=None):
    return {
        "statusCode": status_code,
        "body": json.dumps({
            "message": message,
            "data": data,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        })
    }

def handle_get_projects(event):
    query_params = event.get('queryStringParameters', {})
    response_data = {
        "param1_received": query_params.get('param1'),
        "param2_received": query_params.get('param2')
    }
    return simple_response(200, "GET request handled for projects route.", response_data)

def handle_post_data_v1(event):
    try:
        payload = json.loads(event.get('body', '{}'))
        response_data = {
            "received_key1": payload.get('key1'),
            "received_key2": payload.get('key2')
        }
        return simple_response(200, "POST request handled for v1 data.", response_data)
    except json.JSONDecodeError:
        return simple_response(400, "Invalid JSON body.")

def handle_get_metrics(event):
    query_params = event.get('queryStringParameters', {})
    response_data = {
        "start_date": query_params.get('startDate'),
        "end_date": query_params.get('endDate'),
        "limit": query_params.get('limit')
    }
    return simple_response(200, "GET request handled for metrics route.", response_data)

def handle_post_data_v2(event):
    try:
        payload = json.loads(event.get('body', '{}'))
        response_data = {
            "received_id": payload.get('id'),
            "received_status": payload.get('status')
        }
        return simple_response(200, "POST request handled for v2 data.", response_data)
    except json.JSONDecodeError:
        return simple_response(400, "Invalid JSON body.")

def handle_create_loc(event):
    try:
        payload = json.loads(event.get('body', '{}'))
        return simple_response(200, "POST request handled for CREATE_LOC route.", {"status": "Payload received and processed."})
    except json.JSONDecodeError:
        return simple_response(400, "Invalid JSON body.")

ROUTES = {
    'GET': {
        '/v1/module1/path1': handle_get_projects,
        '/v1/module2/path2': handle_get_projects,
        '/v1/module3/pathA': handle_get_metrics
    },
    'POST': {
        '/v1/module1/path1': handle_post_data_v1,
        '/v1/module2/path2': handle_post_data_v1,
        '/v1/module4/pathB': handle_post_data_v2,
        '/locations': handle_create_loc
    }
}

def main(event, context):
    path = event.get('path', '')
    http_method = event.get('httpMethod')
    
    logger.info(f"Received {http_method} request for path: {path}")

    try:
        if http_method in ROUTES and path in ROUTES[http_method]:
            handler_function = ROUTES[http_method][path]
            return handler_function(event)
        else:
            return simple_response(404, "Endpoint not found", None)
            
    except Exception as e:
        logger.error(f"An unexpected error occurred: {str(e)}")
        return simple_response(500, "Internal Server Error", str(e))