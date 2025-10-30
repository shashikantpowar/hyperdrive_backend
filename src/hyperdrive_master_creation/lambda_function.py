import importlib
import json
import logging
import os
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, error_response, ApiError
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
    logger.info(event)
    try:
        token_data = is_authorized(event.get('params').get('header').get('Authorization'))
        if not token_data:
            raise ApiError(401, "Invalid or missing token")

        headers = event.get('headers', {}) or {} 
        # raw_path = event["context"]["resource-path"]
        raw_path = event.get("resource")  # e.g., "/v1/master/createRate"
        endpoint = raw_path.strip("/").split("/")[-1] if raw_path else None        
        # endpoint = last_segment_from_event(event)
        fun_name = camel_to_snake_case(endpoint)

        body = event.get("body")
        json_body = json.loads(body) if body else {}
        payload = {camel_to_snake_case(k): v for k, v in json_body.items()}

        qs = event.get("queryStringParameters") or {}
        params = {camel_to_snake_case(k): v for k, v in qs.items()}

        # payload = {camel_to_snake_case(k): v for k, v in (event.get("body-json") or {}).items()}
        # params = {camel_to_snake_case(k): v for k, v in (event.get("params") or {}).get("querystring", {}).items()}

        module_name = HANDLER_MAP.get(fun_name)
        if not module_name:
            raise ApiError(404, f"Unknown endpoint: {fun_name}")

        module = importlib.import_module(module_name)
        response = getattr(module, fun_name)(payload=payload, token_data=token_data, params=params)

        if isinstance(response, dict):
            code = response.get("status_code") or response.get("statusCode")
            if code and int(code) >= 400:
                msg = response.get("error") or response.get("message") or "Request failed"
                raise ApiError(int(code), msg)

        return response

    except ApiError as e:
        raise
    except Exception as err:
        logger.exception(err)
        raise Exception("500:Something went wrong")

# a = main({'body-json': {}, 'params': {'path': {}, 'querystring': {'page': '1', 'pageSize': '10'}, 'header': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJQcm9kdWN0IE1hbmFnZXIgIiwiam9iX2JhbmQiOiI4IiwiYnVzaW5lc3NfdW5pdCI6IlRlY2ggJiBQcm9kdWN0IiwiZW1haWwiOiJhbnVyYWcuc29ua2FyQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsid3JpdGVfY29udHJhY3QiLCJ3cml0ZV92ZWhpY2xlIiwid3JpdGVfcm91dGUiLCJ3cml0ZV9yYXRlIiwidmlld19jb250cmFjdCIsInZpZXdfdmVoaWNsZSIsInZpZXdfcm91dGUiLCJ2aWV3X3JhdGUiLCJhcHByb3ZlX2NvbnRyYWN0IiwiYXBwcm92ZV92ZWhpY2xlIiwiYXBwcm92ZV9yb3V0ZSIsImFwcHJvdmVfcmF0ZSJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdfX0sInNlc3Npb24iOiJmMGJjOTUxZS01NmMyLTQ5ZTQtYWFmMS01MWU0OWYwMjhlZjUiLCJzZXNzaW9uX2lkIjoiODg0NzlmNWUtMTBmMy00ZDUyLWIyZDgtMTQzN2E5ZjBlMWFlIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjE4MjQwNDYsImlhdCI6MTc2MTgyMzE0NiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.dgRUq0O40ij3Yv3IDN13DrvzwmoUSBDydHco06K5cicMp6dmaS2ZsDJIU_p1RKm1kxUVur712dxhBdoL_SE2WGtQlI4Vpgj-GGnC3h_ms3dky3Mnubfgs7YyrHBRa7cp0T98x03J9Uw2K2VvK0P-eGTBocWr4PA0Vbe0TO2gdGlRgsfOMupsPvsyzFTnPRtGnDssPj2Hus1DZH11jr-CeoICdc6qA8wLNx5rpmjeu_15jFJf1sCmVf-J_TP41Qw16scMCtbnhK98KwVNUazs9YFN99qG07CVYu1pZd9XLlnDwAcYUgyvmG6zHUobChArsHQGKN4jmoKXeeU8SHHMcVfCiLvNAThBqedWC38QfTx74G8lQGppTeW6uJRr50Er7Hv31Dyp79fBHyQtRoeQqXXjET21iXx_dHzuk-hRpUIJqzzhgzeKADNSwfXaF6a5Ufhs6OtoiUBXbu6iVro8Mufq5Bp4PfSXJQ1SLa_zrq00Y4iaYpjmtXUcggD3SECxRDXL56MI_ft4jmJhTmCwJ8HuLN-7T-3EJmGesA57O9f5-570h66utOhqyURlRkHpV8rHFU5z_kFKvIyxlQhEgxVJZEmM0Lrc-BbIJC9AM9hctm7myilb70eiqRSrp3tKmdHEZWtc5JRDH7VQLEdjYUT3CHQB8I6AwkxysM-LZ3Q', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'Via': '2.0 30a3edeee0421eda2330eddbba537a1c.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': '1BS6P3kKtnW5H8KnWUma7jAYmSuBiunkXJe3vFEum9O2la4v3iuFoA==', 'X-Amzn-Trace-Id': 'Root=1-690349aa-27005c6d1d93b0980f7332d1', 'X-Forwarded-For': '223.228.63.134, 15.158.22.169', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}}, 'stage-variables': {}, 'context': {'account-id': '', 'api-id': 'd9a4qpxns5', 'api-key': '', 'authorizer-principal-id': '', 'caller': '', 'cognito-authentication-provider': '', 'cognito-authentication-type': '', 'cognito-identity-id': '', 'cognito-identity-pool-id': '', 'http-method': 'GET', 'stage': 'dev', 'source-ip': '223.228.63.134', 'user': '', 'user-agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'user-arn': '', 'request-id': '13d99c3e-d739-4255-8271-613cbd614d7c', 'resource-id': 'cj5597', 'resource-path': '/v1/master/listContracts'}})
# print(a)
