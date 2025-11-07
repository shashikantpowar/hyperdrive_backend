from .service import ContractService
from app_config.session import session_scope
from datetime import datetime
# from utils.helper import error_response, success_response, snake_to_camel_case
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3
from utils.constants import (
    WRITE_CONTRACT, VIEW_CONTRACT, 
    WRITE_RATE, VIEW_RATE,
    WRITE_VEHICLE, VIEW_VEHICLE,
    WRITE_ROUTE, VIEW_ROUTE,
    APPROVE_CONTRACT, APPROVE_RATE, APPROVE_ROUTE, APPROVE_VEHICLE)
from modules.auth.authentication import require_scope, require_scope_for_any_location

ALL_ENTITY_SCOPES = [
    VIEW_CONTRACT, VIEW_VEHICLE, VIEW_ROUTE, VIEW_RATE,
    WRITE_CONTRACT, WRITE_VEHICLE, WRITE_ROUTE, WRITE_RATE,
    APPROVE_CONTRACT, APPROVE_VEHICLE, APPROVE_ROUTE, APPROVE_RATE,
]

def query_suppliers(session, *, vendor_id=None, limit=10, offset=0, search=""):
    """
    Pure data function — no HTTP formatting.
    Returns (rows, total) for suppliers that are FMS vendors.
    """
    where = ["is_fms_vendor = TRUE"]
    params = {"limit": int(limit), "offset": int(offset)}

    if vendor_id is not None:
        where.append("supplier = :vendor_id")
        params["vendor_id"] = vendor_id
    if search:
        where.append("sup_name ILIKE :search")
        params["search"] = f"%{search}%" 
    
    where_sql = " AND ".join(where)

    suppliers_sql = text(f"""
        SELECT supplier, sup_name
        FROM {secrets.MASTER_SCHEMA}.supplier
        WHERE {where_sql}
        ORDER BY supplier
        LIMIT :limit OFFSET :offset
    """)

    count_sql = text(f"""
        SELECT COUNT(*)::bigint AS c
        FROM {secrets.MASTER_SCHEMA}.supplier
        WHERE {where_sql}
    """)

    rows = session.execute(suppliers_sql, params).mappings().all()
    total = session.execute(count_sql, params).scalar() or 0
    return rows, total

@require_scope(ALL_ENTITY_SCOPES)
def supplier_list(**kwargs):
    params = (kwargs.get("params") or {})
    vendor_id = params.get("vendor_id")
    limit = params.get("pageSize", 10)
    offset = params.get("page", 0)
    search = params.get("search", "")

    with session_scope() as s:
        rows, total = query_suppliers(s, vendor_id=vendor_id,limit=limit, offset=offset, search=search)

        supplier_list_payload = [{
            "supplier": r["supplier"],
            "supName":  r["sup_name"],
        } for r in rows]

        return success_response(
            status_code=200,
            result={"supplierList": supplier_list_payload, "count": int(total)}
        )

