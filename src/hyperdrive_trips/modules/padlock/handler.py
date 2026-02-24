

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
from .service import PadlockProcess

@require_scope_or_location([TRIP_WRITE], module="Padlock Management")
def assign_padlock(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("event")
    user_id = token_data.get("employee_id")
    asset_id = payload.get("asset_id")
    trip_id = payload.get("trip_id")
    allowed_locations = kwargs.get("_allowed_locations")

    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id, allowed_locations)
            result = pp.assign(trip_id, asset_id)
        return success_response(msg="Assigned successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))

@require_scope_or_location([TRIP_WRITE], module="Padlock Management")
def open_padlock(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("event")
    user_id = token_data.get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")
    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id, allowed_locations)
            result = pp.open(payload)
            # print(error, "Open padlock result")
            print(result, "Open padlock result")

        return success_response(msg="Success", result=result)

    except Exception as error:
        print(error, "Open padlock response")
        return error_response(error=str(error))

@require_scope_or_location([TRIP_WRITE], module="Padlock Management")
def update_padlock_status(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("event")
    user_id = token_data.get("employee_id")
    allowed_locations = kwargs.get("_allowed_locations")
    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id, allowed_locations)
            result = pp.update(payload)
        return success_response(msg="Success", result=result)

    except Exception as error:
        return error_response(error=str(error))

@require_scope_or_location([TRIP_WRITE], module="Padlock Management")
def un_assign_padlock(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("event")
    user_id = token_data.get("employee_id")
    asset_id = payload.get("asset_id")
    trip_id = payload.get("trip_id")
    allowed_locations = kwargs.get("_allowed_locations")

    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id, allowed_locations)
            result = pp.unassign(trip_id, asset_id)
        return success_response(msg="Assigned successfully",result=result)
    except Exception as error:
        return error_response(error=str(error))

@require_scope_or_location([TRIP_WRITE], module="Padlock Management")
def store_padlock_open_log(**kwargs):
    token_data = kwargs.get("token_data")
    payload = kwargs.get("event")
    user_id = token_data.get("employee_id")
    try:
        with DBSession() as session:
            pp = PadlockProcess(session, user_id, None)
            result = pp.store_open_call(payload)
        return success_response(msg="Logged successfully", result=result)
    except Exception as error:
        return error_response(error=str(error))
