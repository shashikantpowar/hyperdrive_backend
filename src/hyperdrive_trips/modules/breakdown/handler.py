import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
import math
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_or_location
from .service import BreakdownProcess


@require_scope_or_location([TRIP_WRITE], module="Breakdown Management")
def update_trip_breakdown_vehicle(**kwargs):
    print("🐍 File: breakdown/handler.py | Line: 18 | undefined ~ kwargs",kwargs)
    payload = kwargs.get("event")
    token_data = kwargs.get("token_data")
    user_id = token_data.get("employee_id")
    fleet_id = payload.get("vehicle_id")
    trip_id = payload.get("trip_id")
    contract_id = payload.get("contract_id")
    action = payload.get("action")
    allowed_locations = kwargs.get("_allowed_locations")

    try:
        with DBSession() as session:
            bdp = BreakdownProcess(session, user_id, allowed_locations)
            if action == "assign":
                result = bdp.assign(fleet_id, trip_id, contract_id)
            elif action == "remove":
                result = bdp.remove(trip_id, contract_id)
        return success_response(msg="Updated successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))
    
@require_scope_or_location([TRIP_WRITE], module="Breakdown Management")
def create_brkdown_trip(**kwargs):
    payload = kwargs.get("event")
    print("🐍 File: breakdown/handler.py | Line: 43 | create_brkdown_trip ~ payload",payload)
    token_data = kwargs.get("token_data")
    user_id = token_data.get("employee_id")
    trip_id = payload.get("trip_id")
    vehicle_id = payload.get("vehicle_id")
    covered_kms = payload.get("covered_kms")
    new_vehicle_number = payload.get("new_vehicle_number")
    allowed_locations = kwargs.get("_allowed_locations")
    try:
        with DBSession() as session:
            bdp = BreakdownProcess(session, user_id, allowed_locations, token_data)
            result = bdp.create_breakdown_trip(trip_id, vehicle_id, covered_kms, new_vehicle_number)
        return success_response(msg="Updated successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))
    