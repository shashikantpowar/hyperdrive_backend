from sqlalchemy import text
from utils.helper import snake_to_camel_case, camel_to_snake_case, push_file_from_a_to_b, pre_signed_post, get_content_type_from_s3, invoke_docuverse_api
from app_config.secrets import secrets
import json
from utils.openAI import extract_rc_id_from_gemini
import boto3
import requests

class FleetNotFound(Exception):
    pass
class FleetNotExtracted(Exception):
    pass

class RCNotExtracted(Exception):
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
            response = requests.post(api_url, headers=headers, json=payload)
            response.raise_for_status()
            print("🐍 File: fleet/service.py | Line: 38 | get_vehicle_details ~ response",response)
            
            return response.json()
            
        except requests.exceptions.HTTPError as e:
            print(f"❌ HTTP Error from Surepass API: {e.response.status_code} {e.response.text}")
            return None
        except requests.exceptions.RequestException as e:
            print(f"❌ Network or connection error: {e}")
            return None

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        rc_doc_id = payload.get("rc_doc_id")
<<<<<<< HEAD

        # if rc_doc_id:
        #     try:
        #         lambda_payload = {
        #             "version": "2.0",
        #             "routeKey": "$default",
        #             "rawPath": "/getPreSignedGetUrl",
        #             "headers": {"content-type": "application/json"},
        #             "requestContext": {"http": {"method": "POST"}},
        #             "body": json.dumps({"docId": rc_doc_id, "contentType": "image/jpeg"}),
        #             "isBase64Encoded": False,
        #         }

        #         response = self.lambda_client.invoke(
        #             FunctionName="docuverse_uat_v2",
        #             InvocationType="RequestResponse",
        #             Payload=json.dumps(lambda_payload).encode("utf-8"),
        #         )

        #         payload_bytes = response["Payload"].read()
        #         payload_str = payload_bytes.decode("utf-8")
        #         url_response = json.loads(payload_str)

        #         presigned_url = None
        #         if (
        #             isinstance(url_response, dict)
        #             and url_response.get("statusCode") == 200
        #         ):
        #             presigned_url = (
        #                 url_response.get("body", {}).get("result")
        #                 if isinstance(url_response.get("body"), dict)
        #                 else None
        #             )

        #         if presigned_url:
        #             image_url = presigned_url.get("docUrl")
        #             gemini_api_key = secrets.GOOGLE_API_KEY
        #             rc_id_number = extract_rc_id_from_gemini(image_url, gemini_api_key)
        #             print("🪪 Extracted RC ID:", rc_id_number)
        #     except Exception as e:
        #         print("⚠️ RC OCR Extraction Failed:", e)
        #         rc_id_number = None
        #         raise e
        # if rc_id_number:
        #     print("🐍 File: fleet/service.py | Line: 100 | create ~ rc_id_number",rc_id_number)
        #     vehicle_data = self.get_vehicle_details(rc_id_number)
        # else:
        #     raise FleetNotExtracted("Failed to extract RC number.")
        
        # if vehicle_data:
        #     payload["vehicle_num"] = vehicle_data.get("rc_number")
        #     payload["vehicle_type"] = (
        #         vehicle_data.get("vehicle_category_description")
        #         or vehicle_data.get("maker_model")
        #     )
        #     manuf_date = vehicle_data.get("manufacturing_date_formatted")
        #     if manuf_date:
        #         try:
        #             payload["manufac_year"] = int(manuf_date[:4])
        #         except ValueError:
        #             payload["manufac_year"] = None
        #     payload["reg_date"] = vehicle_data.get("registration_date")
        # else:
        #     raise FleetNotExtracted("Failed to extract vehicle details.")
        
=======
        s3_file_name = payload.get("s3_file_name")
        source_bucket = secrets.HYPERDRIVE_BUCKET
        source_key = f"hyperdrive_uat/master/{s3_file_name}"
        content_type = get_content_type_from_s3(source_bucket, source_key)
        print("🧾 Content type detected:", content_type)
        dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
        try:
            upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
        except Exception as e:
            print(f"🚨 File push failed: {e}")
            raise Exception("Upload to destination bucket failed; aborting contract creation.")        

