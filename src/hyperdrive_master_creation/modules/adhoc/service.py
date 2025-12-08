# services/contracts.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.engine import Row, Connection
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from app_config.secrets import secrets
from utils.helper import snake_to_camel_case, camel_to_snake_case, compute_diff_dict
import boto3
import json
from typing import Dict, Any, Tuple, List
import traceback
from modules.approval.service import ApprovalService

class RouteNotFound(Exception):
    pass

class RouteAlreadyExist(Exception):
    pass

class RouteNameAlreadyExist(Exception):
    pass

class TripSubsetOverlap(Exception):
    def __init__(self, conflicts):
        self.conflicts = conflicts

class TripService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def _as_int_loc(self, stop):
        return int(stop["loc"]) if isinstance(stop, dict) else int(stop)

    def create_ad_hoc_trip(self, payload):
        """
        payload expected:
        {
            "stops": [1108, 1594, ...],
            "trip_date": "2025-12-20",
            "adhoc_trip_reason": "...",
            "vehicle_id": null | int,
            "rate_id": null | int
        }
        """

        stops = payload.get("stops", [])
        if not stops or len(stops) < 2:
            raise Exception("At least two stops required")

        requested_stops = set(int(s["loc"]) if isinstance(s, dict) else int(s) for s in stops)

        overlap_sql = text(f"""
            SELECT 
                t.trip_id,
                t.trip_status,
                ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) AS loc_seq
            FROM {secrets.SCHEMA}.trip t
            JOIN {secrets.SCHEMA}.trip_track tt 
                ON t.trip_id = tt.trip_id
            WHERE 
                t.is_active = TRUE
                AND t.trip_status IN ('Created','Assigned','ReadyToDispatch')
            GROUP BY t.trip_id, t.trip_status
        """)

        rows = self.c.execute(overlap_sql).mappings().all()

        conflicts = []
        for r in rows:
            existing_set = set(r["loc_seq"] or [])
            if requested_stops.issubset(existing_set):
                conflicts.append({
                    "tripId": r["trip_id"],
                    "tripStatus": r["trip_status"],
                    "stops": list(existing_set)
                })

        if conflicts:
            raise TripSubsetOverlap(conflicts)

        insert_trip_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip
                (trip_reference, route_id, vehicle_id, rate_id,
                trip_date, toll_cost, adhoc_trip_reason,
                is_adhoc, trip_status, created_at, updated_at, updated_by)
            VALUES
                (:trip_reference, NULL, :vehicle_id, :rate_id,
                :trip_date, :toll_cost, :reason,
                TRUE, 'Created', NOW(), NOW(), :updated_by)
            RETURNING trip_id
        """)

        trip_reference = f"ADHOC-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        trip_row = self.c.execute(
            insert_trip_sql,
            {
                "trip_reference": trip_reference,
                "vehicle_id": payload.get("vehicle_id"),
                "rate_id": payload.get("rate_id"),
                "trip_date": payload.get("trip_date"),
                "toll_cost": payload.get("toll_cost", 0),
                "reason": payload.get("adhoc_trip_reason"),
                "updated_by": self.owner_user_id,
            }
        ).mappings().first()

        if not trip_row:
            raise Exception("Trip could not be created")

        trip_id = trip_row["trip_id"]

        track_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip_track
                (trip_id, loc, sequence_order, updated_by)
            VALUES
                (:trip_id, :loc, :seq, :updated_by)
        """)

        for idx, stop in enumerate(stops, start=1):
            loc = stop["loc"] if isinstance(stop, dict) else stop
            self.c.execute(
                track_sql,
                {
                    "trip_id": trip_id,
                    "loc": int(loc),
                    "seq": idx,
                    "updated_by": self.owner_user_id
                }
            )

        approval_svc = ApprovalService(self.c, self.owner_user_id)
        approval_svc.raise_approval(
            entity_type="trip",
            entity_id=trip_id,
            action_type="create",
            payload_json=payload,
            approver_id=None
        )

        self.c.commit()
        return {"tripId": trip_id, "tripReference": trip_reference}, 200
    
