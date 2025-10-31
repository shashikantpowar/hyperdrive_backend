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
    "verify_gps_device_status"      :   "modules.fleet.handler"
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

# a = main({'resource': '/v1/master/supplierList', 'path': '/v1/master/supplierList', 'httpMethod': 'GET', 'headers': {'Accept': '*/*', 'Accept-Encoding': 'gzip, deflate, br', 'Authorization': 'Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiZGlzcGxheV9uYW1lIjoiUmFodWwgS2FsbGlsIiwicGVybWlzc2lvbnMiOnt9LCJhdWQiOiJzc28iLCJzZXNzaW9uIjoiMGY0N2ViMzgtNDNiYy00ZDU5LWE3MmItYjhjNzQ4MmE1ZTdlIiwic2Vzc2lvbl9pZCI6IjBkZGY5NGU0LTFmNGMtNGUyOC04NDdkLTg1Y2Q1MDA1Mzg4OSIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzYxODg3Nzc0LCJpYXQiOjE3NjE4ODY4NzQsInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.f13Uy0XhbT83PldqiVHNeflEf7hdgq4qiLt3NsH1FAyEQWGj0W8czHltp75G4crspvPio7sw-MKhTLGbIPuzPS29woY6VjiyrxHkJV6VAZx-b5wbFwnYQg_S5qhbq_jkqLwOUVp3fGWv70b5MoI8R_YzQXbZSBuhylsUetP3hw20-UI2ioVj-sKBH6o4meBU5Xo6n2j_hyqki6ME_o0vUZ2Rjd4DFjjYGpftAUu0tW3C6mXQFmE-dNtGgZVC5hNlJtHqXC2-uRD0yDVqzof-q_InVYvJB-4_ytZu6sPKntUctXtlGZf81A3adVf7nNF8zufm5fuGZw0nl5TNhTYJFA2nWPOLTs3LsR4nb_vpH2jIBVgcuolj5806cfyZYhQjxAT_0uOQzUn_49efRC02VlQbhjiYpoKTR4wORTRaYZvPSvI2YaX1h9yror4BCKMV4XeEyLJJjzWpgAN5IXF-Js0I89AVbo_qRxjrBRdOhHh83cSi4lvlECWKlk-NnYobsSrVY_n1zQx3MChHy4RUlvYBeYyW1dKHeItgRMsasNXJfmJzEwKM6_vcs8yNhJt0SLKeMHR9tPcN2Grwgv4PQrDpCc7bTehH4MVQ2bolNLyfBuyjv45tvXUYy_5UkVtKf6MwQ1obzhU5atuxJUltsF2HVNa_tu4GiBRwToJa59o', 
#                                                                                                                      'Cache-Control': 'no-cache', 'CloudFront-Forwarded-Proto': 'https', 'CloudFront-Is-Desktop-Viewer': 'true', 'CloudFront-Is-Mobile-Viewer': 'false', 'CloudFront-Is-SmartTV-Viewer': 'false', 'CloudFront-Is-Tablet-Viewer': 'false', 'CloudFront-Viewer-ASN': '45609', 'CloudFront-Viewer-Country': 'IN', 'Host': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'Postman-Token': 'b81c9e4f-ccc2-4b91-9f72-19c9686044e2', 'User-Agent': 'PostmanRuntime/7.49.0', 'Via': '1.1 1e8e398ee1186c75383bade3dffceaf6.cloudfront.net (CloudFront)', 'X-Amz-Cf-Id': 'PKyJDJlld5onFI3MU6fW4HB7CHRfWO_ABjjX-b0VL0SqxkTJZvSu7Q==', 'X-Amzn-Trace-Id': 'Root=1-69044239-4c8933750fa4f7f93abf7aa5', 'X-Forwarded-For': '223.228.57.24, 15.158.22.180', 'X-Forwarded-Port': '443', 'X-Forwarded-Proto': 'https'}, 'multiValueHeaders': {'Accept': ['*/*'], 'Accept-Encoding': ['gzip, deflate, br'], 'Authorization': ['eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCIsImtpZCI6ImVhMzA4YjhiLTQzNTYtNDkwZC1iZWY5LWYzMjhhYmVhZDZlMSJ9.eyJ1c2VyX2lkIjoiM2Q2MzIwOGMtZjBiYy00ZjFkLWJkOGMtZmZlMTBlMzA5MDE3IiwiaWRlbnRpZmllciI6IjQyMTUyMyIsImRvbWFpbl9pZCI6IjQyMTUyMyIsImVtcGxveWVlX2lkIjoiNDIxNTIzIiwibWFuYWdlcl9pZCI6IjM2OTg3MiIsImRlc2lnbmF0aW9uIjoiU0RFIElJICIsImpvYl9iYW5kIjoiMTEiLCJidXNpbmVzc191bml0IjoiVGVjaCAmIFByb2R1Y3QiLCJlbWFpbCI6InJhaHVsLmthbGxpbEBtb3JlcmV0YWlsLmluIiwiZGlzcGxheV9uYW1lIjoiUmFodWwgS2FsbGlsIiwicGVybWlzc2lvbnMiOnt9LCJhdWQiOiJzc28iLCJzZXNzaW9uIjoiMDNkMTc4NjktMDNjNi00ODExLTk4NjgtZTBjMWNlYjlmMTk1Iiwic2Vzc2lvbl9pZCI6ImIyYTdkOGZkLTI3OTAtNDIxZS1hNTQ1LTFlNjkwY2Y2YWQ3YyIsImlzcyI6ImlkLmRldi5tb3JlLmluIiwiZXhwIjoxNzYxODg2MjcyLCJpYXQiOjE3NjE4ODUzNzIsInRva2VuX3R5cGUiOiJhY2Nlc3MifQ.FngiCu7gKzU1hT4CFse0s6zalHS9bONUXpKr4UPNDs7aC1SgVccsLy6OzwRZU8nw_8KTpx8sViAqdA9aDAsAAcoMcvzn2drtM9Us65vXZdBhh7tGvGOc1Hjg6f-CZcOcf_Y9jjSsxQCsb8J_DAp17bOpmFewtkrpmch-pG0cUCRTcrnZE_LzgsRdy7GzTFASrcg2nrK4U9AyB6RYG7jCFYYz_ZEu0vT8EGfGhrSelLP-_S5qg45eLh_PjOfitkQoCAK2sawsRyZudLdRTNyTNtz6h8-qnZIhIhxzY5z5-0pFijfFob9UGdIhifhrVSUc8AqV3OCQl2T-_x3OM3_Dp9ujgzo6sAZED_XjhIki8RSaECcY4UpXhrzGxHOyBRdf5gqCaekscyG8GGA5ZcUf7M5sSwCgNL5YftQ0Y5D3qpZxTdm5s_-RUMzJ3ygQlAxa-DbGSpHehkz4ySabw7Y5QbyIrBoYUDrm8RRKdhNJLXlni0aBrwtNMea_LYPwxJxBkhv9wE6KUxfDGz5Hns7p_nSD1E-ApP8WwChAkoVa7jI2DdxsWip-7FhmYfnFSa3RzBabwZEBP7sdfw0By6GFGRmQmsZ3lq-lYoQPw85GKui9cOp2RrZ3Kc-31oryL9nPGXvBmsKllAsUUppJq5dPI1gBWBntV9UfhVPMWPJeKM0'], 'Cache-Control': ['no-cache'], 'CloudFront-Forwarded-Proto': ['https'], 'CloudFront-Is-Desktop-Viewer': ['true'], 'CloudFront-Is-Mobile-Viewer': ['false'], 'CloudFront-Is-SmartTV-Viewer': ['false'], 'CloudFront-Is-Tablet-Viewer': ['false'], 'CloudFront-Viewer-ASN': ['45609'], 'CloudFront-Viewer-Country': ['IN'], 'Host': ['d9a4qpxns5.execute-api.ap-south-1.amazonaws.com'], 'Postman-Token': ['b81c9e4f-ccc2-4b91-9f72-19c9686044e2'], 'User-Agent': ['PostmanRuntime/7.49.0'], 'Via': ['1.1 1e8e398ee1186c75383bade3dffceaf6.cloudfront.net (CloudFront)'], 'X-Amz-Cf-Id': ['PKyJDJlld5onFI3MU6fW4HB7CHRfWO_ABjjX-b0VL0SqxkTJZvSu7Q=='], 'X-Amzn-Trace-Id': ['Root=1-69044239-4c8933750fa4f7f93abf7aa5'], 'X-Forwarded-For': ['223.228.57.24, 15.158.22.180'], 'X-Forwarded-Port': ['443'], 'X-Forwarded-Proto': ['https']}, 'queryStringParameters': {'limit': '1'}, 'multiValueQueryStringParameters': {'limit': ['1']}, 'pathParameters': None, 'stageVariables': None, 'requestContext': {'resourceId': '2yvih4', 'resourcePath': '/v1/master/supplierList', 'httpMethod': 'GET', 'extendedRequestId': 'TS9JAHKFhcwEBhQ=', 'requestTime': '31/Oct/2025:04:59:37 +0000', 'path': '/dev/v1/master/supplierList', 'accountId': '174241535978', 'protocol': 'HTTP/1.1', 'stage': 'dev', 'domainPrefix': 'd9a4qpxns5', 'requestTimeEpoch': 1761886777272, 'requestId': 'f8c219c3-584d-4a92-bbac-007b538b0de0', 'identity': {'cognitoIdentityPoolId': None, 'accountId': None, 'cognitoIdentityId': None, 'caller': None, 'sourceIp': '223.228.57.24', 'principalOrgId': None, 'accessKey': None, 'cognitoAuthenticationType': None, 'cognitoAuthenticationProvider': None, 'userArn': None, 'userAgent': 'PostmanRuntime/7.49.0', 'user': None}, 'domainName': 'd9a4qpxns5.execute-api.ap-south-1.amazonaws.com', 'deploymentId': '7hcntr', 'apiId': 'd9a4qpxns5'}, 'body': None, 'isBase64Encoded': False})
# print(a)
