import json
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from typing import Any, Dict, Optional

from app_config.secrets import secrets
from utils.helper import camel_to_snake_case, snake_to_camel_case
from typing import Any, Dict, Optional, List
from sqlalchemy.sql import text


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
            group_id_q = text(f"SELECT COALESCE(MAX(approval_group_id), 0) + 1 FROM {secrets.SCHEMA}.approval_queue")
            group_id = self.c.execute(group_id_q).scalar() or 1

        if (action_type or "").lower() == "create":
            current_data_json = {}
        else:
            current_data_json = self._get_current_data(entity_type, entity_id) or {}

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

        if status.lower() == "approved":
            try:
                self.apply_diff(row)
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
        # Format expected previously: "<entity_type>_<entity_id>"
        try:
            entity_type, entity_id = approval_group_id.split("_", 1)
        except ValueError:
            return {"error": "Invalid approvalGroupId format. Expected: entitytype_entityid"}, 400

        q = text(f"""
            SELECT id, entity_type, entity_id, status
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :etype
              AND entity_id   = :eid::int
              AND status = 'pending'
            ORDER BY created_at
        """)
        rows = self.c.execute(q, {"etype": entity_type, "eid": entity_id}).mappings().all()
        if not rows:
            return {"error": f"No pending approvals found for group {approval_group_id}."}, 404

        processed, failed = [], []
        for r in rows:
            try:
                res, code = self.process_single(r["id"], status=status, remarks=remarks)
                if code == 200:
                    processed.append(r["id"])
                else:
                    failed.append({"id": r["id"], "error": res.get("error")})
            except Exception as e:
                failed.append({"id": r["id"], "error": str(e)})

        self.c.commit()
        total, success_count, fail_count = len(rows), len(processed), len(failed)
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
            "msg": f"✅ {success_count}/{total} approvals in group {approval_group_id} "
                   f"{'approved' if status.lower() == 'approved' else 'rejected'} successfully.",
        }
        return result, 200


    def _get_vendor_name(self, vendor_id: int | None) -> str | None:
        if vendor_id is None:
            return None
        row = self.c.execute(
            text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
            {"vid": int(vendor_id)}
        ).mappings().first()
        return row["sup_name"] if row else None

    def _get_contract_name(self, contract_id: int | None) -> str | None:
        if contract_id is None:
            return None
        row = self.c.execute(
            text(f"SELECT contract_name FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
            {"cid": int(contract_id)}
        ).mappings().first()
        return row["contract_name"] if row else None

    def _get_current_data(self, entity_type: str, entity_id: int, *, enrich: bool = True) -> Dict[str, Any]:
        et = (entity_type or "").strip().lower()

        if et == "contract":
            q = text(f"""
                SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                       dc_city, effective_from, effective_to, is_active, doc_id,
                       approval_date, created_at, updated_at
                FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vrow = self.c.execute(
                    text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                    {"vid": snap["vendor_id"]}
                ).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        if et == "rate":
            q = text(f"""
                SELECT r.rate_id, r.contract_id, r.pri_fleet_id,
                       r.payload_capacity_min, r.payload_capacity_max,
                       r.trip_rate, r.per_km_rate, r.min_guarantee_km, r.mg_amount, r.waiting_charge_per_hour,
                       r.effective_from, r.effective_to, r.is_active, r.doc_id, r.name,
                       r.created_at, r.updated_at
                FROM {secrets.SCHEMA}.rate_mast r
                WHERE r.rate_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("contract_id"):
                cq = text(f"""
                    SELECT vendor_id, freight_method, dc_city,
                           effective_from AS contract_effective_from,
                           effective_to   AS contract_effective_to
                    FROM {secrets.SCHEMA}.contract_mast
                    WHERE contract_id = :cid
                """)
                crow = self.c.execute(cq, {"cid": snap["contract_id"]}).mappings().first()
                if crow:
                    snap.update({
                        "contract_vendor_id": crow["vendor_id"],
                        "freight_method": crow["freight_method"],
                        "dc_city": crow["dc_city"],
                        "contract_effective_from": crow["contract_effective_from"],
                        "contract_effective_to": crow["contract_effective_to"],
                    })
                    if crow.get("vendor_id"):
                        vrow = self.c.execute(
                            text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                            {"vid": crow["vendor_id"]}
                        ).mappings().first()
                        snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        if et == "route":
            q = text(f"""
                SELECT route_id, route_name, est_km, est_time, toll_cost, frequency,
                       effective_from, effective_to, is_active, source_loc, sink_dest,
                       created_at, updated_at
                FROM {secrets.SCHEMA}.route_mast
                WHERE route_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich:
                sq = text(f"""
                    SELECT loc, sequence_order, distance_prev, time_prev
                    FROM {secrets.SCHEMA}.store_sequence_mast
                    WHERE route_id = :rid
                    ORDER BY sequence_order ASC
                """)
                stops = [dict(s) for s in self.c.execute(sq, {"rid": entity_id}).mappings().all()]
                snap["stops"] = stops
            return snap

        if et == "fleet":
            q = text(f"""
                SELECT fleet_id, vehicle_num, vendor_id, vehicle_type,
                       payload_wt, payload_vol, length_ft, width_ft, height_ft, volume_cft,
                       km_type, gps_provider, gps_device_number, is_gps_enabled,
                       rc_doc_id, vehicle_category_description, maker_description, maker_model,
                       permit_number, permit_valid_upto, pucc_upto, insurance_upto, vehicle_category,
                       created_at, updated_at
                FROM {secrets.SCHEMA}.fleet_mast
                WHERE fleet_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vrow = self.c.execute(
                    text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                    {"vid": snap["vendor_id"]}
                ).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        return {}

    def lists(self, params: dict | None = None, limit: int = 10, offset: int = 0, search: str = ""):
        """
        Return each approval row in the exact 'previous good' shape:
        - Common: approvalId, entityType, entityId, actionType, status, createdAt, updatedAt
        - contract: contractId, contractName, freightMethod
        - rate:     rateId, contractId, freightMethod
        - route:    routeId, routeName
        - fleet:    fleetId, vehicleNum
        - original / updated per your earlier logic
        Removes any keys with None to avoid nulls in JSON.
        """
        params = params or {}
        where = ["1 = 1"]
        qparams: Dict[str, Any] = {}

        # -------- Filters (exactly as you asked) --------
        if params.get("entity_type") or params.get("entityType"):
            where.append("entity_type = :entity_type")
            qparams["entity_type"] = params.get("entity_type") or params.get("entityType")

        if params.get("status"):
            where.append("status = :status")
            qparams["status"] = params["status"]

        if params.get("vendor_id") not in (None, "", "null") or params.get("vendorId") not in (None, "", "null"):
            where.append("""
                COALESCE((payload_json->>'vendor_id')::int,
                        (current_data_json->>'vendor_id')::int) = :vendor_id
            """)
            qparams["vendor_id"] = int(params.get("vendor_id") or params.get("vendorId"))

        if params.get("freight_method") or params.get("freightMethod"):
            where.append("""
                LOWER(COALESCE(payload_json->>'freight_method', current_data_json->>'freight_method'))
                = LOWER(:freight_method)
            """)
            qparams["freight_method"] = params.get("freight_method") or params.get("freightMethod")

        if params.get("dc_city") or params.get("dcCity"):
            where.append("""
                LOWER(COALESCE(payload_json->>'dc_city', current_data_json->>'dc_city')) = LOWER(:dc_city)
            """)
            qparams["dc_city"] = params.get("dc_city") or params.get("dcCity")

        if search:
            where.append("""
                COALESCE(payload_json->>'contract_name', current_data_json->>'contract_name') ILIKE :search
            """)
            qparams["search"] = f"%{search}%"

        where_sql = " AND ".join(where)

        # -------- Sorting --------
        sort_by    = (params.get("sort_by") or params.get("sortBy") or "").strip()
        sort_order = (params.get("sort_order") or params.get("sortOrder") or "").strip().upper()
        if sort_order not in ("ASC", "DESC"):
            sort_order = "DESC"

        if sort_by == "createdAt":
            order_sql = f"created_at {sort_order}"
        elif sort_by == "updatedAt":
            order_sql = f"updated_at {sort_order}"
        elif sort_by == "contractName":
            order_sql = f"COALESCE(payload_json->>'contract_name', current_data_json->>'contract_name') {sort_order}"
        else:
            order_sql = "created_at DESC"

        # -------- Pagination --------
        # If the caller uses page / pageSize (as in your handler), compute SQL offset here if desired.
        # We accept explicit limit/offset as arguments, so just pass them through.
        qparams.update({"limit": limit, "offset": offset})

        # -------- Count --------
        count_q = text(f"""
            SELECT COUNT(*) FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
        """)
        total = int(self.c.execute(count_q, qparams).scalar() or 0)

        # -------- Page rows --------
        page_q = text(f"""
            SELECT id AS approval_id, entity_type, entity_id, action_type,
                status, created_at::varchar, updated_at::varchar,
                requester_id, approver_id, diff_json, payload_json, current_data_json
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)
        rows = self.c.execute(page_q, qparams).mappings().all()

        def _camelize_map(d: dict) -> dict:
            return {snake_to_camel_case(k): v for k, v in d.items()}

        def _prune_nones(obj):
            if isinstance(obj, dict):
                return {k: _prune_nones(v) for k, v in obj.items() if v is not None}
            if isinstance(obj, list):
                return [_prune_nones(v) for v in obj if v is not None]
            return obj

        approvals: List[Dict[str, Any]] = []

        for r in rows:
            et   = r["entity_type"]
            eid  = r["entity_id"]
            act  = (r["action_type"] or "").lower()
            cur  = r["current_data_json"] or {}
            pay  = r["payload_json"] or {}
            diff = r["diff_json"] or {}

            # ---------- Base record: ALWAYS include approvalId & core meta ----------
            record: Dict[str, Any] = {
                "approvalId": r["approval_id"],
                "entityType": et,
                "entityId":   eid,
                "actionType": r["action_type"],
                "status":     r["status"],
                "createdAt":  r["created_at"],
                "updatedAt":  r["updated_at"],
            }

            # ---------- Entity-specific projection (match your previous response) ----------
            if et == "contract":
                record["contractId"]   = eid
                record["contractName"] = pay.get("contract_name") or cur.get("contract_name")
                record["freightMethod"]= pay.get("freight_method") or cur.get("freight_method")

            elif et == "rate":
                record["rateId"]       = eid
                # ensure no null: prefer payload, then current
                cid = pay.get("contract_id") or cur.get("contract_id")
                if cid is not None:
                    record["contractId"] = cid
                # some schemas keep freight method at contract level; still attempt to surface if present
                fm = pay.get("freight_method") or cur.get("freight_method")
                if fm is not None:
                    record["freightMethod"] = fm

            elif et == "route":
                record["routeId"]   = eid
                rn = cur.get("route_name") or pay.get("route_name")
                if rn is not None:
                    record["routeName"] = rn

            elif et == "fleet":
                record["fleetId"] = eid
                vn = cur.get("vehicle_num") or pay.get("vehicle_num")
                if vn is not None:
                    record["vehicleNum"] = vn

            # ---------- original / updated exactly like your earlier code ----------
            original: Dict[str, Any] = {}
            updated:  Dict[str, Any] = {}

            if act == "create":
                original = {}
                updated  = _camelize_map(pay)  # all payload, camelCase
            elif act == "update":
                # only changed keys from diff_json (camelCase)
                for k, ch in diff.items():
                    ck = snake_to_camel_case(k)
                    original[ck] = ch.get("old")
                    updated[ck]  = ch.get("new")
            else:
                # rare/fallback case: compute minimal diffs between cur & pay
                keys = set(pay.keys()) | set(cur.keys())
                for k in keys:
                    if cur.get(k) != pay.get(k):
                        ck = snake_to_camel_case(k)
                        original[ck] = cur.get(k)
                        updated[ck]  = pay.get(k)

            record["original"] = _prune_nones(original)
            record["updated"]  = _prune_nones(updated)

            record = _prune_nones(record)

            approvals.append(record)

        return {"approvalList": approvals, "count": total}, "success", 200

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
    #         result={"approvalList": approvals}
    #     return approvals, "success", 200
    
    
    def _compute_diff(self, current: Dict[str, Any], proposed: Dict[str, Any]) -> Dict[str, Any]:
        diff = {}
        for key, new_val in proposed.items():
            old_val = current.get(key)
            if old_val != new_val:
                diff[key] = {"old": old_val, "new": new_val}
        return diff

    def _get_current_data(self, entity_type: str, entity_id: int, *, enrich: bool = True) -> Dict[str, Any]:
        et = (entity_type or "").strip().lower()

        if et == "contract":
            q = text(f"""
                SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                       dc_city, effective_from, effective_to, is_active, doc_id,
                       approval_date, created_at, updated_at
                FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                vrow = self.c.execute(vq, {"vid": snap["vendor_id"]}).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        elif et == "rate":
            q = text(f"""
                SELECT r.rate_id, r.contract_id, r.pri_fleet_id,
                       r.payload_capacity_min, r.payload_capacity_max,
                       r.trip_rate, r.per_km_rate, r.min_guarantee_km, r.mg_amount, r.waiting_charge_per_hour,
                       r.effective_from, r.effective_to, r.is_active, r.doc_id, r.name,
                       r.created_at, r.updated_at
                FROM {secrets.SCHEMA}.rate_mast r
                WHERE r.rate_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("contract_id"):
                cq = text(f"""
                    SELECT vendor_id, freight_method, dc_city,
                           effective_from AS contract_effective_from,
                           effective_to   AS contract_effective_to
                    FROM {secrets.SCHEMA}.contract_mast
                    WHERE contract_id = :cid
                """)
                crow = self.c.execute(cq, {"cid": snap["contract_id"]}).mappings().first()
                if crow:
                    snap.update({
                        "contract_vendor_id": crow["vendor_id"],
                        "freight_method": crow["freight_method"],
                        "dc_city": crow["dc_city"],
                        "contract_effective_from": crow["contract_effective_from"],
                        "contract_effective_to":   crow["contract_effective_to"],
                    })
                    if crow.get("vendor_id"):
                        vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                        vrow = self.c.execute(vq, {"vid": crow["vendor_id"]}).mappings().first()
                        snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        elif et == "route":
            q = text(f"""
                SELECT route_id, route_name, est_km, est_time, toll_cost, frequency,
                       effective_from, effective_to, is_active, source_loc, sink_dest,
                       created_at, updated_at
                FROM {secrets.SCHEMA}.route_mast
                WHERE route_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich:
                sq = text(f"""
                    SELECT loc, sequence_order, distance_prev, time_prev
                    FROM {secrets.SCHEMA}.store_sequence_mast
                    WHERE route_id = :rid
                    ORDER BY sequence_order ASC
                """)
                stops = [dict(s) for s in self.c.execute(sq, {"rid": entity_id}).mappings().all()]
                snap["stops"] = stops
            return snap

        elif et == "fleet":
            q = text(f"""
                SELECT fleet_id, vehicle_num, vendor_id, vehicle_type,
                       payload_wt, payload_vol, length_ft, width_ft, height_ft, volume_cft,
                       km_type, gps_provider, gps_device_number, is_gps_enabled,
                       rc_doc_id, vehicle_category_description, maker_description, maker_model,
                       permit_number, permit_valid_upto, pucc_upto, insurance_upto, vehicle_category,
                       created_at, updated_at
                FROM {secrets.SCHEMA}.fleet_mast
                WHERE fleet_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                vrow = self.c.execute(vq, {"vid": snap["vendor_id"]}).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        return {}

