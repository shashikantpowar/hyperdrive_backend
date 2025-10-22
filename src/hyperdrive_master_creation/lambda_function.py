import importlib
import json
import logging
import os
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, error_response

logger = logging.getLogger(__name__)
logger.setLevel(secrets.LOG_LEVEL)

HANDLER_MAP = {
    "contract_create": "modules.contract.handler",
    "supplier_list": "modules.contract.handler",
    "list_contracts": "modules.contract.handler",
    "update_contract":  "modules.contract.handler",
    "dc_city_list":  "modules.contract.handler",
    "pre_signed_post":  "modules.contract.handler",
    "create_route":  "modules.route.handler",
    "calculate_route_estimates":  "modules.route.handler",
    "list_routes":  "modules.route.handler",
    "update_route":  "modules.route.handler",
    "create_rate":  "modules.rate.handler",
    "update_rate":  "modules.rate.handler",
    "list_rates":  "modules.rate.handler",    
    "create_fleet":  "modules.fleet.handler",
    "list_fleet":  "modules.fleet.handler",
    "update_fleet":  "modules.fleet.handler",      
}


def last_segment_from_event(event):
    ctx = event.get("context") or {}
    path = ctx.get("path") or ctx.get("resource-path") or ctx.get("resourcePath")
    if not path:
        return None
    return path.strip("/").split("/")[-1]


def main(event, context=None):
    """
    Lambda handler
    """
    logger.info(event)
    print("🐍 File: hyperdrive_master_creation/lambda_function.py | Line: 31 | main ~ event",event)
    try:
        headers = event.get('headers', {})
        token = headers.get('authorization') or headers.get('Authorization', '')

        raw_path = event["context"]["resource-path"]
        endpoint = last_segment_from_event(event)
        logger.info("Routing path: %s", endpoint)
        fun_name = camel_to_snake_case(endpoint)
        print("🐍 File: hyperdrive_master_creation/lambda_function.py | Line: 41 | main ~ fun_name",fun_name)

        payload = {camel_to_snake_case(k): v for k, v in event.get("body-json", "{}").items()}
        params = {camel_to_snake_case(k): v for k, v in event.get("params").get("querystring", {}).items()}
        
        module_name = HANDLER_MAP.get(fun_name)
        module = importlib.import_module(module_name)
        response = getattr(module, fun_name)(payload=payload, token_data=None, params=params)
        logger.info(response)

        return response
    except Exception as err:
        logger.exception(err)
        return error_response(SOMETHING_WENT_WRONG)
    


