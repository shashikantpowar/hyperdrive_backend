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


a = main({'resource': '/v1/uploadDocuments', 'path': '/v1/uploadDocuments', 'httpMethod': 'POST', 'headers': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE3MiI6WyJ0cmlwX3dyaXRlIl0sIjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdfX0sInNlc3Npb24iOiJlYmZiNDMwMy00ODIzLTQ1ZWUtYTM5ZS0xOGQ1N2YyODExM2IiLCJzZXNzaW9uX2lkIjoiNDc3NmRhZmUtMDY5NS00YzRiLWE0NzYtOWUzZTczMWJhODMxIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQxNTMxMzcsImlhdCI6MTc2NDE1MjIzNywidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.CFMDRPi82a7-1cr6K2FO9Kfywfcuq4Sgf3js9sgEk3I6r0jhCFpvcq5b4WPl5NJMaAOJAgfuFKCfRGhrchpfOE6wgRj6W2vye_-cgB3_zcTnshRm2RvwnAw8JPyrC1N0EmHzcwalzGHIqkVrWU1R8VtwsGLbSQO9LN_UWHzg1i9f8_srxXdzhsf3V81yF34r9R7eJbvmQwTDn94DrBU8bw8phzNvRNKd0-RqKGmFs0ImD6_rKrgj8hDodqvFU4BMU7L8o1gtqmluP4_WHij9H9kzK1oLHhGiM2WvkeA80F87JrlSINXpw6lVTAXT5wCXtW-rpDKhFXauaF5NpochwvWu-MlepVod9fxDsHejAFWCHqhznfyviXOVMe7RbyHQrxNCcmUQvZ3CU16tu3dhRV0EJn9puI4QpkTN2AVmmsYQSVyUBkF17H1jc57diR8rbjwEMmsk9yoYmQLhjIZPLgljb-sx1GiMgxlVzIF5dAwcMqm_sDNxjvgwZhC3B883wwaOl15GcL3mlPDl0o065IY6zJn4dycBE5vhRXswZ6xHeqFXBbJV_byhwKCDP-JWshcKvlTSdLRLSmpJRz8musB9Ao0jgnf_BgSbhFfA3NdO3XO08BI4xJwqhjh53ubtEnCNJyIgjasy5k9ugoAtkjy1HeO8SiiXBswpH2-P4us', 'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '55836', 'CloudFront-Viewer-Country': 'IN', 'Content-Type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': '5252111b-6160-4802-9ebe-15ee9bf364b3', 'User-Agent': 'PostmanRuntime/7.49.1', 'Via': '1.1 153a29b6f73d1188a3a2c0797369516a.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'tAxTAs5uUZdYa2_Vxhf3MWCZ8uyFswZzUQ3vPKmM85it1jbtaVyn-A==', 'X-Amzn-Trace-Id': 'Root=1-6926d454-4d1c72eb127eb3bf157d038d', 'X-Forwarded-For': '137.97.217.246, 15.158.22.134', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['*/*'], 'Accept-Encoding': ['gzip, deflate, br'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM4MTI2MCIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiOSIsImJ1c2luZXNzX3VuaXQiOiJUZWNoICYgUHJvZHVjdCIsImVtYWlsIjoicmFodWwua2FsbGlsQG1vcmVyZXRhaWwuaW4iLCJhdWQiOiJmbGVldF91YXQiLCJwZXJtaXNzaW9ucyI6eyJyZXNvdXJjZXMiOlsiY29udHJhY3RfdmlldyJdLCJhbGxBY2Nlc3MiOmZhbHNlLCJsb2NhdGlvblBlcm1pc3Npb25zIjp7IjE3MiI6WyJ0cmlwX3dyaXRlIl0sIjE1OTQiOlsidmlld19yb3V0ZSIsIndyaXRlX3JvdXRlIl0sIjE2MDEiOlsidmlld19jb250cmFjdCIsInZpZXdfcmF0ZSJdfX0sInNlc3Npb24iOiJlYmZiNDMwMy00ODIzLTQ1ZWUtYTM5ZS0xOGQ1N2YyODExM2IiLCJzZXNzaW9uX2lkIjoiNDc3NmRhZmUtMDY5NS00YzRiLWE0NzYtOWUzZTczMWJhODMxIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjQxNTMxMzcsImlhdCI6MTc2NDE1MjIzNywidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.CFMDRPi82a7-1cr6K2FO9Kfywfcuq4Sgf3js9sgEk3I6r0jhCFpvcq5b4WPl5NJMaAOJAgfuFKCfRGhrchpfOE6wgRj6W2vye_-cgB3_zcTnshRm2RvwnAw8JPyrC1N0EmHzcwalzGHIqkVrWU1R8VtwsGLbSQO9LN_UWHzg1i9f8_srxXdzhsf3V81yF34r9R7eJbvmQwTDn94DrBU8bw8phzNvRNKd0-RqKGmFs0ImD6_rKrgj8hDodqvFU4BMU7L8o1gtqmluP4_WHij9H9kzK1oLHhGiM2WvkeA80F87JrlSINXpw6lVTAXT5wCXtW-rpDKhFXauaF5NpochwvWu-MlepVod9fxDsHejAFWCHqhznfyviXOVMe7RbyHQrxNCcmUQvZ3CU16tu3dhRV0EJn9puI4QpkTN2AVmmsYQSVyUBkF17H1jc57diR8rbjwEMmsk9yoYmQLhjIZPLgljb-sx1GiMgxlVzIF5dAwcMqm_sDNxjvgwZhC3B883wwaOl15GcL3mlPDl0o065IY6zJn4dycBE5vhRXswZ6xHeqFXBbJV_byhwKCDP-JWshcKvlTSdLRLSmpJRz8musB9Ao0jgnf_BgSbhFfA3NdO3XO08BI4xJwqhjh53ubtEnCNJyIgjasy5k9ugoAtkjy1HeO8SiiXBswpH2-P4us'], 'Cache-Control': ['no-cache'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['55836'], 'CloudFront-Viewer-Country': ['IN'], 'Content-Type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'Postman-Token': ['5252111b-6160-4802-9ebe-15ee9bf364b3'], 'User-Agent': ['PostmanRuntime/7.49.1'], 'Via': ['1.1 153a29b6f73d1188a3a2c0797369516a.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['tAxTAs5uUZdYa2_Vxhf3MWCZ8uyFswZzUQ3vPKmM85it1jbtaVyn-A=='], 'X-Amzn-Trace-Id': ['Root=1-6926d454-4d1c72eb127eb3bf157d038d'], 'X-Forwarded-For': ['137.97.217.246, 15.158.22.134'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'ue6m52', 'resourcePath': '/v1/uploadDocuments', 'httpMethod': 'POST', 'extendedRequestId': 'UpYdMGdyhcwEVXg=', 'requestTime': '26/Nov/2025:10:20:04 +0000', 'path': '/dev/v1/uploadDocuments', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1764152404034, 'requestId': '0ef0e32c-0a53-4cfe-a517-f539ad59d0a1', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '137.97.217.246', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'PostmanRuntime/7.49.1', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'purmka', 'apiId': 'd9a4qpxns5'}, 'body': '{\n    "entity": "trip_docs",\n    "s3FileName": "123123",\n    "tripId": 1234,\n    "bolNo": "12313"\n    \n}', 'isBase64Encoded': False})
print(a)