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
 public_key_uri=secrets.SSO_PUBLIC_KEY_URI,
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
    "upload_documents"              :   "modules.external.handler",
    "create_ad_hoc"                 :   "modules.adhoc.handler",
    "preview_ad_hoc"                :   "modules.adhoc.handler",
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


# a = main({'resource': '/v1/adHocTrips/createAdHoc', 'path': '/v1/adHocTrips/createAdHoc', 'httpMethod': 'POST', 'headers': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X3ZpZXciXSwiYWxsQWNjZXNzIjp0cnVlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsicm91dGVfdmlldyIsInJvdXRlX3dyaXRlIl0sIjE2MDEiOlsiY29udHJhY3RfdmlldyIsInJhdGVfdmlldyJdfX0sInNlc3Npb24iOiI0ZjI1MzBkOC05MTBjLTQ1ZmUtOWI4Yi1mZGE2MjNkZjVjZTYiLCJzZXNzaW9uX2lkIjoiNjhlZDRmYWItZGQ4NC00NjAyLThkZjEtYjQ4ZGQ1YjI1NDhkIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjUxOTM5ODAsImlhdCI6MTc2NTE5MzA4MCwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.CWnHfURpAwUDCk33KiV9HAWmJH6ojQK2vIvHhpEkRn44cN1aN5Pe9rkzMisK4CNy7VPeB_7nE1WgBJQS7-Z8XTHzRTG8G4HRIJUCeb-V7omsjVREEf_emM9dLU2OpTRmbgkZ6VOXj4Sg1BncWMuy63mHFBI2Tup1H_4m4pV4aelFZ5_XqK3V_9YluDxcYZEB5A2PGjnAE6Oix0He7E7IeGPyxkb2OKZ3Kdx0mPuhprgfNiSOIo_tQAdkmq19iZ6AtqfFhh8rc-dOux_QJX4ZJS8cHqrlYrl7pau65kwwtSxGNlIEJ0iNJrzZP7FZKXOLSWGTad8d151evn2fWbF5dSxkXw78L9mTcwWq_vf3yed3KzX5zYmmghW9B6txj-mPl5J518L8-3yi-YnJfDoi_6y9fZfxX-HVplT48ERlNxuf1mRPdePrL0bJsua5k8FbRE_yttF6njdHjae-FdDpeXrEgOP9gNQARSLjeRSrUXEihcX4x9LNmKwgJT2x2mjdWsZAdJmX2xPP_OFDOdlk6BW0wyrIIKLYjS0DoYcA6MERmWWtdltSyiKVDcz2kOWt3W9aww5ewtycIGfT8NqlSb2VwTUeN5CqZrQdkulw4qiUqoNGJ0JAv_UVEXQO_2Bv0v6OztzZsQXNo7lj8XUvlLl5-sZYEtIyiEJO11BHpTQ',
#                                                                                                                              'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '10029', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '64ea679a-73bd-4aea-ae31-491a0b29e534', 'User-Agent': 'PostmanRuntime/7.49.1', 'Via': '1.1 f511c4300e088170d2c0ce01959cf750.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'z-kToXOHzmFlOpVwAMY7Iz5A3oLPJvB3eAYCh0VS8i7_TvPLNefk_Q==', 'X-Amzn-Trace-Id': 'Root=1-6936b0b2-7a8278fe71cc23f4184cae80', 'X-Forwarded-For': '203.92.48.130, 15.158.22.168', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['*/*'], 'Accept-Encoding': ['gzip, deflate, br'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiZGFmMWY2MDgtOWM2Ny00NmFjLTk2Y2MtOWVhZDgzNGM2M2JjIiwiaWRlbnRpZmllciI6ImFudXJhZy5zb25rYXIiLCJkb21haW5faWQiOiJhbnVyYWcuc29ua2FyIiwiZW1wbG95ZWVfaWQiOiIzODEyNjAiLCJtYW5hZ2VyX2lkIjoiMzY5ODcyIiwiZGVzaWduYXRpb24iOiJTci4gUHJvZHVjdCBNYW5hZ2VyICIsImpvYl9iYW5kIjoiOCIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoiYW51cmFnLnNvbmthckBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbImNvbnRyYWN0X3ZpZXciXSwiYWxsQWNjZXNzIjp0cnVlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE1OTQiOlsicm91dGVfdmlldyIsInJvdXRlX3dyaXRlIl0sIjE2MDEiOlsiY29udHJhY3RfdmlldyIsInJhdGVfdmlldyJdfX0sInNlc3Npb24iOiI0ZjI1MzBkOC05MTBjLTQ1ZmUtOWI4Yi1mZGE2MjNkZjVjZTYiLCJzZXNzaW9uX2lkIjoiYTVmYjEyYzAtMWNmMy00NmRhLTllNTQtMGVkNTYyZGM2NWUyIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjUxOTI3NDIsImlhdCI6MTc2NTE5MTg0MiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.Rd0kncx50Wi0oJ0EEu4tIyvROjdKldLY2nzN7V-QPiu1NbaJhYVchcwvtwdHqFWuNVCwILDdZmhrYe6oODFI4meV2R3NF66wE2CJI7rtmfsSKRAvkbEHo_FCKsiovUmf2FXhNQ2KQQXJHxBPftErgz9hAP6U6KhHEdZYuFmqOgQaeDGbtsFA2i2uotZbo97JjJTihV6EXv-khd7Gk7XhwyDL_jQxNy-zqtQAJrmj_sCOUpEuWXemFk7w1I9h-MqjMOkg3vivzhBHDBatwaMQxE5UHBIM75v7nFv8LUZQ3i4PT0GwkJcffb614OQrDq51ve91ACjP_eudl3lXyNy2VgTeQi_Bes0-uoBqsKAvMcGAFS2MpYbNnqbCCcOjWp3Cz4kE-hC7NKEJhEl1H73p4x3KQONEEsYD0Iz_I2jJAabkp1TAJNPwVsLcMFR85NXmWpKRKZwbCUJxC9sXqISukJyQlvO1_m9ZNXnIMbX1VtKj8_kP6Dlcbytgsf-AwOwhNtIOcuZjaVJFF1BA4vxDUXSb55J7F9an0HAVGsA_ofLNOM8x-5n8ln9qWoPNx311o64jMQMRrwkpa44bVyIoTR1ATqTpOWPKcpnHTSTWeZPPawd2yQ0EF1Fom5waHEzxCZzKsGi8kQS4oZM_4BSgXw0yPP_uD_xUXu3I1OR4mec'], 'Cache-Control': ['no-cache'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['10029'], 'CloudFront-Viewer-Country': ['IN'], 'Content-Type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'Postman-Token': ['64ea679a-73bd-4aea-ae31-491a0b29e534'], 'User-Agent': ['PostmanRuntime/7.49.1'], 'Via': ['1.1 f511c4300e088170d2c0ce01959cf750.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['z-kToXOHzmFlOpVwAMY7Iz5A3oLPJvB3eAYCh0VS8i7_TvPLNefk_Q=='], 'X-Amzn-Trace-Id': ['Root=1-6936b0b2-7a8278fe71cc23f4184cae80'], 'X-Forwarded-For': ['203.92.48.130, 15.158.22.168'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'dozs30', 'resourcePath': '/v1/adHocTrips/createAdHoc', 'httpMethod': 'POST', 'extendedRequestId': 'VRCMBGqWBcwENAA=', 'requestTime': '08/Dec/2025:11:04:18 +0000', 'path': '/dev/v1/adHocTrips/createAdHoc', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1765191858928, 'requestId': '850387fc-aaba-4122-b55c-795e0ac0829e', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '203.92.48.130', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'PostmanRuntime/7.49.1', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'sb7se5', 'apiId': 'd9a4qpxns5'}, 'body': '{\n    "tripName": "Anurag - PKM",\n    "stops": [\n        {\n            "loc": "171",\n            "distancePrev": 0,\n            "timePrev": 0\n        },\n        {\n            "loc": "4065",\n            "distancePrev": 10.15,\n            "timePrev": 32\n        },\n        {\n            "loc": "171",\n            "distancePrev": 10.45,\n            "timePrev": 33\n        }\n    ],\n    "estimatedKm": 20.6,\n    "tollCost": 0,\n    "estimatedTime": 65,\n    "effectiveFrom": "2025-12-05",\n    "effectiveTo": "2026-12-31"\n}', 'isBase64Encoded': False})
# print(a)