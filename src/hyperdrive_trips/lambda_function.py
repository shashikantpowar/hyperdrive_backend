import json
import logging
from datetime import datetime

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
    
def handle_get_created_trips(event):
    query_params = event.get('queryStringParameters', {})
    response_data = {
        "dc_received": query_params.get('dc')
    }
    return simple_response(200, "GET request handled for trips.get_created route.", response_data)

ROUTES = {
    'GET': {
        '/v1/trips/get_created': handle_get_created_trips,
    },
    # Add other methods and routes here later
}

def main(event, context):
    path = event.get('path', '')
    http_method = event.get('httpMethod')
    
    logger.info(f"Received {http_method} request for path: {path}")

    try:
        # Check for a specific handler in the ROUTES dictionary
        if http_method in ROUTES and path in ROUTES[http_method]:
            handler_function = ROUTES[http_method][path]
            return handler_function(event)
        
        # If no specific handler is found, handle it with the catch-all ANY method logic
        # You can add logic here to handle various paths under /v1/trips
        if path.startswith('/v1/trips/'):
            return simple_response(200, f"Catch-all handler for trips service. Path: {path}")
            
        else:
            return simple_response(404, "Endpoint not found", None)
            
    except Exception as e:
        logger.error(f"An unexpected error occurred: {str(e)}")
        return simple_response(500, "Internal Server Error", str(e))