from app_config.session import session_scope
from utils.http_response import success_response, error_response
from modules.approval.service import ApprovalService
import traceback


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


def lists(**kwargs):
    token = kwargs.get("token_data")
    print("🐍 File: approval/handler.py | Line: 40 | lists ~ token",token)
    params = (kwargs.get("params") or {})
    limit = params.get("pageSize", 10)
    offset = params.get("page", 0)
    search = params.get("search", "")    
    try:
        with session_scope() as s:
            svc = ApprovalService(s, token["employee_id"])
            res, msg, code = svc.lists(params,limit,offset,search)
            return success_response(status_code=code, msg=msg, result=res)
    except Exception as e:
        print("🐍 list_approvals:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Unable to fetch approvals.")


def process(**kwargs):
    """
    Body:
    {
        "approvalId": 501,
        "status": "approved" | "rejected",
        "remarks": "All good."
    }
    """
    body = kwargs.get("payload") or {}
    try:
        with session_scope() as s:
            svc = ApprovalService(s, None)
            res, code = svc.process(
                approval_id=body["approval_id"],
                status=body["status"],
                remarks=body.get("remarks"),
            )
            print("🐍 File: approval/handler.py | Line: 70 | process ~ res",res)
            return success_response(status_code=code, msg=res["msg"], result=res)
    except Exception as e:
        print("🐍 process_approval:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Error processing approval.")
