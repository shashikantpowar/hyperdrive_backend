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


# a = main({'resource': '/v1/master/createRate', 'path': '/v1/master/createRate', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbInZpZXdfY29udHJhY3QiLCJ2aWV3X3ZlaGljbGUiLCJ2aWV3X3JvdXRlIiwidmlld19yYXRlIiwiYXBwcm92ZV9jb250cmFjdCIsImFwcHJvdmVfdmVoaWNsZSIsImFwcHJvdmVfcm91dGUiLCJhcHByb3ZlX3JhdGUiXX0sInNlc3Npb24iOiIxNjU5NmI4Ny0wM2FmLTRiOGUtYTE3Mi02Njg5M2M4ZGQ2ODciLCJzZXNzaW9uX2lkIjoiZDY0Y2M0ZjktYzI2ZC00YzE4LTg4YmEtMGM3ZmUxOWY0OGIwIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjIwNjQ5MjYsImlhdCI6MTc2MjA2NDAyNiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.bLg-LF_b42KKV9NZjUl6w5j8jcieUo4q594h-vTS-sEaDFRWgSF5gbfS530WBviguAWFiyKB_CjIuwcYJvPvPE9Nxp8OtaCGr5CLDzUVnjUmb9gk5OanTy1I0U0fUa7BaqHSEgu1i7CmFG-qJXuW0Vvw0PfjuFOT-ZSmA6EdADC40Ow9z4GKRzs3l1Lk9U51S6MZ2isiwpTzGkcHlVMhmfYIfG84vjGvuY3EsMv7ij2kQau8W4BRl2egOaC84Ob3JcigBjGa7fgs5Zga_KpNoiPmK4cU_cMWehDu_ih0pPq0P9xVB9HuT4M2THKO3u_srTSaire3XxglvRBgDaRKqFRIp_g8opqyyILifjjPq2Zj_gPrXQmSLNVRTMcFJOyZviSQSgdhFSRr1U4XQbCcYiEkxIFxGG5WwRuCaz2PdkLxe89ISiwXPuk6Y_WG6Seu677JXryZh2LDBFX92KnzKO0r1bYVT-5gdJ0tlMS3ppbwfrt4aWzw7Gs47kglz3vXYrWNF2Ns5dG61fuTjiPOT0JmKO_REgseh0WgaslZ4UvfMyyzVNsjG6V_eHHk4OU4dayb4zBe_N9iauBntiHc-D13ol4o0LoLhbcWmu95rBaqymCje0KXimepMlvhNT6kMECRnzm9NRtAdjRG9jqv01_8iXLNc7RC6C_e61VGWhs', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'Via': '2.0 108d5a9e3ae4a6f7785254208da77608.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'mu7Z0GOkxVX--oZ3WEG3sSinZZt6N8tZ_XVqrHgBvl1K6eNPxjourQ==', 'X-Amzn-Trace-Id': 'Root=1-6906f858-176285cd323c58d45be4d709', 'X-Forwarded-For': '171.48.86.231, 15.158.22.180', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbInZpZXdfY29udHJhY3QiLCJ2aWV3X3ZlaGljbGUiLCJ2aWV3X3JvdXRlIiwidmlld19yYXRlIiwiYXBwcm92ZV9jb250cmFjdCIsImFwcHJvdmVfdmVoaWNsZSIsImFwcHJvdmVfcm91dGUiLCJhcHByb3ZlX3JhdGUiXX0sInNlc3Npb24iOiIxNjU5NmI4Ny0wM2FmLTRiOGUtYTE3Mi02Njg5M2M4ZGQ2ODciLCJzZXNzaW9uX2lkIjoiZDY0Y2M0ZjktYzI2ZC00YzE4LTg4YmEtMGM3ZmUxOWY0OGIwIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjIwNjQ5MjYsImlhdCI6MTc2MjA2NDAyNiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.bLg-LF_b42KKV9NZjUl6w5j8jcieUo4q594h-vTS-sEaDFRWgSF5gbfS530WBviguAWFiyKB_CjIuwcYJvPvPE9Nxp8OtaCGr5CLDzUVnjUmb9gk5OanTy1I0U0fUa7BaqHSEgu1i7CmFG-qJXuW0Vvw0PfjuFOT-ZSmA6EdADC40Ow9z4GKRzs3l1Lk9U51S6MZ2isiwpTzGkcHlVMhmfYIfG84vjGvuY3EsMv7ij2kQau8W4BRl2egOaC84Ob3JcigBjGa7fgs5Zga_KpNoiPmK4cU_cMWehDu_ih0pPq0P9xVB9HuT4M2THKO3u_srTSaire3XxglvRBgDaRKqFRIp_g8opqyyILifjjPq2Zj_gPrXQmSLNVRTMcFJOyZviSQSgdhFSRr1U4XQbCcYiEkxIFxGG5WwRuCaz2PdkLxe89ISiwXPuk6Y_WG6Seu677JXryZh2LDBFX92KnzKO0r1bYVT-5gdJ0tlMS3ppbwfrt4aWzw7Gs47kglz3vXYrWNF2Ns5dG61fuTjiPOT0JmKO_REgseh0WgaslZ4UvfMyyzVNsjG6V_eHHk4OU4dayb4zBe_N9iauBntiHc-D13ol4o0LoLhbcWmu95rBaqymCje0KXimepMlvhNT6kMECRnzm9NRtAdjRG9jqv01_8iXLNc7RC6C_e61VGWhs'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['45609'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'], 'Via': ['2.0 108d5a9e3ae4a6f7785254208da77608.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['mu7Z0GOkxVX--oZ3WEG3sSinZZt6N8tZ_XVqrHgBvl1K6eNPxjourQ=='], 'X-Amzn-Trace-Id': ['Root=1-6906f858-176285cd323c58d45be4d709'], 'X-Forwarded-For': ['171.48.86.231, 15.158.22.180'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'oh8usx', 'resourcePath': '/v1/master/createRate', 'httpMethod': 'POST', 'extendedRequestId': 'TZu97ECchcwEO7g=', 'requestTime': '02/Nov/2025:06:21:12 +0000', 'path': '/dev/v1/master/createRate', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1762064472761, 'requestId': 'c891e624-8dcb-4c72-990c-462bdd10451a', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '171.48.86.231', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'c9l0q6', 'apiId': 'd9a4qpxns5'}, 'body': '{"name":"test rate 1","contractId":20936,"payloadCapacityMin":100,"payloadCapacityMax":101,"waitingChargePerHour":7,"effectiveFrom":"2025-11-24","effectiveTo":"2025-11-28","perKmRate":3,"s3FileName":"report-6e8c1924-6607-4bc0-a30a-baee255f66af.pdf"}', 'isBase64Encoded': False})
# print(a)

