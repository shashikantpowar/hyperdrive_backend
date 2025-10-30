import json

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

def fail(status=400, error="Bad Request", details=None):
    return {
        "statusCode": status,
        "headers": _CORS,
        "body": json.dumps({"error": error, "details": details}),
    }