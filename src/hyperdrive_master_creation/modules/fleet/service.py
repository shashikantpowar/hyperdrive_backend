from sqlalchemy import text
from utils.helper import snake_to_camel_case, camel_to_snake_case, push_file_from_a_to_b, pre_signed_post, get_content_type_from_s3, invoke_docuverse_api, compute_diff_dict
from app_config.secrets import secrets
import json
from utils.openAI import extract_rc_id_from_gemini
import boto3
import requests
from sqlalchemy.exc import IntegrityError
from modules.approval.service import ApprovalService
from datetime import datetime, date


class FleetNotFound(Exception):
    pass
class FleetNotExtracted(Exception):
    pass
class RCNotExtracted(Exception):
    pass
class FleetInActive(Exception):
    pass
class PayloadDifference(Exception):
    pass

class PayloadInvalid(Exception):
    pass

class FleetService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id
        self.lambda_client = boto3.client("lambda")

    def get_vehicle_details(self, rc_number: str) -> dict | None:
        """Fetches vehicle details from the Surepass API using the RC number."""
        
        api_url = secrets.SURE_PASS_API
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": secrets.SURE_PASS_API_KEY
        }
        
        payload = {
            "id_number": rc_number,
            "enrich": True 
        }
        
        
        try:
            print(headers, "HADERSS")
            # MH02FJ8393
            if secrets.ENV == "PROD":
                response = requests.post(api_url, headers=headers, json=payload)
                response.raise_for_status()
                return response.json()
            response = {
                        "data": {
                            "client_id": "rc_v2_lbOAwfcKjIbPDfvVtNpp",
                            "rc_number": "KL07DF5221",
                            "fit_up_to": "2027-02-16",
                            "registration_date": "2025-02-17",
                            "owner_name": "N A REGHU, PARTNER",
                            "father_name": "",
                            "present_address": "Ernakulam, 682024",
                            "permanent_address": "Ernakulam, 682024",
                            "mobile_number": "",
                            "vehicle_category": "MGV",
                            "vehicle_chasi_number": "MEC7424AJRP074715",
                            "vehicle_engine_number": "400932D00*****",
                            "maker_description": "DAIMLER INDIA COMMERCIAL VEHICLES PVT. LTD",
                            "maker_model": "BHARATBENZ 1117R 4X2 BSVI - 3",
                            "body_type": "CLOSED",
                            "fuel_type": "DIESEL",
                            "color": "ARCTIC WHITE",
                            "norms_type": "BHARAT STAGE VI",
                            "financer": "SUNDARAM FINANCE LTD.",
                            "financed": True,
                            "insurance_company": "United India Insurance Co. Ltd.",
                            "insurance_policy_number": "1013043124P116015079",
                            "insurance_upto": "2026-01-08",
                            "manufacturing_date": "9/2024",
                            "manufacturing_date_formatted": "2024-09",
                            "registered_at": "ERNAKULAM RTO, Kerala",
                            "latest_by": "2025-10-24",
                            "less_info": True,
                            "tax_upto": "2025-12-31",
                            "tax_paid_upto": "2025-12-31",
                            "cubic_capacity": "3907.00",
                            "vehicle_gross_weight": "11125",
                            "no_cylinders": "4",
                            "seat_capacity": "3",
                            "sleeper_capacity": "0",
                            "standing_capacity": "0",
                            "wheelbase": "3760",
                            "unladen_weight": "4720",
                            "vehicle_category_description": "Goods Carrier(MGV)",
                            "pucc_number": "Newv4",
                            "pucc_upto": "2026-02-16",
                            "permit_number": "KL2025-GP-3754A",
                            "permit_issue_date": "2025-02-20",
                            "permit_valid_from": "2025-02-20",
                            "permit_valid_upto": "2030-02-19",
                            "permit_type": "Goods Permit [GOODS CARRIAGE(Others)-STATE PERMIT]",
                            "national_permit_number": "",
                            "national_permit_upto": None,
                            "national_permit_issued_by": None,
                            "non_use_status": None,
                            "non_use_from": None,
                            "non_use_to": None,
                            "blacklist_status": "",
                            "noc_details": "",
                            "owner_number": "1",
                            "rc_status": "ACTIVE",
                            "rto_code": None,
                            "response_metadata": {
                                "masked_chassis": True,
                                "masked_engine": True,
                                "masked_owner_name": True
                            }
                        },
                        "status_code": 200,
                        "success": True,
                        "message": None,
                        "message_code": "success"}
            return response
            
        except requests.exceptions.HTTPError as e:
            print(f"❌ HTTP Error from Surepass API: {e.response.status_code} {e.response.text}")
            return None
        except requests.exceptions.RequestException as e:
            print(f"❌ Network or connection error: {e}")
            return None

    def create(self, payload):
        print("🐍 File: fleet/service.py | Line: 132 | get_vehicle_details ~ payload",payload)
        """
        Create new Fleet entry and push RC file to destination bucket.
        Expected payload:
        {
            "vehicle_num": "MH12AB1234",
            "vendor_id": 1001,
            "vehicle_type": "TRUCK 12T",
            "payload_wt": 10.5,
            "payload_vol": 18.0,
            "length_ft": 20,
            "width_ft": 8,
            "height_ft": 7,
            "volume_cft": 1120,
            "km_type": "PER_KM" | "PER_TRIP",
            "gps_provider": "MapMyIndia",
            "gps_device_number": "M12345",
            "is_gps_enabled": true,
            "s3_file_name": "RC_MH12AB1234.jpg",
            "vehicle_category_description": "Light Goods Vehicle",
            "permit_number": "PN123456",
            "permit_valid_upto": "2026-05-31",
            "pucc_upto": "2025-08-12",
            "insurance_upto": "2025-09-15",
            "maker_description": "TATA MOTORS",
            "maker_model": "TATA ACE GOLD",
            "vehicle_category": "LMV"
        }
        """
        payload["updated_by"] = str(self.owner_user_id)
        payload["created_by"] = self.owner_user_id
        s3_file_name = payload.get("s3_file_name")
        vehicle_num = payload.get("vehicle_num")

        if not vehicle_num:
            raise Exception("vehicle_num is required.")

        attr_query = text(f"""
            SELECT vehicle_details
            FROM {secrets.SCHEMA}.vehicle_attributes
            WHERE vehicle_number = :vehicle_number
        """)
        attr_row = self.c.execute(attr_query, {"vehicle_number": vehicle_num}).mappings().first()

        if not attr_row:
            raise FleetInActive

        vehicle_data = attr_row["vehicle_details"]
        if isinstance(vehicle_data, str):
            vehicle_data = json.loads(vehicle_data)

        data = vehicle_data.get("data", {})
        rc_status = data.get("rc_status")

        if not rc_status or rc_status.upper() != "ACTIVE":
            raise FleetInActive
            # raise Exception(f"RC status for vehicle '{vehicle_num}' is '{rc_status or 'UNKNOWN'}'. Only ACTIVE vehicles can be added.")

        payload.update({
            "vehicle_category_description": data.get("vehicle_category_description"),
            "permit_number": data.get("permit_number"),
            "permit_valid_upto": data.get("permit_valid_upto"),
            "pucc_upto": data.get("pucc_upto"),
            "insurance_upto": data.get("insurance_upto"),
            "maker_description": data.get("maker_description"),
            "maker_model": data.get("maker_model"),
        })

        today = date.today()

        def parse_date(val):
            if not val:
                return None
            if isinstance(val, date):
                return val
            try:
                return datetime.strptime(str(val), "%Y-%m-%d").date()
            except Exception:
                return None

        permit_upto = parse_date(payload.get("permit_valid_upto"))
        pucc_upto = parse_date(payload.get("pucc_upto"))
        insurance_upto = parse_date(payload.get("insurance_upto"))

        # Deactivate if any are expired or missing
        if (
            (permit_upto and permit_upto <= today)
            or (pucc_upto and pucc_upto <= today)
            or (insurance_upto and insurance_upto <= today)
        ):
            payload["is_active"] = False
        else:
            payload["is_active"] = True

        gross = float(data.get("vehicle_gross_weight", 0))
        print("🐍 File: fleet/service.py | Line: 200 | create ~ gross",gross)
        unladen = float(data.get("unladen_weight", 0))
        print("🐍 File: fleet/service.py | Line: 202 | create ~ unladen",unladen)
        payload_wt = float(payload.get("payload_wt", 0))
        print("🐍 File: fleet/service.py | Line: 204 | create ~ payload_wt",payload_wt)

        if gross <= 0 or unladen <= 0 or payload_wt <= 0:
            raise PayloadDifference

        diff = gross - unladen
        print("🐍 File: fleet/service.py | Line: 210 | create ~ diff",diff)
        if diff <= 0:
            raise PayloadDifference

        min_allowed = diff * 0.75
        print("🐍 File: fleet/service.py | Line: 215 | create ~ min_allowed",min_allowed)
        max_allowed = diff * 1.25
        print("🐍 File: fleet/service.py | Line: 217 | create ~ max_allowed",max_allowed)

        if not (min_allowed <= payload_wt <= max_allowed):
            raise PayloadDifference
    
        doc_id = None
        if not s3_file_name:
            raise Exception("RC document missing — please upload before fleet creation.")

        source_bucket = secrets.HYPERDRIVE_BUCKET
        source_key = f"hyperdrive_uat/master/{s3_file_name}"
        content_type = get_content_type_from_s3(source_bucket, source_key)
        print("🧾 Content type detected:", content_type)

        dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
        try:
            upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
        except Exception as e:
            print(f"🚨 File push failed: {e}")
            raise Exception("Upload to destination bucket failed; aborting fleet creation.")

        print("✅ File moved to destination bucket successfully.")
        payload_res = invoke_docuverse_api(s3_file_name, "Supply Chain", "hyperdrive", tags=["RC Book", payload.get("vendor_name")],owner_id=int(self.owner_user_id), doc_name=vehicle_num)
        print("🐍 File: fleet/service.py | create ~ payload_res", payload_res)

        if payload_res.get("statusCode") == 200:
            doc_id = payload_res.get("body").get("result").get("doc_id")[0]
            print(f"📄 Received doc_id from Docuverse: {doc_id}")
        else:
            print("⚠️ Docuverse upload failed, proceeding without doc_id.")
            doc_id = None

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.fleet_mast
                (vehicle_num, vendor_id, vehicle_type, payload_wt, payload_vol,
                length_ft, width_ft, height_ft, volume_cft, km_type,
                gps_provider, gps_device_number, is_gps_enabled, rc_doc_id,
                vehicle_category_description, permit_number, permit_valid_upto,
                pucc_upto, insurance_upto, maker_description, maker_model, vehicle_category,
                manufac_year, updated_by, created_by)
            VALUES
                (:vehicle_num, :vendor_id, :vehicle_type, :payload_wt, :payload_vol,
                :length_ft, :width_ft, :height_ft, :volume_cft, :km_type,
                :gps_provider, :gps_device_number, :is_gps_enabled, :rc_doc_id,
                :vehicle_category_description, :permit_number, :permit_valid_upto,
                :pucc_upto, :insurance_upto, :maker_description, :maker_model, :vehicle_category,
                :manufac_year, :updated_by, :created_by)
            RETURNING fleet_id, vehicle_num, vendor_id, vehicle_type, payload_wt::float, payload_vol::float,
                    vehicle_category_description, maker_description, maker_model,
                    permit_number, permit_valid_upto::varchar, pucc_upto::varchar,
                    insurance_upto::varchar, vehicle_category, is_gps_enabled,
                    rc_doc_id, created_at::varchar, manufac_year, updated_at::varchar, created_by
        """)

        params = {
            "vehicle_num": payload.get("vehicle_num"),
            "vendor_id": payload.get("vendor_id"),
            "vehicle_type": payload.get("vehicle_type"),
            "payload_wt": payload.get("payload_wt"),
            "payload_vol": payload.get("payload_vol"),
            "length_ft": payload.get("length_ft"),
            "width_ft": payload.get("width_ft"),
            "height_ft": payload.get("height_ft"),
            "volume_cft": payload.get("volume_cft"),
            "km_type": payload.get("km_type"),
            "gps_provider": payload.get("gps_provider"),
            "gps_device_number": payload.get("gps_device_number"),
            "is_gps_enabled": payload.get("is_gps_enabled", False),
            "rc_doc_id": doc_id,
            "vehicle_category_description": payload.get("vehicle_category_description"),
            "permit_number": payload.get("permit_number"),
            "permit_valid_upto": payload.get("permit_valid_upto"),
            "pucc_upto": payload.get("pucc_upto"),
            "insurance_upto": payload.get("insurance_upto"),
            "maker_description": payload.get("maker_description"),
            "maker_model": payload.get("maker_model"),
            "vehicle_category": payload.get("vehicle_category"),
            "updated_by": payload["updated_by"],
            "manufac_year": payload.get("manufac_year"),
            "created_by": payload.get("created_by")
        }

        try:
            row = self.c.execute(sql, params).mappings().first()
            if not row:
                raise Exception("Failed to insert fleet record.")
            self.c.commit()

            fleet_record = {snake_to_camel_case(k): v for k, v in dict(row).items()}
            print(f"✅ Fleet created successfully: {fleet_record['fleetId']}")
            new_id = fleet_record["fleetId"]
            
            # ---- Raise approval ----
            payload["doc_id"] = doc_id
            approval_svc = ApprovalService(self.c, self.owner_user_id)
            approval_svc.raise_approval(
                entity_type="fleet",
                entity_id=new_id,
                action_type="create",
                payload_json=payload,
                approver_id=None
            )

            self.c.commit()
            return fleet_record, 200

        except Exception as e:
            self.c.rollback()
            print(f"🚨 Fleet creation failed: {e}")
            raise e

    def update(self, payload):
        """
        Update fleet data (or trigger approval for changes).
        """
        fleet_id = payload.get("fleet_id")
        if not fleet_id:
            raise Exception("fleet_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)
        approver_id = payload.get("approver_id")

        existing_sql = text(f"""
            SELECT fleet_id, vehicle_num, vendor_id, vehicle_type, payload_wt::float, payload_vol::float,
                km_type, gps_provider, gps_device_number, is_gps_enabled,
                manufac_year, reg_date::varchar, insurance_upto::date, rc_doc_id, is_active
            FROM {secrets.SCHEMA}.fleet_mast
            WHERE fleet_id = :fleet_id
        """)
        current_row = self.c.execute(existing_sql, {"fleet_id": fleet_id}).mappings().first()
        if not current_row:
            raise FleetNotFound(f"Fleet ID {fleet_id} not found.")
        current_dict = dict(current_row)

        did_toggle_active = False
        check_query = text(f"""
            SELECT 
                (pucc_upto IS NULL OR pucc_upto < CURRENT_DATE) AS pucc_fail,
                (permit_valid_upto IS NULL OR permit_valid_upto < CURRENT_DATE) AS permit_fail,
                (insurance_upto IS NULL OR insurance_upto < CURRENT_DATE) AS insurance_fail
            FROM {secrets.SCHEMA}.fleet_mast
            WHERE fleet_id = :fleet_id
        """)
        fail_flags = self.c.execute(check_query, {"fleet_id": fleet_id}).mappings().first()

        if fail_flags:
            if fail_flags["insurance_fail"]:
                return {"message": "Insurance expired or missing"}, 400
            if fail_flags["permit_fail"]:
                return {"message": "Permit expired or missing"}, 400
            if fail_flags["pucc_fail"]:
                return {"message": "PUCC expired or missing"}, 400

        if "is_active" in payload:
            new_active = payload.get("is_active")
            if new_active is not None and (bool(new_active) != bool(current_dict.get("is_active"))):
                upd = text(f"""
                    UPDATE {secrets.SCHEMA}.fleet_mast
                    SET is_active = :is_active,
                        updated_by = :updated_by,
                        updated_at = NOW()
                    WHERE fleet_id = :fleet_id
                """)
                self.c.execute(
                    upd,
                    {
                        "is_active": bool(new_active),
                        "updated_by": payload["updated_by"],
                        "fleet_id": fleet_id,
                    },
                )
                self.c.commit()
                did_toggle_active = True

            # Remove from payload before diffing the rest
            payload = {k: v for k, v in payload.items() if k != "is_active"}
            return {"is_active": new_active, "fleetId": fleet_id}, 200
        else:
            diff_dict = compute_diff_dict(current_dict, payload)
            if not diff_dict and not payload.get("s3_file_name"):
                msg = "No changes detected."
                if did_toggle_active:
                    msg = "is_active updated successfully."
                return {"message": msg, "fleetId": fleet_id}, 200

            approval_svc = ApprovalService(self.c, self.owner_user_id)
            approval_svc.raise_approval(
                entity_type="fleet",
                entity_id=fleet_id,
                action_type="update",
                payload_json=payload, 
                diff_json=diff_dict,
                approver_id=approver_id,
            )

        return {"status": "pending", "fleetId": fleet_id, "diff": diff_dict}, 202
     
    # def update(self, payload):
    #     fleet_id = payload.get("fleet_id")
    #     if not fleet_id:
    #         raise Exception("fleet_id is required for update.")

    #     payload["updated_by"] = str(self.owner_user_id)

    #     excluded = {"fleet_id", "created_at", "s3_file_name"}
    #     update_fields = [f"{k} = :{k}" for k in payload.keys() if k not in excluded]

    #     if not update_fields and not payload.get("s3_file_name"):
    #         raise Exception("No fields provided for update.")

    #     try:
    #         if update_fields:
    #             sql = text(f"""
    #                 UPDATE {secrets.SCHEMA}.fleet_mast
    #                 SET {', '.join(update_fields)}, updated_at = NOW()
    #                 WHERE fleet_id = :fleet_id
    #                 RETURNING fleet_id, vehicle_num, vehicle_type,
    #                         payload_wt::float, payload_vol::float, is_gps_enabled,
    #                         rc_doc_id, updated_at::varchar
    #             """)
    #             row = self.c.execute(sql, payload).mappings().first()
    #             if not row:
    #                 raise FleetNotFound(f"Fleet ID {fleet_id} not found.")
    #             self.c.commit()
    #             fleet = {snake_to_camel_case(k): v for k, v in row.items()}
    #         else:
    #             fleet = {"fleetId": fleet_id}

    #         s3_file_name = payload.get("s3_file_name")
    #         if s3_file_name:
    #             print(f"📄 RC file received for fleet update: {s3_file_name}")

    #             source_bucket = secrets.HYPERDRIVE_BUCKET
    #             source_key = f"hyperdrive_uat/master/{s3_file_name}"

    #             # Detect MIME type from S3
    #             content_type = get_content_type_from_s3(source_bucket, source_key)
    #             print("🧾 Content type detected:", content_type)

    #             # Generate presigned POST for Docuverse destination
    #             dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})

    #             try:
    #                 upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
    #                 print("✅ File successfully pushed to Docuverse bucket.")
    #             except Exception as e:
    #                 print(f"🚨 RC document upload failed: {e}")
    #                 raise Exception("Upload to destination bucket failed; aborting fleet update.")

    #             # --- Step 3: Register in Docuverse ---
    #             payload_res = invoke_docuverse_api(s3_file_name)
    #             print("🐍 File: fleet/service.py | update | invoke_docuverse_api response:", payload_res)

    #             if payload_res.get("statusCode") == 200:
    #                 doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
    #                 print(f"📎 Received rc_doc_id from Docuverse: {doc_id}")

    #                 upd_q = text(f"""
    #                     UPDATE {secrets.SCHEMA}.fleet_mast
    #                     SET rc_doc_id = :doc_id, updated_at = NOW()
    #                     WHERE fleet_id = :fleet_id
    #                 """)
    #                 self.c.execute(upd_q, {"doc_id": doc_id, "fleet_id": fleet_id})
    #                 self.c.commit()

    #                 fleet["rcDocId"] = doc_id
    #             else:
    #                 print("⚠️ Docuverse registration failed; rc_doc_id not updated.")
    #                 fleet["rcDocId"] = None

    #         return fleet, 200

    #     except Exception as e:
    #         self.c.rollback()
    #         print("❌ Exception during fleet update:", e)
    #         raise


    def list(self, params, limit=10, offset=1, search=""):
        where = ["approval_status = 'approved' "]
        query_params = {}

        # --- Filters ---
        if vendor_id := params.get("vendor_id"):
            where.append("fm.vendor_id = :vendor_id")
            query_params["vendor_id"] = vendor_id

        if vehicle_type := params.get("vehicle_type"):
            where.append("fm.vehicle_type ILIKE :vehicle_type")
            query_params["vehicle_type"] = f"%{vehicle_type}%"

        if search:
            where.append("(fm.vehicle_num ILIKE :search OR fm.gps_device_number ILIKE :search)")
            query_params["search"] = f"%{search}%"

        if is_active := params.get("is_active"):
            where.append("fm.is_active = :is_active")
            query_params["is_active"] = is_active.lower() == "true"

        if freight_method := params.get("freight_method"):
            join_contract_sql = f"INNER JOIN {secrets.SCHEMA}.contract_mast cm ON cm.vendor_id = fm.vendor_id"
            where.append("cm.freight_method = :freight_method")
            query_params["freight_method"] = freight_method
        else:
            join_contract_sql = ""

        # always left-join vehicle_attributes for enrichment
        join_attrs_sql = f"""
            LEFT JOIN {secrets.SCHEMA}.vehicle_attributes va
                ON va.vehicle_number = fm.vehicle_num
        """

        sort_by = params.get("sort_by", "updated_at")
        sort_order = params.get("sort_order", "desc")
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"

        where_sql = " AND ".join(where)

        # --- Main query ---
        q = text(f"""
            SELECT
                fm.fleet_id,
                fm.vehicle_num,
                fm.vendor_id,
                ms.sup_name AS vendor_name,
                fm.vehicle_type,
                fm.payload_wt::float,
                fm.payload_vol::float,
                fm.length_ft::float,
                fm.width_ft::float,
                fm.height_ft::float,
                fm.volume_cft::float,
                fm.km_type,
                fm.gps_provider,
                fm.gps_device_number,
                fm.is_gps_enabled,
                fm.is_active,
                fm.rc_doc_id,
                fm.manufac_year,
                fm.vehicle_category_description,
                fm.permit_number,
                fm.permit_valid_upto::varchar,
                fm.pucc_upto::varchar,
                fm.insurance_upto::varchar,
                fm.maker_description,
                fm.maker_model,
                fm.vehicle_category,
                fm.updated_by,
                fm.reg_date::varchar,
                fm.created_at::varchar,
                fm.updated_at::varchar,
                fm.created_by,
                CONCAT('{secrets.DOCUVERSE_DASHBOARD_URL}&docId=', fm.rc_doc_id) AS docuverse_link,
                -- Enrichment fields from vehicle_attributes
                (va.vehicle_details::jsonb -> 'data' ->> 'rc_status') AS rc_status,
                (va.vehicle_details::jsonb -> 'data' ->> 'vehicle_gross_weight')::float AS vehicle_gross_weight,
                (va.vehicle_details::jsonb -> 'data' ->> 'unladen_weight')::float AS vehicle_unladen_weight,
                (va.vehicle_details::jsonb -> 'data' ->> 'vehicle_class') AS vehicle_class,
                CASE 
                    WHEN EXISTS (
                        SELECT 1 
                        FROM {secrets.SCHEMA}.approval_queue aq
                        WHERE aq.entity_id = fm.fleet_id 
                        AND LOWER(aq.status) = 'pending'
                    ) THEN 'pending'
                    ELSE COALESCE(fm.approval_status, 'approved')
                END AS approval_status

                -- (va.vehicle_details::jsonb -> 'data' ->> 'registration_authority') AS registration_authority,
                -- (va.vehicle_details::jsonb -> 'data' ->> 'rc_owner_name') AS owner_name
            FROM {secrets.SCHEMA}.fleet_mast fm
            INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms ON ms.supplier = fm.vendor_id
            {join_contract_sql}
            LEFT JOIN {secrets.SCHEMA}.vehicle_attributes va
                ON va.vehicle_number = fm.vehicle_num
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)        
        # q = text(f"""
        #     SELECT
        #         fm.fleet_id,
        #         fm.vehicle_num,
        #         fm.vendor_id,
        #         ms.sup_name AS vendor_name,
        #         fm.vehicle_type,
        #         fm.payload_wt::float,
        #         fm.payload_vol::float,
        #         fm.length_ft::float,
        #         fm.width_ft::float,
        #         fm.height_ft::float,
        #         fm.volume_cft::float,
        #         fm.km_type,
        #         fm.gps_provider,
        #         fm.gps_device_number,
        #         fm.is_gps_enabled,
        #         fm.is_active,
        #         fm.manufac_year,
        #         fm.reg_date::varchar,
        #         fm.rc_doc_id,
        #         fm.vehicle_category_description,
        #         fm.permit_number,
        #         fm.permit_valid_upto::varchar,
        #         fm.pucc_upto::varchar,
        #         fm.insurance_upto::varchar,
        #         fm.maker_description,
        #         fm.maker_model,
        #         fm.vehicle_category,
        #         (va.vehicle_details::jsonb -> 'data' ->> 'vehicle_gross_weight')::float AS vehicle_gross_weight,
        #         (va.vehicle_details::jsonb -> 'data' ->> 'unladen_weight')::float      AS vehicle_unladen_weight,
        #         fm.created_at::varchar,
        #         fm.updated_at::varchar
        #     FROM {secrets.SCHEMA}.fleet_mast fm
        #     INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms ON ms.supplier = fm.vendor_id
        #     {join_contract_sql}
        #     {join_attrs_sql}
        #     WHERE {where_sql}
        #     ORDER BY {order_sql}
        #     LIMIT :limit OFFSET :offset
        # """)

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})

        # --- Count query ---
        c = text(f"""
            SELECT COUNT(*)
            FROM {secrets.SCHEMA}.fleet_mast fm
            {join_contract_sql}
            WHERE {where_sql}
        """)
        total = self.c.execute(c, query_params).scalar() or 0

        # --- Fetch results ---
        rows = self.c.execute(q, query_params).mappings().all()
        fleet_list = [{snake_to_camel_case(k): v for k, v in dict(r).items()} for r in rows]

        result = {"fleetList": fleet_list, "count": int(total)}
        return result, "success", 200

    # def delete(self, payload):
    #     fleet_id = payload.get("fleet_id")
    #     if not fleet_id:
    #         raise Exception("fleet_id is required to delete.")

    #     sql = text(f"""
    #         UPDATE {secrets.SCHEMA}.fleet_mast
    #         SET is_active = :is_active, updated_by = :updated_by, updated_at = NOW()
    #         WHERE fleet_id = :fleet_id
    #         RETURNING fleet_id, is_active, updated_at::varchar
    #     """)
    #     row = self.c.execute(sql, {
    #         "fleet_id": fleet_id,
    #         "is_active": payload.get("is_active", False),
    #         "updated_by": str(self.owner_user_id)
    #     }).mappings().first()

    #     if not row:
    #         raise FleetNotFound(f"Fleet ID {fleet_id} not found.")
    #     self.c.commit()

    #     return {snake_to_camel_case(k): v for k, v in row.items()}, 200
