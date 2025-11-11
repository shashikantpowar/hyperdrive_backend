from app_config.session import session_scope
from utils.http_response import success_response, error_response
from datetime import datetime
from sqlalchemy import text
from app_config.secrets import secrets

from modules.auth.authentication import require_scope
from utils.constants import (
CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
)

ANY_ENTITY_SCOPES = [
    CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
    RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
    ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
    VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
]

APPROVAL_MAPPINGS = {
    "contract_approve": "contract",
    "rate_approve": "rate",
    "veh_approve": "fleet",
    "route_approve": "route",
}
@require_scope([ANY_ENTITY_SCOPES],module="list approvals")
def sidebar(**kwargs):
    """
    Sidebar summary API.
    Returns pending approval counts grouped by entity type.
    """
    token = kwargs.get("token_data") or {}
    permissions = token.get("permissions")
    all_access = permissions.get("allAccess")
    user_id = token.get("employee_id")
    user_filter = False
    if not all_access:
        resources = permissions.get("resources")
        entity_types = []
        for scope in resources:
            entity_types.append(APPROVAL_MAPPINGS.get(scope))
    if all(e is None for e in entity_types):
        user_filter = True
    print("🐍 File: sidebar/summary.py | Line: 44 | sidebar ~ entity_types",entity_types)

    try:
        where = ["LOWER(status) = 'pending'"]
        qparams = {}
        if user_filter:
            where.append("requester_id = :user_id")
            qparams["user_id"] = user_id
            result = {
                "approvals": {"contract": 0, "rate": 0, "route": 0, "fleet": 0}
            }
            return success_response(
                status_code=200,
                msg="Sidebar summary fetched successfully.",
                result=result
            )
        else:
            valid_entity_types = [e for e in entity_types if e]
            print("🐍 File: sidebar/summary.py | Line: 64 | sidebar ~ valid_entity_types",valid_entity_types)
            valid_entity_types = [e for e in entity_types if e]
            if valid_entity_types:
                placeholders = []
                for idx, e in enumerate(valid_entity_types):
                    key = f"entity_type_{idx}"
                    placeholders.append(f":{key}")
                    qparams[key] = e
                where.append(f"entity_type IN ({', '.join(placeholders)})")          
        final_where = " AND ".join(where)
        with session_scope() as s:
            q = text(f"""
                SELECT entity_type, COUNT(*) AS pending_count
                FROM {secrets.SCHEMA}.approval_queue
                WHERE {final_where}
                GROUP BY entity_type
            """)
            rows = s.execute(q, qparams).mappings().all()
            print("🐍 File: sidebar/summary.py | Line: 80 | sidebar ~ rows",rows)

            approval_counts = {r["entity_type"]: int(r["pending_count"]) for r in rows}
            default_entities = ["contract", "rate", "route", "fleet"]
            result = {
                "approvals": {et: approval_counts.get(et, 0) for et in default_entities}
            }

            return success_response(
                status_code=200,
                msg="Sidebar summary fetched successfully.",
                result=result
            )

    except Exception as e:
        print(f"🐍 sidebar/handler.py | get_sidebar_summary | Exception: {e}")
        return error_response(status_code=500, error="Failed to fetch sidebar summary.")