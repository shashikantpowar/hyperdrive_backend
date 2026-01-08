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
    if details == "":
        details = error
    return {
        "statusCode": status_code,
        "headers": _CORS,
        "body": json.dumps({"error": details, "details": details}),
    }    

def fail(status=400, error="Bad Request", details=None):
    return {
        "statusCode": status,
        "headers": _CORS,
        "body": json.dumps({"error": error, "details": details}),
    }

def to_proxy_response(resp):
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
            return success_response(result=result if result is not None else resp, msg=msg or "OK", status_code=int(code))

    # anything else -> 200 with serialised body
    return {
        "statusCode": 200,
        "headers": {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,X-Api-Key,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET,PUT,PATCH,DELETE",
        },
        "body": json.dumps(resp),
    }