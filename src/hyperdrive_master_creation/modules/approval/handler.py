from app_config.session import session_scope
from utils.http_response import success_response, error_response
from modules.approval.service import ApprovalService
import traceback
from utils.constants import (
CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
)
from modules.auth.authentication import require_scope, require_scope_for_any_location

ANY_ENTITY_SCOPES = [
    CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
    RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
    ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
    VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
]

@require_scope([CONTRACT_WRITE, RATE_WRITE, ROUTE_WRITE, VEHICLE_WRITE],module="raise approvals")
def raise_approval(**kwargs):
    """
    Body:
    {
        "entityType": "contract",
        "entityId": 123,
        "actionType": "update",
        "payload": {...},
        "approverId": 381260
    }
    """
    token = kwargs.get("token_data")
    body = kwargs.get("payload") or {}

    try:
        with session_scope() as s:
            svc = ApprovalService(s, token["employee_id"])
            res, status = svc.raise_approval(
                entity_type=body["entityType"],
                entity_id=body["entityId"],
                action_type=body.get("actionType", "update"),
                payload_json=body["payload"],
                approver_id=body["approverId"],
            )
            return success_response(status_code=status, msg="Approval created.", result=res)
    except Exception as e:
        print("🐍 raise_approval:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Error while creating approval request.")


APPROVAL_MAPPINGS = {
    "contract_approve": "contract",
    "rate_approve": "rate",
    "veh_approve": "fleet",
    "route_approve": "route",
}

@require_scope([ANY_ENTITY_SCOPES],module="list approvals")
def lists(**kwargs):
    
    token = kwargs.get("token_data") or {}
    params = (kwargs.get("params") or {})
    user_id = token.get("employee_id")
    permissions = token.get("permissions")
    all_access = permissions.get("allAccess")
    user_filter = False
    # if not all_access:
    #     resources = permissions.get("resources")
    #     entity_types = []
    #     for scope in resources:
    #         entity_types.append(APPROVAL_MAPPINGS.get(scope))
    # if all(e is None for e in entity_types):
    #     user_filter = True
    try:
        limit  = int(params.get("pageSize", 10)) or 10
    except Exception:
        limit = 10

    try:
        page   = int(params.get("page", 1)) or 1
    except Exception:
        page = 1
    offset = (page - 1) * limit

    search       = (params.get("search") or "").strip()
    status       = (params.get("status") or "").strip() or None   
    entity_type  = (params.get("entity_type") or "").strip() or None
    sort_by      = (params.get("sort_by") or "").strip() or None 
    sort_order   = (params.get("sort_order") or "").strip().upper() or None

    vendor_id        = params.get("vendor_id")
    freight_method   = (params.get("freight_method") or "").strip() or None
    dc_city          = (params.get("dc_city") or "").strip() or None

    # if entity_type not in entity_types and not user_filter:
    #     return success_response(status_code=200, msg="", result=[])

    try:
        with session_scope() as s:
            svc = ApprovalService(s, token.get("employee_id"))
            res, msg, code = svc.lists(
                params={
                    "status": status,
                    "entity_type": entity_type,
                    "vendor_id": vendor_id,
                    "freight_method": freight_method,
                    "dc_city": dc_city,
                    "sort_by": sort_by,
                    "sort_order": sort_order,
                    "user_id":user_id,
                    "user_filter":user_filter
                },
                limit=limit,
                offset=offset,
                search=search,
            )
            return success_response(status_code=code, msg=msg, result=res)
    except Exception as e:
        print("🐍 list_approvals error:", e)
        return error_response(status_code=500, error="Unable to fetch approvals.")

@require_scope([CONTRACT_APPROVE, RATE_APPROVE, ROUTE_APPROVE, VEHICLE_APPROVE],module="process approvals")
def process(**kwargs):
    """
    Handles both single and group approval processing.

    Body:
    {
        "approvalId": 11,                       # for single
        "approvalGroupId": 1111,                # for group
        "status": "approved" | "rejected",
        "remarks": "All verified and approved."
    }
    """
    body = kwargs.get("payload") or {}
    token_data = kwargs.get("token_data")
    user_id = token_data.get("employee_id")
    try:
        approval_goup_id = body.get("approval_goup_id")
        single_id = body.get("approval_id")
        status = body.get("status")
        remarks = body.get("remarks")

        if not status:
            return error_response(status_code=400, error="Missing status field.")

        with session_scope() as s:
            svc = ApprovalService(s, None)

            if approval_goup_id:
                res, code = svc.process_group(
                    approval_ids=approval_goup_id,
                    status=status,
                    remarks=remarks,
                    approver_id = user_id
                )
            elif single_id:
                res, code = svc.process_single(
                    approval_id=single_id,
                    status=status,
                    remarks=remarks,
                    approver_id = user_id
                )
            else:
                return error_response(status_code=400, error="Either approval Id or approval group Id must be provided.")

            return success_response(status_code=code, msg=res.get("msg", ""), result=res)

    except Exception as e:
        print("🐍 process_approval:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Error processing approval.")