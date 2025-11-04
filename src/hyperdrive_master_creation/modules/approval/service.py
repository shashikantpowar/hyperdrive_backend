import json
import traceback
from datetime import datetime
from sqlalchemy import text
from app_config.session import session_scope
from utils.http_response import error_response, success_response
from utils.helper import snake_to_camel_case, generate_diff

from app_config.secrets import secrets


class ApprovalService:
    def __init__(self, conn, user_id):
        self.c = conn
        self.user_id = user_id

    def raise_approval(self, entity_type, entity_id, action_type, payload_json, approver_id):
        """
        Inserts or updates an approval record if a pending one already exists for the same entity.
        """
        # --- Get current DB data ---
        current_sql = text(f"""
            SELECT row_to_json(t) AS current_data
            FROM (
                SELECT * FROM {secrets.SCHEMA}.{entity_type}_mast WHERE {entity_type}_id = :id
            ) t
        """)
        current = self.c.execute(current_sql, {"id": entity_id}).mappings().first()
        if not current:
            return {"error": f"{entity_type.capitalize()} ID {entity_id} not found"}, 404

        current_data = current["current_data"]
        proposed = payload_json
        diff = self._compute_diff(current_data, proposed)

        # --- Check if pending approval exists ---
        check_sql = text(f"""
            SELECT id FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :etype
            AND entity_id = :eid
            AND status = 'pending'
            LIMIT 1
        """)
        existing = self.c.execute(check_sql, {"etype": entity_type, "eid": entity_id}).mappings().first()

        if existing:
            upd_sql = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET payload_json = :payload_json,
                    current_data_json = :current_data_json,
                    diff_json = :diff_json,
                    updated_at = NOW(),
                    approver_id = COALESCE(:approver_id, approver_id),
                    requester_id = :requester_id
                WHERE id = :id
                RETURNING id, status, updated_at
            """)
            row = self.c.execute(upd_sql, {
                "payload_json": json.dumps(proposed),
                "current_data_json": json.dumps(current_data),
                "diff_json": json.dumps(diff),
                "approver_id": approver_id,
                "requester_id": self.owner_user_id,
                "id": existing["id"]
            }).mappings().first()
            self.c.commit()

            return {
                "approvalId": row["id"],
                "status": "pending",
                "entityType": entity_type,
                "entityId": entity_id,
                "updatedAt": row["updated_at"].isoformat(),
                "msg": "Existing pending approval updated."
            }, 200

        ins_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.approval_queue
                (entity_type, entity_id, action_type, payload_json, current_data_json, diff_json,
                approver_id, requester_id, status, created_at, updated_at)
            VALUES
                (:entity_type, :entity_id, :action_type, :payload_json, :current_data_json, :diff_json,
                :approver_id, :requester_id, 'pending', NOW(), NOW())
            RETURNING id, status, created_at
        """)
        row = self.c.execute(ins_sql, {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action_type": action_type,
            "payload_json": json.dumps(proposed),
            "current_data_json": json.dumps(current_data),
            "diff_json": json.dumps(diff),
            "approver_id": approver_id,
            "requester_id": self.owner_user_id
        }).mappings().first()
        self.c.commit()

        return {
            "approvalId": row["id"],
            "status": row["status"],
            "entityType": entity_type,
            "entityId": entity_id,
            "createdAt": row["created_at"].isoformat(),
            "msg": "New approval created."
        }, 202

    def list_pending(self, approver_id):
        q = text(f"""
            SELECT id, entity_type, entity_id, action_type,
                   status, created_at::varchar, updated_at::varchar,
                   diff_json, requester_id
            FROM {secrets.SCHEMA}.approval_queue
            WHERE approver_id = :approver_id AND status = 'pending'
            ORDER BY created_at DESC
        """)
        rows = self.c.execute(q, {"approver_id": approver_id}).mappings().all()
        result = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()} for r in rows
        ]
        return {"approvals": result}, "success", 200

    def process_approval(self, approval_id, status, remarks=None):
        """
        When approved: update entity table with payload_json.
        When rejected: just mark as rejected.
        """
        try:
            q = text(f"""
                SELECT * FROM {secrets.SCHEMA}.approval_queue
                WHERE id = :approval_id
            """)
            row = self.c.execute(q, {"approval_id": approval_id}).mappings().first()
            if not row:
                return {"error": "Approval record not found."}, 404

            if status not in ("approved", "rejected"):
                return {"error": "Invalid status."}, 400

            if status == "approved":
                entity_type = row["entity_type"]
                entity_id = row["entity_id"]
                payload = row["payload_json"]
                data = json.loads(payload)

                set_clause = ", ".join([f"{k} = :{k}" for k in data.keys()])
                data["entity_id"] = entity_id

                upd = text(f"""
                    UPDATE {secrets.SCHEMA}.{entity_type}_mast
                    SET {set_clause}, updated_at = NOW()
                    WHERE {entity_type}_id = :entity_id
                """)
                self.c.execute(upd, data)

            upd_status = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET status = :status, remarks = :remarks, updated_at = NOW()
                WHERE id = :approval_id
            """)
            self.c.execute(upd_status, {"status": status, "remarks": remarks, "approval_id": approval_id})
            self.c.commit()
            return {"message": f"Approval {status} successfully."}, 200

        except Exception as e:
            self.c.rollback()
            print("🐍 process_approval error:", e)
            traceback.print_exc()
            raise e


    def _compute_diff(self, current, proposed):
        diff = {}
        for k, v in proposed.items():
            if k not in current or current[k] != v:
                diff[k] = {"old": current.get(k), "new": v}
        return diff
    