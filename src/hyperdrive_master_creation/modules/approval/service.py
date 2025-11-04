import json
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from typing import Any, Dict, Optional

from app_config.secrets import secrets

class ApprovalNotFound(Exception):
    pass


class ApprovalService:
    def __init__(self, conn, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def raise_approval(
        self,
        entity_type: str,
        entity_id: int,
        action_type: str,
        payload_json: Dict[str, Any],
        approver_id: Optional[int] = None,
    ):

        current_sql = text(f"""
            SELECT row_to_json(t) AS current_data
            FROM (
                SELECT * FROM {secrets.SCHEMA}.{entity_type}_mast
                WHERE {entity_type}_id = :id
            ) t
        """)
        current = self.c.execute(current_sql, {"id": entity_id}).mappings().first()
        if not current:
            return {"error": f"{entity_type.capitalize()} ID {entity_id} not found"}, 404

        current_data = current["current_data"]
        proposed = payload_json
        diff = self._compute_diff(current_data, proposed)

        # 2️⃣ Check for existing pending approval
        check_sql = text(f"""
            SELECT id
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :etype
              AND entity_id = :eid
              AND status = 'pending'
            LIMIT 1
        """)
        existing = self.c.execute(
            check_sql, {"etype": entity_type, "eid": entity_id}
        ).mappings().first()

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
            row = self.c.execute(
                upd_sql,
                {
                    "payload_json": json.dumps(proposed),
                    "current_data_json": json.dumps(current_data),
                    "diff_json": json.dumps(diff),
                    "approver_id": approver_id,
                    "requester_id": self.owner_user_id,
                    "id": existing["id"],
                },
            ).mappings().first()
            self.c.commit()

            return {
                "approvalId": row["id"],
                "status": "pending",
                "entityType": entity_type,
                "entityId": entity_id,
                "updatedAt": row["updated_at"].isoformat(),
                "msg": "Existing pending approval updated.",
            }, 200

        ins_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.approval_queue
                (entity_type, entity_id, action_type,
                 payload_json, current_data_json, diff_json,
                 approver_id, requester_id, status,
                 created_at, updated_at)
            VALUES
                (:entity_type, :entity_id, :action_type,
                 :payload_json, :current_data_json, :diff_json,
                 :approver_id, :requester_id, 'pending',
                 NOW(), NOW())
            RETURNING id, status, created_at
        """)
        row = self.c.execute(
            ins_sql,
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "action_type": action_type,
                "payload_json": json.dumps(proposed),
                "current_data_json": json.dumps(current_data),
                "diff_json": json.dumps(diff),
                "approver_id": approver_id,
                "requester_id": self.owner_user_id,
            },
        ).mappings().first()
        self.c.commit()

        return {
            "approvalId": row["id"],
            "status": row["status"],
            "entityType": entity_type,
            "entityId": entity_id,
            "createdAt": row["created_at"].isoformat(),
            "msg": "New approval created.",
        }, 202

    def process(self, approval_id: int, decision: str, remarks: Optional[str] = None):

        decision = decision.lower()
        if decision not in ["approved", "rejected"]:
            raise ValueError("Invalid decision. Must be 'approved' or 'rejected'.")

        fetch_sql = text(f"""
            SELECT * FROM {secrets.SCHEMA}.approval_queue
            WHERE id = :id
        """)
        row = self.c.execute(fetch_sql, {"id": approval_id}).mappings().first()
        if not row:
            raise ApprovalNotFound(f"Approval ID {approval_id} not found.")

        if row["status"] != "pending":
            return {"msg": f"Approval {approval_id} already processed."}, 409

        entity_type = row["entity_type"]
        entity_id = row["entity_id"]
        payload_json = row["payload_json"]

        if decision == "rejected":
            self.c.execute(
                text(f"""
                    UPDATE {secrets.SCHEMA}.approval_queue
                    SET status = 'rejected', remarks = :remarks, updated_at = NOW()
                    WHERE id = :id
                """),
                {"remarks": remarks, "id": approval_id},
            )
            self.c.commit()
            return {"msg": "Approval rejected successfully."}, 200

        payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
        update_parts = []
        params = {"id": entity_id}

        for k, v in payload.items():
            if k not in ["entity_id", "contract_id", "rate_id", "route_id", "fleet_id"]:
                update_parts.append(f"{k} = :{k}")
                params[k] = v

        if not update_parts:
            return {"error": "No valid fields to update"}, 400

        update_sql = text(f"""
            UPDATE {secrets.SCHEMA}.{entity_type}_mast
            SET {', '.join(update_parts)}, updated_at = NOW()
            WHERE {entity_type}_id = :id
        """)

        try:
            self.c.execute(update_sql, params)
            self.c.execute(
                text(f"""
                    UPDATE {secrets.SCHEMA}.approval_queue
                    SET status = 'approved', remarks = :remarks, updated_at = NOW()
                    WHERE id = :id
                """),
                {"remarks": remarks, "id": approval_id},
            )
            self.c.commit()

            return {
                "msg": f"{entity_type.capitalize()} update approved and applied successfully.",
                "entityId": entity_id,
                "status": "approved",
            }, 200

        except IntegrityError as e:
            self.c.rollback()
            print(f"❌ DB constraint error: {e}")
            return {"error": "Approval could not be applied due to DB constraint."}, 409
        except Exception as e:
            self.c.rollback()
            print(f"❌ Unexpected error while processing approval: {e}")
            raise e

    def list(self, approver_id: Optional[int] = None, status: Optional[str] = None):
        where = ["1=1"]
        params = {}

        if approver_id:
            where.append("approver_id = :approver_id")
            params["approver_id"] = approver_id
        if status:
            where.append("status = :status")
            params["status"] = status

        q = text(f"""
            SELECT id AS approval_id, entity_type, entity_id, action_type,
                   status, created_at::varchar, updated_at::varchar,
                   requester_id, approver_id,
                   diff_json, remarks
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {' AND '.join(where)}
            ORDER BY created_at DESC
        """)
        rows = self.c.execute(q, params).mappings().all()
        return [dict(r) for r in rows], "success", 200

    def _compute_diff(self, current: Dict[str, Any], proposed: Dict[str, Any]) -> Dict[str, Any]:
        diff = {}
        for key, new_val in proposed.items():
            old_val = current.get(key)
            if old_val != new_val:
                diff[key] = {"old": old_val, "new": new_val}
        return diff
