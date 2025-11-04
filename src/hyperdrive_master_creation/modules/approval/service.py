import json
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from typing import Any, Dict, Optional

from app_config.secrets import secrets
from utils.helper import camel_to_snake_case, snake_to_camel_case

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

    def process(self, approval_id: int, status: str, remarks: Optional[str] = None):
        """
        Approves or rejects a pending approval request.
        - For create: updates both approval + master statuses.
        - For update: applies payload changes to master, but only marks approval_queue as approved.
        """
        status = status.lower()
        if status not in ["approved", "rejected"]:
            raise ValueError("Invalid decision. Must be 'approved' or 'rejected'.")

        row = self.c.execute(
            text(f"SELECT * FROM {secrets.SCHEMA}.approval_queue WHERE id = :id"),
            {"id": approval_id}
        ).mappings().first()

        if not row:
            raise ApprovalNotFound(f"Approval ID {approval_id} not found.")
        if row["status"] != "pending":
            return {"msg": f"Approval {approval_id} already processed."}, 200

        entity_type = row["entity_type"]
        entity_id = row["entity_id"]
        action_type = row["action_type"] 
        payload_json = row["payload_json"]

        payload = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
        new_status = "approved" if status == "approved" else "rejected"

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
                if status == "approved":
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

    def lists(self, params, limit: int = 10, offset: int = 0, search: str = "") -> Dict[str, Any]:

        where = ["1 = 1"]
        sort_by = params.get("sort_by")
        sort_order = params.get("sort_order")
        entity_type = params.get("entity_type")
        status = params.get("status")
        vendor_id = params.get("vendor_id")
        freight_method = params.get("freight_method")
        dc_city = params.get("dc_city")

        # --- Sorting ---
        if (sort_by and not sort_order) or (sort_order and not sort_by):
            raise ValueError("Both sort_by and sort_order must be provided together")

        if sort_by and sort_order:
            order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
        else:
            order_sql = "created_at DESC"

        if entity_type:
            where.append("entity_type = :entity_type")
            params["entity_type"] = entity_type

        if status:
            where.append("status = :status")
            params["status"] = status

        if vendor_id:
            where.append("(payload_json->>'vendor_id')::int = :vendor_id")
            params["vendor_id"] = int(vendor_id)

        if freight_method:
            where.append("LOWER(payload_json->>'freight_method') = LOWER(:freight_method)")
            params["freight_method"] = freight_method

        if dc_city:
            where.append("LOWER(payload_json->>'dc_city') = LOWER(:dc_city)")
            params["dc_city"] = dc_city

        if search:
            where.append("(payload_json->>'contract_name') ILIKE :search")
            params["search"] = f"%{search}%"

        where_sql = " AND ".join(where)

        if int(offset) > 0:
            offset = (int(offset) - 1) * limit
        params.update({"limit": limit, "offset": offset})

        q = text(f"""
            SELECT id AS approval_id, entity_type, entity_id, action_type,
                status, created_at::varchar, updated_at::varchar,
                requester_id, approver_id,
                diff_json, payload_json, current_data_json
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        c = text(f"SELECT COUNT(*) AS c FROM {secrets.SCHEMA}.approval_queue WHERE {where_sql}")
        total = self.c.execute(c, params).scalar() or 0

        rows = self.c.execute(q, params).mappings().all()
        approvals = []
        vendor_cache = {}

        for r in rows:
            entity_type = r["entity_type"]
            entity_id = r["entity_id"]
            current_data = r["current_data_json"] or {}
            payload_data = r["payload_json"] or {}
            diff_data = r["diff_json"] or {}

            vendor_id_val = payload_data.get("vendor_id") or current_data.get("vendor_id")

            if vendor_id_val:
                if vendor_id_val not in vendor_cache:
                    vendor_query = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                    vendor_row = self.c.execute(vendor_query, {"vid": vendor_id_val}).mappings().first()
                    vendor_cache[vendor_id_val] = vendor_row["sup_name"] if vendor_row else None
                vendor_name = vendor_cache[vendor_id_val]

            record = {
                "approvalId": r["approval_id"],
                "entityType": entity_type,
                "entityId": entity_id,
                "actionType": r["action_type"],
                "status": r["status"],
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
                "vendorId": vendor_id_val,
                "vendorName": vendor_name
            }

            # --- Entity specific fields ---
            if entity_type == "contract":
                record.update({
                    "contractId": entity_id,
                    "contractName": current_data.get("contract_name") or payload_data.get("contract_name"),
                    "freightMethod": payload_data.get("freight_method") or current_data.get("freight_method"),
                    "dcCity": payload_data.get("dc_city") or current_data.get("dc_city"),
                })
            elif entity_type == "rate":
                record.update({
                    "rateId": entity_id,
                    "contractId": payload_data.get("contract_id") or current_data.get("contract_id"),
                    "freightMethod": payload_data.get("freight_method") or current_data.get("freight_method"),
                })
            elif entity_type == "route":
                record.update({
                    "routeId": entity_id,
                    "routeName": payload_data.get("route_name") or current_data.get("route_name"),
                })
            elif entity_type == "fleet":
                record.update({
                    "fleetId": entity_id,
                    "vehicleNum": payload_data.get("vehicle_num") or current_data.get("vehicle_num"),
                })

            original = {}
            updated = {}

            if r["action_type"] == "create":
                updated = {snake_to_camel_case(k): v for k, v in payload_data.items()}
            elif r["action_type"] == "update":
                for key, val in diff_data.items():
                    original[snake_to_camel_case(key)] = val.get("old")
                    updated[snake_to_camel_case(key)] = val.get("new")

            record["original"] = original
            record["updated"] = updated
            approvals.append(record)

        result = {
            "approvalList": approvals,
            "count": int(total)
        }
        return result, "success", 200
    
    # def lists(self, requester_id: Optional[int] = None, status: Optional[str] = None):
    #     """
    #     Returns a formatted list of approvals with 'original' and 'updated' blocks.
    #     """
    #     where = ["1=1"]
    #     params = {}

    #     if requester_id:
    #         where.append("requester_id != :requester_id")
    #         params["requester_id"] = requester_id
    #     if status:
    #         where.append("status = :status")
    #         params["status"] = status

    #     q = text(f"""
    #         SELECT id AS approval_id, entity_type, entity_id, action_type,
    #             status, created_at::varchar, updated_at::varchar,
    #             requester_id, approver_id,
    #             diff_json, payload_json, current_data_json
    #         FROM {secrets.SCHEMA}.approval_queue
    #         WHERE {' AND '.join(where)}
    #         ORDER BY created_at DESC
    #     """)
    #     rows = self.c.execute(q, params).mappings().all()

    #     approvals = []
    #     for r in rows:
    #         entity_type = r["entity_type"]
    #         entity_id = r["entity_id"]  

    #         current_data = r["current_data_json"] if r["current_data_json"] else {}
    #         payload_data = r["payload_json"] if r["payload_json"] else {}
    #         diff_data = r["diff_json"] if r["diff_json"] else {}

    #         record = {
    #             "approvalId": r["approval_id"],
    #             "entityType": entity_type,
    #             "entityId": entity_id,
    #             "actionType": r["action_type"],
    #             "status": r["status"],
    #         }

    #         if entity_type == "contract":
    #             record["contractId"] = entity_id
    #             record["contractName"] = current_data.get("contract_name") or payload_data.get("contract_name")
    #             record["freightMethod"] = (
    #                 payload_data.get("freight_method") or current_data.get("freight_method")
    #             )

    #         elif entity_type == "rate":
    #             record["rateId"] = entity_id
    #             record["contractId"] = payload_data.get("contract_id") or current_data.get("contract_id")
    #             record["freightMethod"] = current_data.get("freight_method") or payload_data.get("freight_method")

    #         elif entity_type == "route":
    #             record["routeId"] = entity_id
    #             record["routeName"] = current_data.get("route_name") or payload_data.get("route_name")

    #         elif entity_type == "fleet":
    #             record["fleetId"] = entity_id
    #             record["vehicleNum"] = current_data.get("vehicle_num") or payload_data.get("vehicle_num")

    #         original = {}
    #         updated = {}

    #         for key, change in diff_data.items():
    #             original[key] = change.get("old")
    #             updated[key] = change.get("new")

    #         if r["action_type"] == "create":
    #             original = {}
    #             updated = payload_data

    #         elif r["action_type"] == "update":
    #             for key, val in current_data.items():
    #                 if key not in updated:
    #                     original[key] = val
    #             for key, val in payload_data.items():
    #                 updated[key] = val

    #         record["original"] = original
    #         record["updated"] = updated

    #         approvals.append(record)
    #         result={"approvalList": approvals, "count": int(total)}
    #     return approvals, "success", 200

    def _compute_diff(self, current: Dict[str, Any], proposed: Dict[str, Any]) -> Dict[str, Any]:
        diff = {}
        for key, new_val in proposed.items():
            old_val = current.get(key)
            if old_val != new_val:
                diff[key] = {"old": old_val, "new": new_val}
        return diff
