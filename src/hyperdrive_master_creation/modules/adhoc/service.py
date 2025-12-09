
from __future__ import annotations
from typing import Any, Dict, List, Tuple
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app_config.secrets import secrets
from utils.helper import snake_to_camel_case
from modules.approval.service import ApprovalService


class AdhocTripService:
    """
    Service for:
    - Previewing ad-hoc trip overlaps (no DB writes)
    - Creating an ad-hoc trip + raising approval carrying YES/NO + overlap info
    """

    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    # ----------------- Helpers -----------------

    def _normalize_stops_from_payload(self, raw_stops: List[Any]) -> List[Dict[str, Any]]:
        """
        Normalize incoming stops to:
        [
          { "loc": int, "sequenceOrder": 1 },
          { "loc": int, "sequenceOrder": 2 },
          ...
        ]
        Accepts:
        - [int, int, ...]
        - [{"loc": 171}, {"loc": 3093}, ...]
        - mix of both
        """
        norm: List[Dict[str, Any]] = []
        for idx, s in enumerate(raw_stops, start=1):
            if isinstance(s, dict):
                loc = s.get("loc")
            else:
                loc = s
            if loc is None:
                continue
            try:
                loc_int = int(str(loc))
            except Exception:
                continue
            norm.append({"loc": loc_int, "sequenceOrder": idx})
        return norm

    def _fetch_loc_meta(self, loc_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        """
        Load location metadata (name, city) for all involved loc IDs.
        Adjust 'city' column name if your table uses a different one.
        """
        if not loc_ids:
            return {}

        unique_ids = list({int(x) for x in loc_ids})
        sql = text(f"""
            SELECT loc, loc_name, city
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE loc = ANY(:ids)
        """)
        rows = self.c.execute(sql, {"ids": unique_ids}).mappings().all()

        meta: Dict[int, Dict[str, Any]] = {}
        for r in rows:
            loc = int(r["loc"])
            meta[loc] = {
                "name": r.get("loc_name"),
                "city": r.get("city"),
            }
        return meta

    def _load_active_trip_tracks(self) -> List[Dict[str, Any]]:
        """
        Load all active trips + their tracks for statuses:
        Created, Assigned, ReadyToDispatch, R2D (if used).
        We don't filter by overlap here; we'll do it in Python.
        """
        sql = text(f"""
            SELECT 
                t.trip_id,
                t.trip_status,
                t.is_adhoc,
                tt.track_id,
                tt.loc,
                tt.sequence_order
            FROM {secrets.SCHEMA}.trip t
            JOIN {secrets.SCHEMA}.trip_track tt 
              ON t.trip_id = tt.trip_id
            WHERE 
                COALESCE(t.is_active, TRUE) = TRUE
                AND t.trip_status IN ('Created', 'Assigned', 'ReadyToDispatch', 'R2D')
                AND COALESCE(tt.is_active, TRUE) = TRUE
            ORDER BY t.trip_id, tt.sequence_order
        """)
        return [dict(r) for r in self.c.execute(sql).mappings().all()]

    def _group_trip_tracks(self, rows: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
        """
        Group raw trip/track rows into:
        {
          trip_id: {
            "tripId": ...,
            "tripStatus": ...,
            "isAdhoc": bool,
            "stops": [{loc, sequenceOrder}, ...]
          },
          ...
        }
        """
        grouped: Dict[int, Dict[str, Any]] = {}
        for r in rows:
            tid = int(r["trip_id"])
            if tid not in grouped:
                grouped[tid] = {
                    "tripId": tid,
                    "tripStatus": r["trip_status"],
                    "isAdhoc": bool(r.get("is_adhoc")),
                    "stops": [],
                }
            grouped[tid]["stops"].append({
                "loc": int(r["loc"]),
                "sequenceOrder": int(r["sequence_order"]),
            })
        return grouped

    # ----------------- Core Overlap Logic -----------------

    def _compute_overlap(
        self,
        user_stops_norm: List[Dict[str, Any]],
    ) -> Tuple[
        List[Dict[str, Any]],      # overlappingTrips with stops + flags
        Dict[str, List[Dict[str, Any]]]  # userStopsClassification
    ]:
        """
        Implements:
        5) If requested stops are 2 → compare only trips with 2 stops.
        6) If requested stops > 2 → ignore first and last stop for overlap comparison.
        """

        if not user_stops_norm or len(user_stops_norm) < 2:
            # No meaningful overlap
            return [], {"overlappingStops": [], "nonOverlappingStops": user_stops_norm}

        user_full_locs = [s["loc"] for s in user_stops_norm]
        user_len = len(user_full_locs)

        # Effective comparison set
        if user_len == 2:
            compare_locs = set(user_full_locs)
            compare_on_full_len = True
        else:
            # Ignore first & last (source/destination)
            inner = user_full_locs[1:-1]
            compare_locs = set(inner)
            compare_on_full_len = False

        # Load all active trips + tracks
        raw_rows = self._load_active_trip_tracks()
        grouped_trips = self._group_trip_tracks(raw_rows)

        # Build a master list of all locs (for name/city lookup)
        all_loc_ids: List[int] = list(user_full_locs)
        for trip in grouped_trips.values():
            for s in trip["stops"]:
                all_loc_ids.append(s["loc"])

        loc_meta = self._fetch_loc_meta(all_loc_ids)

        overlapping_trips: List[Dict[str, Any]] = []

        # Build candidate trips based on rules
        for tid, trip in grouped_trips.items():
            stops = trip["stops"]
            trip_locs = [s["loc"] for s in stops]

            # Rule: if user len == 2 → only compare trips with exactly 2 stops
            if compare_on_full_len and len(trip_locs) != 2:
                continue

            # Overlap = intersection between compare_locs and trip locs
            overlap_set = compare_locs.intersection(set(trip_locs))
            if not overlap_set:
                continue

            # Build stop list with name/city + isOverlapping
            enriched_stops: List[Dict[str, Any]] = []
            for s in stops:
                loc = s["loc"]
                meta = loc_meta.get(loc, {})
                is_overlapping = loc in overlap_set
                enriched_stops.append({
                    "loc": loc,
                    "name": meta.get("name") or "None",
                    "city": meta.get("city") or "None",
                    "sequenceOrder": s["sequenceOrder"],
                    "isOverlapping": is_overlapping,
                })

            overlapping_trips.append({
                "tripId": trip["tripId"],
                "tripStatus": trip["tripStatus"],
                "stops": enriched_stops,
            })

        # ---- Classify user stops (overlapping vs non overlapping) ----
        overlapping_user_stops: List[Dict[str, Any]] = []
        non_overlapping_user_stops: List[Dict[str, Any]] = []

        # Build a set of locs that are overlapping anywhere in trips
        overlapping_locs_global = set()
        for trip in overlapping_trips:
            for s in trip["stops"]:
                if s["isOverlapping"]:
                    overlapping_locs_global.add(s["loc"])

        for s in user_stops_norm:
            loc = s["loc"]
            meta = loc_meta.get(loc, {})
            is_overlap_here = (
                (loc in overlapping_locs_global)
                and (not compare_on_full_len and loc in compare_locs or compare_on_full_len)
            )
            item = {
                "loc": loc,
                "name": meta.get("name") or "None",
                "city": meta.get("city") or "None",
            }
            if is_overlap_here:
                overlapping_user_stops.append(item)
            else:
                non_overlapping_user_stops.append(item)

        user_classification = {
            "overlappingStops": overlapping_user_stops,
            "nonOverlappingStops": non_overlapping_user_stops,
        }

        return overlapping_trips, user_classification


    def preview_ad_hoc_trip(self, payload: Dict[str, Any]):
        """
        PREVIEW API:
        - Validates adhoc payload
        - Computes overlapping trips
        - Returns UI-ready structure
        - Does NOT modify DB
        - Does NOT raise approval
        """

        errors, norm_stops = self._validate_adhoc_payload(payload)
        if errors:
            return {
                "valid": False,
                "errors": errors,
                "requestedTrip": {
                    "tripName": payload.get("trip_name") or payload.get("tripName"),
                    "stops": payload.get("stops") or [],
                },
            }, 400

        user_locs = [s["loc"] for s in norm_stops]
        user_set = set(user_locs)
        stop_count = len(norm_stops)

        if stop_count == 2:
            comp_set = user_set
            exact_len_required = True
        else:
            middle = user_locs[1:-1]
            comp_set = set(middle)
            exact_len_required = False

        trips_sql = text(f"""
            SELECT 
                t.trip_id,
                t.trip_reference,
                ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) AS loc_seq
            FROM {secrets.SCHEMA}.trip t
            JOIN {secrets.SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id
            WHERE 
                t.is_active = TRUE
                AND t.trip_status IN ('Created','Assigned','ReadyToDispatch')
            GROUP BY t.trip_id, t.trip_reference
        """)

        rows = self.c.execute(trips_sql).mappings().all()

        overlapping_trips = []
        non_overlapping_trips = []

        for r in rows:
            t_id = r["trip_id"]
            seq = r["loc_seq"] or []
            seq_set = set(seq)

            if exact_len_required and len(seq) != 2:
                non_overlapping_trips.append(r)
                continue

            overlap_stops = []
            for loc in seq:
                if loc in comp_set:
                    overlap_stops.append(loc)

            if overlap_stops:
                overlapping_trips.append({
                    "tripId": t_id,
                    "tripName": r["trip_reference"],
                    "overlapStops": overlap_stops
                })
            else:
                non_overlapping_trips.append(r)

        loc_details_sql = text("""
            SELECT loc, loc_name AS name
            FROM master.loc
            WHERE loc = ANY(:loc_ids)
        """)

        all_locs = list(user_set)
        details_map = {}
        if all_locs:
            loc_rows = self.c.execute(loc_details_sql, {"loc_ids": all_locs}).mappings().all()
            for lr in loc_rows:
                details_map[int(lr["loc"])] = lr["name"]

        enriched_requested = []
        for s in norm_stops:
            enriched_requested.append({
                "loc": s["loc"],
                "sequence_order": s["sequence_order"],
                "name": details_map.get(s["loc"], "Unknown"),
                "isOverlapping": s["loc"] in comp_set
            })

        return {
            "valid": True,
            "errors": {},
            "requestedTrip": {
                "tripName": payload.get("trip_name") or payload.get("tripName"),
                "stops": enriched_requested,
            },
            "overlappingTrips": overlapping_trips,
            "nonOverlappingTrips": non_overlapping_trips,
            "userStopsClassification": {
                "overlapLocIds": list(comp_set),
                "nonOverlapLocIds": list(user_set - comp_set),
            }
        }, 200

    def create_ad_hoc_trip(self, payload: Dict[str, Any]):
        """
        This endpoint:
        - Validates (safety net)
        - Creates a technical route_mast WITHOUT approval
        - Inserts store_sequence_mast stops
        - Creates the adhoc trip using that route_id
        - Inserts trip_track rows
        - Raises approval for adhoc YES/NO processing
        """
        errors, norm_stops = self._validate_adhoc_payload(payload)
        if errors:
            return {
                "error": "Invalid ad-hoc trip payload.",
                "fieldErrors": errors
            }, 400

        trip_name = payload.get("trip_name") or payload.get("tripName")
        trip_date = payload.get("trip_date") or datetime.utcnow().date()

        # ----------------------------------------------------
        # 1) AUTO-CREATE ROUTE MAST FOR THIS ADHOC TRIP
        # ----------------------------------------------------
        auto_route_name = f"{trip_name} - Adhoc"

        est_km  = payload.get("estimated_km") or payload.get("estimatedKm") or 0
        est_time = payload.get("estimated_time") or payload.get("estimatedTime") or 0
        toll_cost = payload.get("toll_cost") or payload.get("tollCost") or 0

        # Route dates same as trip date (Q1 = C)
        eff_from = str(trip_date)
        eff_to = str(trip_date)

        route_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name, est_km, toll_cost, frequency,
                effective_from, effective_to,
                is_active, approval_status,
                created_by, updated_by,
                source_loc, sink_dest, est_time)
            VALUES
                (:route_name, :est_km, :toll_cost, NULL,
                :eff_from, :eff_to,
                TRUE, 'approved',
                :created_by, :updated_by,
                :source_loc, :sink_dest, :est_time)
            RETURNING route_id
        """)

        route_row = self.c.execute(
            route_sql,
            {
                "route_name": auto_route_name,
                "est_km": est_km,
                "toll_cost": toll_cost,
                "eff_from": eff_from,
                "eff_to": eff_to,
                "created_by": self.owner_user_id,
                "updated_by": str(self.owner_user_id),
                "source_loc": norm_stops[0]["loc"],
                "sink_dest": norm_stops[-1]["loc"],
                "est_time": est_time,
            },
        ).mappings().first()

        if not route_row:
            raise RuntimeError("Failed to auto-create route for adhoc trip.")

        route_id = route_row["route_id"]

        # ----------------------------------------------------
        # 2) Insert store_sequence_mast for this route
        # ----------------------------------------------------
        insert_seq_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.store_sequence_mast
                (route_id, loc, sequence_order, distance_prev, time_prev, updated_by)
            VALUES
                (:route_id, :loc, :sequence_order, 0, 0, :updated_by)
        """)

        for s in norm_stops:
            self.c.execute(
                insert_seq_sql,
                {
                    "route_id": route_id,
                    "loc": s["loc"],
                    "sequence_order": s["sequence_order"],
                    "updated_by": str(self.owner_user_id),
                },
            )

        # ----------------------------------------------------
        # 3) Create the adhoc trip using this new route_id
        # ----------------------------------------------------
        trip_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip
                (trip_reference, route_id, trip_date,
                toll_cost, is_adhoc, trip_status,
                trip_source, created_at, updated_at,
                updated_by, is_active)
            VALUES
                (:trip_reference, :route_id, :trip_date,
                :toll_cost, TRUE, 'Created',
                'adhoc', NOW(), NOW(),
                :updated_by, TRUE)
            RETURNING trip_id
        """)

        trip_row = self.c.execute(
            trip_sql,
            {
                "trip_reference": trip_name,
                "route_id": route_id,   # Q4 = YES
                "trip_date": trip_date,
                "toll_cost": toll_cost,
                "updated_by": str(self.owner_user_id),
            },
        ).mappings().first()

        if not trip_row:
            raise RuntimeError("Failed to create adhoc trip.")

        trip_id = trip_row["trip_id"]

        # ----------------------------------------------------
        # 4) Insert trip_track rows
        # ----------------------------------------------------
        track_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip_track
                (trip_id, loc, sequence_order, updated_by, is_active)
            VALUES
                (:trip_id, :loc, :sequence_order, :updated_by, TRUE)
        """)

        for s in norm_stops:
            self.c.execute(
                track_sql,
                {
                    "trip_id": trip_id,
                    "loc": s["loc"],
                    "sequence_order": s["sequence_order"],
                    "updated_by": str(self.owner_user_id),
                },
            )

        # ----------------------------------------------------
        # 5) Raise approval for the YES/NO decision
        # ----------------------------------------------------
        adhoc_action = (payload.get("adhoc_action") or payload.get("adhocAction") or "").upper()
        overlap_trip_ids = payload.get("overlapTripIds") or []
        overlap_stops_by_trip = payload.get("overlapStopsByTrip") or {}

        approval_payload = {
            "trip_id": trip_id,
            "is_adhoc": True,
            "adhoc_action": adhoc_action,
            "overlap_trip_ids": overlap_trip_ids,
            "overlap_stops_by_trip": overlap_stops_by_trip,
        }

        approval_svc = ApprovalService(self.c, self.owner_user_id)
        approval_svc.raise_approval(
            entity_type="trip",
            entity_id=trip_id,
            action_type="create",
            payload_json=approval_payload,
            approver_id=payload.get("approver_id"),
        )

        self.c.commit()

        return {
            "tripId": trip_id,
            "routeId": route_id,
            "status": "pendingApproval",
        }, 200
