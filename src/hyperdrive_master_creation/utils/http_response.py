import json
from utils.constants import SUCCESS, STATUS_CODE, BODY, RESULT, MSG

_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,Authorization",
    "Access-Control-Allow-Methods": "OPTIONS,POST,GET,PUT,PATCH,DELETE",
}

def ok(result=None, msg="OK", status=200):
    return {
        "statusCode": status,
        "headers": _CORS,
        "body": json.dumps({"message": msg, "result": result}),
    }

def success_response(
    msg: str = SUCCESS,
    status_code: int = 200,
    result=None,
):
    """
    Function created to provide success response
    """
    return {
        "statusCode": status_code,
        "headers": _CORS,
        "body": json.dumps({"message": msg, "result": result}),
    }    



def error_response(error: str, status_code: int = 400, details: str = ""):
    """
    Function created to provide error response.
    """
    return {
        "statusCode": status_code,
        "headers": _CORS,
        "body": json.dumps({"error": error, "details": details}),
    }    

def fail(status=400, error="Bad Request", details=None):
    return {
        "statusCode": status,
        "headers": _CORS,
        "body": json.dumps({"error": error, "details": details}),
    }