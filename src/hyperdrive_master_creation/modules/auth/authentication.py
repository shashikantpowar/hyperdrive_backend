from more_sso import validate_token,JWTValidationError
from functools import wraps
# from utils.helper import error_response
from utils.http_response import error_response
import logging
from app_config.secrets import secrets
from utils.constants import TOKEN_EXPIRED
from typing import Dict, List, Optional, Tuple, Set


def is_authorized(access_token:str)->str:
    try:
        user = validate_token(access_token)
        print("🐍 File: auth/authentication.py | Line: 13 | is_authorized ~ user",user)
        return user
    except JWTValidationError as e:
        return None


# def _norm_scopes(scopes) -> Set[str]:
#     return set(map(lambda s: str(s).lower(), scopes or []))

def _resolve_scope_access_from_token(perm: dict, scope: str) -> Tuple[bool, Optional[List[str]]]:
    """
    Returns (is_global, allowed_locations)
      - is_global=True  => the scope is granted globally (allAccess or global resources)
      - allowed_locations = list of locations where the scope is allowed (if not global)
      - if neither global nor any locations -> (False, [])
    """
    scope = scope.lower()
    if not perm:
        return (False, [])

    # 1) Superuser
    if perm.get("allAccess") is True:
        return (True, None)

    resources = _norm_scopes(perm.get("resources"))
    # global_scopes = _norm_scopes(perm.get("globalScopes"))
    location_permissions: Dict[str, List[str]] = (perm.get("locationPermissions") or {})

    # 2) Global scope via resources/globalScopes
    if scope in resources:
        return (True, None)

    # 3) Wildcard per-location scope
    if scope in _norm_scopes(location_permissions.get("*", [])):
        return (True, None)

    # 4) Gather locations that include this scope
    allowed = []
    for loc, scopes in location_permissions.items():
        if loc == "*":
            continue
        if scope in _norm_scopes(scopes):
            allowed.append(str(loc))

    return (False, allowed)

# def _flatten_scopes(items):
#     for x in (items if isinstance(items, (list, tuple, set)) else [items]):
#         if isinstance(x, (list, tuple, set)):
#             for y in _flatten_scopes(x):
#                 yield y
#         else:
#             yield x

from functools import wraps

def _as_bool(x):
    # Accept True/False, "true"/"false", 1/0
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        return x.strip().lower() in ("1", "true", "yes", "y", "on")
    if isinstance(x, (int, float)):
        return bool(x)
    return False

def _flatten_scopes(scopes):
    if scopes is None:
        return []
    if isinstance(scopes, (list, tuple, set)):
        out = []
        for s in scopes:
            if isinstance(s, (list, tuple, set)):
                out.extend(s)
            else:
                out.append(s)
        return out
    return [scopes]

def _norm_scopes(scopes):
    return {str(s).strip().lower() for s in _flatten_scopes(scopes) if s is not None}

def require_scope(required_scopes, module=""):
    """
    Pass if user has ANY of the required scopes globally:
      - permissions.allAccess == True
      - OR any(required ∩ permissions.resources)
      - OR any(required ∩ permissions.globalScopes)  (optional key)
    """
    req = _norm_scopes(required_scopes)

    def deco(fn):
        @wraps(fn)
        def wrap(*args, **kwargs):
            token = kwargs.get("token_data") or {}
            perm  = token.get("permissions") or {}

            # 1) superuser / all access
            if _as_bool(perm.get("allAccess")):
                return fn(*args, **kwargs)

            # 2) global (non-location) scopes
            resources = _norm_scopes(perm.get("resources"))
            global_sc = _norm_scopes(perm.get("globalScopes"))

            has_required = bool(req & resources) or bool(req & global_sc)
            if has_required:
                return fn(*args, **kwargs)

            # 3) deny
            return error_response(
                status_code=403,
                error=f"Access denied: {module}"
            )
        return wrap
    return deco

# def require_scope(required_scopes):
#     print("🐍 File: auth/authentication.py | Line: 61 | undefined ~ required_scopes",required_scopes)
#     """
#     Pass if user has ANY of the required scopes globally:
#       - permissions.allAccess == True
#       - OR scope in permissions.resources
#       - OR scope in permissions.globalScopes (optional key)
#     No location logic here.
#     """
#     req = {str(s).lower() for s in _flatten_scopes(required_scopes)}
#     print("🐍 File: auth/authentication.py | Line: 78 | require_scope ~ req",req)

#     def deco(fn):
#         @wraps(fn)
#         def wrap(*args, **kwargs):
#             token = kwargs.get("token_data") or {}
#             perm = token.get("permissions") or {}
#             print("🐍 File: auth/authentication.py | Line: 84 | wrap ~ perm",perm)

#             # 1) Superuser
#             if perm.get("allAccess") is True:
#                 return fn(*args, **kwargs)

#             # 2) Global scopes
#             resources = _norm_scopes(perm.get("resources"))
#             print("🐍 File: auth/authentication.py | Line: 92 | wrap ~ resources",resources)
#             globalsc = _norm_scopes(perm.get("globalScopes"))
#             print("🐍 File: auth/authentication.py | Line: 92 | wrap ~ globalsc",globalsc)

#             if req and resources or req and globalsc:
#                 return fn(*args, **kwargs)

#             return error_response(
#                 status_code=403,
#                 error=f"Forbidden: need one of {sorted(req)}"
#             )
#         return wrap
#     return deco

def require_scope_for_any_location(scope: str):
    """
    If token grants the scope globally => allow.
    Else, compute list of allowed locations for this scope and inject into kwargs["_allowed_locations"].
    If none => 403.
    """
    scope = scope.lower()

    def deco(fn):
        @wraps(fn)
        def wrap(*args, **kwargs):
            token_data = kwargs.get("token_data") or {}
            perm = (token_data.get("permissions") or {})
            is_global, allowed_locations = _resolve_scope_access_from_token(perm, scope)

            if is_global:
                kwargs.setdefault("_allowed_locations", None) 
                return fn(*args, **kwargs)

            if not allowed_locations:
                return error_response(
                    status_code=403,
                    error=f"Forbidden: missing '{scope}' permission for any location."
                )

            kwargs.setdefault("_allowed_locations", allowed_locations)
            return fn(*args, **kwargs)
        return wrap
    return deco


# def require_scope(required_scopes):
#     """
#     Decorator to enforce that the user has at least one of the required scopes.
#     Example: @require_scope(["write_contract", "approve_contract"])
#     """
#     def decorator(func):
#         @wraps(func)
#         def wrapper(*args, **kwargs):
#             token_data = kwargs.get("token_data")
#             print("🐍 File: auth/authentication.py | Line: 23 | wrapper ~ token_data",token_data)
#             if not token_data or "permissions" not in token_data or "resources" not in token_data.get("permissions"):
#                 return error_response(401, msg="Unauthorized - no token or scopes found")

#             user_scopes = token_data.get("permissions").get("resources")
#             print("🐍 File: auth/authentication.py | Line: 35 | wrapper ~ user_scopes",user_scopes)
#             if not any(scope in user_scopes for scope in required_scopes):
#                 return error_response(403, msg=f"Access denied. Required: {required_scopes}")

#             logger.info(f"User {token_data['user_id']} tried {func.__name__} with scopes {user_scopes}")
#             return func(*args, **kwargs)
#         return wrapper
#     return decorator