# from .service import NotificationService
# from app_config.session import session_scope
# from utils.http_response import success_response, error_response
# import traceback


# # @require_scope([NOTIFICATION_VIEW])
# def list_notifications(**kwargs):
#     params = kwargs.get("params") or {}
#     token_data = kwargs.get("token_data")
#     user_id = token_data.get("employee_id")

#     limit = int(params.get("page_size", 20))
#     page = int(params.get("page", 1))
#     unread_only = str(params.get("unreadOnly", "false")).lower() == "true"
#     offset = (page - 1) * limit

#     try:
#         with session_scope() as s:
#             svc = NotificationService(s, user_id)
#             res, msg, code = svc.list(
#                 limit=limit,
#                 offset=offset,
#                 unread_only=unread_only
#             )
#             return success_response(status_code=code, msg=msg, result=res)

#     except Exception as e:
#         print("🐍 notification/handler.py | list_notifications:", e)
#         traceback.print_exc()
#         return error_response(status_code=500, error="Failed to fetch notifications")


# def mark_notification_read(**kwargs):
#     token_data = kwargs.get("token_data")
#     user_id = token_data.get("employee_id")
#     payload = kwargs.get("payload") or {}
#     nid = payload.get("notificationId")

#     if not nid:
#         return error_response(status_code=400, error="notificationId is required")

#     try:
#         with session_scope() as s:
#             svc = NotificationService(s, user_id)
#             svc.mark_read(int(nid))
#             s.commit()

#         return success_response(
#             status_code=200,
#             msg="Notification marked as read"
#         )

#     except Exception as e:
#         print("🐍 notification/handler.py | mark_notification_read:", e)
#         traceback.print_exc()
#         return error_response(status_code=500, error="Failed to update notification")
