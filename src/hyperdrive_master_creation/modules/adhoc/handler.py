from app_config.session import session_scope
from utils.http_response import success_response, error_response
from modules.adhoc.service import AdhocTripService, AdhocValidationError
from modules.auth.authentication import require_scope_or_location
from modules.route.service import ConsecutiveStopsError, SameRouteError
from utils.constants import TRIP_WRITE
import traceback



@require_scope_or_location([TRIP_WRITE], module="Trip Management")
def preview_ad_hoc(**kwargs):
    token_data = kwargs.get("token_data") or {}
    payload = kwargs.get("payload") or {}
    user_id = token_data.get("employee_id")
    allowed = kwargs.get("_allowed_locations")

    try:
        # if allowed is not None:
        #     stops = payload.get("stops", [])
        #     allowed_stops = []
        #     if stops:
        #         for stop in stops:
        #             allowed_stops.append(stop.get("loc"))
        #         if set(allowed_stops) != set(allowed):
        #             return error_response(status_code=403, error=f"Forbidden: You do not have permission to create trips from location {allowed_stops}")

        with session_scope() as s:
            svc = AdhocTripService(s, user_id)
            result = svc.preview_ad_hoc_trip(payload)
            return success_response(status_code=200, msg="", result=result)
    except AdhocValidationError as ve:
        return error_response(status_code=400, error="Invalid ad-hoc trip payload.", details=ve.errors)
    except ConsecutiveStopsError:
        return error_response(status_code=400, error="Consecutive duplicate stops are not allowed.")
    except SameRouteError:
        return error_response(status_code=400, error="For a 2-stop route, Source and sink cannot be the same.")
    except Exception as e:
        print("🐍 preview_ad_hoc:", e)
        traceback.print_exc()
        return error_response(status_code=500, error="Error while previewing ad-hoc trip.")

@require_scope_or_location([TRIP_WRITE], module="Trip Management")
def create_ad_hoc(**kwargs):
    """
    POST /adhoc/create
    """
    token_data = kwargs.get("token_data") or {}
    payload = kwargs.get("payload") or {}
    user_id = token_data.get("employee_id")
    allowed = kwargs.get("_allowed_locations")

    try:
        # if allowed is not None:
        #     stops = payload.get("stops", [])
        #     allowed_stops = []
        #     if stops:
        #         for stop in stops:
        #             allowed_stops.append(stop.get("loc"))
        #         if set(allowed_stops) != set(allowed):
        #             return error_response(status_code=403, error=f"Forbidden: You do not have permission to create trips from location {allowed_stops}")

        with session_scope() as s:
            svc = AdhocTripService(s, user_id)
            result, status_code = svc.create_ad_hoc_trip(payload)

            return success_response(
                status_code=status_code,
                msg="Ad-hoc trip created successfully. Pending approval.",
                result=result,
            )

    except ValueError as ve:
        # Validation errors
        return error_response(status_code=400, error=str(ve))

    except ConsecutiveStopsError:
        return error_response(status_code=400, error="Consecutive duplicate stops are not allowed.")
    except SameRouteError:
        return error_response(status_code=400, error="For a 2-stop route, Source and sink cannot be the same.")

    except Exception as e:
        print("🐍 create_ad_hoc | Exception:", e)
        traceback.print_exc()
        return error_response(
            status_code=500,
            error="Something went wrong while creating ad-hoc trip.",
        )

# @require_scope_or_location([TRIP_WRITE], module="Route Management")
# def create_ad_hoc(**kwargs):
#     """
#     Expected body (JSON):
#     {
#         "routeName": "test",
#         "stops": ["1594", "1108"],
#         "estimatedKm": 110.22,
#         "tollCost": 110,
#         "frequency": ["M", "T"],
#         "startDate": "2025-12-31",
#         "endDate": "2025-12-31"
#     }
#     """
#     token_data = kwargs.get("token_data")
#     payload = kwargs.get("payload") or {}
#     user_id = token_data.get("employee_id")
#     try:
#         start_date = datetime.strptime(payload.get("effective_from"), "%Y-%m-%d").date()
#         end_date = datetime.strptime(payload.get("effective_to"), "%Y-%m-%d").date()

#         if start_date > end_date:
#             return error_response(
#                 status_code=400,
#                 error="Invalid date range. Start date cannot be after end date."
#             )

#         stops = payload.get("stops", [])
#         if not stops or len(stops) < 2:
#             return error_response(
#                 status_code=400,
#                 error="At least two stops are required to create a route."
#             )
        
#         trip_name = payload.get("trip_name").strip()
#         with session_scope() as s:
#             if trip_name:
#                 duplicate_sql = text(f"""
#                     SELECT trip_reference FROM {secrets.SCHEMA}.trip
#                     WHERE trip_reference = :trip_name
#                     LIMIT 1
#                 """)

#                 existing = s.execute(duplicate_sql, {"trip_name": trip_name}).mappings().first()
#                 if existing:
#                     return error_response(
#                         status_code=409,
#                         error=f"Trip name '{trip_name}' already exists. Please use a different name."
#                     )
#                 service = TripService(s, user_id)

#                 result, status = service.create_ad_hoc_trip(payload)
#                 return success_response(200, "Ad-Hoc Trip Created Successfully", result)


#     except ValueError as e:
#         return error_response(status_code=400, error=f"Invalid date format: {e}")
#     except TripSubsetOverlap as e:
#         return error_response(status_code=409,error="Overlapping active trips found",details=e.payload)
#     except RouteNameAlreadyExist as e:
#         return error_response(status_code=400, error= f"Trip name '{payload.get('route_name')}' already exists. Please use a different name")

#     except RouteAlreadyExist as e:
#         return error_response(status_code=400, error= f"Trip with same or subset of stores already exists.")
    
#     except Exception as e:
#         print("🐍 File: route/handler.py | create_route | Exception:", e)
#         traceback.print_exc()

#         # Custom handling for duplicate store/subset validation
#         if "subset of store sequence already exists" in str(e).lower():
#             return error_response(
#                 status_code=409,
#                 error="AdHoc creation failed: A trip with the same or subset of stores already exists."
#             )

#         return error_response(status_code=500, error="Something went wrong while creating the route.")
