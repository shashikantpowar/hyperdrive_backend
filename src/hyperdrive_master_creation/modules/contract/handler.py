from .service import ContractService
from app_config.session import session_scope
from datetime import datetime
from utils.helper import error_response, success_response, snake_to_camel_case
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3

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

def contract_create(**kwargs):
    """
    Expected body (JSON):
    {
      "vendorId": 111,
      "freightMethod": "FR" | "PKM" | "MGPKM",
      "effectiveFrom": "2025-09-01"
      "effectiveTo":   "2025-12-31"
      "contractDetails": "...", 
    }
    """
    body = kwargs.get("payload")
    print("🐍 File: contract/handler.py | Line: 18 | contract_create ~ body",body)
    vendor_id = body.get("vendor_id")
    freight_method = (body.get("freight_method") or "").upper()
    s3_file_name = body.get("s3_file_name")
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

    current_date = datetime.now().date()
    effective_from_date = datetime.strptime(payload["effective_from"], "%Y-%m-%d").date()
    effective_to_date = datetime.strptime(payload["effective_to"], "%Y-%m-%d").date()

    current_date = datetime.now().date()
    if effective_to_date < effective_from_date:
        return success_response(status_code=404, msg="Effective To date cannot be greater than Effective From date")
    
    if effective_from_date <= current_date <= effective_to_date:
        payload["is_active"] = True
    else:
        payload["is_active"] = False
        
    with session_scope() as s:
        vendor_rows, _ = query_suppliers(s, vendor_id=vendor_id, limit=1, offset=0)
        if not vendor_rows:
            return success_response(status_code=404, msg="Vendor not found or not an FMS vendor")

        svc = ContractService(s, 421523)
        res, status_code = svc.create(payload)
        if status_code == 409:
            msg = "Active contract already exists for this vendor and freight method."
        elif status_code == 200:
            msg = "Successfully Created"
        else:
            msg = ""
            
        return success_response(status_code=status_code,msg=msg,result=res)

def list_contracts(**kwargs):
    params = (kwargs.get("params") or {})
    limit = params.get("pageSize", 10)
    offset = params.get("page", 0)
    search = params.get("search", "")

    with session_scope() as s:
        svc = ContractService(s, 421523)
        res, msg, status_code = svc.list(params,limit,offset,search)

        return success_response(
            status_code=status_code,
            result=res
        )
    
def update_contract(**kwargs):
    body = kwargs.get("payload", {})
    print("🐍 File: contract/handler.py | update_contract ~ body", body)

    contract_id = body.get("contract_id")
    if not contract_id:
        return error_response(status_code=400, error="Missing contract_id in payload.")

    effective_from = body.get("effective_from")
    effective_to = body.get("effective_to")

    try:
        current_date = datetime.now().date()
        if effective_from and effective_to:
            effective_from_date = datetime.strptime(effective_from, "%Y-%m-%d").date()
            effective_to_date = datetime.strptime(effective_to, "%Y-%m-%d").date()

            if effective_to_date < effective_from_date:
                return error_response(
                    status_code=400,
                    error="Effective To date cannot be earlier than Effective From date."
                )

            # Auto-determine active status
            if effective_from_date <= current_date <= effective_to_date:
                body["is_active"] = True
            else:
                body["is_active"] = False
    except ValueError:
        return error_response(
            status_code=400,
            error="Invalid date format. Expected YYYY-MM-DD."
        )

    # --- Proceed with update ---
    with session_scope() as s:
        svc = ContractService(s, 421523)
        try:
            res, status_code = svc.update(contract_id, body)
        except Exception as e:
            print("❌ Exception in update_contract:", e)
            return error_response(status_code=500, error="Contract update failed.")

        if status_code == 409:
            msg = "Active contract already exists for this vendor and freight method."
        elif status_code == 200:
            msg = "Successfully Updated"
        else:
            msg = "Contract update executed."

        return success_response(
            status_code=status_code,
            result=res,
            msg=msg
        )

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

