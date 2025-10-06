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
}


def last_segment_from_event(event):
    ctx = event.get("context") or {}
    # Prefer $context.path (actual path with values), fallback to resource-path (route template)
    path = ctx.get("path") or ctx.get("resource-path") or ctx.get("resourcePath")
    if not path:
        return None
    return path.strip("/").split("/")[-1]



def main(event, context=None):
    """
    Lambda handler
    """
    logger.info(event)
    try:
        headers = event.get('headers', {})
        token = headers.get('authorization') or headers.get('Authorization', '')

        raw_path = event["context"]["resource-path"]
        endpoint = last_segment_from_event(event)
        logger.info("Routing path: %s", endpoint)
        fun_name = camel_to_snake_case(endpoint)

        payload = json.loads(event.get("body", "{}"))
        params = event.get("queryStringParameters", {})

        module_name = HANDLER_MAP.get(fun_name)
        module = importlib.import_module(module_name)
        print("🐍 File: hyperdrive_master_creation/lambda_function.py | Line: 37 | main ~ module",module)
        print(raw_path)
        response = getattr(module, fun_name)(payload=payload, token_data=None, params=params)
        logger.info(response)

        return response
    except Exception as err:
        logger.exception(err)
        return error_response(SOMETHING_WENT_WRONG)
    

a = main({'body-json': {'vendorId': 111, 'freightMethod': 'FR', 'effectiveFrom': '2025-09-01', 'effectiveTo': '2025-09-01'}, 'params': {'path': {}, 'querystring': {}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': 'e808d357-db36-404e-9d92-921bccee03af', 'User-Agent': 'PostmanRuntime/7.48.0', 'Via': '1.1 244599dac3b6870d24f59489eedfd068.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'CR2PjudLDYGZsITJIcp5VR4HXxT058yTVXoznJ8jZVAhUHMgG_riVA==', 'X-Amzn-Trace-Id': 'Root=1-68e39990-0cb0cbc70f93d1204baf98eb', 'X-Forwarded-For': '137.97.217.246, 18.68.57.73', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'POST', 'stage': 'dev', 'source-ip': '137.97.217.246', 'user': '', 'user-agent': 'PostmanRuntime/7.48.0', 'user-arn': '', 'request-id': 'e3054fb7-d646-43c1-b838-4fe8f789aa72', 'resource-id': 'wvr1br', 'resource-path': '/v1/contract/create'}})
print(a)