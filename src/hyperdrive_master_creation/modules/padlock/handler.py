from .service import PadlockService
from app_config.session import session_scope
from utils.http_response import success_response, error_response
import traceback

def create_padlock(**kwargs):
    payload = kwargs.get("payload")
    token_data = kwargs.get("token_data")
    user_id = token_data.get("employee_id") if token_data else None

    try:
        with session_scope() as s:
            svc = PadlockService(s, user_id)
            result = svc.upsert(payload)
            s.commit()
            return success_response(status_code=200, result=result, msg=f"Padlock master {result['action']} successfully")
            
    except Exception as e:
        print(f"Error in create_padlock_master: {e}")
        traceback.print_exc()
        if hasattr(e, 'status_code') and hasattr(e, 'message'):
           return error_response(status_code=e.status_code, error=e.message)
        return error_response(status_code=500, error=f"Error in create_padlock_master: {e}")