@require_scope([WRITE_CONTRACT])
def contract_create(**kwargs):
    """
    Expected body (JSON):
    {
      "vendorId": 111,
      "freightMethod": "FR" | "PKM" | "MGPKM",
      "effectiveFrom": "2025-09-01",
      "effectiveTo": "2025-12-31",
      "contractDetails": "...",
      "contractName": "...",
      "dcCity": "...",
      "s3FileName": "contract_doc.pdf"
    }
    """
    body = kwargs.get("payload")
    print("🐍 File: contract/handler.py | Line: 18 | contract_create ~ body", body)
    vendor_id = body.get("vendor_id")
    freight_method = (body.get("freight_method") or "").upper()
    s3_file_name = body.get("s3_file_name")
    allowed = kwargs.get("_allowed_locations") 
    user_id = kwargs.get("token_data").get("employee_id")
    payload = {
        "vendor_id": vendor_id,
        "freight_method": freight_method,
        "contract_details": body.get("contract_details"),
        "effective_from": body.get("effective_from"),
        "effective_to": body.get("effective_to"),
        "contract_name": body.get("contract_name"),
        "dc_city": body.get("dc_city"),
        "s3_file_name": s3_file_name
    }

    if allowed is not None:
        if not payload.get("dc_city"):
            return success_response(status_code=400, msg="dcCity is required")
        if str(payload["dc_city"]) not in set(map(str, allowed)):
            return success_response(status_code=403, msg=f"Forbidden: write_contract not allowed for dc_city {payload['dc_city']}")

    try:
        effective_from_date = datetime.strptime(payload["effective_from"], "%Y-%m-%d").date()
        effective_to_date = datetime.strptime(payload["effective_to"], "%Y-%m-%d").date()
    except Exception:
        return success_response(status_code=400, msg="Invalid date format, expected YYYY-MM-DD")

    if effective_to_date < effective_from_date:
        return success_response(status_code=400, msg="Effective To date cannot be earlier than Effective From date")

    current_date = datetime.now().date()
    payload["is_active"] = effective_from_date <= current_date <= effective_to_date

    with session_scope() as s:
        vendor_rows, _ = query_suppliers(s, vendor_id=vendor_id, limit=1, offset=0)
        payload["vendor_name"] = vendor_rows[0]["sup_name"] if vendor_rows else ""
        print("🐍 File: contract/handler.py | Line: 133 | contract_create ~ vendor_rows",vendor_rows)
        if not vendor_rows:
            return success_response(status_code=404, msg="Vendor not found or not an FMS vendor")

        overlap_query = text(f"""
            SELECT contract_id, contract_name, effective_from, effective_to
            FROM {secrets.SCHEMA}.contract_mast
            WHERE vendor_id = :vendor_id
              AND freight_method = :freight_method
              AND dc_city = :dc_city
              AND (
                    (:effective_from BETWEEN effective_from AND effective_to)
                    OR (:effective_to BETWEEN effective_from AND effective_to)
                    OR (effective_from BETWEEN :effective_from AND :effective_to)
                    OR (effective_to BETWEEN :effective_from AND :effective_to)
                  )
        """)

        overlap = s.execute(overlap_query, {
            "vendor_id": vendor_id,
            "freight_method": freight_method,
            "effective_from": effective_from_date,
            "effective_to": effective_to_date,
            "dc_city": payload.get("dc_city")
        }).mappings().first()


        if overlap:
            existing_from = overlap["effective_from"]
            existing_to = overlap["effective_to"]
            msg = (
                f"Overlapping contract exists for this vendor and freight method "
                f"({existing_from:%d-%b-%Y} to {existing_to:%d-%b-%Y})."
            )
            return error_response(status_code=409, error=msg)
            # return success_response(status_code=409, msg=msg)

        svc = ContractService(s, user_id)
        res, status_code = svc.create(payload)

        if status_code == 409:
            msg = "Active contract already exists for this vendor and freight method."
        elif status_code == 200:
            msg = "Successfully Created"
        else:
            msg = "Contract creation failed."

        return success_response(status_code=status_code, msg=msg, result=res)

@require_scope([VIEW_CONTRACT, WRITE_CONTRACT])
def list_contracts(**kwargs):
    params = (kwargs.get("params") or {})
    limit = params.get("pageSize", 10)
    offset = params.get("page", 0)
    search = params.get("search", "")
    user_id = kwargs.get("token_data").get("employee_id")
    with session_scope() as s:
        
        svc = ContractService(s, user_id)
        res, msg, status_code = svc.list(params,limit,offset,search)

        return success_response(
            status_code=status_code,
            result=res
        )

