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
from modules.auth.authentication import require_scope_or_location
from utils.helper import get_dc_cities_for_locations

ANY_ENTITY_SCOPES = [
    CONTRACT_WRITE, CONTRACT_VIEW, CONTRACT_APPROVE, 
    RATE_APPROVE, RATE_VIEW, RATE_WRITE, 
    ROUTE_APPROVE, ROUTE_VIEW, ROUTE_WRITE,
    VEHICLE_APPROVE, VEHICLE_VIEW, VEHICLE_WRITE, 
]

APPROVAL_SCOPE_TO_ENTITY = {
    "contract_approve": "contract",
    "rate_approve": "rate",
    "route_approve": "route",
    "veh_approve": "fleet",
    "rate_write": "rate",
    "contract_write": "contract",
    "route_write": "route",
    "veh_write": "fleet",
    "trip_approval": "trip",
    "trip_approve": "adhoctrip",
}


APPROVAL_MAPPINGS = {
    "contract_approve": "contract",
    "rate_approve": "rate",
    "veh_approve": "fleet",
    "route_approve": "route",
    "trip_approval": "trip",
    "trip_approve": "adhoctrip",
}

def get_approver_entities_from_token(token: dict) -> set[str]:
    """
    Returns a set like {'contract', 'rate'} for which the user has any *_approve scope.
    Checks both global resources and per-location permissions.
    """
    permissions = (token or {}).get("permissions") or {}
    entities = set()

    # --- Global resources ---
    resources = permissions.get("resources") or []
    for scope, etype in APPROVAL_SCOPE_TO_ENTITY.items():
        if scope == "trip_approval" and "trip_approve" in resources:
            entities.add(etype)
        if scope in resources:
            entities.add(etype)

    # --- Per-location permissions ---
    location_permissions = permissions.get("locationPermissions") or {}
    for loc_scopes in location_permissions.values():
        for scope, etype in APPROVAL_SCOPE_TO_ENTITY.items():
            if scope == "trip_approval" and "trip_approve" in resources:
                entities.add(etype)
            if scope in loc_scopes:
                entities.add(etype)

    return entities

@require_scope_or_location([CONTRACT_WRITE, RATE_WRITE, ROUTE_WRITE, VEHICLE_WRITE],module="Approval Management")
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



@require_scope_or_location([ANY_ENTITY_SCOPES],module="Approval Management")
def lists(**kwargs):
    
    token = kwargs.get("token_data") or {}
    params = (kwargs.get("params") or {})
    user_id = token.get("employee_id")
    permissions = token.get("permissions")
    all_access = permissions.get("allAccess")
    user_filter = False

    try:
        limit  = int(params.get("page_size", 10)) or 10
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


    approver_entities = get_approver_entities_from_token(token)
    print("🐍 File: approval/handler.py | Line: 131 | lists ~ approver_entities",approver_entities)
    has_approver_scope = len(approver_entities) > 0
    permissions = token.get("permissions") or {}
    if permissions.get("allAccess"):
        approver_entities = {"contract", "rate", "route", "fleet", "trip", "adhoctrip"}
        has_approver_scope = True

    if entity_type and has_approver_scope and (entity_type not in approver_entities):
        return success_response(
            status_code=200,
            msg="",
            result={"approvalList": [], "count": 0}
        )

    if has_approver_scope:
        effective_entity_types = {entity_type} if entity_type else approver_entities
        user_filter = False
    else:
        effective_entity_types = None
        user_filter = True

    try:
        with session_scope() as s:
            svc = ApprovalService(s, token.get("employee_id"))
            res, msg, code = svc.lists(
                params={
                    "status": status,
                    "entity_type": entity_type,
                    "entity_types": effective_entity_types,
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

@require_scope_or_location([CONTRACT_APPROVE, RATE_APPROVE, ROUTE_APPROVE, VEHICLE_APPROVE],module="Approval Management")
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