# modules/adhoc/service.py

from __future__ import annotations

from typing import Any, Dict, List
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app_config.secrets import secrets
from utils.helper import snake_to_camel_case


class AdhocValidationError(Exception):
    """Raised when ad-hoc trip payload is invalid."""

    def __init__(self, errors: Dict[str, str]):
        super().__init__("Invalid ad-hoc trip payload")
        self.errors = errors


class AdhocTripService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def _normalize_stops(self, payload: Dict[str, Any]) -> List[Dict[str, int]]:
        """
        Normalize stops into:
        [
          {"loc": 171, "sequence_order": 1},
          {"loc": 4065, "sequence_order": 2},
          ...
        ]
        """
        raw_stops = payload.get("stops") or []
        norm: List[Dict[str, int]] = []

        for idx, s in enumerate(raw_stops, start=1):
            if isinstance(s, dict):
                loc = s.get("loc")
            else:
                loc = s

            if loc is None or loc == "":
                raise AdhocValidationError({"stops": "Each stop must have a 'loc' value."})

            try:
                loc_int = int(loc)
            except (TypeError, ValueError):
                raise AdhocValidationError({"stops": "All stop 'loc' values must be integers."})

            norm.append({
                "loc": loc_int,
                "sequence_order": idx,
            })

        return norm

    def _validate_adhoc_payload(self, payload: Dict[str, Any]) -> List[Dict[str, int]]:
        """
        Validate incoming ad-hoc preview payload.
        - Raises AdhocValidationError on any problem.
        - Returns normalized stops on success.
        """
        errors: Dict[str, str] = {}

        trip_name = payload.get("trip_name") or payload.get("tripName")
        if not trip_name or not str(trip_name).strip():
            errors["tripName"] = "Trip name is required."

        stops = payload.get("stops")
        if not isinstance(stops, list) or len(stops) < 2:
            errors["stops"] = "At least two stops are required to preview ad-hoc trip."

        if errors:
            raise AdhocValidationError(errors)

        norm_stops = self._normalize_stops(payload)
        if len(norm_stops) < 2:
            raise AdhocValidationError({"stops": "At least two valid stops are required."})

        return norm_stops

    def preview_ad_hoc_trip(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        PREVIEW API (service layer):
        - Validates payload (raises AdhocValidationError on error)
        - Computes overlapping trips using rules:
            * If user stops == 2 → only compare with trips with exactly 2 stops
            * If user stops > 2 → ignore user first & last while computing overlap set
        - Returns:
          {
            "requestedTrip": {
              "tripName": "...",
              "stops": [
                {"loc": ..., "sequence_order": ..., "name": "...", "isOverlapping": true/false},
                ...
              ]
            },
            "overlappingTrips": [
              {
                "tripId": ...,
                "tripName": "...",
                "stops": [
                  {"loc": ..., "sequence_order": ..., "name": "...", "isOverlapping": true/false},
                  ...
                ]
              },
              ...
            ]
          }
        - DOES NOT:
            * modify DB
            * raise approval
        """

        # 1) Validate + normalize
        norm_stops = self._validate_adhoc_payload(payload)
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
                AND t.trip_status IN ('Created','Assigned','R2D')
            GROUP BY t.trip_id, t.trip_reference
        """)

        rows = self.c.execute(trips_sql).mappings().all()
        trips: List[Dict[str, Any]] = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in rows
        ]

        overlapping_raw: List[Dict[str, Any]] = []
        for r in trips:
            seq = r.get("locSeq") or []
            if not isinstance(seq, list):
                continue

            if exact_len_required and len(seq) != 2:
                continue

            has_overlap = any((loc in comp_set) for loc in seq)
            if not has_overlap:
                continue

            overlapping_raw.append(r)

        all_loc_ids: set[int] = set(user_locs)
        for t in overlapping_raw:
            for loc in t.get("locSeq") or []:
                try:
                    all_loc_ids.add(int(loc))
                except (TypeError, ValueError):
                    continue

        loc_name_map: Dict[int, str] = {}
        if all_loc_ids:
            loc_details_sql = text(f"""
                SELECT loc, loc_name AS name
                FROM {secrets.MASTER_SCHEMA}.loc
                WHERE loc = ANY(:loc_ids)
            """)
            loc_rows = self.c.execute(
                loc_details_sql,
                {"loc_ids": list(all_loc_ids)},
            ).mappings().all()
            for lr in loc_rows:
                try:
                    loc_int = int(lr["loc"])
                except (TypeError, ValueError):
                    continue
                loc_name_map[loc_int] = lr["name"]

        enriched_requested: List[Dict[str, Any]] = []
        for s in norm_stops:
            loc = s["loc"]
            enriched_requested.append({
                "loc": loc,
                "sequence_order": s["sequence_order"],
                "name": loc_name_map.get(loc, "Unknown"),
                "isOverlapping": (loc in comp_set),
            })

        overlapping_trips: List[Dict[str, Any]] = []
        for t in overlapping_raw:
            seq = t.get("locSeq") or []
            trip_stops: List[Dict[str, Any]] = []

            for idx, loc in enumerate(seq, start=1):
                try:
                    loc_int = int(loc)
                except (TypeError, ValueError):
                    loc_int = loc

                trip_stops.append({
                    "loc": loc_int,
                    "sequence_order": idx,
                    "name": loc_name_map.get(loc_int, "Unknown"),
                    "isOverlapping": (loc_int in comp_set),
                })

            overlapping_trips.append({
                "tripId": t["tripId"],
                "tripName": t["tripReference"],
                "stops": trip_stops,
            })

        trip_name = payload.get("trip_name") or payload.get("tripName")

        return {
            "requestedTrip": {
                "tripName": trip_name,
                "stops": enriched_requested,
            },
            "overlappingTrips": overlapping_trips,
        }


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
