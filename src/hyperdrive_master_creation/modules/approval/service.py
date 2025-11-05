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
        payload_json: dict,
        diff_json: dict | None = None,
        approver_id: int | None = None
    ):

        existing_group_q = text(f"""
            SELECT approval_group_id 
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :et AND entity_id = :eid
            AND status = 'pending'
            LIMIT 1
        """)
        row = self.c.execute(existing_group_q, {"et": entity_type, "eid": entity_id}).mappings().first()

        if row and row["approval_group_id"]:
            group_id = row["approval_group_id"]
        else:
            # generate next sequential group_id
            group_id_q = text(f"SELECT COALESCE(MAX(approval_group_id), 0) + 1 FROM {secrets.SCHEMA}.approval_queue")
            group_id = self.c.execute(group_id_q).scalar() or 1

        if action_type.lower() == "create":
            current_data_json = {}
        else:
            current_data_json = self.get_current_data(entity_type, entity_id) or {}

        diff_json = diff_json or {}
        payload_json = payload_json or {}

        ins = text(f"""
            INSERT INTO {secrets.SCHEMA}.approval_queue (
                entity_type, entity_id, action_type,
                payload_json, current_data_json, diff_json,
                approver_id, requester_id, status,
                approval_group_id, created_at, updated_at
            )
            VALUES (
                :et, :eid, :act,
                :payload, :current_data, :diff,
                :approver, :requester, 'pending',
                :gid, NOW(), NOW()
            )
        """)

        self.c.execute(ins, {
            "et": entity_type,
            "eid": entity_id,
            "act": action_type,
            "payload": json.dumps(payload_json),
            "current_data": json.dumps(current_data_json),
            "diff": json.dumps(diff_json),
            "approver": approver_id,
            "requester": self.owner_user_id,
            "gid": group_id
        })

        self.c.commit()
        print(f"✅ Raised approval for {entity_type} {entity_id}, group {group_id}")
        return group_id
    def apply_diff(self, approval_row):
        table_map = {
            "contract": "contract_mast",
            "rate": "rate_mast",
            "route": "route_mast",
            "fleet": "fleet_mast"
        }
        entity_type = approval_row["entity_type"]
        table_name = table_map.get(entity_type)
        if not table_name:
            return

        diff = approval_row["diff_json"] or {}
        if not diff:
            return

        set_expr = ", ".join([f"{k} = :{k}" for k in diff.keys()])
        update_sql = text(f"""
            UPDATE {secrets.SCHEMA}.{table_name}
            SET {set_expr}, updated_at = NOW()
            WHERE {entity_type}_id = :eid
        """)
        params = {**{k: v["new"] for k, v in diff.items()}, "eid": approval_row["entity_id"]}
        self.c.execute(update_sql, params)
        print(f"✅ Applied diff for {entity_type} {approval_row['entity_id']}")

    def process_single(self, approval_id: int, status: str, remarks: str = None):
        """
        Processes a single approval record — approves or rejects it.
        On approval, applies diffs to master table.
        """

        # --- Fetch approval record ---
        q = text(f"""
            SELECT *
            FROM {secrets.SCHEMA}.approval_queue
            WHERE id = :id
        """)
        row = self.c.execute(q, {"id": approval_id}).mappings().first()
        if not row:
            return {"error": f"Approval ID {approval_id} not found."}, 404

        current_status = (row.get("status") or "").lower()
        if current_status != "pending":
            return {"error": f"Approval ID {approval_id} is already {current_status}."}, 400

        # --- Handle approval / rejection ---
        if status.lower() == "approved":
            try:
                self.apply_diff(row)  # ✅ Apply proposed changes to master table
                upd = text(f"""
                    UPDATE {secrets.SCHEMA}.approval_queue
                    SET status = 'approved',
                        remarks = :remarks,
                        updated_at = NOW()
                    WHERE id = :id
                """)
                self.c.execute(upd, {"id": approval_id, "remarks": remarks})
                self.c.commit()

                return {
                    "status": "approved",
                    "approvalId": approval_id,
                    "msg": f"Approval ID {approval_id} approved successfully.",
                    "entityType": row["entity_type"],
                    "entityId": row["entity_id"]
                }, 200

            except Exception as e:
                self.c.rollback()
                print(f"❌ Failed to apply diff for approval {approval_id}: {e}")
                return {"error": f"Error while applying approval: {str(e)}"}, 500

        elif status.lower() == "rejected":
            upd = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET status = 'rejected',
                    remarks = :remarks,
                    updated_at = NOW()
                WHERE id = :id
            """)
            self.c.execute(upd, {"id": approval_id, "remarks": remarks})
            self.c.commit()

            return {
                "status": "rejected",
                "approvalId": approval_id,
                "msg": f"Approval ID {approval_id} rejected.",
                "entityType": row["entity_type"],
                "entityId": row["entity_id"]
            }, 200

        else:
            return {"error": "Invalid status — must be 'approved' or 'rejected'."}, 400

    def process_group(self, approval_group_id: str, status: str, remarks: str = None):
        """
        Process all pending approvals in a group (e.g., contract_21041) together.
        Approves or rejects all sub-approvals belonging to that entity.
        """

        # --- Split group into entity_type and entity_id ---
        try:
            entity_type, entity_id = approval_group_id.split("_", 1)
        except ValueError:
            return {"error": "Invalid approvalGroupId format. Expected format: entitytype_entityid"}, 400

        # --- Fetch all pending approvals for this group ---
        q = text(f"""
            SELECT id, entity_type, entity_id, status
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :etype
            AND entity_id = :eid::int
            AND status = 'pending'
            ORDER BY created_at
        """)
        rows = self.c.execute(q, {"etype": entity_type, "eid": entity_id}).mappings().all()

        if not rows:
            return {"error": f"No pending approvals found for group {approval_group_id}."}, 404

        processed = []
        failed = []

        # --- Iterate through each approval in the group ---
        for r in rows:
            try:
                res, code = self.process_single(
                    approval_id=r["id"],
                    status=status,
                    remarks=remarks
                )
                if code == 200:
                    processed.append(r["id"])
                else:
                    failed.append({"id": r["id"], "error": res.get("error")})
            except Exception as e:
                failed.append({"id": r["id"], "error": str(e)})

        # --- Commit once at the end ---
        self.c.commit()

        success_count = len(processed)
        fail_count = len(failed)
        total = len(rows)

        # --- Build response ---
        result = {
            "approvalGroupId": approval_group_id,
            "entityType": entity_type,
            "entityId": int(entity_id),
            "status": status.lower(),
            "processedCount": success_count,
            "failedCount": fail_count,
            "total": total,
            "processedIds": processed,
            "failedIds": failed,
            "msg": (
                f"✅ {success_count}/{total} approvals in group {approval_group_id} "
                f"{'approved' if status.lower() == 'approved' else 'rejected'} successfully."
            ),
        }

        return result, 200

    def lists(self, params, limit: int = 10, offset: int = 0, search: str = "") -> Dict[str, Any]:
        """
        Returns grouped approvals with consistent `original`/`updated` structure,
        vendor names, and pagination + filters. Each group includes root-level
        `entityType` and `actionType` so the UI can show different UIs.
        """
        where = ["1 = 1"]
        sort_by = params.get("sort_by")
        sort_order = params.get("sort_order")
        entity_type = params.get("entity_type")
        status = params.get("status")
        vendor_id = params.get("vendor_id")
        freight_method = params.get("freight_method")
        dc_city = params.get("dc_city")
        group_mode = True

        if (sort_by and not sort_order) or (sort_order and not sort_by):
            raise ValueError("Both sort_by and sort_order must be provided together")
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}" if sort_by and sort_order else "created_at DESC"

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
                requester_id, approver_id, diff_json, payload_json, current_data_json, approval_group_id
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        count_q = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.approval_queue WHERE {where_sql}")
        total = self.c.execute(count_q, params).scalar() or 0
        rows = self.c.execute(q, params).mappings().all()

        vendor_cache = {}
        grouped = {}

        for r in rows:
            e_type = r["entity_type"]
            e_id = r["entity_id"]
            diff_data = r["diff_json"] or {}
            payload_data = r["payload_json"] or {}
            current_data = r["current_data_json"] or {}
            vendor_id_val = payload_data.get("vendor_id") or current_data.get("vendor_id")
            approval_group_id = r["approval_group_id"]

            vendor_name = None
            if vendor_id_val:
                if vendor_id_val not in vendor_cache:
                    vendor_row = self.c.execute(
                        text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                        {"vid": vendor_id_val}
                    ).mappings().first()
                    vendor_cache[vendor_id_val] = vendor_row["sup_name"] if vendor_row else None
                vendor_name = vendor_cache[vendor_id_val]

            # Build original / updated in camelCase
            original = {}
            updated = {}

            if r["action_type"] == "create":
                # For create: no original, updated = full payload
                updated = {snake_to_camel_case(k): v for k, v in (payload_data.items())}
                original = {}
            elif r["action_type"] == "update":
                # For update: use diff_json for field-level old/new values
                for key, val in diff_data.items():
                    original[snake_to_camel_case(key)] = val.get("old")
                    updated[snake_to_camel_case(key)] = val.get("new")
                # Ensure any payload keys not in diff are also shown in updated (if present)
                for k, v in payload_data.items():
                    ck = snake_to_camel_case(k)
                    if ck not in updated:
                        updated[ck] = v
            else:
                updated = {snake_to_camel_case(k): v for k, v in (payload_data.items())}
                original = {snake_to_camel_case(k): v for k, v in (current_data.items())}

            sub_record = {
                "approvalId": r["approval_id"],
                "entityType": e_type,
                "entityId": e_id,
                "actionType": r["action_type"],
                "status": r["status"],
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
                "original": original,
                "updated": updated
            }

            group_key = (e_type, e_id)

            if group_key not in grouped:
                grouped[group_key] = {
                    "approvalGroupId": approval_group_id,
                    "entityType": e_type,
                    "entityId": e_id,
                    "vendorId": vendor_id_val,
                    "vendorName": vendor_name,
                    "contractName": payload_data.get("contract_name") or current_data.get("contract_name"),
                    "freightMethod": payload_data.get("freight_method") or current_data.get("freight_method"),
                    "dcCity": payload_data.get("dc_city") or current_data.get("dc_city"),
                    "records": [],
                    "_action_types": set()
                }

            grouped[group_key]["records"].append(sub_record)
            grouped[group_key]["_action_types"].add(r["action_type"])

        approval_list = []
        for g in grouped.values():
            action_types = g.pop("_action_types", set())
            if not action_types:
                root_action = None
            elif len(action_types) == 1:
                root_action = next(iter(action_types))
            else:
                # multiple action types — give array so UI can decide
                root_action = sorted(list(action_types))
            g["actionType"] = root_action
            # add recordCount to help UI quickly show counts
            g["recordCount"] = len(g["records"])
            approval_list.append(g)

        result = {
            "approvalList": approval_list,
            "count": int(total)
        }
        return result, "success", 200

        
    # def lists(self, params, limit: int = 10, offset: int = 0, search: str = "") -> Dict[str, Any]:
    #     """
    #     Returns grouped approvals.
    #     Each entity_id (e.g. contract_id) will include its multiple field-level changes.
    #     """
    #     where = ["1 = 1"]
    #     sort_by = params.get("sort_by")
    #     sort_order = params.get("sort_order")
    #     entity_type = params.get("entity_type")
    #     status = params.get("status")
    #     vendor_id = params.get("vendor_id")
    #     freight_method = params.get("freight_method")
    #     dc_city = params.get("dc_city")
    #     group_mode = params.get("group_mode", True)  # default: group by entity_id

    #     # --- Sorting ---
    #     if (sort_by and not sort_order) or (sort_order and not sort_by):
    #         raise ValueError("Both sort_by and sort_order must be provided together")

    #     if sort_by and sort_order:
    #         order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
    #     else:
    #         order_sql = "created_at DESC"

    #     # --- Filters ---
    #     if entity_type:
    #         where.append("entity_type = :entity_type")
    #         params["entity_type"] = entity_type
    #     if status:
    #         where.append("status = :status")
    #         params["status"] = status
    #     if vendor_id:
    #         where.append("(payload_json->>'vendor_id')::int = :vendor_id")
    #         params["vendor_id"] = int(vendor_id)
    #     if freight_method:
    #         where.append("LOWER(payload_json->>'freight_method') = LOWER(:freight_method)")
    #         params["freight_method"] = freight_method
    #     if dc_city:
    #         where.append("LOWER(payload_json->>'dc_city') = LOWER(:dc_city)")
    #         params["dc_city"] = dc_city
    #     if search:
    #         where.append("(payload_json->>'contract_name') ILIKE :search")
    #         params["search"] = f"%{search}%"

    #     where_sql = " AND ".join(where)

    #     # Pagination
    #     if int(offset) > 0:
    #         offset = (int(offset) - 1) * limit
    #     params.update({"limit": limit, "offset": offset})

    #     # --- Fetch rows ---
    #     q = text(f"""
    #         SELECT id AS approval_id, entity_type, entity_id, action_type, status,
    #             created_at::varchar, updated_at::varchar, requester_id, approver_id,
    #             diff_json, payload_json, current_data_json
    #         FROM {secrets.SCHEMA}.approval_queue
    #         WHERE {where_sql}
    #         ORDER BY {order_sql}
    #         LIMIT :limit OFFSET :offset
    #     """)
    #     c = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.approval_queue WHERE {where_sql}")
    #     total = self.c.execute(c, params).scalar() or 0

    #     rows = self.c.execute(q, params).mappings().all()
    #     if not rows:
    #         return {"approvalList": [], "count": 0}, "success", 200

    #     vendor_cache = {}
    #     grouped = {}

    #     for r in rows:
    #         entity_type = r["entity_type"]
    #         entity_id = r["entity_id"]
    #         diff_data = r["diff_json"] or {}
    #         payload_data = r["payload_json"] or {}
    #         current_data = r["current_data_json"] or {}
    #         vendor_id_val = payload_data.get("vendor_id") or current_data.get("vendor_id")
    #         vendor_name = None

    #         if vendor_id_val:
    #             if vendor_id_val not in vendor_cache:
    #                 vendor_row = self.c.execute(
    #                     text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
    #                     {"vid": vendor_id_val}
    #                 ).mappings().first()
    #                 vendor_cache[vendor_id_val] = vendor_row["sup_name"] if vendor_row else None
    #             vendor_name = vendor_cache[vendor_id_val]

    #         sub = {
    #             "approvalId": r["approval_id"],
    #             "actionType": r["action_type"],
    #             "status": r["status"],
    #             "createdAt": r["created_at"],
    #             "updatedAt": r["updated_at"],
    #             "remarks": (r.get("remarks") if "remarks" in r else None),
    #             "changes": [
    #                 {
    #                     "field": snake_to_camel_case(k),
    #                     "previousValue": v.get("old"),
    #                     "updatedValue": v.get("new")
    #                 } for k, v in diff_data.items()
    #             ]
    #         }

    #         # Group by entity_id
    #         if group_mode:
    #             key = (entity_type, entity_id)
    #             if key not in grouped:
    #                 grouped[key] = {
    #                     "entityType": entity_type,
    #                     "entityId": entity_id,
    #                     "vendorId": vendor_id_val,
    #                     "vendorName": vendor_name,
    #                     "records": [],
    #                     "contractName": payload_data.get("contract_name") or current_data.get("contract_name"),
    #                     "freightMethod": payload_data.get("freight_method") or current_data.get("freight_method"),
    #                     "dcCity": payload_data.get("dc_city") or current_data.get("dc_city"),
    #                 }
    #             grouped[key]["records"].append(sub)
    #         else:
    #             grouped[(entity_type, entity_id, r["approval_id"])] = sub

    #     if group_mode:
    #         approval_list = list(grouped.values())
    #     else:
    #         approval_list = list(grouped.values())

    #     return {"approvalList": approval_list, "count": int(total)}, "success", 200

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
