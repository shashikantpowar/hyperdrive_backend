import importlib
import json
import logging
import os
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, ApiError
from more_sso import auth_required, init_sso_config, root_auth_required
from modules.auth.authentication import is_authorized
from utils.http_response import error_response, success_response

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
    "verify_gps_device_status"      :   "modules.fleet.handler",
    "lists"                         :   "modules.approval.handler",
    "process"                       :   "modules.approval.handler",
    "sidebar"                       :   "modules.sidebar.summary",
    "refresh_vehicle_status"        :   "modules.fleet.handler",
}




def last_segment_from_event(event):
    ctx = event.get("context") or {}
    path = ctx.get("path") or ctx.get("resource-path") or ctx.get("resourcePath")
    if not path:
        return None
    return path.strip("/").split("/")[-1]


def _to_proxy_response(resp):
    """
    Accepts:
      - already-proxy dict: {statusCode, headers, body} -> return as-is
      - legacy success_response/error_response dict with keys like:
           {"status_code": 409, "error": "...", "msg": "...", "result": {...}}
      - plain object -> wrap as 200 OK
    """
    if isinstance(resp, dict) and "statusCode" in resp and "body" in resp:
        # assume already proxy-shaped
        # ensure body is str
        if not isinstance(resp["body"], str):
            import json as _json
            resp["body"] = _json.dumps(resp["body"])
        return resp

    # legacy dict
    if isinstance(resp, dict):
        code = resp.get("status_code") or resp.get("statusCode") or 200
        msg = resp.get("msg") or resp.get("message")
        err = resp.get("error")
        result = resp.get("result")

        if int(code) >= 400:
            return error_response(status_code=int(code), error=err or msg or "Request failed", details=result)
        else:
            return success_response(result=result if result is not None else resp, msg=msg or "OK", status=int(code))

    # anything else -> 200 with serialised body
    import json as _json
    return {
        "statusCode": 200,
        "headers": {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET,PUT,PATCH,DELETE",
        },
        "body": _json.dumps(resp),
    }

def main(event, context=None):
    logger.info(event)
    try:
        token_data = is_authorized(event.get("headers").get("Authorization"))
        if not token_data:
            return error_response(status_code=401, error=INVALID_TOKEN)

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
        return _to_proxy_response(response)
        # return response

    except Exception as err:
        logger.exception(err)
        return error_response(status_code=500, error=SOMETHING_WENT_WRONG)


