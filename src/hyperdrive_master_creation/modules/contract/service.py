# services/contracts.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.engine import Row, Connection
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from app_config.secrets import secrets
<<<<<<< HEAD
from utils.helper import snake_to_camel_case, camel_to_snake_case, push_file_from_a_to_b, pre_signed_post, get_content_type_from_s3
=======
from utils.helper import snake_to_camel_case, camel_to_snake_case, push_file_from_a_to_b, pre_signed_post, get_content_type_from_s3, invoke_docuverse_api
>>>>>>> uat
import boto3
import json
class ContractNotFound(Exception):
    pass

class ContractService:

    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload["updated_by"] = str(self.owner_user_id)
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

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.contract_mast
                (vendor_id, contract_name, freight_method, contract_details,
                effective_from, effective_to,
                is_active, updated_by, dc_city)
            VALUES
                (:vendor_id, :contract_name, :freight_method, :contract_details,
                :effective_from, :effective_to,
                :is_active, :updated_by, :dc_city)
            RETURNING contract_id, contract_name, vendor_id, freight_method, contract_details,
                    approval_date::varchar, effective_from::varchar, effective_to::varchar,
                    is_active, dc_city, created_at::varchar, updated_at::varchar
        """)
        
        try:
            row = self.c.execute(sql, payload).mappings().first()
            self.c.commit()
            contract = {snake_to_camel_case(k): v for k, v in row.items()} if row else {}
<<<<<<< HEAD
            lambda_ = boto3.client("lambda")
            fn_arn = "docuverse_uat_v2" 

            doc_payload = {
                "ownerId": 381260,
                "orbitTag": "Legal and Compliance",
                "subOrbitTag": "Agreement",
                "visibility": "private",
                # "tags": [],
                "source": "hyperdrive",
                "uploadedFileName": s3_file_name,
                "docName": s3_file_name.rsplit('.', 1)[0],
                # "expiryDate": "2025-10-16",
                "docFormat":  s3_file_name.split('.')[-1]

            }
            print(doc_payload, "Payload")

            payload = {
                "version": "2.0",
                "routeKey": "$default",
                "rawPath": "/uploadDocument",
                "headers": {"content-type": "application/json"},
                "requestContext": {"http": {"method": "POST"}},
                "body": json.dumps(doc_payload),
                "isBase64Encoded": False,
            }

            response = lambda_.invoke(
                FunctionName=fn_arn,
                InvocationType="RequestResponse", 
                Payload=json.dumps(payload).encode("utf-8"),
            )
            payload_bytes = response["Payload"].read()
            payload_str = payload_bytes.decode("utf-8")

            try:
                payload = json.loads(payload_str)
            except json.JSONDecodeError:
                payload = payload_str    
=======
            payload_res = invoke_docuverse_api(s3_file_name)
            print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload_res)
>>>>>>> uat
            
            if payload_res.get("statusCode") == 200:
                doc_id = payload_res.get("body").get("result").get("doc_id")[0]
            else:
                doc_id = None

            upd_q = text(f"""
                UPDATE {secrets.SCHEMA}.contract_mast
                SET doc_id = :doc_id
                WHERE contract_id = :contract_id
            """)
            self.c.execute(upd_q, {"doc_id": doc_id, "contract_id": contract.get("contractId")})
            self.c.commit()
            contract["docId"] = doc_id
            return contract, 200
        
        except IntegrityError as e:
            self.c.rollback()
            if 'uniq_vendor_freight_dc_active_contract' in str(e.orig):
                query = text(f"""
                    SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                        approval_date::varchar, effective_from::varchar, effective_to::varchar,
                        is_active, dc_city, created_at::varchar, updated_at::varchar
                    FROM {secrets.SCHEMA}.contract_mast
                    WHERE vendor_id = :vendor_id
                    AND freight_method = :freight_method
                    AND is_active = TRUE
                    LIMIT 1
                """)
                existing_row = self.c.execute(query, payload).mappings().first()
                contract = {snake_to_camel_case(k): v for k, v in existing_row.items()} if existing_row else {}
                return contract, 409
            else:
                raise


    def get(self, contract_id: int) -> Dict[str, Any]:
        sql = text(f"""
            SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                   approval_date::varchar, effective_from::varchar, effective_to::varchar,
                    is_active, dc_city, created_at::varchar, updated_at::varchar
            FROM {secrets.SCHEMA}.contract_mast
            WHERE contract_id = :id
              AND is_active = TRUE
        """)
        row = self.c.execute(sql, {"id": contract_id}).mappings().first()
        if not row:
            raise ContractNotFound()
        contract_list = [{snake_to_camel_case(k): v for k, v in dict(row).items()}]
        return contract_list, 200

    def list(
        self,
        params,
        limit: int = 10,
        offset: int = 0,
        search: str = ""
    ) -> Dict[str, Any]:

        where = ["effective_to >= CURRENT_DATE"]
        vendor_id  = params.get("vendor_id")
        freight_type  = params.get("freight_type")
        dc_city = params.get("dc_city")
        
        sort_by = params.get("sort_by")
        sort_order = params.get("sort_order")

        if (sort_by and not sort_order) or (sort_order and not sort_by):
            raise
        
        if sort_by and sort_order:
            order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
        else:
            order_sql = f"effective_to desc"

        if vendor_id is not None:
            where.append("vendor_id = :vendor_id")
            params["vendor_id"] = vendor_id
        
        if search:
            where.append("contract_name ILIKE :search")
            params["search"] = f"%{search}%" 

        if freight_type:
            where.append("freight_method = :freight_type")
            params["freight_type"] = freight_type

        if dc_city:
            where.append("dc_city = :dc_city")
            params["dc_city"] = dc_city

        where_sql = " AND ".join(where)
        
        q = text(f"""
            SELECT contract_id, contract_name, vendor_id, sup_name as vendor_name, freight_method, contract_details,
                   approval_date::varchar, effective_from::varchar, effective_to::varchar,
                   is_active, created_at::varchar, updated_at::varchar, doc_id, dc_city
            FROM {secrets.SCHEMA}.contract_mast cm
            INNER JOIN {secrets.MASTER_SCHEMA}.supplier ms on ms.supplier = cm.vendor_id
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)
        # params.update({"limit": limit, "offset": offset})
        if int(offset) > 0:
            offset = (int(offset) - 1) * limit
        params.update({"limit": limit, "offset": offset})

        c = text(f"SELECT COUNT(*) AS c FROM {secrets.SCHEMA}.contract_mast WHERE {where_sql}")
        total = self.c.execute(c, params).scalar() or 0
        contract_list = [{snake_to_camel_case(k): v for k, v in dict(r).items()} for r in self.c.execute(q, params).mappings().all()]
        result={"contractList": contract_list, "count": int(total)}
        return result, "success", 200


    def update(self, contract_id: int, body: Dict[str, Any]) -> Dict[str, Any]:
        body["updated_by"] = str(self.owner_user_id)

        fields = {
            "vendor_id": body.get("vendor_id"),
            "freight_method": (body.get("freight_method") or "").upper() if body.get("freight_method") else None,
            "contract_details": body.get("contract_details"),
            "effective_from": body.get("effective_from"),
            "effective_to": body.get("effective_to"),
            "is_active": body.get("is_active"),
            "contract_name": body.get("contract_name"),
            "dc_city": body.get("dc_city"),
        }

        set_parts, params = [], {"id": contract_id, "updated_by": body["updated_by"]}
        for col, val in fields.items():
            if val is not None:
                set_parts.append(f"{col} = :{col}")
                params[col] = val

        if not set_parts and not body.get("s3_file_name"):
            return self.get(contract_id)

        set_parts.append("updated_at = NOW()")
        set_parts.append("updated_by = :updated_by")
        set_sql = ", ".join(set_parts)

        try:
            sql = text(f"""
                UPDATE {secrets.SCHEMA}.contract_mast
                SET {set_sql}
                WHERE contract_id = :id
                RETURNING contract_id, contract_name, vendor_id, freight_method, contract_details,
                        approval_date::varchar, effective_from::varchar, effective_to::varchar,
                        is_active, dc_city, created_at::varchar, updated_at::varchar
            """)
            row = self.c.execute(sql, params).mappings().first()
            if not row:
                raise ContractNotFound(f"Contract ID {contract_id} not found.")

            contract = {snake_to_camel_case(k): v for k, v in row.items()}

            s3_file_name = body.get("s3_file_name")
            if s3_file_name:
                print(f"📂 File received for contract update: {s3_file_name}")
                source_bucket = secrets.HYPERDRIVE_BUCKET
                source_key = f"hyperdrive_uat/master/{s3_file_name}"

                # Detect content type
                content_type = get_content_type_from_s3(source_bucket, source_key)
                print("🧾 Content type detected:", content_type)

                # Generate presigned POST
                dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
                try:
                    push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
                    print("✅ File successfully pushed to destination bucket.")
                except Exception as e:
                    self.c.rollback()
                    print(f"🚨 File push failed: {e}")
                    raise Exception("Upload to destination bucket failed; transaction rolled back.")

                payload_res = invoke_docuverse_api(s3_file_name)
                print("🐍 File: contract/service.py | update | Docuverse response:", payload_res)

                try:
                    body_data = payload_res.get("body")
                    if isinstance(body_data, str):
                        body_data = json.loads(body_data)
                    doc_id = body_data.get("result", {}).get("doc_id", [None])[0]
                except Exception:
                    doc_id = None

                if payload_res.get("statusCode") == 200 and doc_id:
                    upd_q = text(f"""
                        UPDATE {secrets.SCHEMA}.contract_mast
                        SET doc_id = :doc_id, updated_at = NOW(), updated_by = :updated_by
                        WHERE contract_id = :contract_id
                    """)
                    self.c.execute(upd_q, {
                        "doc_id": doc_id,
                        "contract_id": contract_id,
                        "updated_by": body["updated_by"]
                    })
                    contract["docId"] = doc_id
                    print(f"📄 Updated contract {contract_id} with new doc_id {doc_id}")
                else:
                    print("⚠️ Docuverse registration failed; skipping doc_id update.")
                    contract["docId"] = None

            # Commit once at the end (ensures atomicity)
            self.c.commit()
            return contract, 200

        except IntegrityError as e:
            self.c.rollback()
            if 'uniq_vendor_freight_dc_active_contract' in str(e.orig):
                return None, 409
            raise
        except Exception as e:
            self.c.rollback()
            print("❌ Exception during contract update:", e)
            raise
