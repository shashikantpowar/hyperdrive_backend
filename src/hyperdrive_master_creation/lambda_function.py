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
    

# a = main({'body-json': {'contractId': 20190, 'effectiveFrom': '2025-09-03'}, 'params': {'path': {}, 'querystring': {}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': 'd9e211f0-dbe1-482e-85dc-76e2798a953a', 'User-Agent': 'PostmanRuntime/7.48.0', 'Via': '1.1 c9bba5d83ceccb3e138d05faafb10954.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'HYLAhshikIHTnG2fh_jg5FQ11BGiiZhIDfGGJtyD-mKtnpbI-mCQRQ==', 'X-Amzn-Trace-Id': 'Root=1-68e77371-153f61a7612a27b42d33da17', 'X-Forwarded-For': '137.97.217.246, 18.68.57.77', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'POST', 'stage': 'dev', 'source-ip': '137.97.217.246', 'user': '', 'user-agent': 'PostmanRuntime/7.48.0', 'user-arn': '', 'request-id': 'b3b294e6-357d-40b9-bd85-fd8afb095cbd', 'resource-id': 'uwwckr', 'resource-path': '/v1/master/updateContract'}})
# print(a)