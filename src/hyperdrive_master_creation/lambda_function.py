import importlib
import json
import logging
import os
from aws_lambda_powertools.utilities.validation import SchemaValidationError
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED,INVALID_TOKEN,SOMETHING_WENT_WRONG
from utils.helper import camel_to_snake_case, validate_schema, error_response

logger = logging.getLogger(__name__)
logger.setLevel(secrets.LOG_LEVEL)

HANDLER_MAP = {
    "create_contract": "modules.contract.handlers",
}



def main(event, context=None):
    """
    Lambda handler
    """
    logger.info(event)
    try:

        headers = event.get('headers', {})
        token = headers.get('authorization') or headers.get('Authorization', '')

        raw_path = event["context"]["resource-path"]
        logger.info("Routing path: %s", raw_path)
        fun_name = camel_to_snake_case(raw_path)

        payload = json.loads(event.get("body", "{}"))
        params = event.get("queryStringParameters", {})
        data = validate_schema(payload or params, f"{fun_name}_INPUT")

        module_name = HANDLER_MAP.get(fun_name)
        module = importlib.import_module(module_name)

        response = getattr(module, fun_name)(payload=data, token_data=None, params=data)
        logger.info(response)

        return response

    except SchemaValidationError as err:
        logger.exception(err)
        return error_response(str(err))
    except Exception as err:
        logger.exception(err)
        return error_response(SOMETHING_WENT_WRONG)