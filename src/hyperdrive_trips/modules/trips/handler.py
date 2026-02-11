

import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
from utils.http_response import *
from utils.constants import TRIP_WRITE
from auth import require_scope_or_location
from .service import TripService


@require_scope_or_location([TRIP_WRITE], module="Trip Management")
def add_stops(**kwargs):
    """
    POST /add_stops
    """
    token_data = kwargs.get("token_data") or {}
    payload = kwargs.get("payload") or {}
    user_id = token_data.get("employee_id")

    try:
        with session_scope() as s:
            svc = TripService(s, user_id)
            result, status_code = svc.add_stops(payload)

            return success_response(
                status_code=status_code,
                msg="Trip stops updated successfully.",
                result=result,
            )

    except ValueError as ve:
        return error_response(status_code=400, error=str(ve))
    except Exception as e:
        print("🐍 add_stops | Exception:", e)
        return error_response(
            status_code=500,
            error="Something went wrong while updating trip stops.",
        )