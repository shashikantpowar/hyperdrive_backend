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
        msg = str(err) or ""

        # ✅ If the handler already raised with a known prefix, let API GW map it
        if msg.startswith(("Conflict:", "BadRequest:", "NotFound:", "InternalError:")):
            raise

        # ❗Otherwise wrap as a 500 with your standard body
        wrapped = {"msg": "Technical Issue. Please contact IT support.",  # or SOMETHING_WENT_WRONG
                "result": {"details": msg[:500]}}
        raise Exception(f"InternalError: {json.dumps(wrapped)}")    
    # except ApiError as ae:
    #     print(f"{ae.prefix}: {json.dumps(ae.body)}")
    #     raise Exception(f"{ae.prefix}: {json.dumps(ae.body)}")

    # except Exception as err:
    #     logger.exception(err)
    #     body = {"msg": SOMETHING_WENT_WRONG, "result": {"details": str(err)[:500]}}
    #     raise Exception(f"InternalError: {json.dumps(body)}")
    

# a = main({'body-json': {'vendorId': 4020072, 'freightMethod': 'FR', 'effectiveFrom': '2025-09-02', 'effectiveTo': '2025-10-10'}, 'params': {'path': {}, 'querystring': {}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '2fcc7412-7b86-43d6-af12-42cf4882724e', 'User-Agent': 'PostmanRuntime/7.48.0', 'Via': '1.1 42d8b5806519269a38fa2b69fb2e2d36.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': '7USD-xAcqu_F-uc8YB3BvSEt9LxMIlh-0B7ENZ2h518JzqpjdyuI8A==', 'X-Amzn-Trace-Id': 'Root=1-68e6247c-20480ba76b7196fe100b7211', 'X-Forwarded-For': '137.97.217.246, 18.68.57.107', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'POST', 'stage': 'dev', 'source-ip': '137.97.217.246', 'user': '', 'user-agent': 'PostmanRuntime/7.48.0', 'user-arn': '', 'request-id': '0949a8b0-22e5-46f2-b225-e8b25123f30f', 'resource-id': '9lis35', 'resource-path': '/v1/master/contractCreate'}})
# print(a)