# a = main({'resource': '/v1/master/createRoute', 'path': '/v1/master/createRoute', 'httpMethod': 'POST', 'headers': {'Accept': 'application/json, text/plain, */*', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-GB,en-US;q=0.9,en;q=0.8', 'Authorization': 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbInZpZXdfY29udHJhY3QiLCJ2aWV3X3ZlaGljbGUiLCJ2aWV3X3JvdXRlIiwidmlld19yYXRlIiwiYXBwcm92ZV9jb250cmFjdCIsImFwcHJvdmVfdmVoaWNsZSIsImFwcHJvdmVfcm91dGUiLCJhcHByb3ZlX3JhdGUiXX0sInNlc3Npb24iOiIxNjU5NmI4Ny0wM2FmLTRiOGUtYTE3Mi02Njg5M2M4ZGQ2ODciLCJzZXNzaW9uX2lkIjoiNmZkODY4MjQtN2UxOC00ZWIzLWJkYjQtYWZjZGU3Nzk5NGFmIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjIyMDExNTYsImlhdCI6MTc2MjIwMDI1NiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.haQKHBrE6zOsAR9ClzNYNGTEMtB74UZ1WltHW2g2fU8gI1eifNbBV9hg5Z8BsgKwxtb-jKJPat57l_kUlZkdtREKuEydqJZJkoGu_W--ztARy3laPDahNTduzKoCkuh2DunxC0pr1MPIgzSAebKC-ry0L-KZyQf-0oyNMf-czwZihzLNjxIdmoZsA6eQezD0FNsVCGvxycfIb6qOA3r32jav_4QRDGai-Ic6Ony_UDb-yTZBtrxOw1lVJI-b1H-x48QrP6zlBhijMOoQlPhpa60QJYiFAOk9w6peX7ruEam5AMEWX37Qt2gDmt2cMEePeUSThJfIEOFOQuYLV1OfiafcWPrGdvbFQRrpAs-jtr7YLgNV4Gv_qYyQxof_D-0EnFF_ChOetIYuNlUV21tlji3yS5wT7kFz6dCwkVMvVo4b89W1EvPtkbxQL6J5Tkrwpa0geVkVGt1aNlqmk7TtxZ6tz2N6FaBqDTAKCQh3Ho7JAuQW6HMgeITY13uGkBY_eSk2idokYZIZ7Q6HtogIvIYDD-XH4UlrSXUo9ifFtre3xTDdZeP9bSusEWH4WGTJYCNF8T6yV9phtZrXcB-c0u3-_72PmEm3DO9CKWheHacglsSvRA95EleLRifz9L_d5_IaP-ljh5SxXYNrW9CPUx0bRa0Y-Wb_6RHXDs5gRHA', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'content-type': 'application/json', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'origin': 'https://fleet.dev.more.in', 'priority': 'u=1, i', 'Referer': 'https://fleet.dev.more.in/', 'sec-ch-ua': '"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"macOS"', 'sec-fetch-dest': 'empty', 'sec-fetch-mode': 'cors', 'sec-fetch-site': 'cross-site', 'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'Via': '2.0 1e8e398ee1186c75383bade3dffceaf6.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'RdUdMKpDVO_iuKZmz9YFOrtgP_MZ2ytOoyZUDNog-_WXZoOt0dEWYg==', 'X-Amzn-Trace-Id': 'Root=1-69090dfc-03f89a957a6d246b194191c4', 'X-Forwarded-For': '223.228.49.156, 15.158.22.183', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['application/json, text/plain, */*'], 'Accept-Encoding': ['gzip, deflate, br, zstd'], 'Accept-Language': ['en-GB,en-US;q=0.9,en;q=0.8'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiYXVkIjoiZmxlZXRfdWF0IiwicGVybWlzc2lvbnMiOnsicmVzb3VyY2VzIjpbInZpZXdfY29udHJhY3QiLCJ2aWV3X3ZlaGljbGUiLCJ2aWV3X3JvdXRlIiwidmlld19yYXRlIiwiYXBwcm92ZV9jb250cmFjdCIsImFwcHJvdmVfdmVoaWNsZSIsImFwcHJvdmVfcm91dGUiLCJhcHByb3ZlX3JhdGUiXX0sInNlc3Npb24iOiIxNjU5NmI4Ny0wM2FmLTRiOGUtYTE3Mi02Njg5M2M4ZGQ2ODciLCJzZXNzaW9uX2lkIjoiNmZkODY4MjQtN2UxOC00ZWIzLWJkYjQtYWZjZGU3Nzk5NGFmIiwiaXNzIjoiaWQuZGV2Lm1vcmUuaW4iLCJleHAiOjE3NjIyMDExNTYsImlhdCI6MTc2MjIwMDI1NiwidG9rZW5fdHlwZSI6ImFjY2VzcyJ9.haQKHBrE6zOsAR9ClzNYNGTEMtB74UZ1WltHW2g2fU8gI1eifNbBV9hg5Z8BsgKwxtb-jKJPat57l_kUlZkdtREKuEydqJZJkoGu_W--ztARy3laPDahNTduzKoCkuh2DunxC0pr1MPIgzSAebKC-ry0L-KZyQf-0oyNMf-czwZihzLNjxIdmoZsA6eQezD0FNsVCGvxycfIb6qOA3r32jav_4QRDGai-Ic6Ony_UDb-yTZBtrxOw1lVJI-b1H-x48QrP6zlBhijMOoQlPhpa60QJYiFAOk9w6peX7ruEam5AMEWX37Qt2gDmt2cMEePeUSThJfIEOFOQuYLV1OfiafcWPrGdvbFQRrpAs-jtr7YLgNV4Gv_qYyQxof_D-0EnFF_ChOetIYuNlUV21tlji3yS5wT7kFz6dCwkVMvVo4b89W1EvPtkbxQL6J5Tkrwpa0geVkVGt1aNlqmk7TtxZ6tz2N6FaBqDTAKCQh3Ho7JAuQW6HMgeITY13uGkBY_eSk2idokYZIZ7Q6HtogIvIYDD-XH4UlrSXUo9ifFtre3xTDdZeP9bSusEWH4WGTJYCNF8T6yV9phtZrXcB-c0u3-_72PmEm3DO9CKWheHacglsSvRA95EleLRifz9L_d5_IaP-ljh5SxXYNrW9CPUx0bRa0Y-Wb_6RHXDs5gRHA'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['45609'], 'CloudFront-Viewer-Country': ['IN'], 'content-type': ['application/json'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'origin': ['https://fleet.dev.more.in'], 'priority': ['u=1, i'], 'Referer': ['https://fleet.dev.more.in/'], 'sec-ch-ua': ['"Google Chrome";v="141", "Not?A_Brand";v="8", "Chromium";v="141"'], 'sec-ch-ua-mobile': ['?0'], 'sec-ch-ua-platform': ['"macOS"'], 'sec-fetch-dest': ['empty'], 'sec-fetch-mode': ['cors'], 'sec-fetch-site': ['cross-site'], 'User-Agent': ['Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36'], 'Via': ['2.0 1e8e398ee1186c75383bade3dffceaf6.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['RdUdMKpDVO_iuKZmz9YFOrtgP_MZ2ytOoyZUDNog-_WXZoOt0dEWYg=='], 'X-Amzn-Trace-Id': ['Root=1-69090dfc-03f89a957a6d246b194191c4'], 'X-Forwarded-For': ['223.228.49.156, 15.158.22.183'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': None, 'multiValueQueryStringParameters': None, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': 'c9bhbi', 'resourcePath': '/v1/master/createRoute', 'httpMethod': 'POST', 'extendedRequestId': 'Te8flGYrBcwEYzQ=', 'requestTime': '03/Nov/2025:20:18:04 +0000', 'path': '/dev/v1/master/createRoute', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1762201084996, 'requestId': '4a9b4e4b-9dc3-41b8-862d-a9201162228f', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '223.228.49.156', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': 'oxt95m', 'apiId': 'd9a4qpxns5'}, 'body': '{"contractId":21007,"routeName":"Blr city route dupe","stops":[{"loc":"171","distancePrev":0,"timePrev":0},{"loc":"3089","distancePrev":24.62,"timePrev":64},{"loc":"3093","distancePrev":12.28,"timePrev":27},{"loc":"171","distancePrev":0,"timePrev":0}],"estimatedKm":36.9,"tollCost":7,"estimatedTime":91,"frequency":["Mon","Wed","Fri","Sat"],"startDate":"2025-11-05","endDate":"2025-11-08"}', 'isBase64Encoded': False})
# print(a)