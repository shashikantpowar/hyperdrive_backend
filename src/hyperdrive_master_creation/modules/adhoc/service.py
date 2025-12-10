# modules/adhoc/service.py

from __future__ import annotations

from typing import Any, Dict, List
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app_config.secrets import secrets
from utils.helper import snake_to_camel_case
from modules.approval.service import ApprovalService
from datetime import datetime, date
from sqlalchemy.exc import IntegrityError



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


    # def create_ad_hoc_trip(self, payload: Dict[str, Any]) -> Dict[str, Any]:
    #     """
    #     CREATE AD-HOC TRIP API:
    #     - Inserts trip + trip_track immediately with approval_status = 'pending'
    #     - Does NOT apply YES/NO logic now
    #     - Creates approval_queue entry with resolution + overlapping trips
    #     - Approval will later apply the non-op / cancellation effects

    #     Payload contains:
    #         tripName, stops, estimatedKm, tollCost, effectiveFrom, effectiveTo,
    #         resolution (YES/NO), overlappingTrips
    #     """

    #     trip_name = payload.get("tripName") or payload.get("trip_name")
    #     stops = payload.get("stops") or []
    #     resolution = payload.get("resolution")
    #     overlappingTrips = payload.get("overlappingTrips") or []

    #     if not trip_name:
    #         raise Exception("Trip name is required.")
    #     if not stops or len(stops) < 2:
    #         raise Exception("At least two stops are required.")
    #     if resolution not in ("YES", "NO"):
    #         raise Exception("resolution must be YES or NO")

    #     insert_trip_sql = text(f"""
    #         INSERT INTO {secrets.SCHEMA}.trip (
    #             trip_reference,
    #             trip_name,
    #             estimated_km,
    #             toll_cost,
    #             effective_from,
    #             effective_to,
    #             approval_status,
    #             created_by,
    #             is_active
    #         ) VALUES (
    #             :trip_reference,
    #             :trip_name,
    #             :estimated_km,
    #             :toll_cost,
    #             :effective_from,
    #             :effective_to,
    #             'pending',
    #             :created_by,
    #             TRUE
    #         )
    #         RETURNING trip_id
    #     """)

    #     new_trip_reference = f"ADHOC-{self.owner_user_id}"

    #     trip_id = self.c.execute(insert_trip_sql, {
    #         "trip_reference": new_trip_reference,
    #         "trip_name": trip_name,
    #         "estimated_km": payload.get("estimatedKm"),
    #         "toll_cost": payload.get("tollCost"),
    #         "effective_from": payload.get("effectiveFrom"),
    #         "effective_to": payload.get("effectiveTo"),
    #         "created_by": self.owner_user_id,
    #     }).scalar()

    #     insert_track_sql = text(f"""
    #         INSERT INTO {secrets.SCHEMA}.trip_track (
    #             trip_id,
    #             sequence_order,
    #             loc,
    #             distance_prev,
    #             time_prev
    #         ) VALUES (
    #             :trip_id,
    #             :sequence_order,
    #             :loc,
    #             :distance_prev,
    #             :time_prev
    #         )
    #     """)

    #     for idx, stop in enumerate(stops, start=1):
    #         self.c.execute(insert_track_sql, {
    #             "trip_id": trip_id,
    #             "sequence_order": idx,
    #             "loc": stop.get("loc"),
    #             "distance_prev": stop.get("distancePrev") or 0,
    #             "time_prev": stop.get("timePrev") or 0
    #         })

    #     approval_payload = {
    #         "type": "adhoc_trip_resolution",
    #         "resolution": resolution,
    #         "overlappingTrips": overlappingTrips,
    #         "adhocTripId": trip_id,
    #         "adhocTripName": trip_name
    #     }

    #     insert_approval_sql = text(f"""
    #         INSERT INTO {secrets.SCHEMA}.approval_queue (
    #             entity_type,
    #             entity_id,
    #             action_type,
    #             payload_json,
    #             status,
    #             requester_id
    #         ) VALUES (
    #             'trip',
    #             :trip_id,
    #             'create',
    #             :payload_json,
    #             'pending',
    #             :requester_id
    #         )
    #     """)

    #     self.c.execute(insert_approval_sql, {
    #         "trip_id": trip_id,
    #         "payload_json": approval_payload,
    #         "requester_id": self.owner_user_id
    #     })

    #     self.c.commit()

    #     return {
    #         "message": "Ad-Hoc trip created and sent for approval.",
    #         "tripId": trip_id,
    #         "approvalPayload": approval_payload
    #     }


    def _normalize_adhoc_stops(self, raw_stops: List[Any]) -> List[Dict[str, Any]]:
        """
        Normalizes stops into:
        [
          {"loc": 171, "sequence_order": 1, "distance_prev": 0.0, "time_prev": 0},
          ...
        ]
        distance_prev / time_prev are optional and default to 0.
        """
        if not raw_stops or len(raw_stops) < 2:
            raise ValueError("At least two stops are required for an ad-hoc trip.")

        norm: List[Dict[str, Any]] = []
        for idx, s in enumerate(raw_stops, start=1):
            if isinstance(s, dict):
                try:
                    loc = int(s.get("loc"))
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid stop at index {idx}: 'loc' is required and must be numeric.")
                distance_prev = float(s.get("distancePrev", 0) or 0)
                time_prev = int(s.get("timePrev", 0) or 0)
            else:
                # raw integer / string loc
                try:
                    loc = int(s)
                except (TypeError, ValueError):
                    raise ValueError(f"Invalid stop value at index {idx}: must be loc id or object with 'loc'.")
                distance_prev = 0.0
                time_prev = 0

            norm.append(
                {
                    "loc": loc,
                    "sequence_order": idx,
                    "distance_prev": distance_prev,
                    "time_prev": time_prev,
                }
            )
        return norm

    def _get_or_create_adhoc_route(
        self,
        *,
        trip_name: str,
        stops: List[Dict[str, Any]],
        effective_from: datetime.date,
        effective_to: datetime.date,
        estimated_km: float | int | None,
        toll_cost: float | int | None,
        estimated_time: int | None,
        explicit_route_name: str | None = None,
    ) -> int:
        """
        For ad-hoc trips:
        - Try to find an existing route with EXACT loc sequence and overlapping dates.
        - If found, reuse that route_id.
        - Else create a new route_mast + store_sequence_mast.
        - DOES NOT raise approval for route.
        """
        ordered_locs = [s["loc"] for s in stops]

        # 1) Try to find existing exact-sequence route with overlapping dates
        existing_routes_sql = text(f"""
            SELECT s.route_id,
                   ARRAY_AGG(s.loc ORDER BY s.sequence_order) AS store_seq,
                   r.effective_from::date AS eff_from,
                   r.effective_to::date   AS eff_to
            FROM {secrets.SCHEMA}.store_sequence_mast s
            JOIN {secrets.SCHEMA}.route_mast r
              ON r.route_id = s.route_id
             AND NOT (:eff_to < r.effective_from OR :eff_from > r.effective_to)
            GROUP BY s.route_id, r.effective_from, r.effective_to
        """)

        rows = (
            self.c.execute(
                existing_routes_sql,
                {"eff_from": effective_from, "eff_to": effective_to},
            )
            .mappings()
            .all()
        )

        for r in rows:
            seq = list(r["store_seq"] or [])
            if seq == ordered_locs:
                # ✅ Exact match found: reuse
                return int(r["route_id"])

        # 2) No existing exact match: create a new route (NO approval)
        source_loc = ordered_locs[0]
        sink_dest = ordered_locs[-1]

        route_name = (
            explicit_route_name
            or f"Adhoc-{trip_name}"
            or f"Adhoc-{source_loc}-{sink_dest}"
        )

        insert_route_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name,
                 est_km,
                 toll_cost,
                 frequency,
                 effective_from,
                 effective_to,
                 is_active,
                 created_by,
                 updated_by,
                 source_loc,
                 sink_dest,
                 est_time)
            VALUES
                (:route_name,
                 :est_km,
                 :toll_cost,
                 :frequency,
                 :effective_from,
                 :effective_to,
                 TRUE,
                 :created_by,
                 :updated_by,
                 :source_loc,
                 :sink_dest,
                 :est_time)
            RETURNING route_id
        """)

        try:
            route_row = (
                self.c.execute(
                    insert_route_sql,
                    {
                        "route_name": route_name,
                        "est_km": float(estimated_km or 0),
                        "toll_cost": float(toll_cost or 0),
                        "frequency": None,  # Ad-hoc: no frequency
                        "effective_from": effective_from,
                        "effective_to": effective_to,
                        "created_by": self.owner_user_id,
                        "updated_by": str(self.owner_user_id),
                        "source_loc": source_loc,
                        "sink_dest": sink_dest,
                        "est_time": estimated_time,
                    },
                )
                .mappings()
                .first()
            )
        except IntegrityError as e:
            self.c.rollback()
            error_text = str(e.orig)
            # In case of duplicate route_name, surface a clear error
            if "uniq_route_name" in error_text:
                raise ValueError(
                    f"Route name '{route_name}' already exists. Please use a different name for ad-hoc route."
                )
            raise

        if not route_row:
            raise RuntimeError("Failed to create ad-hoc route.")

        route_id = int(route_row["route_id"])

        # Insert store sequence
        insert_stop_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.store_sequence_mast
                (route_id,
                 loc,
                 sequence_order,
                 distance_prev,
                 time_prev,
                 updated_by)
            VALUES
                (:route_id,
                 :loc,
                 :sequence_order,
                 :distance_prev,
                 :time_prev,
                 :updated_by)
        """)

        for s in stops:
            self.c.execute(
                insert_stop_sql,
                {
                    "route_id": route_id,
                    "loc": s["loc"],
                    "sequence_order": s["sequence_order"],
                    "distance_prev": s["distance_prev"],
                    "time_prev": s["time_prev"],
                    "updated_by": str(self.owner_user_id),
                },
            )

        # ⚠️ No approval raised for this adhoc-created route
        return route_id

    # def create_ad_hoc_trip(self, payload: Dict[str, Any]):
    #     """
    #     CREATE AD-HOC API

    #     Behaviour:
    #     - Validates input.
    #     - Normalizes stops.
    #     - Reuses existing route (exact sequence + overlapping dates) OR creates new adhoc route.
    #     - Creates trip + trip_track with adhoc_approval_status = 'pending'.
    #     - Raises approval with payload type='adhoc_trip_resolution' containing YES/NO choice
    #       and overlappingTripIds.
    #     - DOES NOT directly apply non-ops / cancellation; that is done in apply_adhoc_trip_resolution
    #       on approval.
    #     """

    #     # 1) Basic fields
    #     trip_name = (
    #         payload.get("trip_name")
    #         or payload.get("tripName")
    #         or ""
    #     ).strip()
    #     if not trip_name:
    #         raise ValueError("tripName is required.")

    #     raw_stops = payload.get("stops") or []
    #     stops = self._normalize_adhoc_stops(raw_stops)

    #     # Dates
    #     eff_from_str = payload.get("effective_from") or payload.get("effectiveFrom")
    #     eff_to_str = payload.get("effective_to") or payload.get("effectiveTo")

    #     if not eff_from_str or not eff_to_str:
    #         raise ValueError("effectiveFrom and effectiveTo are required for ad-hoc trip.")

    #     try:
    #         eff_from = datetime.strptime(eff_from_str, "%Y-%m-%d").date()
    #         eff_to = datetime.strptime(eff_to_str, "%Y-%m-%d").date()
    #     except ValueError:
    #         raise ValueError("effectiveFrom/effectiveTo must be in 'YYYY-MM-DD' format.")

    #     if eff_from > eff_to:
    #         raise ValueError("effectiveFrom cannot be after effectiveTo.")

    #     estimated_km = payload.get("estimated_km") or payload.get("estimatedKm")
    #     toll_cost = payload.get("toll_cost") or payload.get("tollCost")
    #     estimated_time = payload.get("estimated_time") or payload.get("estimatedTime")

    #     # YES / NO decision (for how to treat overlapping trips vs adhoc trip)
    #     decision_raw = (payload.get("decision") or "").strip().lower()
    #     if decision_raw not in ("yes", "no"):
    #         raise ValueError("decision must be either 'yes' or 'no'.")

    #     overlapping_trip_ids = (
    #         payload.get("overlappingTripIds")
    #         or payload.get("overlapping_trip_ids")
    #         or []
    #     )
    #     # We allow empty list even if decision='yes' – approval logic can deal with it.

    #     # Optional routeName override
    #     route_name_override = payload.get("route_name") or payload.get("routeName")

    #     # 2) Route: reuse or create
    #     route_id = self._get_or_create_adhoc_route(
    #         trip_name=trip_name,
    #         stops=stops,
    #         effective_from=eff_from,
    #         effective_to=eff_to,
    #         estimated_km=estimated_km,
    #         toll_cost=toll_cost,
    #         estimated_time=estimated_time,
    #         explicit_route_name=route_name_override,
    #     )

    #     # 3) Create trip (approval_status = 'pending')
    #     trip_reference = trip_name  # you can adjust to your own naming logic (e.g., TR-XXX-XXX-Name)

    #     insert_trip_sql = text(f"""
    #         INSERT INTO {secrets.SCHEMA}.trip
    #             (trip_reference,
    #             route_id,
    #             trip_status,
    #             is_active,
    #             adhoc_approval_status,
    #             trip_date,
    #             trip_start_time,
    #             is_adhoc,
    #             trip_source,
    #             updated_by
    #            )
    #         VALUES
    #             (:trip_reference,
    #             :route_id,
    #             'Created',
    #             TRUE,
    #             'Pending',
    #             :trip_date,
    #             :trip_start_time,
    #             TRUE,
    #             'fleet',
    #             :updated_by)
    #         RETURNING trip_id, trip_reference
    #     """)

    #     trip_row = (
    #         self.c.execute(
    #             insert_trip_sql,
    #             {
    #                 "trip_reference": trip_reference,
    #                 "route_id": route_id,
    #                 "created_by": self.owner_user_id,
    #                 "updated_by": self.owner_user_id,
    #                 "trip_date" : eff_from_str,
    #                 "trip_start_time": None
    #             },
    #         )
    #         .mappings()
    #         .first()
    #     )

    #     if not trip_row:
    #         self.c.rollback()
    #         raise RuntimeError("Failed to create ad-hoc trip.")

    #     trip_id = int(trip_row["trip_id"])
    #     trip_reference = trip_row["trip_reference"]

    #     # 4) Create trip_track from stops
    #     # insert_track_sql = text(f"""
    #     #     INSERT INTO {secrets.SCHEMA}.trip_track
    #     #         (trip_id,
    #     #          loc,
    #     #          sequence_order)
    #     #     VALUES
    #     #         (:trip_id,
    #     #          :loc,
    #     #          :sequence_order)
    #     # """)

    #     # for s in stops:
    #     #     self.c.execute(
    #     #         insert_track_sql,
    #     #         {
    #     #             "trip_id": trip_id,
    #     #             "loc": s["loc"],
    #     #             "sequence_order": s["sequence_order"],
    #     #         },
    #     #     )

    #     # 5) Raise approval with adhoc resolution payload
    #     approval_payload = {
    #         "type": "adhoc_trip_resolution",
    #         "decision": decision_raw,
    #         "trip_id": trip_id,
    #         "trip_reference": trip_reference,
    #         "route_id": route_id,
    #         "stops": [s["loc"] for s in stops],
    #         "overlappingTripIds": overlapping_trip_ids,
    #         "effectiveFrom": eff_from_str,
    #         "effectiveTo": eff_to_str,
    #     }

    #     approval_svc = ApprovalService(self.c, self.owner_user_id)
    #     approval_svc.raise_approval(
    #         entity_type="trip",
    #         entity_id=trip_id,
    #         action_type="create",
    #         payload_json=approval_payload,
    #         approver_id=None,
    #     )

    #     self.c.commit()
    #     return {
    #         "tripId": trip_id,
    #         "tripReference": trip_reference,
    #         "routeId": route_id,
    #         "approvalStatus": "pending",
    #     }, 201
    

    def _enrich_stops_with_loc_details(self, norm_stops: list[dict]) -> list[dict]:
        """
        Takes normalized stops [{loc, sequence_order}, ...]
        and adds name + lat/lng for UI.
        """
        loc_ids = [s["loc"] for s in norm_stops]
        if not loc_ids:
            return []

        q = text("""
            SELECT 
                loc,
                loc_name AS name,
                latitude,
                longitude
            FROM master.loc
            WHERE loc = ANY(:loc_ids)
        """)
        rows = self.c.execute(q, {"loc_ids": loc_ids}).mappings().all()
        lookup = {int(r["loc"]): r for r in rows}

        enriched = []
        for s in norm_stops:
            loc_id = s["loc"]
            info = lookup.get(loc_id, {})
            enriched.append({
                "loc": loc_id,
                "name": info.get("name", "Unknown"),
                "lat": float(info["latitude"]) if info.get("latitude") is not None else None,
                "lng": float(info["longitude"]) if info.get("longitude") is not None else None,
                "sequenceOrder": s["sequence_order"],
            })
        return enriched

    def _fetch_route_details_for_adhoc(self, route_id: int) -> dict:
        """
        Fetch route + its stops (with loc name + lat/lng) for detail page.
        """
        q = text(f"""
            SELECT 
                r.route_id,
                r.route_name,
                r.est_km::float        AS estimated_km,
                r.est_time             AS estimated_time,
                r.toll_cost::float     AS toll_cost,
                r.effective_from::varchar AS effective_from,
                r.effective_to::varchar   AS effective_to,
                s.loc,
                s.sequence_order,
                l.loc_name,
                l.latitude,
                l.longitude
            FROM {secrets.SCHEMA}.route_mast r
            JOIN {secrets.SCHEMA}.store_sequence_mast s
              ON r.route_id = s.route_id
            JOIN master.loc l
              ON l.loc = s.loc
            WHERE r.route_id = :rid
            ORDER BY s.sequence_order
        """)
        rows = self.c.execute(q, {"rid": route_id}).mappings().all()
        if not rows:
            return {}

        first = rows[0]
        stops = []
        for r in rows:
            stops.append({
                "loc": int(r["loc"]),
                "name": r["loc_name"],
                "lat": float(r["latitude"]) if r["latitude"] is not None else None,
                "lng": float(r["longitude"]) if r["longitude"] is not None else None,
                "sequenceOrder": int(r["sequence_order"]),
            })

        return {
            "routeId": int(first["route_id"]),
            "routeName": first["route_name"],
            "estimatedKm": first["estimated_km"],
            "estimatedTime": first["estimated_time"],
            "tollCost": first["toll_cost"],
            "effectiveFrom": first["effective_from"],
            "effectiveTo": first["effective_to"],
            "stops": stops,
        }

    # ---------- MAIN CREATE METHOD ----------

    def create_ad_hoc_trip(self, payload: Dict[str, Any]):
        """
        CREATE AD-HOC API

        Behaviour:
        - Validates input.
        - Normalizes stops.
        - Reuses existing route (exact sequence + overlapping dates) OR creates new adhoc route.
        - Creates trip + trip_track with adhoc_approval_status = 'Pending'.
        - Raises approval with payload type='adhoc_trip_resolution' containing:
            * YES/NO decision
            * overlappingTripIds
            * full preview data (requestedTrip, overlappingTrips, etc.)
            * enriched stop details (names + lat/lng)
            * route details
            * metadata for listing (tripId, tripReference, tripDate, createdAt, originCity, tripTime, count)
        - DOES NOT directly apply non-ops / cancellation; that is done in apply_adhoc_trip_resolution
          on approval.
        """

        # 1) Basic fields
        trip_name = (
            payload.get("trip_name")
            or payload.get("tripName")
            or ""
        ).strip()
        if not trip_name:
            raise ValueError("tripName is required.")

        raw_stops = payload.get("stops") or []
        stops = self._normalize_adhoc_stops(raw_stops)  # [{loc, sequence_order}, ...]

        # Dates
        eff_from_str = payload.get("effective_from") or payload.get("effectiveFrom")
        eff_to_str = payload.get("effective_to") or payload.get("effectiveTo")

        if not eff_from_str or not eff_to_str:
            raise ValueError("effectiveFrom and effectiveTo are required for ad-hoc trip.")

        try:
            eff_from = datetime.strptime(eff_from_str, "%Y-%m-%d").date()
            eff_to = datetime.strptime(eff_to_str, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("effectiveFrom/effectiveTo must be in 'YYYY-MM-DD' format.")

        if eff_from > eff_to:
            raise ValueError("effectiveFrom cannot be after effectiveTo.")

        estimated_km = payload.get("estimated_km") or payload.get("estimatedKm")
        toll_cost = payload.get("toll_cost") or payload.get("tollCost")
        estimated_time = payload.get("estimated_time") or payload.get("estimatedTime")

        # Optional trip start time (for listing detail)
        trip_time_str = payload.get("trip_start_time") or payload.get("tripStartTime")

        # YES / NO decision (for how to treat overlapping trips vs adhoc trip)
        decision_raw = (payload.get("decision") or "").strip().lower()
        if decision_raw not in ("yes", "no"):
            raise ValueError("decision must be either 'yes' or 'no'.")

        overlapping_trip_ids = (
            payload.get("overlappingTripIds")
            or payload.get("overlapping_trip_ids")
            or []
        )

        # Optional routeName override
        route_name_override = payload.get("route_name") or payload.get("routeName")

        # 2) Route: reuse or create (no approval for this adhoc route)
        route_id = self._get_or_create_adhoc_route(
            trip_name=trip_name,
            stops=stops,
            effective_from=eff_from,
            effective_to=eff_to,
            estimated_km=estimated_km,
            toll_cost=toll_cost,
            estimated_time=estimated_time,
            explicit_route_name=route_name_override,
        )

        # 3) Create trip (approval_status = 'Pending')
        trip_reference = trip_name  # or your TR-XXX style if you add that

        insert_trip_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip
                (trip_reference,
                 route_id,
                 trip_status,
                 is_active,
                 adhoc_approval_status,
                 trip_date,
                 trip_start_time,
                 is_adhoc,
                 trip_source,
                 updated_by)
            VALUES
                (:trip_reference,
                 :route_id,
                 'Created',
                 TRUE,
                 'Pending',
                 :trip_date,
                 :trip_start_time,
                 TRUE,
                 'fleet',
                 :updated_by)
            RETURNING trip_id, trip_reference, created_at
        """)
        try:
            trip_row = (
                self.c.execute(
                    insert_trip_sql,
                    {
                        "trip_reference": trip_reference,
                        "route_id": route_id,
                        "updated_by": self.owner_user_id,
                        "trip_date": eff_from_str,
                        "trip_start_time": trip_time_str,
                    },
                )
                .mappings()
                .first()
            )
        except IntegrityError as e:
            self.c.rollback()
            if "unique_trip" in str(e):
                raise ValueError(
                    f"A trip already exists on {eff_from_str} for this route. "
                    f"Please select a different date or modify stops so a new route is created."
                )
            raise
        if not trip_row:
            self.c.rollback()
            raise RuntimeError("Failed to create ad-hoc trip.")

        trip_id = int(trip_row["trip_id"])
        trip_reference = trip_row["trip_reference"]
        created_at_db = trip_row.get("created_at")  # may be datetime or string
        # normalize for JSON
        if isinstance(created_at_db, (datetime, date)):
            created_at_iso = created_at_db.isoformat()
        else:
            created_at_iso = str(created_at_db) if created_at_db is not None else datetime.utcnow().isoformat()

        # 4) Create trip_track from stops
        insert_track_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip_track
                (trip_id,
                 loc,
                 sequence_order)
            VALUES
                (:trip_id,
                 :loc,
                 :sequence_order)
        """)

        for s in stops:
            self.c.execute(
                insert_track_sql,
                {
                    "trip_id": trip_id,
                    "loc": s["loc"],
                    "sequence_order": s["sequence_order"],
                },
            )

        # 5) Build extra data needed for Approval UI

        # 5a) Reuse preview logic so approval screen == preview
        preview_data = self.preview_ad_hoc_trip(payload)
        overlapping_trips_for_count = preview_data.get("overlappingTrips") or []
        overlapping_trips_count = len(overlapping_trips_for_count)

        # 5b) Enriched stops (names + lat/lng)
        stops_detailed = self._enrich_stops_with_loc_details(stops)
        origin_city = stops_detailed[0]["name"] if stops_detailed else None

        # 5c) Route details section for detail page
        route_details = self._fetch_route_details_for_adhoc(route_id)

        # 6) Raise approval with rich payload
        approval_payload = {
            "type": "adhoc_trip_resolution",

            # decision + ids
            "decision": decision_raw,                  # "yes" / "no"
            "tripId": trip_id,
            "tripReference": trip_reference,
            "routeId": route_id,
            "overlappingTripIds": overlapping_trip_ids,

            # metadata for listing cards (image 1)
            "tripDate": eff_from_str,
            "tripTime": trip_time_str,                 # may be null
            "createdAt": created_at_iso,
            "originCity": origin_city,
            "overlappingTripsCount": overlapping_trips_count,

            # stops for listing/detail
            "stopsDetailed": stops_detailed,

            # full preview result for detail page (image 2)
            "previewData": preview_data,

            # route section for detail page
            "routeDetails": route_details,
        }

        approval_svc = ApprovalService(self.c, self.owner_user_id)
        approval_svc.raise_approval(
            entity_type="trip",
            entity_id=trip_id,
            action_type="create",
            payload_json=approval_payload,
            approver_id=None,
        )

        self.c.commit()
        return {
            "tripId": trip_id,
            "tripReference": trip_reference,
            "routeId": route_id,
            "approvalStatus": "pending",
        }, 201