# a = main({'resource': '/v1/master/createRoute', 'path': '/v1/master/createRoute', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJQcm9kdWN0IE1hbmFnZXIgIiwiam9iX2JhbmQiOiI4IiwiYnVzaW5lc3NfdW5pdCI6IlRlY2ggJiBQcm9kdWN0IiwiZW1haWwiOiJhbnVyYWcuc29ua2FyQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOnRydWUsImxvY2F0aW9uUGVybWlzc2lvbnMiOnsiMTU5NCI6WyJyb3V0ZV92aWV3Iiwicm91dGVfd3JpdGUiXSwiMTYwMSI6WyJjb250cmFjdF92aWV3IiwicmF0ZV92aWV3Il19fSwic2Vzc2lvbiI6IjkzODc0MDEyLTI2ZDAtNDMxNS1hMWViLTU3OTVlYjk1NmRjYSIsInNlc3Npb25faWQiOiI5Mjk0ZjJhNy1jMThkLTRhOGQtYWVmYS1hNmY3MWIxZjY1NWMiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc2Mjk2OTIxMCwiaWF0IjoxNzYyOTY4MzEwLCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.OKEc256qUFfv4SqFT8gjy-iB9GfPjHkxh8QkC2hVdSIZpZ8bE9Pap-eW7RnSfEYdSVFR6Noyke-ubGDeTQHUThnE61FJ0IyqIW48u0m7_DXM56_h3Zx2-TGySTorxgWAeDPDBHqzZO6oWO_hzMSW2n6ZtaBMvkIUz2UYoAv0FBlMNBoQeMQ4ky3OE4ouEjOYPdzd3Dd9UP7KGeHCDhx6AKlTsDRSSj3tNYW4L9Tho5ArVgbXB63q33Tt4pTr7L9dInHsv_z9J3N-QGM2XOJO7v8xSF3fm4VICLXJxheR4C1izWEt0luFNWgVBP9JaT0nCwAFLsb23wGNTDHFRpYeYUdHd4kj7CXqHJuGF34mvFqDMoNyHPYCBSyOF-Kc9R0t7L9GH6VKJM4WcUyNqyuiCTv4U8IjDHsS2KgO16h2kBjjCWAB9lA4bIQHcnmpkowC3vwewYCOtIoI4-JWIeM_6KcX3h2AAlqE32iE3kNuoYrjr_xjwCrqDyk16-uaNBmQnWPkf87fySSzDBxUn5q9M9syDlYLCgQ9JhTcwvROC_QKJURedlbHz8wNE5t35lqb7uJjPDCr8_bgZwY15cYQzUuVh00YhyA-cRXRVeKKQLM7cLJyqa2SeODCulLPhCMhV_R3iQF1ere7aqyvuvG8TjXg3OrhyENV_5h_ai_oxZI', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'Via': '2.0 719a8a3051824d9bf82ea46b74aff862.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'BVynicZ3kvAqKFU4p2sgp6oVqzBC3XEYG7-pfwMAdbNFhEwsxqdryQ==', 'X-Amzn-Trace-Id': 'Root=1-6914c2f7-1b8b8dd072b267352e56c0ea', 'X-Forwarded-For': '223.228.53.89, 15.158.22.137', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJQcm9kdWN0IE1hbmFnZXIgIiwiam9iX2JhbmQiOiI4IiwiYnVzaW5lc3NfdW5pdCI6IlRlY2ggJiBQcm9kdWN0IiwiZW1haWwiOiJhbnVyYWcuc29ua2FyQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOnRydWUsImxvY2F0aW9uUGVybWlzc2lvbnMiOnsiMTU5NCI6WyJyb3V0ZV92aWV3Iiwicm91dGVfd3JpdGUiXSwiMTYwMSI6WyJjb250cmFjdF92aWV3IiwicmF0ZV92aWV3Il19fSwic2Vzc2lvbiI6IjkzODc0MDEyLTI2ZDAtNDMxNS1hMWViLTU3OTVlYjk1NmRjYSIsInNlc3Npb25faWQiOiI5Mjk0ZjJhNy1jMThkLTRhOGQtYWVmYS1hNmY3MWIxZjY1NWMiLCJpc3MiOiJpZC5kZXYubW9yZS5pbiIsImV4cCI6MTc2Mjk2OTIxMCwiaWF0IjoxNzYyOTY4MzEwLCJ0b2tlbl90eXBlIjoiYWNjZXNzIn0.OKEc256qUFfv4SqFT8gjy-iB9GfPjHkxh8QkC2hVdSIZpZ8bE9Pap-eW7RnSfEYdSVFR6Noyke-ubGDeTQHUThnE61FJ0IyqIW48u0m7_DXM56_h3Zx2-TGySTorxgWAeDPDBHqzZO6oWO_hzMSW2n6ZtaBMvkIUz2UYoAv0FBlMNBoQeMQ4ky3OE4ouEjOYPdzd3Dd9UP7KGeHCDhx6AKlTsDRSSj3tNYW4L9Tho5ArVgbXB63q33Tt4pTr7L9dInHsv_z9J3N-QGM2XOJO7v8xSF3fm4VICLXJxheR4C1izWEt0luFNWgVBP9JaT0nCwAFLsb23wGNTDHFRpYeYUdHd4kj7CXqHJuGF34mvFqDMoNyHPYCBSyOF-Kc9R0t7L9GH6VKJM4WcUyNqyuiCTv4U8IjDHsS2KgO16h2kBjjCWAB9lA4bIQHcnmpkowC3vwewYCOtIoI4-JWIeM_6KcX3h2AAlqE32iE3kNuoYrjr_xjwCrqDyk16-uaNBmQnWPkf87fySSzDBxUn5q9M9syDlYLCgQ9JhTcwvROC_QKJURedlbHz8wNE5t35lqb7uJjPDCr8_bgZwY15cYQzUuVh00YhyA-cRXRVeKKQLM7cLJyqa2SeODCulLPhCMhV_R3iQF1ere7aqyvuvG8TjXg3OrhyENV_5h_ai_oxZI'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['45609'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'], 'Via': ['2.0 719a8a3051824d9bf82ea46b74aff862.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['BVynicZ3kvAqKFU4p2sgp6oVqzBC3XEYG7-pfwMAdbNFhEwsxqdryQ=='], 'X-Amzn-Trace-Id': ['Root=1-6914c2f7-1b8b8dd072b267352e56c0ea'], 'X-Forwarded-For': ['223.228.53.89, 15.158.22.137'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': '8khc0g', 'resourcePath': '/v1/master/createRoute', 'httpMethod': 'POST', 'extendedRequestId': 'T8NmsFfJBcwEPYQ=', 'requestTime': '12/Nov/2025:17:25:11 +0000', 'path': '/dev/v1/master/createRoute', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1762968311257, 'requestId': 'eaf1d818-a6f9-497c-8776-23014b8b3ce8', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '223.228.53.89', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'kyn64a', 'apiId': 'd9a4qpxns5'}, 'body': '{"routeName":"Route Test 2","stops":[{"loc":"20041","distancePrev":0,"timePrev":0},{"loc":"121","distancePrev":0,"timePrev":0}],"estimatedKm":0,"tollCost":10,"estimatedTime":0,"frequency":["Mon","Tue"],"effectiveFrom":"2025-11-21","effectiveTo":"2025-11-28"}', 'isBase64Encoded': False})
# print(a)