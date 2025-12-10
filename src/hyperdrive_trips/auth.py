from more_sso import validate_token,JWTValidationError
from functools import wraps
from typing import Dict, List, Optional, Tuple, Set
import logging
from sqlalchemy import text
from config import *
from utils.http_response import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'msg': message,
        'result': detail
        }

def is_authorized(access_token:str)->str:
    try:
        user = validate_token(access_token)
        logger.info("🐍 File: auth.py | Line: 13 | is_authorized ~ user: %s", user)
        return user
    except JWTValidationError as e:
        return None


def _norm_scopes(scopes) -> Set[str]:
    return set(map(lambda s: str(s).lower(), scopes or []))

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
            allowed.append(int(loc))

    return (False, allowed)

def _flatten_scopes(items):
    for x in (items if isinstance(items, (list, tuple, set)) else [items]):
        if isinstance(x, (list, tuple, set)):
            for y in _flatten_scopes(x):
                yield y
        else:
            yield x

def require_scope(required_scopes):
    print("🐍 File: auth/authentication.py | Line: 61 | undefined ~ required_scopes",required_scopes)
    """
    Pass if user has ANY of the required scopes globally:
      - permissions.allAccess == True
      - OR scope in permissions.resources
      - OR scope in permissions.globalScopes (optional key)
    No location logic here.
    """
    req = {str(s).lower() for s in _flatten_scopes(required_scopes)}

    def deco(fn):
        @wraps(fn)
        def wrap(*args, **kwargs):
            token = kwargs.get("token_data") or {}
            perm = token.get("permissions") or {}

            # 1) Superuser
            if perm.get("allAccess") is True:
                return fn(*args, **kwargs)

            # 2) Global scopes
            resources = _norm_scopes(perm.get("resources"))
            globalsc = _norm_scopes(perm.get("globalScopes"))

            if req and resources or req and globalsc:
                return fn(*args, **kwargs)

            return _error_response(
                f"Forbidden: need one of {sorted(req)}",
                403
            )
        return wrap
    return deco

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
                return _error_response(
                    f"Forbidden: missing '{scope}' permission for any location.",
                    403
                )

            kwargs.setdefault("_allowed_locations", allowed_locations)
            return fn(*args, **kwargs)
        return wrap
    return deco


def is_user_authorized_for_trip(connection, trip_id: int, allowed_locations: list) -> bool:
    """
    Checks if a user has permission for a specific trip by matching
    their allowed locations (which are store codes) against the trip's stops.

    If allowed_locations is None, the user is a global admin and access is granted.
    """
    # If _allowed_locations is None, the user is a global admin (from @require_scope_for_any_location)
    if allowed_locations is None:
        return True

    # Convert allowed_locations to integers since ssm.loc is an integer column
    try:
        allowed_loc_ints = [int(loc) for loc in allowed_locations]
    except (ValueError, TypeError) as e:
        logger.error(f"Invalid location format in allowed_locations: {allowed_locations}, error: {e}")
        return False

    # If they are a location-specific user, they must have at least one stop in common.
    # SECURE: This query is parameterized and uses plain text.
    auth_sql = text(f"""
        SELECT 1
        FROM {HYPERDRIVE_SCHEMA}.trip t
        JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON t.route_id = ssm.route_id
        WHERE t.trip_id = :trip_id
        AND ssm.loc = ANY(:allowed_locations)
        LIMIT 1
    """)

    auth_result = connection.execute(
        auth_sql,
        {'trip_id': trip_id, 'allowed_locations': allowed_loc_ints}
    ).fetchone()

    # Returns True if a matching record was found, False otherwise
    return auth_result is not None

def _as_bool(x):
    """Normalize truthy/falsy values like 'true', 'yes', 1, etc."""
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        return x.strip().lower() in ("1", "true", "yes", "y", "on")
    if isinstance(x, (int, float)):
        return bool(x)
    return False

def require_scope_or_location(required_scopes, module=""):

    req = _norm_scopes(required_scopes)

    def deco(fn):
        @wraps(fn)
        def wrap(*args, **kwargs):
            token_data = kwargs.get("token_data") or {}
            perm = token_data.get("permissions") or {}
            print("🐍 File: hyperdrive_trips/auth.py | Line: 197 | wrap ~ perm",perm)

            if _as_bool(perm.get("allAccess")):
                return fn(*args, **kwargs, _is_global=True, _allowed_locations=None)

            resources = _norm_scopes(perm.get("resources"))
            print("🐍 File: hyperdrive_trips/auth.py | Line: 203 | wrap ~ resources",resources)
            location_permissions = perm.get("locationPermissions") or {}
            print("🐍 File: hyperdrive_trips/auth.py | Line: 205 | wrap ~ location_permissions",location_permissions)

            matched_locations = set()
            for loc, scopes in location_permissions.items():
                if not scopes:
                    continue
                loc_scopes = _norm_scopes(scopes)
                if req & loc_scopes:
                    matched_locations.add(str(loc))

            if matched_locations:
                return fn(*args, **kwargs, _is_global=False, _allowed_locations=list(matched_locations))

            if req & resources:
                return fn(*args, **kwargs, _is_global=True, _allowed_locations=None)

            return error_response(
                status_code=403,
                error=f"Forbidden: missing any of {list(req)} in {module}"
            )

        return wrap
    return deco
