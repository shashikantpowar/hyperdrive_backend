import importlib
import json
import logging
import os
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, error_response, ApiError

logger = logging.getLogger(__name__)
logger.setLevel(secrets.LOG_LEVEL)

HANDLER_MAP = {
    "contract_create": "modules.contract.handler",
    "supplier_list": "modules.contract.handler",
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

        payload = {camel_to_snake_case(k): v for k, v in event.get("body-json", "{}").items()}
        params = {camel_to_snake_case(k): v for k, v in event.get("params").get("querystring", {}).items()}
        
        module_name = HANDLER_MAP.get(fun_name)
        module = importlib.import_module(module_name)
        response = getattr(module, fun_name)(payload=payload, token_data=None, params=params)
        logger.info(response)

        return response
    except ApiError as ae:
        raise Exception(f"{ae.prefix}: {json.dumps(ae.body)}")

    except Exception as err:
        logger.exception(err)
        body = {"msg": SOMETHING_WENT_WRONG, "result": {"details": str(err)[:500]}}
        raise Exception(f"InternalError: {json.dumps(body)}")
    

# a = main({'body-json': {'vendorId': 4020072, 'freightMethod': 'FR', 'effectiveFrom': '2025-09-02', 'effectiveTo': '2025-10-10'}, 'params': {'path': {}, 'querystring': {}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '10029', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '6f4e12ac-31ef-43f1-91cc-ef20584dc49a', 'User-Agent': 'PostmanRuntime/7.48.0', 'Via': '1.1 430b905be220acad607f370219d1315e.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'bWl21j4Ko0MeeZG82E42xK5Q0z17JISkSYfG9hL6kmGhw9_UoYMnhA==', 'X-Amzn-Trace-Id': 'Root=1-68e6033d-6a81c1df22ec3554177ff08b', 'X-Forwarded-For': '203.92.48.130, 18.68.57.69', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'POST', 'stage': 'dev', 'source-ip': '203.92.48.130', 'user': '', 'user-agent': 'PostmanRuntime/7.48.0', 'user-arn': '', 'request-id': 'b05f8f37-c387-4c42-a740-6154c67b30c5', 'resource-id': '9lis35', 'resource-path': '/v1/master/contractCreate'}})
# print(a)