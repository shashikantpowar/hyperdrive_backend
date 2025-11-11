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


from functools import wraps
from utils.http_response import error_response


# ============================================================
# 🔧 Helper Functions
# ============================================================

def _as_bool(x):
    """Normalize truthy/falsy values like 'true', 'yes', 1, etc."""
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        return x.strip().lower() in ("1", "true", "yes", "y", "on")
    if isinstance(x, (int, float)):
        return bool(x)
    return False


def _flatten_scopes(scopes):
    """Flattens nested lists/tuples/sets of scopes into a single list."""
    if scopes is None:
        return []
    if isinstance(scopes, (list, tuple, set)):
        out = []
        for s in scopes:
            if isinstance(s, (list, tuple, set)):
                out.extend(_flatten_scopes(s))
            else:
                out.append(s)
        return out
    return [scopes]


def _canon_scope(s: str) -> str:
    """Canonicalize scope to <resource>_<verb>, e.g. view_contract → contract_view."""
    s = (s or "").strip().lower()
    if "_" not in s:
        return s
    a, b = s.split("_", 1)
    verbs = {"view", "write", "approve", "create", "delete"}
    if a in verbs:
        return f"{b}_{a}"
    return s


def _norm_scopes(scopes):
    """Return a canonicalized set of scope strings for consistent matching."""
    return {
        _canon_scope(str(s).strip().lower())
        for s in _flatten_scopes(scopes)
        if s is not None
    }


# ============================================================
# 🔐 Main Authorization Decorator (LOCATION-FIRST)
# ============================================================

def require_scope_or_location(required_scopes, module=""):
    """
    Allows access if ANY of the required scopes are granted via:
      1️⃣ allAccess == True (superuser)
      2️⃣ locationPermissions[loc] contains any required scope (location-first)
      3️⃣ resources[] contains any required scope (global fallback)
    """
    req = _norm_scopes(required_scopes)

    def deco(fn):
        @wraps(fn)
        def wrap(*args, **kwargs):
            token_data = kwargs.get("token_data") or {}
            perm = token_data.get("permissions") or {}

            # 1️⃣ Superuser — full access
            if _as_bool(perm.get("allAccess")):
                return fn(*args, **kwargs, _is_global=True, _allowed_locations=None)

            resources = _norm_scopes(perm.get("resources"))
            location_permissions = perm.get("locationPermissions") or {}

            # 2️⃣ Location-based access (priority)
            matched_locations = set()
            for loc, scopes in location_permissions.items():
                if not scopes:
                    continue
                loc_scopes = _norm_scopes(scopes)
                if req & loc_scopes:
                    matched_locations.add(str(loc))

            # If any locations match, use those and ignore global resources
            if matched_locations:
                return fn(*args, **kwargs, _is_global=False, _allowed_locations=list(matched_locations))

            # 3️⃣ Global fallback if no location match
            if req & resources:
                return fn(*args, **kwargs, _is_global=True, _allowed_locations=None)

            # ❌ No access match
            return error_response(
                status_code=403,
                error=f"Forbidden: missing any of {list(req)} in {module}"
            )

        return wrap
    return deco