@require_scope([WRITE_CONTRACT])
def update_contract(**kwargs):
    """
    Handles contract update request — validates overlap, triggers approval.
    """
    body = kwargs.get("payload", {})
    contract_id = body.get("contract_id")
    user_id = kwargs.get("token_data").get("employee_id")

    if not contract_id:
        return error_response(status_code=400, error="Missing 'contract_id' in payload.")

    effective_from = body.get("effective_from")
    effective_to = body.get("effective_to")

    try:
        eff_from_date = datetime.strptime(effective_from, "%Y-%m-%d").date() if effective_from else None
        eff_to_date = datetime.strptime(effective_to, "%Y-%m-%d").date() if effective_to else None
        if eff_from_date and eff_to_date and eff_to_date < eff_from_date:
            return error_response(status_code=400, error="Effective To date cannot be earlier than Effective From date.")
    except Exception:
        return error_response(status_code=400, error="Invalid date format. Expected YYYY-MM-DD.")

    with session_scope() as s:
        current_data = s.execute(
            text(f"""
                SELECT vendor_id, freight_method, dc_city, effective_from, effective_to, is_active
                FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_id = :contract_id
            """),
            {"contract_id": contract_id},
        ).mappings().first()

        if not current_data:
            return error_response(status_code=404, error="Contract not found.")

        vendor_id = body.get("vendor_id") or current_data["vendor_id"]
        freight_method = (body.get("freight_method") or current_data["freight_method"] or "").upper()
        dc_city = body.get("dc_city") or current_data["dc_city"]
        eff_from_date = eff_from_date or current_data["effective_from"]
        eff_to_date = eff_to_date or current_data["effective_to"]

        overlap_query = text(f"""
            SELECT contract_id
            FROM {secrets.SCHEMA}.contract_mast
            WHERE vendor_id = :vendor_id
              AND freight_method = :freight_method
              AND dc_city = :dc_city
              AND contract_id <> :contract_id
              AND (
                    (:effective_from BETWEEN effective_from AND effective_to)
                    OR (:effective_to BETWEEN effective_from AND effective_to)
                    OR (effective_from BETWEEN :effective_from AND :effective_to)
                    OR (effective_to BETWEEN :effective_from AND :effective_to)
                  )
        """)
        overlap = s.execute(overlap_query, {
            "vendor_id": vendor_id,
            "freight_method": freight_method,
            "dc_city": dc_city,
            "effective_from": eff_from_date,
            "effective_to": eff_to_date,
            "contract_id": contract_id,
        }).mappings().first()

        if overlap:
            existing_from = eff_from_date
            existing_to = eff_to_date
            msg = (
                f"Overlapping contract exists for this vendor and freight method "
                f"({existing_from:%d-%b-%Y} to {existing_to:%d-%b-%Y})."
            )

            # msg = (
            #     f"Overlapping contract exists for Vendor {vendor_id}, "
            #     f"Freight Method {freight_method}, DC {dc_city}."
            # )
            return error_response(status_code=409, error=msg)

        current_date = datetime.now().date()
        if eff_from_date and eff_to_date:
            body["is_active"] = eff_from_date <= current_date <= eff_to_date
        else:
            body["is_active"] = current_data.get("is_active", False)

        svc = ContractService(s, user_id)
        try:
            res, status_code = svc.update(contract_id, body)
        except Exception as e:
            print("❌ Exception in update_contract:", e)
            return error_response(status_code=500, error="Contract update failed.")

        msg = "Approval request raised for Contract update." if status_code == 202 else "Contract update executed."
        return success_response(status_code=status_code, result=res, msg=msg)

# @require_scope([WRITE_CONTRACT])
# def update_contract(**kwargs):
#     body = kwargs.get("payload", {})

#     contract_id = body.get("contract_id")
#     if not contract_id:
#         return error_response(status_code=400, error="Missing contract_id in payload.")

#     effective_from = body.get("effective_from")
#     effective_to = body.get("effective_to")

#     try:
#         eff_from_date = datetime.strptime(effective_from, "%Y-%m-%d").date() if effective_from else None
#         eff_to_date = datetime.strptime(effective_to, "%Y-%m-%d").date() if effective_to else None
#         if eff_from_date and eff_to_date and eff_to_date < eff_from_date:
#             return error_response(400, "Effective To date cannot be earlier than Effective From date")
#     except Exception:
#         return error_response(400, "Invalid date format, expected YYYY-MM-DD")

#     with session_scope() as s:
#         current_data = s.execute(text(f"""
#             SELECT vendor_id, freight_method, dc_city, effective_from, effective_to
#             FROM {secrets.SCHEMA}.contract_mast
#             WHERE contract_id = :contract_id
#         """), {"contract_id": contract_id}).mappings().first()

#         if not current_data:
#             return error_response(404, "Contract not found.")

#         vendor_id = body.get("vendor_id") or current_data["vendor_id"]
#         freight_method = (body.get("freight_method") or current_data["freight_method"] or "").upper()
#         dc_city = body.get("dc_city") or current_data["dc_city"]
#         eff_from_date = eff_from_date or current_data["effective_from"]
#         eff_to_date = eff_to_date or current_data["effective_to"]

