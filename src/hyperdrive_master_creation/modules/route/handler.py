from .service import RouteService, RouteNotFound
from app_config.session import session_scope
from datetime import datetime
from utils.helper import error_response, success_response, snake_to_camel_case
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3



def create_route(**kwargs):
    """
    Expected body (JSON):
    {
        "contractId": 1223,
        "routeName": "test",
        "stops": ["1594", "1108"],
        "estimatedKm": 110.22,
        "tollCost": 110,
        "frequency": ["M", "T"],
        "startDate": "2025-12-31",
        "endDate": "2025-12-31"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    with session_scope() as s:
        service = RouteService(s, token_data["user_id"])

    try:
        res, status_code = service.create(payload)
        msg = "Route created successfully."
        return success_response(status_code=status_code, msg=msg, result=res)
    except RouteNotFound as e:
        msg = str(e)
        return error_response(status_code=404, msg=msg)
    except Exception as e:
        msg = "Something went wrong while creating the route."
        return error_response(status_code=500, msg=msg, result={"details": str(e)})

# def list_routes(**kwargs):
#     params = (kwargs.get("params") or {})
#     limit = params.get("pageSize", 10)
#     offset = params.get("page", 0)
#     search = params.get("search", "")

#     with session_scope() as s:
#         svc = ContractService(s, 421523)
#         res, msg, status_code = svc.list(params,limit,offset,search)

#         return success_response(
#             status_code=status_code,
#             result=res
#         )
    
# def update_route(**kwargs):
    body = kwargs.get("payload")
    print("🐍 File: contract/handler.py | Line: 18 | contract_create ~ body",body)
    contract_id = body.get("contract_id")


    with session_scope() as s:
        svc = ContractService(s, 421523)
        res, status_code = svc.update(contract_id,body)
        if status_code == 409:
            msg = "Active contract already exists for this vendor and freight method."
        elif status_code == 200:
            msg = "Successfully Updated"
        else:
            msg = ""

        return success_response(
            status_code=status_code,
            result=res,
            msg=msg
        )
    

    payload = kwargs.get("payload")
    key = payload.get("key")
    content_type = payload.get("content_type")
    lambda_ = boto3.client("lambda")
    fn_arn = "docuverse_uat_v2" 

    payload = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/getPreSignedPostUrl",
        "headers": {"content-type": "application/json"},
        "requestContext": {"http": {"method": "POST"}},
        "body": json.dumps({"key": key, "contentType": content_type}),
        "isBase64Encoded": False,
    }

    response = lambda_.invoke(
        FunctionName=fn_arn,
        InvocationType="RequestResponse", 
        Payload=json.dumps(payload).encode("utf-8"),
    )

    payload_bytes = response["Payload"].read()
    payload_str = payload_bytes.decode("utf-8")

    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        payload = payload_str    
    
    print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload)
    if payload.get("statusCode") == 200:
        url = payload.get("body").get("result")
    else:
        url = None
    
    return success_response(
        status_code=200,
        result=url
    )    