>>>>>>> uat
        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.fleet_mast
                (vehicle_num, vendor_id, vehicle_type, payload_wt, payload_vol,
                 length_ft, width_ft, height_ft, volume_cft, km_type,
                 gps_provider, gps_device_number, is_gps_enabled,
                 manufac_year, reg_date, rc_doc_id, is_active, updated_by)
            VALUES
                (:vehicle_num, :vendor_id, :vehicle_type, :payload_wt, :payload_vol,
                 :length_ft, :width_ft, :height_ft, :volume_cft, :km_type,
                 :gps_provider, :gps_device_number, :is_gps_enabled,
                 :manufac_year, :reg_date, :rc_doc_id, true, :updated_by)
            RETURNING fleet_id, vehicle_num, vendor_id, vehicle_type,
                      gps_device_number, is_gps_enabled, is_active,
                      created_at::varchar, updated_at::varchar
        """)

        row = self.c.execute(sql, payload).mappings().first()
        if not row:
            raise FleetNotFound("Failed to create fleet entry.")

        self.c.commit()
        result = {snake_to_camel_case(k): v for k, v in row.items()}
<<<<<<< HEAD
=======

        payload_res = invoke_docuverse_api(s3_file_name)
        print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload_res)
        
        if payload_res.get("statusCode") == 200:
            doc_id = payload_res.get("body").get("result").get("doc_id")[0]
        else:
            doc_id = None

        upd_q = text(f"""
            UPDATE {secrets.SCHEMA}.fleet_mast
            SET rc_doc_id = :doc_id
            WHERE fleet_id = :fleet_id
        """)
        self.c.execute(upd_q, {"doc_id": doc_id, "fleet_id": result.get("fleetId")})
        self.c.commit()
        result["docId"] = doc_id

>>>>>>> uat
        return result, 200        


    def update(self, payload):
        fleet_id = payload.get("fleet_id")
        if not fleet_id:
            raise Exception("fleet_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)

        excluded = {"fleet_id", "created_at", "s3_file_name"}
        update_fields = [f"{k} = :{k}" for k in payload.keys() if k not in excluded]

        if not update_fields and not payload.get("s3_file_name"):
            raise Exception("No fields provided for update.")

<<<<<<< HEAD
        sql = text(f"""
            UPDATE {secrets.SCHEMA}.fleet_mast
            SET {', '.join(update_fields)}, updated_at = NOW()
            WHERE fleet_id = :fleet_id
            RETURNING fleet_id, vehicle_num, vehicle_type,
                      payload_wt, payload_vol, is_gps_enabled,
                      rc_doc_id,
                      updated_at::varchar
        """)
=======
        try:
            if update_fields:
                sql = text(f"""
                    UPDATE {secrets.SCHEMA}.fleet_mast
                    SET {', '.join(update_fields)}, updated_at = NOW()
                    WHERE fleet_id = :fleet_id
                    RETURNING fleet_id, vehicle_num, vehicle_type,
                            payload_wt, payload_vol, is_gps_enabled,
                            rc_doc_id, updated_at::varchar
                """)
                row = self.c.execute(sql, payload).mappings().first()
                if not row:
                    raise FleetNotFound(f"Fleet ID {fleet_id} not found.")
                self.c.commit()
                fleet = {snake_to_camel_case(k): v for k, v in row.items()}
            else:
                fleet = {"fleetId": fleet_id}
>>>>>>> uat

            s3_file_name = payload.get("s3_file_name")
            if s3_file_name:
                print(f"📄 RC file received for fleet update: {s3_file_name}")

                source_bucket = secrets.HYPERDRIVE_BUCKET
                source_key = f"hyperdrive_uat/master/{s3_file_name}"

                # Detect MIME type from S3
                content_type = get_content_type_from_s3(source_bucket, source_key)
                print("🧾 Content type detected:", content_type)

                # Generate presigned POST for Docuverse destination
                dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})

                try:
                    upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
                    print("✅ File successfully pushed to Docuverse bucket.")
                except Exception as e:
                    print(f"🚨 RC document upload failed: {e}")
                    raise Exception("Upload to destination bucket failed; aborting fleet update.")

                # --- Step 3: Register in Docuverse ---
                payload_res = invoke_docuverse_api(s3_file_name)
                print("🐍 File: fleet/service.py | update | invoke_docuverse_api response:", payload_res)

                if payload_res.get("statusCode") == 200:
                    doc_id = payload_res.get("body", {}).get("result", {}).get("doc_id", [None])[0]
                    print(f"📎 Received rc_doc_id from Docuverse: {doc_id}")

                    upd_q = text(f"""
                        UPDATE {secrets.SCHEMA}.fleet_mast
                        SET rc_doc_id = :doc_id, updated_at = NOW()
                        WHERE fleet_id = :fleet_id
                    """)
                    self.c.execute(upd_q, {"doc_id": doc_id, "fleet_id": fleet_id})
                    self.c.commit()

                    fleet["rcDocId"] = doc_id
                else:
                    print("⚠️ Docuverse registration failed; rc_doc_id not updated.")
                    fleet["rcDocId"] = None

            return fleet, 200

        except Exception as e:
            self.c.rollback()
            print("❌ Exception during fleet update:", e)
            raise



    def list(self, params, limit=10, offset=1, search=""):
        where = ["1=1"]
        query_params = {}

        if vendor_id := params.get("vendor_id"):
            where.append("vendor_id = :vendor_id")
            query_params["vendor_id"] = vendor_id

        if vehicle_type := params.get("vehicle_type"):
            where.append("vehicle_type ILIKE :vehicle_type")
            query_params["vehicle_type"] = f"%{vehicle_type}%"

        if search:
            where.append("(vehicle_num ILIKE :search OR gps_device_number ILIKE :search)")
            query_params["search"] = f"%{search}%"

        if is_active := params.get("is_active"):
            where.append("is_active = :is_active")
            query_params["is_active"] = is_active.lower() == "true"


        if freight_method := params.get("freight_method"):
            join_sql = f"INNER JOIN {secrets.SCHEMA}.contract_mast cm ON cm.contract_id = rm.contract_id"
            where.append("cm.freight_method = :freight_type")
            query_params["freight_method"] = freight_method
        else:
            join_sql = "" 

        sort_by = params.get("sort_by", "updated_at")
        sort_order = params.get("sort_order", "desc")

        where_sql = " AND ".join(where)
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"

        q = text(f"""
            SELECT fleet_id, vehicle_num, fm.vendor_id, vehicle_type, payload_wt, payload_vol,
                   gps_provider, gps_device_number, is_gps_enabled, fm.is_active,
                   fm.created_at::varchar, fm.updated_at::varchar
            FROM {secrets.SCHEMA}.fleet_mast fm
            WHERE {where_sql}
            {join_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})
        c = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.fleet_mast {join_sql} WHERE {where_sql}")
        total = self.c.execute(c, query_params).scalar() or 0

        fleet_list = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in self.c.execute(q, query_params).mappings().all()
        ]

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
