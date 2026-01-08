
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from utils.helper import (
    snake_to_camel_case,
    camel_to_snake_case,
    push_file_from_a_to_b,
    pre_signed_post,
    get_content_type_from_s3,
    invoke_docuverse_api,
    compute_diff_dict
)
from app_config.secrets import secrets
import json
from datetime import datetime, timezone, timedelta
from modules.approval.service import ApprovalService
class RateNotFound(Exception):
    pass

class RateService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        s3_file_name = payload.get("s3_file_name")

        if not s3_file_name:
            raise Exception("Missing required document (s3_file_name). Please upload before creating rate.")

        eff_from = datetime.strptime(payload["effective_from"], "%Y-%m-%d").date()
        eff_to = datetime.strptime(payload["effective_to"], "%Y-%m-%d").date()
        if eff_to < eff_from:
            return {"error": "Invalid date range: effective_to cannot be earlier than effective_from"}, 400

        contract_id = payload.get("contract_id")
        pri_fleet_id = payload.get("pri_fleet_id")
        cap_min = payload.get("payload_capacity_min")
        cap_max = payload.get("payload_capacity_max")
        trip_rate_route_id = payload.get("trip_rate_route_id", None)
        where_cond = ["1 = 1"]
        # --- Contract validation (only if contract_id is provided) ---
        if contract_id:
            contract_sql = text(f"""
                SELECT effective_from, effective_to 
                FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_id = :contract_id
            """)
            contract = self.c.execute(contract_sql, {"contract_id": contract_id}).mappings().first()
            if not contract:
                return {"error": "Invalid contract_id"}, 404

            c_from, c_to = contract["effective_from"], contract["effective_to"]
            if eff_from < c_from or eff_to > c_to:
                return {"error": "Rate effective range must fall within the contract's effective range"}, 400
        if pri_fleet_id:
            where_cond.append(f"""pri_fleet_id = :pri_fleet_id""")
        if trip_rate_route_id:
            where_cond.append(f"""trip_rate_route_id = :trip_rate_route_id""")
        # else:
        #     where_cond = "1=1"
        

        where_sql = " AND ".join(where_cond)            
        overlap_sql = text(f"""
            SELECT rate_id
            FROM {secrets.SCHEMA}.rate_mast
            WHERE {where_sql}
            AND contract_id = :contract_id
            AND (
                (:cap_min BETWEEN payload_capacity_min AND payload_capacity_max)
                OR (:cap_max BETWEEN payload_capacity_min AND payload_capacity_max)
                OR (payload_capacity_min BETWEEN :cap_min AND :cap_max)
                OR (payload_capacity_max BETWEEN :cap_min AND :cap_max)
            )
            AND (
                    (:eff_from BETWEEN effective_from AND effective_to)
                    OR (:eff_to BETWEEN effective_from AND effective_to)
                    OR (effective_from BETWEEN :eff_from AND :eff_to)
                    OR (effective_to BETWEEN :eff_from AND :eff_to)
                )
        """)
        overlap = self.c.execute(overlap_sql, {
            "contract_id": contract_id,
            "pri_fleet_id": pri_fleet_id,
            "eff_from": eff_from,
            "eff_to": eff_to,
            "cap_min": cap_min,
            "cap_max": cap_max,
            "trip_rate_route_id": trip_rate_route_id
        }).mappings().first()
        if overlap:
            return {"error": "Overlapping active rate already exists"}, 409
        if contract_id and pri_fleet_id:
            duplicate_sql = text(f"""
                SELECT rate_id
                FROM {secrets.SCHEMA}.rate_mast
                WHERE contract_id = :contract_id
                AND pri_fleet_id = :pri_fleet_id
                AND payload_capacity_min = :cap_min
                AND payload_capacity_max = :cap_max
                AND effective_from = :eff_from
                AND effective_to = :eff_to
                AND is_active = TRUE
            """)
            duplicate = self.c.execute(duplicate_sql, {
                "contract_id": contract_id,
                "pri_fleet_id": pri_fleet_id,
                "cap_min": cap_min,
                "cap_max": cap_max,
                "eff_from": eff_from,
                "eff_to": eff_to
            }).mappings().first()
        else:
            duplicate = None

        if duplicate:
            payload["is_active"] = False
        else:
            current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
            payload["is_active"] = eff_from <= current_date <= eff_to

        source_bucket = secrets.HYPERDRIVE_BUCKET
        source_key = f"{secrets.HYPERDRIVE_FOLDER}/master/{s3_file_name}"
        content_type = get_content_type_from_s3(source_bucket, source_key)
        dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
        push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
        cname_row = self.c.execute(
            text(f"""SELECT ms.sup_name FROM {secrets.SCHEMA}.contract_mast cm
                    INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms ON cm.vendor_id = ms.supplier
                    WHERE cm.contract_id = :cid"""),
            {"cid": contract_id}
        ).mappings().first()
        custom_tags = ["Rate Master"]
        if cname_row:
            custom_tags.append(cname_row["sup_name"])
        
        payload_res = invoke_docuverse_api(s3_file_name, "Supply Chain", "Hyperdrive", tags=custom_tags,owner_id=int(self.owner_user_id))
        doc_id = None
        if payload_res.get("statusCode") == 200:
            doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
        payload["doc_id"] = doc_id
        payload["created_by"] = self.owner_user_id
        columns = [
            "contract_id", "pri_fleet_id",
            "payload_capacity_min", "payload_capacity_max",
            "trip_rate", "trip_rate_route_id", "per_km_rate",
            "min_guarantee_km", "mg_amount", "waiting_charge_per_hour",
            "effective_from", "effective_to", "is_active",
            "updated_by", "doc_id", "name", "created_by"
        ]

        insertable_cols = [c for c in columns if c in payload and payload[c] is not None]
        col_list = ", ".join(insertable_cols)
        val_list = ", ".join([f":{c}" for c in insertable_cols])

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.rate_mast (
                {col_list}, created_at, updated_at
            ) VALUES (
                {val_list}, timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW())
            )
            RETURNING rate_id, contract_id, pri_fleet_id, is_active,
                    effective_from::varchar, effective_to::varchar, created_at::varchar
        """)

        # --- Execute safely ---
        try:
            row = self.c.execute(sql, payload).mappings().first()
            self.c.commit()

            new_id = row["rate_id"]
            payload["doc_id"] = doc_id

            # --- Trigger approval ---
            approval_svc = ApprovalService(self.c, self.owner_user_id)
            approval_svc.raise_approval(
                entity_type="rate",
                entity_id=new_id,
                action_type="create",
                payload_json=payload,
                approver_id=None
            )
            return {snake_to_camel_case(k): v for k, v in row.items()}, 200
        except IntegrityError as e:
            self.c.rollback()
            if "uniq_contract_fleet_active" in str(e.orig):
                return {"error": "Active rate already exists for this fleet and contract"}, 409
            if "uniq_rate_name" in str(e.orig):
                return {"error": f"Rate name '{payload.get('name')}' already exists."}, 409
            raise 
    
    
    # def update(self, payload):
    #     rate_id = payload.get("rate_id")
    #     if not rate_id:
    #         raise Exception("rate_id is required for update.")

    #     payload["updated_by"] = str(self.owner_user_id)

    #     existing_sql = text(f"""
    #         SELECT contract_id, pri_fleet_id, payload_capacity_min, payload_capacity_max,
    #             effective_from, effective_to, is_active
    #         FROM {secrets.SCHEMA}.rate_mast
    #         WHERE rate_id = :rate_id
    #     """)
    #     existing = self.c.execute(existing_sql, {"rate_id": rate_id}).mappings().first()
    #     if not existing:
    #         raise RateNotFound(f"Rate ID {rate_id} not found.")

    #     contract_id = payload.get("contract_id") if payload.get("contract_id") else existing["contract_id"]
    #     pri_fleet_id = existing["pri_fleet_id"]
    #     cap_min = payload.get("payload_capacity_min", existing["payload_capacity_min"])
    #     cap_max = payload.get("payload_capacity_max", existing["payload_capacity_max"])
    #     eff_from = datetime.strptime(payload.get("effective_from", str(existing["effective_from"])), "%Y-%m-%d").date()
    #     eff_to = datetime.strptime(payload.get("effective_to", str(existing["effective_to"])), "%Y-%m-%d").date()

    #     contract_sql = text(f"""
    #         SELECT effective_from, effective_to 
    #         FROM {secrets.SCHEMA}.contract_mast 
    #         WHERE contract_id = :cid
    #     """)
    #     contract = self.c.execute(contract_sql, {"cid": contract_id}).mappings().first()
    #     if not contract:
    #         return {"error": "Invalid contract for rate"}, 404

    #     if eff_from < contract["effective_from"] or eff_to > contract["effective_to"]:
    #         return {"error": "Updated rate period must fall within the parent contract's effective range"}, 400

    #     overlap_sql = text(f"""
    #         SELECT rate_id 
    #         FROM {secrets.SCHEMA}.rate_mast
    #         WHERE contract_id = :contract_id
    #         AND pri_fleet_id = :pri_fleet_id
    #         AND rate_id <> :rate_id
    #         AND is_active = TRUE
    #         AND (
    #                 (:eff_from BETWEEN effective_from AND effective_to)
    #                 OR (:eff_to BETWEEN effective_from AND effective_to)
    #                 OR (effective_from BETWEEN :eff_from AND :eff_to)
    #                 OR (effective_to BETWEEN :eff_from AND :eff_to)
    #             )
    #     """)
    #     overlap = self.c.execute(overlap_sql, {
    #         "contract_id": contract_id,
    #         "pri_fleet_id": pri_fleet_id,
    #         "eff_from": eff_from,
    #         "eff_to": eff_to,
    #         "rate_id": rate_id
    #     }).mappings().first()
    #     if overlap:
    #         return {"error": "Another active rate overlaps this period for the same contract and fleet"}, 409

    #     dup_sql = text(f"""
    #         SELECT rate_id
    #         FROM {secrets.SCHEMA}.rate_mast
    #         WHERE contract_id = :contract_id
    #         AND pri_fleet_id = :pri_fleet_id
    #         AND payload_capacity_min = :cap_min
    #         AND payload_capacity_max = :cap_max
    #         AND effective_from = :eff_from
    #         AND effective_to = :eff_to
    #         AND is_active = TRUE
    #         AND rate_id <> :rate_id
    #     """)
    #     duplicate = self.c.execute(dup_sql, {
    #         "contract_id": contract_id,
    #         "pri_fleet_id": pri_fleet_id,
    #         "cap_min": cap_min,
    #         "cap_max": cap_max,
    #         "eff_from": eff_from,
    #         "eff_to": eff_to,
    #         "rate_id": rate_id
    #     }).mappings().first()

    #     if duplicate:
    #         payload["is_active"] = False
    #     else:
    #         current_date = datetime.now().date()
    #         payload["is_active"] = eff_from <= current_date <= eff_to

    #     update_cols = [f"{k} = :{k}" for k in payload.keys() if k not in ["rate_id", "s3_file_name"]]
    #     sql = text(f"""
    #         UPDATE {secrets.SCHEMA}.rate_mast
    #         SET {', '.join(update_cols)}, updated_at = timezone('Asia/Kolkata', NOW())
    #         WHERE rate_id = :rate_id
    #         RETURNING rate_id, contract_id, pri_fleet_id, is_active,
    #                 effective_from::varchar, effective_to::varchar, updated_at::varchar
    #     """)

    #     try:
    #         row = self.c.execute(sql, payload).mappings().first()
    #         self.c.commit()
    #         return {snake_to_camel_case(k): v for k, v in row.items()}, 200
    #     except IntegrityError as e:
    #         self.c.rollback()
    #         if "uniq_contract_fleet_active" in str(e.orig):
    #             return {"error": "Active rate already exists for this fleet and contract"}, 409
    #         raise

    
    def update(self, payload):
        rate_id = payload.get("rate_id")
        if not rate_id:
            raise Exception("rate_id is required for update.")

        DIRECT_UPDATE_FIELDS = {
            "rate_name",
        }
        payload["updated_by"] = str(self.owner_user_id)
        approver_id = payload.get("approver_id")

        existing_sql = text(f"""
            SELECT rate_id, contract_id, pri_fleet_id, payload_capacity_min::float, payload_capacity_max::float,
                   trip_rate::float, per_km_rate::float, min_guarantee_km, mg_amount, waiting_charge_per_hour::float,
                   effective_from::varchar, effective_to::varchar, is_active, name
            FROM {secrets.SCHEMA}.rate_mast
            WHERE rate_id = :rate_id
        """)
        existing = self.c.execute(existing_sql, {"rate_id": rate_id}).mappings().first()
        if not existing:
            raise RateNotFound(f"Rate ID {rate_id} not found.")
        existing_dict = dict(existing)

        contract_id = payload.get("contract_id") or existing_dict["contract_id"]
        pri_fleet_id = payload.get("pri_fleet_id") or existing_dict["pri_fleet_id"]
        cap_min = payload.get("payload_capacity_min", existing_dict["payload_capacity_min"])
        cap_max = payload.get("payload_capacity_max", existing_dict["payload_capacity_max"])
        eff_from = datetime.strptime(payload.get("effective_from", str(existing_dict["effective_from"])), "%Y-%m-%d").date()
        eff_to = datetime.strptime(payload.get("effective_to", str(existing_dict["effective_to"])), "%Y-%m-%d").date()

        contract_sql = text(f"""
            SELECT effective_from, effective_to
            FROM {secrets.SCHEMA}.contract_mast
            WHERE contract_id = :cid
        """)
        contract = self.c.execute(contract_sql, {"cid": contract_id}).mappings().first()
        if not contract:
            return {"error": "Invalid contract for rate."}, 404

        if eff_from < contract["effective_from"] or eff_to > contract["effective_to"]:
            return {"error": "Rate effective dates must lie within the contract period."}, 400

        # overlap_sql = text(f"""
        #     SELECT rate_id
        #     FROM {secrets.SCHEMA}.rate_mast
        #     WHERE contract_id = :contract_id
        #       AND pri_fleet_id = :pri_fleet_id
        #       AND rate_id <> :rate_id
        #       AND is_active = TRUE
        #       AND ((effective_from, effective_to) OVERLAPS (:eff_from, :eff_to))
        # """)
        overlap_sql = text(f"""
            SELECT rate_id
            FROM {secrets.SCHEMA}.rate_mast
            WHERE contract_id = :contract_id
            AND pri_fleet_id = :pri_fleet_id
            AND rate_id <> :rate_id
            AND is_active = TRUE
            AND (
                    -- payload capacity overlap
                    (:cap_min BETWEEN payload_capacity_min AND payload_capacity_max)
                    OR (:cap_max BETWEEN payload_capacity_min AND payload_capacity_max)
                    OR (payload_capacity_min BETWEEN :cap_min AND :cap_max)
                    OR (payload_capacity_max BETWEEN :cap_min AND :cap_max)
                )
            AND (
                    -- effective date overlap
                    (:eff_from BETWEEN effective_from AND effective_to)
                    OR (:eff_to BETWEEN effective_from AND effective_to)
                    OR (effective_from BETWEEN :eff_from AND :eff_to)
                    OR (effective_to BETWEEN :eff_from AND :eff_to)
                )
        """)

        overlap = self.c.execute(overlap_sql, {
            "contract_id": contract_id,
            "pri_fleet_id": pri_fleet_id,
            "eff_from": eff_from,
            "eff_to": eff_to,
            "rate_id": rate_id,
            "cap_min": cap_min,
            "cap_max": cap_max
        }).mappings().first()
        if overlap:
            return {"error": "Another active rate overlaps this period for the same contract and fleet."}, 409

        # --- Step 4: Duplicate check
        dup_sql = text(f"""
            SELECT rate_id
            FROM {secrets.SCHEMA}.rate_mast
            WHERE contract_id = :contract_id
              AND pri_fleet_id = :pri_fleet_id
              AND payload_capacity_min = :cap_min
              AND payload_capacity_max = :cap_max
              AND effective_from = :eff_from
              AND effective_to = :eff_to
              AND is_active = TRUE
              AND rate_id <> :rate_id
        """)
        duplicate = self.c.execute(dup_sql, {
            "contract_id": contract_id,
            "pri_fleet_id": pri_fleet_id,
            "cap_min": cap_min,
            "cap_max": cap_max,
            "eff_from": eff_from,
            "eff_to": eff_to,
            "rate_id": rate_id,
        }).mappings().first()

        current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        payload["is_active"] = not duplicate and (eff_from <= current_date <= eff_to)

        diff_dict = compute_diff_dict(existing_dict, payload)
        if not diff_dict:
            print("⚠️ No differences detected, skipping approval creation.")
            return {"message": "No changes detected."}, 200

        allowed_update_keys = DIRECT_UPDATE_FIELDS & payload.keys()
        set_cols = ", ".join(f"{k} = :{k}" for k in allowed_update_keys)
        remaining_update = None
        if set_cols:
            upd_sql = text(f"""
                UPDATE {secrets.SCHEMA}.rate_mast
                SET {set_cols}, updated_at = timezone('Asia/Kolkata', NOW()), updated_by = :updated_by
                WHERE rate_id = :rid
            """)
            params = {**payload, "updated_by": payload["updated_by"], "rid": rate_id}
            try:
                self.c.execute(upd_sql, params)
            except IntegrityError as e:
                self.c.rollback()
                error_text = str(e.orig)
                if "uniq_rate_name" in error_text or "uniq_rate_contract_name" in error_text:
                    return {
                        "error": f"Rate name '{payload.get('rate_name')}' already exists."
                    }, 409

                raise            
        remaining_update = payload.keys() - DIRECT_UPDATE_FIELDS
        self.c.commit()  
        if remaining_update:
            approval_svc = ApprovalService(self.c, self.owner_user_id)
            approval_svc.raise_approval(
                entity_type="rate",
                entity_id=rate_id,
                action_type="update",
                payload_json=payload,
                diff_json=diff_dict,
                approver_id=approver_id,
            )

            print(f"✅ Approval raised for rate ID {rate_id}, skipping immediate DB update.")
            return {"status": "pending", "rateId": rate_id, "diff": diff_dict}, 202
        return remaining_update, 200
    
    def list(self, params, limit=10, offset=1, search=""):

        where = ["rm.approval_status in ('approved','Approved') "]
        query_params = {}
        join_sql = ""
        dc_city_list = params.get("dc_city_list")
        
        if dc_city_list:
            where.append("dc_city IN :dc_city_list")
            query_params["dc_city_list"] = tuple(dc_city_list)

        if vendor_id := params.get("vendor_id"):
            join_sql += f"""
                INNER JOIN {secrets.SCHEMA}.fleet_mast fm 
                    ON fm.fleet_id = rm.pri_fleet_id
                INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms 
                    ON ms.supplier = fm.vendor_id
            """
            where.append("ms.supplier = :vendor_id")
            query_params["vendor_id"] = vendor_id


        if contract_id := params.get("contract_id"):
            where.append("rm.contract_id = :contract_id")
            query_params["contract_id"] = contract_id

        if freight_method := params.get("freight_method"):
            where.append("cm.freight_method = :freight_method")
            query_params["freight_method"] = freight_method

        if start := params.get("effective_from"):
            where.append("rm.effective_from >= :start")
            query_params["start"] = start

        if end := params.get("effective_to"):
            where.append("rm.effective_to <= :end")
            query_params["end"] = end

        if search:
            where.append("""
                (
                    cm.contract_name ILIKE :search OR
                    rt.route_name ILIKE :search OR
                    rm.name ILIKE :search
                )
            """)
            query_params["search"] = f"%{search}%"

        if "is_active" in params and params["is_active"] is not None:
            is_active = str(params["is_active"]).lower() in ("true")
            where.append("rm.is_active = :is_active")
            query_params["is_active"] = is_active

        if "rate_id" in params and params["rate_id"] is not None:
            rate_id = params["rate_id"]
            where.append("rm.rate_id = :rate_id")
            query_params["rate_id"] = rate_id

        where_sql = " AND ".join(where)

        sort_by = params.get("sort_by", "effective_from")
        sort_order = params.get("sort_order", "desc")
        order_sql = f"rm.{camel_to_snake_case(sort_by)} {sort_order}, rm.effective_to {sort_order}"

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})

        base_joins = f"""
            INNER JOIN {secrets.SCHEMA}.contract_mast cm 
                ON cm.contract_id = rm.contract_id
            INNER JOIN {secrets.MASTER_SCHEMA}.supplier s ON s.supplier = cm.vendor_id
            LEFT JOIN {secrets.SCHEMA}.route_mast rt 
                ON rt.route_id = rm.trip_rate_route_id
            LEFT JOIN {secrets.SCHEMA}.fleet_mast fm_primary
                ON fm_primary.fleet_id = rm.pri_fleet_id
            LEFT JOIN {secrets.SCHEMA}.fleet_mast fm_secondary
                ON fm_secondary.fleet_id = rm.sec_fleet_id                
        """

        final_joins = base_joins + join_sql

        q = text(f"""
            SELECT 
                rm.name, rm.rate_id, rm.contract_id, cm.contract_name, rt.route_name,
                rm.trip_rate::float, rm.trip_rate_route_id, rm.per_km_rate::float,
                rm.payload_capacity_min::float, rm.payload_capacity_max::float,
                rm.min_guarantee_km, rm.mg_amount, rm.waiting_charge_per_hour::float,
                rm.effective_from::varchar, rm.effective_to::varchar,
                rm.approver_id, rm.pri_fleet_id,
                rm.doc_id, cm.freight_method, cm.dc_city,
                CONCAT('{secrets.DOCUVERSE_DASHBOARD_URL}&docId=', rm.doc_id) AS docuverse_link,
                rm.created_at::varchar, rm.updated_at::varchar,
                fm_primary.vehicle_num AS primary_vehicle_num, rm.created_by,
                fm_secondary.vehicle_num AS secondary_vehicle_num,
                cm.vendor_id,
                s.sup_name,
                CASE 
                    WHEN EXISTS (
                        SELECT 1 
                        FROM {secrets.SCHEMA}.approval_queue aq
                        WHERE aq.entity_id = rm.rate_id 
                        AND LOWER(aq.status) = 'pending'
                    ) THEN 'pending'
                    ELSE COALESCE(rm.approval_status, 'Approved')
                END AS approval_status                             
                {", ms.supplier_name AS vendor_name" if vendor_id else ""}
            FROM {secrets.SCHEMA}.rate_mast rm
            {final_joins}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)
        print(q, "QQQ")
        c = text(f"""
            SELECT COUNT(*) 
            FROM {secrets.SCHEMA}.rate_mast rm
            {final_joins}
            WHERE {where_sql}
        """)

        total = self.c.execute(c, query_params).scalar() or 0

        rate_list = [
            {snake_to_camel_case(k): v for k, v in dict(row).items()}
            for row in self.c.execute(q, query_params).mappings().all()
        ]

        result = {"rateList": rate_list, "count": int(total)}
        return result, "success", 200
