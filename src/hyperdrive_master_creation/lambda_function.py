import importlib
import json
import logging
import os
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, error_response
from more_sso import auth_required, init_sso_config, root_auth_required
from modules.auth.authentication import is_authorized

logger = logging.getLogger(__name__)
logger.setLevel(secrets.LOG_LEVEL)


init_sso_config(
 public_key_uri="ea308b8b-4356-490d-bef9-f328abead6e1",
 audience="fleet_uat"
)


HANDLER_MAP = {
    "contract_create"               :   "modules.contract.handler",
    "supplier_list"                 :   "modules.contract.handler",
    "list_contracts"                :   "modules.contract.handler",
    "update_contract"               :   "modules.contract.handler",
    "dc_city_list"                  :   "modules.contract.handler",
    "pre_signed_post"               :   "modules.contract.handler",
    "create_route"                  :   "modules.route.handler",
    "calculate_route_estimates"     :   "modules.route.handler",
    "list_routes"                   :   "modules.route.handler",
    "update_route"                  :   "modules.route.handler",
    "create_rate"                   :   "modules.rate.handler",
    "update_rate"                   :   "modules.rate.handler",
    "list_rates"                    :   "modules.rate.handler",    
    "create_fleet"                  :   "modules.fleet.handler",
    "list_fleet"                    :   "modules.fleet.handler",
    "update_fleet"                  :   "modules.fleet.handler",  
    "verify_vehicle_details"        :   "modules.fleet.handler",
    "list_gps_vendors"              :   "modules.fleet.handler",
    "verify_gps_device_status"      :   "modules.fleet.handler"
}




def last_segment_from_event(event):
    ctx = event.get("context") or {}
    path = ctx.get("path") or ctx.get("resource-path") or ctx.get("resourcePath")
    if not path:
        return None
    return path.strip("/").split("/")[-1]


# @auth_required(permission='role',value='admin')
def main(event, context=None):
    """
    Lambda handler
    """
    logger.info(event)
    print("🐍 File: hyperdrive_master_creation/lambda_function.py | Line: 31 | main ~ event",event)

    try:
        if event.get("resolverContext"):
            user = {"role":"default",**event.get("resolverContext")}
        else:
            user = is_authorized(event.get('params').get('header').get('Authorization'))
        print("🐍 File: hyperdrive_master_creation/lambda_function.py | Line: 64 | main ~ user",user)

    except:
        pass    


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
    


# a = main({'body-json': {}, 'params': {'path': {}, 'querystring': {'limit': '1'}, 'header': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwicGVybWlzc2lvbnMiOnt9LCJhdWQiOiJzc28iLCJzZXNzaW9uIjoiOTU1YzMwY2MtMTU1ZS00N2JjLWI2MjctNGRjMGZmMGJmNDgxIiwic2Vzc2lvbl9pZCI6IjU3YzU5YjZmLWIzZjYtNDY1Mi1iMzFkLWFmMjY2M2QxYjgxOCIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzYxNzEzODIxLCJpYXQiOjE3NjE3MTI5MjEsInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.ZMYIehxrRxTJgya9bmaHCupG95zl-OCQNaHVvAdU7K_1OgrhP-DcSWm-nexjnHhSHOrK9nsbnzC_frSj3cbK856fnazX533aYg2Fsh8OfvRNOPG8Iw18C7HyYeA0X71QgT3QzykrHdPBSEAPG7Kn_ytyDz1vrL67JHzDYumLN1cO9M9NWj9-fiLk4xtIU0taS8ck2B8I-vxweDnrCVkndSEZiKSDfeMsHPTAbQbvcKBQtdQSrluL87nIN1wGMDPTI5PR_1beszWZRkIYmTF5ud-kT7VhLs7cpIsw0TJ-JPCD2ZLD6gZU7z5nQx5DyaVnAFUcJLbZomL39FAKLYl614oQvzMsKmV-F73KvPrTcP_aOIS1STy5gLl5xcJZI0Gumk25WgaQ4LwoDi_zaCkhcyRLCfXI13LKrunNlm8oWueMVGMUaXAkQKhjeJcLmtlTZ9IiatOuidjl8k69GXFjj2iL5C_pr5-o3FigzM0wk30Ax-pM4TugR3S2QvFjzJD2kwZZBoTaEbc_5e_YJSaMJYwnIXMP3dfypIcO4xf4sVBaFMav7o3Co9wPc-9UkvvX_v3AQtmZr46VhWFZrhN0vWXbAWm7vfedhRYP4vFoJfvQ37516TtqEwn40bsZYa0BcJ0QGEAhGxjIKnV7WhP5JRbrD8Hy8MChLYoAbOajx-I', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '17ba5899-7662-4266-8914-8610a6dca54a', 'User-Agent': 'PostmanRuntime/7.49.0', 'Via': '1.1 020873db1c43b536009b06ed5b89f9fc.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'FAop5Z_vLuzZbAq7TbIFcMigmi0NoL7BaAmpfEpFIYNiqcfKtkKBhA==', 'X-Amzn-Trace-Id': 'Root=1-6901aca6-590fbf641e85ac0650d375f8', 'X-Forwarded-For': '137.97.217.246, 15.158.22.140', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'GET', 'stage': 'dev', 'source-ip': '137.97.217.246', 'user': '', 'user-agent': 'PostmanRuntime/7.49.0', 'user-arn': '', 'request-id': '2ff5afb8-680e-4c67-86a5-c65eb9e80de0', 'resource-id': '2yvih4', 'resource-path': '/v1/master/supplierList'}})
# print(a)
