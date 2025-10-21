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
    


# a = main({'body-json': {'contractId': 20663, 'routeName': 'Mumbai–Pune Daily Route', 'estimatedTime': 150, 'stops': [{'loc': '1594', 'distancePrev': 0, 'timePrev': '0'}, {'loc': '1601', 'distancePrev': 35.8, 'timePrev': '45'}, {'loc': '1108', 'distancePrev': 58.4, 'timePrev': '75'}], 'estimatedKm': 94.2, 'tollCost': 150.75, 'frequency': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], 'startDate': '2025-12-31', 'endDate': '2026-12-30'}, 'params': {'path': {}, 'querystring': {}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': 'fee9cfc6-ffc4-40bf-a2de-4c407f470887', 'User-Agent': 'PostmanRuntime/7.49.0', 'Via': '1.1 98d0559864f73df6f6a82beaacdff652.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'OTCcGFSKqINcRQyfLrbk8_VBz6-NS6SvuGKZ64XaZ2yTZj-qxCtuyw==', 'X-Amzn-Trace-Id': 'Root=1-68f623a3-73a006300c76d168509023d1', 'X-Forwarded-For': '106.194.212.142, 18.68.63.12', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'POST', 'stage': 'dev', 'source-ip': '106.194.212.142', 'user': '', 'user-agent': 'PostmanRuntime/7.49.0', 'user-arn': '', 'request-id': '727b93cb-0cd4-4903-abd6-3e649db19a87', 'resource-id': 'c9bhbi', 'resource-path': '/v1/master/createRoute'}})
# print(a)
