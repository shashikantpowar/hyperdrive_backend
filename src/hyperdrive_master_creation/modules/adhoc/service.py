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
    def __init__(self, payload):
        self.payload = payload

class TripService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def _as_int_loc(self, stop):
        return int(stop["loc"]) if isinstance(stop, dict) else int(stop)

    def _fetch_loc_metadata(self, loc_ids):
        if not loc_ids:
            return {}

        q = text("""
            SELECT loc, loc_name, dc_city
            FROM master.loc
            WHERE loc IN :locs
        """)

        rows = self.c.execute(q, {"locs": tuple(loc_ids)}).mappings().all()
        return {int(r["loc"]): {"name": r["loc_name"], "city": r["dc_city"]} for r in rows}

    def create_ad_hoc_trip(self, payload):
        stops = payload.get("stops", [])
        if not stops or len(stops) < 2:
            raise Exception("At least two stops are required")

        user_seq = [int(s["loc"]) for s in stops]
        user_stop_set = set(user_seq)

        loc_meta = self._fetch_loc_metadata(user_seq)

        overlap_sql = text(f"""
            SELECT 
                t.trip_id,
                t.trip_status,
                ARRAY_AGG(DISTINCT tt.loc ORDER BY tt.sequence_order) AS loc_seq
            FROM {secrets.SCHEMA}.trip t
            JOIN {secrets.SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id
            WHERE 
                t.is_active = TRUE
                AND t.trip_status IN ('Created','Assigned','ReadyToDispatch')
            GROUP BY t.trip_id, t.trip_status
        """)

        rows = self.c.execute(overlap_sql).mappings().all()

        overlapping_trips = []
        overlapping_stops = set()

        for r in rows:
            existing_list = r["loc_seq"] or []
            existing_set = set(existing_list)

            intersection = user_stop_set.intersection(existing_set)

            if intersection:
                # Add trip to overlapping list
                trip_data = {
                    "tripId": r["trip_id"],
                    "tripStatus": r["trip_status"],
                    "stops": []
                }

                for idx, loc in enumerate(existing_list, start=1):
                    trip_data["stops"].append({
                        "loc": loc,
                        "name": loc_meta.get(loc, {}).get("name"),
                        "city": loc_meta.get(loc, {}).get("city"),
                        "sequenceOrder": idx,
                        "isOverlapping": loc in intersection
                    })

                overlapping_trips.append(trip_data)
                overlapping_stops |= intersection

        # If ANY overlap → return UI-style modal data
        if overlapping_trips:
            response_payload = {
                "overlappingTrips": overlapping_trips,
                "userStopsClassification": {
                    "overlappingStops": [
                        {
                            "loc": loc,
                            "name": loc_meta.get(loc, {}).get("name"),
                            "city": loc_meta.get(loc, {}).get("city")
                        }
                        for loc in user_seq if loc in overlapping_stops
                    ],
                    "nonOverlappingStops": [
                        {
                            "loc": loc,
                            "name": loc_meta.get(loc, {}).get("name"),
                            "city": loc_meta.get(loc, {}).get("city")
                        }
                        for loc in user_seq if loc not in overlapping_stops
                    ]
                }
            }

            raise TripSubsetOverlap(response_payload)

        # ------------------------------------------------------------------
        # 2️⃣ NO OVERLAP → CREATE TRIP
        # ------------------------------------------------------------------
        trip_reference = f"ADHOC-{datetime.now().strftime('%Y%m%d%H%M%S')}"

        insert_trip_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip
                (trip_reference, route_id, vehicle_id, rate_id, trip_date,
                 toll_cost, adhoc_trip_reason, is_adhoc, trip_status,
                 created_at, updated_at, updated_by)
            VALUES
                (:ref, NULL, :vehicle, :rate, :date,
                 :toll_cost, :reason, TRUE, 'Created',
                 NOW(), NOW(), :updated_by)
            RETURNING trip_id
        """)

        trip_row = self.c.execute(
            insert_trip_sql,
            {
                "ref": trip_reference,
                "vehicle": payload.get("vehicle_id"),
                "rate": payload.get("rate_id"),
                "date": payload.get("trip_date"),
                "toll_cost": payload.get("toll_cost", 0),
                "reason": payload.get("adhoc_trip_reason"),
                "updated_by": self.owner_user_id
            }
        ).mappings().first()

        if not trip_row:
            raise Exception("Trip creation failed")

        trip_id = trip_row["trip_id"]

        insert_track_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip_track
                (trip_id, loc, sequence_order, updated_by)
            VALUES
                (:trip, :loc, :seq, :updated)
        """)

        for idx, stop in enumerate(stops, start=1):
            self.c.execute(
                insert_track_sql,
                {
                    "trip": trip_id,
                    "loc": int(stop["loc"]),
                    "seq": idx,
                    "updated": self.owner_user_id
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

        return {"tripId": trip_id,"tripReference": trip_reference}, 200
