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


def main(event, context=None):
    """
    Lambda handler
    """
    logger.info(event)

    try:
        token_data = is_authorized(event.get('params').get('header').get('Authorization'))
        if not token_data:
            return error_response(INVALID_TOKEN)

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
        response = getattr(module, fun_name)(payload=payload, token_data=token_data, params=params)
        logger.info(response)

        return response
    except Exception as err:
        logger.exception(err)
        return error_response(SOMETHING_WENT_WRONG)
    


# a = main({'body-json': {}, 'params': {'path': {}, 'querystring': {'page': '1', 'pageSize': '10'}, 'header': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en;q=0.9', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbInZpZXdfY29udHJhY3QiLCJ2aWV3X3ZlaGljbGUiLCJ2aWV3X3JvdXRlIiwidmlld19yYXRlIiwiYXBwcm92ZV9jb250cmFjdCIsImFwcHJvdmVfdmVoaWNsZSIsImFwcHJvdmVfcm91dGUiLCJhcHByb3ZlX3JhdGUiXX0sInNlc3Npb24iOiI3YzVlMjQ3ZC03NGRiLTRkNDYtODBmNS1jY2JiNDIzNDhjNjgiLCJzZXNzaW9uX2lkIjoiODIwNDlhN2ItNjU5Ni00ZDI2LWIxMzEtMzdiY2UwYzc5NThiIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjE4MTIyMzQsImlhdCI6MTc2MTgxMTMzNCwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.NQbEI5FzMAkwR05VlufFBSY4fgTtDQSScyYWCm399sp5Xddy-Wo0YfSsX0CkOXdS8dZib5dnOTWmcNJ6_GfJN7HpS9VHhrxJloZl9l1dm2pa7VTIUXTcE8SCPNJkEHVXJq5A9VYjpjUp3eiyK3or3VR9vrl9QT7sApqTEzTYLo8VTpNhhB9a7c0_37HjnYc16MQa-X72fXCEsua10HxVE05Xf8VV3CdLNTC88IO6_KgdLYnsyMqor835MYYiYW6aL4q5Jcko42abvZh0MAN37HWpJm23MWXayAhjTC1HL7HqdE2IynGg7IAvFO2hpoOHdV2MVHOG0RN7ZC8OqjGqC_pE8DhCRC6k7Xxfmmsb6-WHvD8bTzg8Mh46VSkQlTv-6O4bGuVCmyeyPaNiRmDlH5bkBL0-vUxC5_gxKAe2PSoaL8YhMZV3EjID7izHZWVngbGv0nr9VCIijdmpDLHgj3ZEXhjI02EbS1JEj6J6s3oE6GP0ML4ffODe4QX2tEEBh1fxwFZgdRFGSG_t9ZFR6EeTsCKhSx7JR4biKEi7KP59YfHgVDY1DTX_ED5PUlGtPdvLFL4wvAc8oHktownkFm27FqaO21mbwaAK9b8yfGK0iQkLet0F7Ho-Ruyh971WdfYcZTNE93Ynq0IjjCP1YKSux8bM5hhkBb-IFYhFhAo', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'Via': '2.0 8623b5c13db2419c6cab143e4240ddc0.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'Jz64TnRkKGDgTNZQi12iGbLFUZfxg1oV8OrMq3m8xvtrljL1WaPsmg==', 'X-Amzn-Trace-Id': 'Root=1-69031b97-16fac5661e015c5e33a27e5d', 'X-Forwarded-For': '223.228.48.1, 15.158.22.138', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'GET', 'stage': 'dev', 'source-ip': '223.228.48.1', 'user': '', 'user-agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'user-arn': '', 'request-id': '04f825b4-1ca9-42a7-b9cf-24d145d0b6f2', 'resource-id': 'cj5597', 'resource-path': '/v1/master/listContracts'}})
# print(a)