#         overlap_query = text(f"""
#             SELECT contract_id
#             FROM {secrets.SCHEMA}.contract_mast
#             WHERE vendor_id = :vendor_id
#               AND freight_method = :freight_method
#               AND dc_city = :dc_city
#               AND contract_id <> :contract_id
#               AND (
#                     (:effective_from BETWEEN effective_from AND effective_to)
#                     OR (:effective_to BETWEEN effective_from AND effective_to)
#                     OR (effective_from BETWEEN :effective_from AND :effective_to)
#                     OR (effective_to BETWEEN :effective_from AND :effective_to)
#                   )
#             """)

#         overlap = s.execute(overlap_query, {
#             "vendor_id": vendor_id,
#             "freight_method": freight_method,
#             "dc_city": dc_city,
#             "effective_from": eff_from_date,
#             "effective_to": eff_to_date,
#             "contract_id": contract_id
#         }).mappings().first()

#         if overlap:
#             msg = (
#                 f"Contract with the same date range already exists for Vendor {vendor_id}, "
#                 f"Freight Method {freight_method}, DC {dc_city}."
#             )
#             return error_response(status_code=409, error=msg)

#         current_date = datetime.now().date()
#         if eff_from_date and eff_to_date:
#             body["is_active"] = eff_from_date <= current_date <= eff_to_date
#         else:
#             body["is_active"] = current_data.get("is_active", False)

#         svc = ContractService(s, 421523)
#         try:
#             res, status_code = svc.update(contract_id, body)
#         except Exception as e:
#             print("❌ Exception in update_contract:", e)
#             return error_response(status_code=500, error="Contract update failed.")

#         msg = "Successfully Updated" if status_code == 200 else "Contract update executed."

#         return success_response(status_code=status_code, result=res, msg=msg)

@require_scope([ALL_ENTITY_SCOPES])
def dc_city_list(**kwargs):
    params = (kwargs.get("params") or {})
    search = params.get("search", "")
    
    where = ["1=1"]

    if search:
        where.append("sup_name ILIKE :search")
        params["search"] = f"%{search}%" 

    where_sql = " AND ".join(where)
    
    with session_scope() as s:
        
        dic_city_sql = text(f"""
            select DISTINCT dc_city from {secrets.MASTER_SCHEMA}.loc WHERE {where_sql};
        """)
        rows = s.execute(dic_city_sql, params).mappings().all()
        dc_city_list_payload = [{
            "cityName":  r["dc_city"],
        } for r in rows]

        return success_response(
            status_code=200,
            result={"cityList": dc_city_list_payload}
        )

@require_scope([WRITE_CONTRACT, WRITE_RATE, WRITE_VEHICLE ])
def pre_signed_post(**kwargs):
    payload = kwargs.get("payload")
    key = payload.get("key")
    # content_type = payload.get("content_type")
    # lambda_ = boto3.client("lambda")
    # fn_arn = "docuverse_uat_v2" 

    payload = kwargs["payload"]
    s3_key = key
    fields={ "Content-Type": payload.get("content_type")}
    Conditions=[
        {"Content-Type": payload.get("content_type")},
    ]
    s3_client = boto3.client("s3", region_name="ap-south-1")
    s3_key = f"""hyperdrive_uat/master/{s3_key}"""
    response = s3_client.generate_presigned_post(
        secrets.HYPERDRIVE_BUCKET,
        s3_key,
        Fields=fields,
        Conditions=Conditions,
        ExpiresIn=300,
    )


    # payload = {
    #     "version": "2.0",
    #     "routeKey": "$default",
    #     "rawPath": "/getPreSignedPostUrl",
    #     "headers": {"content-type": "application/json"},
    #     "requestContext": {"http": {"method": "POST"}},
    #     "body": json.dumps({"key": key, "contentType": content_type}),
    #     "isBase64Encoded": False,
    # }

    # response = lambda_.invoke(
    #     FunctionName=fn_arn,
    #     InvocationType="RequestResponse", 
    #     Payload=json.dumps(payload).encode("utf-8"),
    # )

    # payload_bytes = response["Payload"].read()
    # payload_str = payload_bytes.decode("utf-8")

    # try:
    #     payload = json.loads(payload_str)
    # except json.JSONDecodeError:
    #     payload = payload_str    
    
    print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload)
    # if payload.get("statusCode") == 200:
        # url = payload.get("body").get("result")
    # else:
        # url = None
    
    return success_response(
        status_code=200,
        result=response
    )    

