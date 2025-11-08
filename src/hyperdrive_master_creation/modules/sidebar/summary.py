from app_config.session import session_scope
from utils.http_response import success_response, error_response
from datetime import datetime
from sqlalchemy import text
from app_config.secrets import secrets

from modules.auth.authentication import require_scope


def sidebar(**kwargs):
    """
    Sidebar summary API.
    Returns pending approval counts grouped by entity type.
    """
    try:
        with session_scope() as s:
            q = text(f"""
                SELECT entity_type, COUNT(*) AS pending_count
                FROM {secrets.SCHEMA}.approval_queue
                WHERE LOWER(status) = 'pending'
                GROUP BY entity_type
            """)
            rows = s.execute(q).mappings().all()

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