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
        """
        Approves or rejects a pending approval request.
        - For create: updates both approval + master statuses.
        - For update: applies payload changes to master, but only marks approval_queue as approved.
        """
        decision = decision.lower()
        if decision not in ["approved", "rejected"]:
            raise ValueError("Invalid decision. Must be 'approved' or 'rejected'.")

        row = self.c.execute(
            text(f"SELECT * FROM {secrets.SCHEMA}.approval_queue WHERE id = :id"),
            {"id": approval_id}
        ).mappings().first()

        if not row:
            raise ApprovalNotFound(f"Approval ID {approval_id} not found.")
        if row["status"] != "pending":
            return {"msg": f"Approval {approval_id} already processed."}, 409

        entity_type = row["entity_type"]
        entity_id = row["entity_id"]
        action_type = row["action_type"] 
        payload_json = row["payload_json"]

        payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
        new_status = "approved" if decision == "approved" else "rejected"

        try:
            self.c.execute(text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET status = :status, remarks = :remarks, updated_at = NOW()
                WHERE id = :id
            """), {"status": new_status, "remarks": remarks, "id": approval_id})

            if action_type == "create":
                self.c.execute(text(f"""
                    UPDATE {secrets.SCHEMA}.{entity_type}_mast
                    SET approval_status = :status, updated_at = NOW()
                    WHERE {entity_type}_id = :eid
                """), {"status": new_status, "eid": entity_id})

            elif action_type == "update":
                if decision == "approved":
                    update_cols = []
                    params = {"eid": entity_id}
                    for k, v in payload.items():
                        if k not in [f"{entity_type}_id", "entity_id"]:
                            update_cols.append(f"{k} = :{k}")
                            params[k] = v

                    if update_cols:
                        sql = text(f"""
                            UPDATE {secrets.SCHEMA}.{entity_type}_mast
                            SET {', '.join(update_cols)},
                                updated_at = NOW()
                            WHERE {entity_type}_id = :eid
                        """)
                        self.c.execute(sql, params)
                else:
                    pass

            self.c.commit()

            return {
                "msg": f"{entity_type.capitalize()} {action_type} {new_status} successfully.",
                "entityId": entity_id,
                "actionType": action_type,
                "status": new_status
            }, 200

        except Exception as e:
            self.c.rollback()
            print("❌ Error during approval processing:", e)
            raise

    def list(self, approver_id: Optional[int] = None, status: Optional[str] = None):
        """
        Returns a formatted list of approvals with 'original' and 'updated' blocks.
        """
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
                diff_json, payload_json, current_data_json
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {' AND '.join(where)}
            ORDER BY created_at DESC
        """)
        rows = self.c.execute(q, params).mappings().all()

        approvals = []
        for r in rows:
            entity_type = r["entity_type"]
            entity_id = r["entity_id"]

            current_data = json.loads(r["current_data_json"]) if r["current_data_json"] else {}
            payload_data = json.loads(r["payload_json"]) if r["payload_json"] else {}
            diff_data = json.loads(r["diff_json"]) if r["diff_json"] else {}

            record = {
                "approvalId": r["approval_id"],
                "entityType": entity_type,
                "entityId": entity_id,
                "actionType": r["action_type"],
                "status": r["status"],
            }

            if entity_type == "contract":
                record["contractId"] = entity_id
                record["contractName"] = current_data.get("contract_name") or payload_data.get("contract_name")
                record["freightMethod"] = (
                    payload_data.get("freight_method") or current_data.get("freight_method")
                )

            elif entity_type == "rate":
                record["rateId"] = entity_id
                record["contractId"] = payload_data.get("contract_id") or current_data.get("contract_id")
                record["freightMethod"] = current_data.get("freight_method") or payload_data.get("freight_method")

            elif entity_type == "route":
                record["routeId"] = entity_id
                record["routeName"] = current_data.get("route_name") or payload_data.get("route_name")

            elif entity_type == "fleet":
                record["fleetId"] = entity_id
                record["vehicleNum"] = current_data.get("vehicle_num") or payload_data.get("vehicle_num")

            original = {}
            updated = {}

            for key, change in diff_data.items():
                original[key] = change.get("old")
                updated[key] = change.get("new")

            if r["action_type"] == "create":
                original = {}
                updated = payload_data

            elif r["action_type"] == "update":
                for key, val in current_data.items():
                    if key not in updated:
                        original[key] = val
                for key, val in payload_data.items():
                    updated[key] = val

            record["original"] = original
            record["updated"] = updated

            approvals.append(record)

        return approvals, "success", 200

    def _compute_diff(self, current: Dict[str, Any], proposed: Dict[str, Any]) -> Dict[str, Any]:
        diff = {}
        for key, new_val in proposed.items():
            old_val = current.get(key)
            if old_val != new_val:
                diff[key] = {"old": old_val, "new": new_val}
        return diff
