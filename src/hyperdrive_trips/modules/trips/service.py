

import boto3
from typing import Any, Dict, List
import json 
from datetime import datetime, timezone, timedelta
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
from utils.http_response import *

class TripService:
    def __init__(self, session, user_id):
        self.c = session
        self.owner_user_id = user_id

    def add_stops(self, payload: Dict[str, Any]):

        trip_id = payload.get("trip_id") or payload.get("tripId")
        if not trip_id:
            raise ValueError("tripId is required.")

        estimated_km = payload.get("estimated_km") or payload.get("estimatedKm") or 0
        toll_cost_payload = payload.get("toll_cost") or payload.get("tollCost")
        
        trip_data_sql = text(f"""
            SELECT t.rate_id, t.contract_id, t.route_id, t.toll_cost as existing_toll,
                   cm.freight_method, rtm.trip_rate, rtm.per_km_rate, rtm.mg_amount, rtm.min_guarantee_km
            FROM {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN {HYPERDRIVE_SCHEMA}.rate_mast rtm ON t.rate_id = rtm.rate_id
            LEFT JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON t.contract_id = cm.contract_id
            WHERE t.trip_id = :tid AND t.is_active = TRUE
        """)
        trip_row = self.c.execute(trip_data_sql, {"tid": trip_id}).mappings().first()
        if not trip_row:
            raise ValueError(f"Trip {trip_id} not found or inactive.")
        
        rate_id = trip_row["rate_id"]
        
        update_params = {
            "estimated_km": float(estimated_km),
            "updated_by": str(self.owner_user_id),
            "trip_id": trip_id
        }
        
        set_clauses = [
            "manual_rev_km = :estimated_km",
            "rev_km = :estimated_km",
            "updated_by = :updated_by",
            "updated_at = timezone('Asia/Kolkata', NOW())"
        ]
        
        if rate_id:
            freight_method = trip_row["freight_method"]
            trip_rate = float(trip_row["trip_rate"] or 0)
            per_km_rate = float(trip_row["per_km_rate"] or 0)
            mg_amount = float(trip_row["mg_amount"] or 0)
            min_guarantee_km = float(trip_row["min_guarantee_km"] or 1)
            
            manual_rev_cost = 0.0
            if freight_method == 'FR':
                manual_rev_cost = trip_rate
            elif freight_method == 'PKM':
                manual_rev_cost = float(estimated_km) * per_km_rate
            else:
                manual_rev_cost = (mg_amount / min_guarantee_km) * float(estimated_km)
            
            toll_to_use = float(toll_cost_payload if toll_cost_payload is not None else (trip_row["existing_toll"] or 0))
            tot_trip_cost = manual_rev_cost + toll_to_use
            
            update_params.update({
                "manual_rev_cost": manual_rev_cost,
                "tot_trip_cost": tot_trip_cost,
                "toll_cost": toll_to_use
            })
            set_clauses.append("manual_rev_cost = :manual_rev_cost")
            set_clauses.append("tot_trip_cost = :tot_trip_cost")
            set_clauses.append("toll_cost = :toll_cost")

        update_trip_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET {", ".join(set_clauses)}
            WHERE trip_id = :trip_id
        """)
        self.c.execute(update_trip_sql, update_params)

        raw_stops = payload.get("stops") or []
        stops = self._normalize_adhoc_stops(raw_stops)

        delete_track_sql = text(f"DELETE FROM {HYPERDRIVE_SCHEMA}.trip_track WHERE trip_id = :tid")
        self.c.execute(delete_track_sql, {"tid": trip_id})

        insert_track_sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip_track (
                trip_id, loc, sequence_order, loc_type, status, is_active, updated_by, updated_at
            ) VALUES (
                :trip_id, :loc, :seq, :loc_type, 'Pending', TRUE, :user_id, timezone('Asia/Kolkata', NOW())
            )
        """)
        
        for i, s in enumerate(stops):
            loc_type = "stop"
            if i == 0:
                loc_type = "source"
            elif i == len(stops) - 1:
                loc_type = "sink"
            
            self.c.execute(insert_track_sql, {
                "trip_id": trip_id,
                "loc": s["loc"],
                "seq": s["sequence_order"],
                "loc_type": loc_type,
                "user_id": str(self.owner_user_id)
            })

        self.c.commit()
        return {"tripId": int(trip_id), "status": "updated"}, 200

    def _normalize_adhoc_stops(self, raw_stops: List[Any]) -> List[Dict[str, Any]]:
        """
        Normalizes stops into:
        [
          {"loc": 171, "sequence_order": 1, "distance_prev": 0.0, "time_prev": 0},
          ...
        ]
        """
        if not raw_stops or len(raw_stops) < 2:
            raise ValueError("At least two stops are required.")

        norm: List[Dict[str, Any]] = []
        last_loc = None
        for idx, s in enumerate(raw_stops, start=1):
            if isinstance(s, dict):
                try:
                    loc = int(s.get("loc") or s.get("stopCode"))
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid stop at index {idx}: 'loc' is required.")
                distance_prev = float(s.get("distancePrev", 0) or 0)
                time_prev = int(s.get("timePrev", 0) or 0)
            else:
                try:
                    loc = int(s)
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid stop value at index {idx}.")
                distance_prev = 0.0
                time_prev = 0

            if last_loc is not None and loc == last_loc:
                raise ValueError(f"Consecutive stops cannot be the same (Stop {loc}).")
            
            last_loc = loc

            norm.append({
                "loc": loc,
                "sequence_order": idx,
                "distance_prev": distance_prev,
                "time_prev": time_prev,
            })
        return norm
