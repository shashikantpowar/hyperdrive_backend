
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from utils.helper import (
    snake_to_camel_case,
    camel_to_snake_case,
    push_file_from_a_to_b,
    pre_signed_post,
    get_content_type_from_s3,
    invoke_docuverse_api,
)
from app_config.secrets import secrets
import json

class RateNotFound(Exception):
    pass




class RateNotFound(Exception):
    pass

class RateService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        """
        Expected payload:
        {
            "contract_id": 20001,
            "vehicle_type_primary": "TATA ACE GOLD",
            "vehicle_type_alternate": "EICHER 14FT",
            "pri_fleet_id": 1001,
            "payload_capacity_min": 5.0,
            "payload_capacity_max": 10.0,
            "trip_rate": 12500.50,
            "trip_rate_route_id": 40006,
            "per_km_rate": 95.5,
            "min_guarantee_km": 1500,
            "mg_amount": 10000,
            "waiting_charge_per_hour": 250.0,
            "effective_from": "2025-10-20",
            "effective_to": "2025-12-31",
            "s3_file_name": "rate_doc_2025.pdf"
        }
        """

        payload["updated_by"] = str(self.owner_user_id)
        s3_file_name = payload.get("s3_file_name")

        if not s3_file_name:
            raise Exception("Missing required document (s3_file_name). Please upload before creating rate.")

        source_bucket = secrets.HYPERDRIVE_BUCKET
        source_key = f"hyperdrive_uat/master/{s3_file_name}"
        content_type = get_content_type_from_s3(source_bucket, source_key)
        print("🧾 Content type detected:", content_type)

        dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
        try:
            push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
            print("✅ File moved to destination bucket successfully.")
        except Exception as e:
            print(f"🚨 File push failed: {e}")
            self.c.rollback()
            raise Exception("Upload to destination bucket failed; aborting rate creation.")

        payload_res = invoke_docuverse_api(s3_file_name)
        print("🐍 File: rate/service.py | create ~ payload_res", payload_res)

        if payload_res.get("statusCode") == 200:
            doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
            print(f"📄 Received doc_id from Docuverse: {doc_id}")
        else:
            print("⚠️ Docuverse upload failed, proceeding without doc_id.")
            doc_id = None

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.rate_mast
                (contract_id, payload_capacity_min, payload_capacity_max,
                 trip_rate, trip_rate_route_id, per_km_rate,
                 min_guarantee_km, mg_amount, waiting_charge_per_hour,
                 effective_from, effective_to,
                 pri_fleet_id, updated_by, doc_id, name)
            VALUES
                (:contract_id, :payload_capacity_min, :payload_capacity_max,
                 :trip_rate, :trip_rate_route_id, :per_km_rate,
                 :min_guarantee_km, :mg_amount, :waiting_charge_per_hour,
                 :effective_from, :effective_to,
                 :pri_fleet_id, :updated_by, :doc_id, :name)
            RETURNING name, rate_id, contract_id, trip_rate::float, per_km_rate::float, mg_amount,
                      waiting_charge_per_hour::float, pri_fleet_id,
                      effective_from::varchar, effective_to::varchar,
                      doc_id, created_at::varchar, updated_at::varchar, name
        """)

        params = {
            "name": payload.get("name"),
            "contract_id": payload.get("contract_id"),
            "payload_capacity_min": payload.get("payload_capacity_min"),
            "payload_capacity_max": payload.get("payload_capacity_max"),
            "trip_rate": payload.get("trip_rate"),
            "trip_rate_route_id": payload.get("trip_rate_route_id"),
            "per_km_rate": payload.get("per_km_rate"),
            "min_guarantee_km": payload.get("min_guarantee_km"),
            "mg_amount": payload.get("mg_amount"),
            "waiting_charge_per_hour": payload.get("waiting_charge_per_hour"),
            "effective_from": payload.get("effective_from"),
            "effective_to": payload.get("effective_to"),
            "pri_fleet_id": payload.get("pri_fleet_id"),
            "updated_by": payload["updated_by"],
            "doc_id": doc_id,
        }

        try:
            row = self.c.execute(sql, params).mappings().first()
            if not row:
                raise RateNotFound("Failed to create rate entry.")
            self.c.commit()

            rate_result = {snake_to_camel_case(k): v for k, v in row.items()}
            print(f"✅ Successfully created Rate ID: {rate_result['rateId']}")
            return rate_result, 200

        except IntegrityError as e:
            self.c.rollback()
            err_msg = str(e.orig)
            print(f"❌ IntegrityError: {err_msg}")

            if "uniq_contract_fleet_payload" in err_msg:
                conflict_q = text(f"""
                    SELECT rate_id, contract_id, pri_fleet_id, payload_capacity_min,
                           trip_rate, per_km_rate, mg_amount,
                           effective_from::varchar, effective_to::varchar, created_at::varchar
                    FROM {secrets.SCHEMA}.rate_mast
                    WHERE contract_id = :contract_id
                      AND pri_fleet_id = :pri_fleet_id
                      AND payload_capacity_min = :payload_capacity_min
                    LIMIT 1
                """)
                existing = self.c.execute(conflict_q, {
                    "contract_id": payload.get("contract_id"),
                    "pri_fleet_id": payload.get("pri_fleet_id"),
                    "payload_capacity_min": payload.get("payload_capacity_min"),
                }).mappings().first()

                if existing:
                    existing_rate = {snake_to_camel_case(k): v for k, v in existing.items()}
                    print("⚠️ Duplicate rate detected; returning existing record.")
                    return existing_rate, 409

                raise Exception("Duplicate rate exists with same contract, fleet, and payload capacity.")

            else:
                raise Exception(f"Database integrity violation: {err_msg}")

        except Exception as e:
            self.c.rollback()
            print(f"🚨 Error during rate creation: {e}")
            raise e
       

    def update(self, payload):
        rate_id = payload.get("rate_id")
        if not rate_id:
            raise Exception("rate_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)
        excluded = {"rate_id", "created_at", "s3_file_name"}
        update_fields = [f"{k} = :{k}" for k in payload.keys() if k not in excluded]

        if not update_fields and not payload.get("s3_file_name"):
            raise Exception("No fields provided for update.")

        try:
            if update_fields:
                sql = text(f"""
                    UPDATE {secrets.SCHEMA}.rate_mast
                    SET {', '.join(update_fields)}, updated_at = NOW()
                    WHERE rate_id = :rate_id
                    RETURNING rate_id, contract_id, vehicle_type_primary, vehicle_type_alternate,
                            trip_rate::float, per_km_rate::float, mg_amount::float, waiting_charge_per_hour::float,
                            pri_fleet_id, doc_id, updated_at::varchar
                """)
                row = self.c.execute(sql, payload).mappings().first()
                if not row:
                    raise RateNotFound(f"Rate ID {rate_id} not found.")
                self.c.commit()
                rate = {snake_to_camel_case(k): v for k, v in row.items()}
            else:
                rate = {"rateId": rate_id}

            s3_file_name = payload.get("s3_file_name")
            if s3_file_name:
                print(f"📄 File received for rate update: {s3_file_name}")
                source_bucket = secrets.HYPERDRIVE_BUCKET
                source_key = f"hyperdrive_uat/master/{s3_file_name}"
                content_type = get_content_type_from_s3(source_bucket, source_key)
                dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})

                try:
                    push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
                    print("✅ File successfully pushed to destination bucket.")
                except Exception as e:
                    print(f"🚨 File push failed: {e}")
                    raise Exception("Upload to destination bucket failed; aborting rate update.")

                payload_res = invoke_docuverse_api(s3_file_name)
                print("🐍 File: rate/service.py | update | invoke_docuverse_api response:", payload_res)

                if payload_res.get("statusCode") == 200:
                    doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
                    upd_q = text(f"""
                        UPDATE {secrets.SCHEMA}.rate_mast
                        SET doc_id = :doc_id, updated_at = NOW()
                        WHERE rate_id = :rate_id
                    """)
                    self.c.execute(upd_q, {"doc_id": doc_id, "rate_id": rate_id})
                    self.c.commit()
                    rate["docId"] = doc_id
                else:
                    print("⚠️ Docuverse registration failed; doc_id not updated.")
                    rate["docId"] = None

            return rate, 200

        # ---- Handle unique constraint violation
        except IntegrityError as e:
            self.c.rollback()
            err_msg = str(e.orig)
            print(f"❌ IntegrityError during rate update: {err_msg}")

            if "uniq_contract_fleet_payload" in err_msg:
                conflict_q = text(f"""
                    SELECT rate_id, contract_id, pri_fleet_id, payload_capacity_min,
                        trip_rate, per_km_rate, mg_amount,
                        effective_from::varchar, effective_to::varchar, created_at::varchar
                    FROM {secrets.SCHEMA}.rate_mast
                    WHERE contract_id = :contract_id
                    AND pri_fleet_id = :pri_fleet_id
                    AND payload_capacity_min = :payload_capacity_min
                    LIMIT 1
                """)
                existing = self.c.execute(conflict_q, {
                    "contract_id": payload.get("contract_id"),
                    "pri_fleet_id": payload.get("pri_fleet_id"),
                    "payload_capacity_min": payload.get("payload_capacity_min"),
                }).mappings().first()

                if existing:
                    existing_rate = {snake_to_camel_case(k): v for k, v in existing.items()}
                    print("⚠️ Duplicate rate detected on update; returning existing record.")
                    return existing_rate, 409

                raise Exception("Duplicate rate exists with same contract, fleet, and payload capacity.")
            else:
                raise Exception(f"Database integrity violation: {err_msg}")

        except Exception as e:
            self.c.rollback()
            print("❌ Exception during rate update:", e)
            raise
    def list(self, params, limit=10, offset=1, search=""):
        where = ["1=1"]
        query_params = {}
        join_sql = ""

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

        where_sql = " AND ".join(where)

        sort_by = params.get("sort_by", "effective_from")
        sort_order = params.get("sort_order", "desc")
        order_sql = f"rm.{camel_to_snake_case(sort_by)} {sort_order}, rm.effective_to {sort_order}"

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})

        base_joins = f"""
            INNER JOIN {secrets.SCHEMA}.contract_mast cm 
                ON cm.contract_id = rm.contract_id
            LEFT JOIN {secrets.SCHEMA}.route_mast rt 
                ON rt.route_id = rm.trip_rate_route_id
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
                rm.created_at::varchar, rm.updated_at::varchar
                {", ms.supplier_name AS vendor_name" if vendor_id else ""}
            FROM {secrets.SCHEMA}.rate_mast rm
            {final_joins}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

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
