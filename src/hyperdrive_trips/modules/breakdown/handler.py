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
from .service import BreakdownProcess, PadlockProcess


@require_scope_or_location(["view_route"])
def update_trip_breakdown_vehicle(event, token_data):
    user_id = token_data.get("user_id")
    payload = event.get("body")
    fleet_id = payload.get("vehicle_id")
    trip_id = payload.get("trip_id")
    action = payload.get("action")

    try:
        with DBSession() as session:
            bdp = BreakdownProcess(session, user_id)
            if action == "assign":
                result = bdp.assign(fleet_id, trip_id)
            elif action == "remove":
                result = bdp.remove(fleet_id, trip_id)                
        return success_response(msg="Updated successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))
    

@require_scope_or_location([TRIP_WRITE])
def assign_padlock(event, token_data):

    user_id = token_data.get("user_id")
    payload = event.get("body")
    asset_id = payload.get("asset_id")
    trip_id = payload.get("trip_id")

    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id)
            result = pp.assign(trip_id, asset_id)
        return success_response(msg="Assigned successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))

@require_scope_or_location([TRIP_WRITE])
def open_padlock(event, token_data):

    user_id = token_data.get("user_id")
    payload = event.get("body")

    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id)
            result = pp.open(payload)

        return success_response(msg="Success", result=result)

    except Exception as error:
        return error_response(error=str(error))
