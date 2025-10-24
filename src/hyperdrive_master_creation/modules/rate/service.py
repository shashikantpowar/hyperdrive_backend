from sqlalchemy import text
from utils.helper import snake_to_camel_case, camel_to_snake_case,  push_file_from_a_to_b, pre_signed_post, get_content_type_from_s3, invoke_docuverse_api
from app_config.secrets import secrets
import json


class RateNotFound(Exception):
    pass


class RateService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        """
        Create a new rate entry with file upload to destination bucket and Docuverse registration.

        Expected payload:
        {
            "contract_id": 20001,
            "vehicle_type_primary": "TATA ACE GOLD",
            "vehicle_type_alternate": "EICHER 14FT",
            "pri_fleet_id": 1001,
            "sec_fleet_id": 1002,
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

        doc_id = None
        if s3_file_name:
            source_bucket = secrets.HYPERDRIVE_BUCKET
            source_key = f"hyperdrive_uat/master/{s3_file_name}"
            content_type = get_content_type_from_s3(source_bucket, source_key)
            print("🧾 Content type detected:", content_type)

            dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
            try:
                upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
            except Exception as e:
                print(f"🚨 File push failed: {e}")
                self.c.rollback()
                raise Exception("Upload to destination bucket failed; aborting rate creation.")

            print("✅ File moved to destination bucket successfully.")

            payload_res = invoke_docuverse_api(s3_file_name)
            print("🐍 File: rate/service.py | create ~ payload_res", payload_res)

            if payload_res.get("statusCode") == 200:
                doc_id = payload_res.get("body").get("result").get("doc_id")[0]
                print(f"📄 Received doc_id from Docuverse: {doc_id}")
            else:
                print("⚠️ Docuverse upload failed, proceeding without doc_id.")
                doc_id = None

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.rate_mast
                (contract_id, vehicle_type_primary, vehicle_type_alternate,
                payload_capacity_min, payload_capacity_max,
                trip_rate, trip_rate_route_id, per_km_rate,
                min_guarantee_km, mg_amount, waiting_charge_per_hour,
                effective_from, effective_to,
                pri_fleet_id, sec_fleet_id, updated_by, doc_id)
            VALUES
                (:contract_id, :vehicle_type_primary, :vehicle_type_alternate,
                :payload_capacity_min, :payload_capacity_max,
                :trip_rate, :trip_rate_route_id, :per_km_rate,
                :min_guarantee_km, :mg_amount, :waiting_charge_per_hour,
                :effective_from, :effective_to,
                :pri_fleet_id, :sec_fleet_id, :updated_by, :doc_id)
            RETURNING rate_id, contract_id, vehicle_type_primary, vehicle_type_alternate,
                    pri_fleet_id, sec_fleet_id, trip_rate, per_km_rate, mg_amount,
                    waiting_charge_per_hour, effective_from::varchar, effective_to::varchar,
                    doc_id, created_at::varchar, updated_at::varchar
        """)

        params = {
            "contract_id": payload.get("contract_id"),
            "vehicle_type_primary": payload.get("vehicle_type_primary"),
            "vehicle_type_alternate": payload.get("vehicle_type_alternate"),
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
            "sec_fleet_id": payload.get("sec_fleet_id"),
            "updated_by": payload["updated_by"],
            "doc_id": doc_id
        }

        try:
            row = self.c.execute(sql, params).mappings().first()
            if not row:
                raise RateNotFound("Failed to create rate entry.")
            self.c.commit()

            rate_result = {snake_to_camel_case(k): v for k, v in row.items()}
            print(f"✅ Successfully created Rate ID: {rate_result['rateId']}")
            return rate_result, 200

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
                            trip_rate, per_km_rate, mg_amount, waiting_charge_per_hour,
                            pri_fleet_id, sec_fleet_id, doc_id, updated_at::varchar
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

                # Get file content type
                content_type = get_content_type_from_s3(source_bucket, source_key)
                print("🧾 Content type detected:", content_type)

                # Generate presigned POST for destination bucket
                dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})

                try:
                    upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
                    print("✅ File successfully pushed to destination bucket.")
                except Exception as e:
                    print(f"🚨 File push failed: {e}")
                    raise Exception("Upload to destination bucket failed; aborting rate update.")

                payload_res = invoke_docuverse_api(s3_file_name)
                print("🐍 File: rate/service.py | update | invoke_docuverse_api response:", payload_res)

                if payload_res.get("statusCode") == 200:
                    doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
                    print(f"📎 Received doc_id from Docuverse: {doc_id}")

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

        except Exception as e:
            self.c.rollback()
            print("❌ Exception during rate update:", e)
            raise

    def list(self, params, limit=10, offset=1, search=""):
        where = ["1=1"]
        query_params = {}

        if contract_id := params.get("contract_id"):
            where.append("contract_id = :contract_id")
            query_params["contract_id"] = contract_id

        if vehicle_type := params.get("vehicle_type"):
            where.append("vehicle_type_primary ILIKE :vehicle_type")
            query_params["vehicle_type"] = f"%{vehicle_type}%"

        if search:
            where.append("(vehicle_type_primary ILIKE :search OR vehicle_type_alternate ILIKE :search)")
            query_params["search"] = f"%{search}%"

        if start := params.get("effective_from"):
            where.append("effective_from >= :start")
            query_params["start"] = start

        if end := params.get("effective_to"):
            where.append("effective_to <= :end")
            query_params["end"] = end

        sort_by = params.get("sort_by", "updated_at")
        sort_order = params.get("sortOrder", "desc")

        where_sql = " AND ".join(where)
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"

        q = text(f"""
            SELECT rate_id, rm.contract_id, vehicle_type_primary, trip_rate, per_km_rate,
                   min_guarantee_km, mg_amount, rm.effective_from::varchar, rm.effective_to::varchar,
                   rm.created_at::varchar, rm.updated_at::varchar
            FROM {secrets.SCHEMA}.rate_mast rm
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})

        c = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.rate_mast WHERE {where_sql}")
        total = self.c.execute(c, query_params).scalar() or 0

        result = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in self.c.execute(q, query_params).mappings().all()
        ]

        return {"rateList": result, "count": int(total)}, "success", 200
