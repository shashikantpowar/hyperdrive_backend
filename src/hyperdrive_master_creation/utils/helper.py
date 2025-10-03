

import schemas
from utils.constants import SUCCESS, STATUS_CODE, BODY, RESULT, MSG
from aws_lambda_powertools.utilities.validation import validate

def camel_to_snake_case(text: str):
    """
    Function created to convert camel case into snake case.
    """
    return "".join(
        [
            f"_{char.lower()}" if (char.isupper() and idx != 0) else char.lower()
            for idx, char in enumerate(text)
        ]
    ).replace("/", "")

def snake_to_camel_case(text: str):
    """
    Function created to convert snake case to camel case.
    """
    return "".join([w.title() if i > 0 else w for i, w in enumerate(text.split("_"))])

def success_response(
    msg: str = SUCCESS,
    status_code: int = 200,
    result=None,
):
    """
    Function created to provide success response
    """
    return {STATUS_CODE: status_code, BODY: {MSG: msg, RESULT: result or []}}

def error_response(error: str, status_code: int = 400):
    """
    Function created to provide error response.
    """
    return {STATUS_CODE: status_code, BODY: {MSG: error, RESULT: {}}}

def validate_schema(body: dict, input_schema):
    """
    Function crated to validate the input payload
    """
    try:
        req_payload = getattr(schemas, input_schema.upper())
        validate(event=body, schema=req_payload)
        return {
            camel_to_snake_case(k): v
            for k, v in body.items()
            if k in req_payload["properties"].keys()
        }
    except AttributeError:
        pass