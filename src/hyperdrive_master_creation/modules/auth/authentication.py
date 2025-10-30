from more_sso import validate_token,JWTValidationError
from functools import wraps
from utils.helper import error_response
import logging
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED



logger = logging.getLogger(__name__)
logger.setLevel(secrets.LOG_LEVEL)

def is_authorized(access_token:str)->str:
    try:
        user = validate_token(access_token)
        return user
    except JWTValidationError as e:
        return None


def require_scope(required_scopes):
    """
    Decorator to enforce that the user has at least one of the required scopes.
    Example: @require_scope(["write_contract", "approve_contract"])
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            token_data = kwargs.get("token_data")
            print("🐍 File: auth/authentication.py | Line: 23 | wrapper ~ token_data",token_data)
            if not token_data or "permissions" not in token_data or "resources" not in token_data.get("permissions"):
                return error_response(401, msg="Unauthorized - no token or scopes found")

            user_scopes = token_data.get("permissions").get("resources")
            if not any(scope in user_scopes for scope in required_scopes):
                return error_response(403, msg=f"Access denied. Required: {required_scopes}")

            logger.info(f"User {token_data['user_id']} tried {func.__name__} with scopes {user_scopes}")
            return func(*args, **kwargs)
        return wrapper
    return decorator