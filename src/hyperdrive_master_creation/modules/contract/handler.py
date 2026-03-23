from .service import ContractService
from app_config.session import session_scope
from datetime import datetime, timezone, timedelta
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3
from utils.constants import (
CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
)
from modules.auth.authentication import require_scope_or_location
from utils.helper import get_dc_cities_for_locations

ALL_ENTITY_SCOPES = [
    CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
    RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
    ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
    VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
]

def query_suppliers(session, *, active_contracts=False, vendor_id=None, limit=100, offset=0, search=""):
    """
    Pure data function — no HTTP formatting.
    Returns (rows, total) for suppliers that are FMS vendors.
    """
    where = ["is_fms_vendor = TRUE"]
    params = {"limit": int(limit), "offset": int(offset)}
    join_contract_sql = ""
    if vendor_id is not None:
        where.append("supplier = :vendor_id")
        params["vendor_id"] = vendor_id
    if search:
        where.append("sup_name ILIKE :search")
        params["search"] = f"%{search}%" 

    if active_contracts:
        join_contract_sql = f"INNER JOIN {secrets.SCHEMA}.contract_mast cm ON cm.vendor_id = s.supplier"
        where.append("cm.is_active = TRUE and cm.approval_status in ('approved','Approved')")
    where_sql = " AND ".join(where)

    suppliers_sql = text(f"""
        SELECT DISTINCT supplier, sup_name
        FROM {secrets.MASTER_SCHEMA}.supplier s
        {join_contract_sql}
        WHERE {where_sql}
        ORDER BY sup_name
        LIMIT :limit OFFSET :offset
    """)

    count_sql = text(f"""
        SELECT COUNT(DISTINCT supplier)::bigint AS c
        FROM {secrets.MASTER_SCHEMA}.supplier s
        {join_contract_sql}
        WHERE {where_sql}
    """)

    rows = session.execute(suppliers_sql, params).mappings().all()
    total = session.execute(count_sql, params).scalar() or 0
    return rows, total

@require_scope_or_location(ALL_ENTITY_SCOPES)
def supplier_list(**kwargs):
    params = (kwargs.get("params") or {})
    vendor_id = params.get("vendor_id")
    limit = params.get("page_size", 100)
    offset = params.get("page", 0)
    search = params.get("search", "")
    active_contracts = params.get("active_contracts", False)
    with session_scope() as s:
        rows, total = query_suppliers(s, active_contracts=active_contracts, vendor_id=vendor_id,limit=limit, offset=offset, search=search)

        supplier_list_payload = [{
            "supplier": r["supplier"],
            "supName":  r["sup_name"],
        } for r in rows]

        return success_response(
            status_code=200,
            result={"supplierList": supplier_list_payload, "count": int(total)}
        )

@require_scope_or_location([CONTRACT_WRITE], module="Contract Management")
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
        "contract_name": body.get("contract_name").strip(),
        "dc_city": body.get("dc_city"),
        "s3_file_name": s3_file_name,
        "created_by": user_id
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

    current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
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

        name_check_sql = text(f"""
            SELECT contract_id 
            FROM {secrets.SCHEMA}.contract_mast
            WHERE contract_name = :contract_name
            LIMIT 1
        """)

        existing_name = s.execute(name_check_sql, {"contract_name": payload["contract_name"].strip()}).mappings().first()
        if existing_name:
            return error_response(status_code=409, error=f"Contract name '{payload['contract_name']}' already exists. Please use a different name.")
        
        svc = ContractService(s, user_id)
        res, status_code = svc.create(payload)

        if status_code == 409:
            # msg = "Active contract already exists for this vendor and freight method."
            return error_response(status_code=status_code, error=res)
        elif status_code == 200:
            msg = "Successfully Created"
        else:
            msg = "Contract creation failed."

        return success_response(status_code=status_code, msg=msg, result=res)

@require_scope_or_location([CONTRACT_VIEW, CONTRACT_WRITE],module="Contract Management")
def list_contracts(**kwargs):
    params = (kwargs.get("params") or {})
    limit = params.get("page_size", 10)
    offset = params.get("page", 0)
    search = params.get("search", "")
    user_id = kwargs.get("token_data").get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")
    with session_scope() as s:
        dc_city_list_payload = get_dc_cities_for_locations(s, allowed_locations)
        if dc_city_list_payload:
            params["dc_city_list"] = dc_city_list_payload
        svc = ContractService(s, user_id)
        res, msg, status_code = svc.list(params,limit,offset,search)

        return success_response(
            status_code=status_code,
            result=res
        )

@require_scope_or_location([CONTRACT_WRITE], module="Contract Management")
def update_contract(**kwargs):
    """
    Handles contract update request — validates overlap, triggers approval.
    """
    body = kwargs.get("payload", {})
    contract_id = body.get("contract_id")
    user_id = kwargs.get("token_data").get("employee_id")
    allowed = kwargs.get("_allowed_locations")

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
        fetch_current = s.execute(
            text(f"SELECT dc_city FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
            {"cid": contract_id}
        ).mappings().first()

        if not fetch_current:
             return error_response(status_code=404, error="Contract not found.")

        if allowed is not None:
             current_dc = fetch_current["dc_city"]
             if str(current_dc) not in set(map(str, allowed)):
                  return error_response(status_code=403, error=f"Forbidden: You do not have permission to update contracts for DC {current_dc}")
        
        if "dc_city" in body and allowed is not None:
             new_dc = body["dc_city"]
             if str(new_dc) not in set(map(str, allowed)):
                  return error_response(status_code=403, error=f"Forbidden: You do not have permission to set DC to {new_dc}")


        if "contract_name" in body and body.get("contract_name").strip():
            new_name = body["contract_name"].strip()
            name_check_sql = text(f"""
                SELECT contract_id FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_name = :name
                AND contract_id <> :cid
                LIMIT 1
            """)

            existing = s.execute(
                name_check_sql,
                {"name": new_name, "cid": contract_id}
            ).mappings().first()

            if existing:
                return error_response(
                    status_code=409,
                    error=f"Contract name '{new_name}' already exists. Please use a different name."
                )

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

        current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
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
        if status_code == 202:
            return success_response(status_code=status_code, result=res, msg="Approval request raised for Contract update.")
        elif status_code == 200:
            return success_response(status_code=status_code, result=res, msg="Contract update executed.")
        elif status_code == 409:
            return error_response(status_code=status_code, error=f"Contract name already exists.")
            

@require_scope_or_location([ALL_ENTITY_SCOPES])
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
            SELECT DISTINCT dc_city
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE {where_sql}
            UNION
            SELECT DISTINCT loc_name AS dc_city
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE loc_type = 'TRANSIT_WH'
            AND {where_sql}
        """)   
        
        rows = s.execute(dic_city_sql, params).mappings().all()
        dc_city_list_payload = [{
            "cityName":  r["dc_city"],
        } for r in rows]

        return success_response(
            status_code=200,
            result={"cityList": dc_city_list_payload}
        )

@require_scope_or_location([CONTRACT_WRITE, RATE_WRITE, VEHICLE_WRITE], module="updates")
def pre_signed_post(**kwargs):
    payload = kwargs.get("payload")
    key = payload.get("key")

    payload = kwargs["payload"]
    s3_key = key
    fields={ "Content-Type": payload.get("content_type")}
    Conditions=[
        {"Content-Type": payload.get("content_type")},
    ]
    s3_client = boto3.client("s3", region_name="ap-south-1")
    s3_key = f"""{secrets.HYPERDRIVE_FOLDER}/master/{s3_key}"""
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

