from .service import FleetService, FleetNotFound
from app_config.session import session_scope
from utils.helper import success_response, error_response
import traceback


def create_fleet(**kwargs):
    """
    Expected body:
    {
        "vehicleNum": "MH12AB3456",
        "vendorId": 2201,
        "vehicleType": "Truck 10T",
        "payloadWt": 10.0,
        "payloadVol": 22.5,
        "lengthFt": 24.0,
        "widthFt": 8.0,
        "heightFt": 8.5,
        "volumeCft": 1632.0,
        "kmType": "per_km",
        "gpsProvider": "MapMyIndia",
        "gpsDeviceNumber": "GPS-1001",
        "isGpsEnabled": true,
        "manufacYear": 2022,
        "regDate": "2022-06-15"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    try:
        with session_scope() as s:
            svc = FleetService(s, 381260)
            res, status_code = svc.create(payload)
            return success_response(status_code=status_code, msg="Fleet created successfully.", result=res)
    except Exception as e:
        print("🐍 fleet/handler.py | create_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, msg="Something went wrong while creating the fleet.", result={"details": str(e)})


def update_fleet(**kwargs):
    """
    Expected body:
    {
        "fleetId": 3051,
        "vehicleType": "Truck 14T",
        "payloadWt": 14.0,
        "payloadVol": 28.0,
        "isGpsEnabled": true,
        "kmType": "trip_rate",
        "regDate": "2023-02-01"
    }
    """
    token_data = kwargs.get("token_data")
    payload = kwargs.get("payload")

    try:
        with session_scope() as s:
            svc = FleetService(s, 381260)
            res, status_code = svc.update(payload)
            return success_response(status_code=status_code, msg="Fleet updated successfully.", result=res)
    except FleetNotFound as e:
        return error_response(status_code=404, msg=str(e))
    except Exception as e:
        print("🐍 fleet/handler.py | update_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, msg="Something went wrong while updating the fleet.", result={"details": str(e)})


def list_fleet(**kwargs):
    """
    Query Params:
    - pageSize
    - page
    - search
    - vendorId
    - vehicleType
    - isActive
    - sortBy
    - sortOrder
    """
    params = kwargs.get("params") or {}
    limit = int(params.get("pageSize", 10))
    offset = int(params.get("page", 1))
    search = params.get("search", "")

    try:
        with session_scope() as s:
            svc = FleetService(s, 421523)
            res, msg, status_code = svc.list(params, limit, offset, search)
            return success_response(status_code=status_code, msg=msg, result=res)
    except Exception as e:
        print("🐍 fleet/handler.py | list_fleet:", e)
        traceback.print_exc()
        return error_response(status_code=500, msg="Something went wrong while fetching fleet list.", result={"details": str(e)})


# def delete_fleet(**kwargs):
#     """
#     Expected body:
#     {
#         "fleetId": 3051,
#         "isActive": false
#     }
#     """
#     token_data = kwargs.get("token_data")
#     payload = kwargs.get("payload")

#     try:
#         with session_scope() as s:
#             svc = FleetService(s, 381260)
#             res, status_code = svc.delete(payload)
#             return success_response(status_code=status_code, msg="Fleet deleted successfully.", result=res)
#     except FleetNotFound as e:
#         return error_response(status_code=404, msg=str(e))
#     except Exception as e:
#         print("🐍 fleet/handler.py | delete_fleet:", e)
#         traceback.print_exc()
#         return error_response(status_code=500, msg="Something went wrong while deleting the fleet.", result={"details": str(e)})
