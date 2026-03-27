from urllib import response
import pandas as pd
import numpy as np
import logging
from sqlalchemy import text
from datetime import timezone, timedelta
from config import *
from utils.funcs import *
from utils.constants import TRIP_WRITE
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip, require_scope_or_location
from utils.http_response import error_response, to_proxy_response

IST = timezone(timedelta(hours=5, minutes=30))

# Logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def make_json_safe(obj):
    if isinstance(obj, dict):
        return {k: make_json_safe(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [make_json_safe(i) for i in obj]
    elif isinstance(obj, (np.integer,)):
        return int(obj)
    elif isinstance(obj, (np.floating,)):
        return float(obj)
    elif isinstance(obj, (np.bool_,)):
        return bool(obj)
    elif pd.isna(obj):
        return None
    return obj

def is_transit_warehouse(conn, loc):
    query = text("SELECT DISTINCT loc_type FROM master.loc WHERE loc = :loc")
    df = pd.read_sql(query, con=conn, params={"loc": loc})
    return not df.empty and df.iloc[0]["loc_type"] == "TRANSIT_WH"


def fetch_lpn_data(conn, loc, store, is_transit_wh):
    shipment_join = ""
    extra_condition = ""

    if is_transit_wh:
        shipment_join = f"""
            INNER JOIN {TRAN_SCHEMA}.shipment sh 
                ON sh.carton = sl.lpn 
                AND sl.item = sh.item 
                AND sh.status IN ('R','C') 
                AND sl.loc = sh.to_loc
        """
        extra_condition = "OR sh.received_date >= CURRENT_DATE - 5"

    query = text(f"""
        SELECT 
            sl.lpn,
            sl.loc,
            sl.store,
            sl.stock_on_hand AS qty,
            sl.item,
            CASE WHEN sl.lpn_type='Al' THEN 'TUB' ELSE 'CASE' END AS type
        FROM {WMS_SCHEMA}.stock_ledger sl 
        LEFT JOIN {HYPERDRIVE_SCHEMA}.veh_loading vl
            ON sl.store=vl.store
            AND sl.lpn=vl.lpn
        INNER JOIN master.loc l ON l.loc=sl.store 
        {shipment_join}
        WHERE sl.loc = :loc
            AND sl.store = :store
            AND sl.wh_loc = 'Store_Bay_Area'
            AND (sl.create_date>=CURRENT_DATE-7 {extra_condition} OR ( l.open_date>CURRENT_DATE-10 AND sl.lpn IN (
                        SELECT
                            sl.lpn FROM {WMS_SCHEMA}.stock_ledger sl
                                LEFT JOIN {HYPERDRIVE_SCHEMA}.veh_loading vl
                                    ON sl.store=vl.store
                                    AND sl.lpn=vl.lpn
                            WHERE
                                sl.loc = :loc
                                AND sl.wh_loc = 'Store_Bay_Area'
                                AND sl.store = :store
                            ORDER BY
                                sl.create_date ASC
                            LIMIT 4000 ))
                    )
            AND vl.lpn IS NULL
    """)

    return pd.read_sql(query, con=conn, params={"loc": loc, "store": store})


def aggregate_lpn(df):
    res_df = (
        df[["lpn", "type", "qty"]]
        .groupby(["lpn", "type"], as_index=False)["qty"]
        .sum()
    )

    # Business rule (keeping your logic)
    res_df["qty"] = res_df["type"].apply(
        lambda t: 1 if t in ["TUB", "CASE"] else res_df["qty"]
    )

    return res_df


@require_scope_or_location([TRIP_WRITE])
def unloaded_lpn_store(event, token_data=None, _is_global=False, _allowed_locations=None):
    try:
        params = event.get("queryStringParameters", {}) or {}
        trip_id = params.get("tripId")
        loc = params.get("loc")
        store = params.get("store")

        if not all([trip_id, loc, store]):
            return error_response("Failed", 400, "Missing required parameters")

        with postgres_c.connect() as conn:

            # Step 1: Check loc type
            is_transit_wh_flag = is_transit_warehouse(conn, loc)

            # Step 2: Fetch LPN data
            lpn_df = fetch_lpn_data(conn, loc, store, is_transit_wh_flag)

            if lpn_df.empty:
                logger.info(f"No data for trip_id={trip_id}, loc={loc}, store={store}")
                return error_response(
                    "Failed",
                    404,
                    details=f"No LPN Store details found for trip ID {trip_id}",
                )

            # Step 4: Aggregate
            res_df = aggregate_lpn(lpn_df)

        response = {
            "status": "success",
            "body": res_df.to_dict("records"),
            "store": store,
            "trip_id": trip_id,
            "lpn_count": res_df["lpn"].notna().sum(),
        }

        safe_response = make_json_safe(response)
        
        logger.info(f"Success for trip_id={trip_id}, loc={loc}, store={store}")
        return to_proxy_response(safe_response)

    except Exception as e:
        logger.exception("Error in unloaded_lpn_store")
        return error_response("Failed", 500, str(e))

@require_scope_or_location([TRIP_WRITE])
def veh_loading_insert(event, token_data=None, _is_global=False, _allowed_locations=None):
    try:
        payload = get_payload(event)

        trip_id = payload.get("tripId")
        loc = payload.get("loc")
        store = payload.get("store")
        details = payload.get("details", [])

        user_id = token_data.get("employee_id") if token_data else "system"
        if not token_data:
            logger.warning("No token_data found; falling back to 'system' user")

        with postgres_c.begin() as connection:

            # 1. Authorization check
            if not _is_global:
                if not is_user_authorized_for_trip(connection, trip_id, _allowed_locations):
                    return error_response(
                        error="Failed",
                        status_code=403,
                        details="Forbidden: You do not have permission to modify this trip."
                    )
                    
            check_trip_status_sql = text(f"""
                SELECT trip_status
                FROM {HYPERDRIVE_SCHEMA}.trip
                WHERE trip_id = :trip_id
            """)

            trip_status = connection.execute(check_trip_status_sql, {"trip_id": trip_id}).scalar()
            
            if trip_status not in ['Assigned']:
                logger.info(f"Trip {trip_id} is in '{trip_status}' status; cannot dispatch LPNs.")
                return error_response(
                    error="Failed",
                    status_code=400,
                    details=f"Cannot modify trip in '{trip_status}' status."
                )

            insert_sql = text(f"""
                INSERT INTO {HYPERDRIVE_SCHEMA}.veh_loading (
                    loc,
                    store,
                    lpn,
                    lpn_qty,
                    trip_id,
                    created_at,
                    updated_at,
                    updated_by
                )
                VALUES (
                    :loc,
                    :store,
                    :lpn,
                    :lpn_qty,
                    :trip_id,
                    timezone('Asia/Kolkata', NOW()),
                    timezone('Asia/Kolkata', NOW()),
                    :updated_by
                )
                ON CONFLICT (trip_id, lpn)
                DO UPDATE SET
                    lpn_qty   = EXCLUDED.lpn_qty,
                    updated_at = timezone('Asia/Kolkata', NOW()),
                    updated_by = EXCLUDED.updated_by
            """)

            batch_params = [
                {
                    "loc": loc,
                    "store": store,
                    "lpn": item["lpn"],
                    "lpn_qty": item["qty"],
                    "trip_id": trip_id,
                    "updated_by": user_id,
                }
                for item in details
            ]

            result = connection.execute(insert_sql, batch_params)
            upserted_count = result.rowcount

        logger.info(f"Upserted {upserted_count} LPNs for trip {trip_id}")

        return to_proxy_response({
            "statusCode": 200,
            "msg": "Success",
            "result": {
                "tripId": trip_id,
                "upsertedCount": upserted_count,
            }
        })

    except Exception as e:
        logger.error(f"Error inserting veh loading: {str(e)}", exc_info=True)
        return error_response("Failed", 500, str(e))