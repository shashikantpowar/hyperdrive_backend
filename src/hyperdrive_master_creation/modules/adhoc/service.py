# modules/adhoc/service.py

from __future__ import annotations

from typing import Any, Dict, List
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app_config.secrets import secrets
from utils.helper import snake_to_camel_case
from modules.approval.service import ApprovalService
from modules.route.service import ConsecutiveStopsError, SameRouteError
from datetime import datetime, date, timezone, timedelta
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

        # --- Validation Logic ---
        locs = [x["loc"] for x in norm]
        for i in range(len(locs) - 1):
            if locs[i] == locs[i+1]:
                raise ConsecutiveStopsError

        if len(locs) == 2 and locs[0] == locs[-1]:
            raise SameRouteError

        return norm

    def _validate_adhoc_payload(self, payload: Dict[str, Any]) -> List[Dict[str, int]]:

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


        norm_stops = self._validate_adhoc_payload(payload)
        if not norm_stops or not isinstance(norm_stops, list):
            raise ValueError("Invalid stops payload.")

        user_locs = [int(s["loc"]) for s in norm_stops]
        user_set = set(user_locs)
        stop_count = len(norm_stops)

        if stop_count == 2:
            comp_set = set(user_locs)
            exact_len_required = True
        else:
            comp_set = set(user_locs[1:-1])
            exact_len_required = False

        if not comp_set:
            return {
                "requestedTrip": {
                    "tripName": payload.get("trip_name"),
                    "stops": self._enrich_stops_with_loc_details(norm_stops),
                },
                "overlappingTrips": [],
            }
        
        comp_list = list(comp_set)

        trip_date_str = payload.get("trip_date")
        if trip_date_str:
             target_date_expr = "t.trip_date::date = :trip_date" 
             params = {"comp_locs": comp_list, "trip_date": trip_date_str}
        else:
             target_date_expr = "t.trip_date::date = (timezone('Asia/Kolkata', NOW()) + interval '1 day')::date"
             params = {"comp_locs": comp_list}

        specific_ids = payload.get("overlappingTripIds")
        if specific_ids and isinstance(specific_ids, list):
             try:
                 id_list = [int(x) for x in specific_ids]
             except:
                 id_list = []
             
             if id_list:
                 target_ids_expr = "t.trip_id = ANY(:target_ids)"
                 params["target_ids"] = id_list
             else:
                 target_ids_expr = "TRUE"
        else:
             target_ids_expr = "TRUE"

        exclude_trip_id = payload.get("exclude_trip_id")
        if exclude_trip_id:
            try:
                exclude_trip_id = int(exclude_trip_id)
                exclude_expr = "t.trip_id != :exclude_trip_id"
                params["exclude_trip_id"] = exclude_trip_id
            except (TypeError, ValueError):
                exclude_expr = "TRUE"
        else:
            exclude_expr = "TRUE"

        trips_sql = text(f"""
            SELECT 
                t.trip_id,
                t.trip_reference,
                ARRAY_AGG(tt.loc ORDER BY tt.sequence_order) AS loc_seq
            FROM {secrets.SCHEMA}.trip t
            JOIN {secrets.SCHEMA}.trip_track tt ON t.trip_id = tt.trip_id
            WHERE 
                t.is_active = TRUE
                AND t.trip_status IN ('Created','Assigned')
                AND {target_date_expr}
                AND {target_ids_expr}
                AND {exclude_expr}
                AND (adhoc_approval_status in ('Approved') or adhoc_approval_status is null)
                AND EXISTS (
                    SELECT 1 
                    FROM {secrets.SCHEMA}.trip_track inner_tt
                    WHERE inner_tt.trip_id = t.trip_id
                    AND inner_tt.loc = ANY(:comp_locs)
                )
            GROUP BY t.trip_id, t.trip_reference
        """)

        rows = self.c.execute(trips_sql, params).mappings().all()
        trips: List[Dict[str, Any]] = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in rows
        ]

        overlapping_raw: List[Dict[str, Any]] = []
        for r in trips:
            seq = r.get("locSeq") or []
            if not isinstance(seq, list):
                continue

            try:
                seq_ints = [int(s) for s in seq]
            except Exception:
                seq_ints = seq

            if exact_len_required and len(seq_ints) != 2:
                continue

            if exact_len_required:
                matching_locs = set(seq_ints) & comp_set
            else:
                if len(seq_ints) <= 2:
                    matching_locs = set()
                else:
                    trip_middle = seq_ints[1:-1]
                    matching_locs = set(trip_middle) & comp_set

            if not matching_locs:
                continue

            overlapping_raw.append({**r, "locSeqInts": seq_ints})

        all_loc_ids: set[int] = set(user_locs)
        for t in overlapping_raw:
            for loc in (t.get("locSeqInts") or []):
                try:
                    all_loc_ids.add(int(loc))
                except Exception:
                    pass

        loc_name_map: Dict[int, str] = {}
        if all_loc_ids:
            loc_details_sql = text(f"""
                SELECT loc, loc_name AS name, latitude, longitude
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
                loc_name_map[loc_int] = lr.get("name") or "Unknown"

        if stop_count > 2:
            target_for_highlight = set(user_locs[1:-1])
        else:
            target_for_highlight = set(user_locs)

        overlapped_locs: set[int] = set()
        for t in overlapping_raw:
            seq_ints = t.get("locSeqInts") or []
            for loc in seq_ints:
                try:
                    li = int(loc)
                except Exception:
                    continue
                if li in target_for_highlight:
                    overlapped_locs.add(li)

        enriched_requested: List[Dict[str, Any]] = []
        for s in norm_stops:
            loc = int(s["loc"])
            enriched_requested.append({
                "loc": loc,
                "sequence_order": s["sequence_order"],
                "name": loc_name_map.get(loc, "Unknown"),
                "isOverlapping": (loc in overlapped_locs),
            })

        overlapping_trips: List[Dict[str, Any]] = []
        for t in overlapping_raw:
            seq_ints = t.get("locSeqInts") or []
            trip_stops: List[Dict[str, Any]] = []
            for idx, loc in enumerate(seq_ints, start=1):
                loc_int = int(loc)
                trip_stops.append({
                    "loc": loc_int,
                    "sequence_order": idx,
                    "name": loc_name_map.get(loc_int, "Unknown"),
                    "isOverlapping": (loc_int in overlapped_locs),
                })

            overlapping_trips.append({
                "tripId": t["tripId"],
                "tripName": t.get("tripReference"),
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

        # --- Validation Logic ---
        locs = [x["loc"] for x in norm]
        for i in range(len(locs) - 1):
            if locs[i] == locs[i+1]:
                raise ConsecutiveStopsError

        if len(locs) == 2 and locs[0] == locs[-1]:
            raise SameRouteError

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

        ordered_locs = [s["loc"] for s in stops]

        existing_routes_sql = text(f"""
            SELECT s.route_id,
                   ARRAY_AGG(s.loc ORDER BY s.sequence_order) AS store_seq,
                   r.effective_from::date AS eff_from,
                   r.effective_to::date   AS eff_to
            FROM {secrets.SCHEMA}.store_sequence_mast s
            JOIN {secrets.SCHEMA}.route_mast r
              ON r.route_id = s.route_id
             AND r.source_loc = :src_loc
             AND r.sink_dest = :sink_loc
             AND NOT (:eff_to < r.effective_from OR :eff_from > r.effective_to)
            GROUP BY s.route_id, r.effective_from, r.effective_to
        """)

        rows = (
            self.c.execute(
                existing_routes_sql,
                {
                    "eff_from": effective_from, 
                    "eff_to": effective_to,
                    "src_loc": ordered_locs[0],
                    "sink_loc": ordered_locs[-1]
                },
            )
            .mappings()
            .all()
        )

        for r in rows:
            seq = list(r["store_seq"] or [])
            if seq == ordered_locs:
                return int(r["route_id"])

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
                 est_time,
                 approval_status,
                 is_adhoc)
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
                 :est_time,
                 'Approved',
                 TRUE)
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

        return route_id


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
        is_fr = payload.get("is_fr",False)
        eff_from_str = payload.get("effective_from")
        eff_to_str = payload.get("effective_to")

        rate = payload.get("rate",0)

        if not eff_from_str or not eff_to_str:
            raise ValueError("effectiveFrom and effectiveTo are required for ad-hoc trip.")

        try:
            eff_from = datetime.strptime(eff_from_str, "%Y-%m-%d").date()
            eff_to = datetime.strptime(eff_to_str, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("effectiveFrom/effectiveTo must be in 'YYYY-MM-DD' format.")

        if eff_from > eff_to:
            raise ValueError("effectiveFrom cannot be after effectiveTo.")

        estimated_km = payload.get("estimated_km")
        toll_cost = payload.get("toll_cost")
        estimated_time = payload.get("estimated_time")

        trip_time_str = payload.get("trip_start_time")

        decision_raw = (payload.get("decision") or "").strip().lower()
        if decision_raw not in ("yes", "no", "both"):
            raise ValueError("decision must be either 'yes', 'no' or 'both'.")

        overlapping_trip_ids = (
            payload.get("overlappingTripIds")
            or payload.get("overlapping_trip_ids")
            or []
        )

        route_name_override = payload.get("route_name")

        route_id = self._get_or_create_adhoc_route(
            trip_name=trip_name,
            stops=stops,
            effective_from=eff_from,
            effective_to=eff_to,
            estimated_km=estimated_km,
            toll_cost=toll_cost,
            estimated_time=estimated_time,
            explicit_route_name=route_name_override
        )

        if payload.get("action") == "add_stops":
             check_existing_q = text(f"""
                 SELECT trip_id FROM {secrets.SCHEMA}.trip
                 WHERE route_id = :rid AND trip_date = :tdate
                   AND is_active = TRUE AND trip_status IN ('Created', 'Assigned')
                 LIMIT 1
             """)
             existing_t = self.c.execute(check_existing_q, {"rid": route_id, "tdate": eff_from_str}).mappings().first()
             if existing_t:
                  raise ValueError("trips already exists with same route")

        trip_reference = trip_name 

        adhoc_approval_status = 'Pending'
        copied_vehicle_id = None
        copied_contract_id = None
        copied_rate_id = None
        copied_trip_status = None

        if payload.get("action") == "add_stops" and payload.get("trip_id"):
            q_copy = text(f"""
                SELECT vehicle_id, contract_id, rate_id, trip_status
                FROM {secrets.SCHEMA}.trip 
                WHERE trip_id = :tid
            """)
            row_copy = self.c.execute(q_copy, {"tid": payload.get("trip_id")}).mappings().first()
            if row_copy:
                copied_vehicle_id = row_copy.get("vehicle_id")
                copied_contract_id = row_copy.get("contract_id")
                copied_rate_id = row_copy.get("rate_id")
                adhoc_approval_status = 'Approved'

        insert_trip_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.trip
                (trip_reference,
                 route_id,
                 trip_status,
                 is_active,
                 trip_date,
                 trip_start_time,
                 is_adhoc,
                 trip_source,
                 updated_by,
                 manual_rev_cost,
                 actual_km,
                 created_at,
                 updated_at,
                 is_adhoc_fr,
                 tot_trip_cost,
                 actual_time,
                 vehicle_id,
                 contract_id,
                 rate_id,
                 adhoc_approval_status,
                 rev_km)
            VALUES
                (:trip_reference,
                 :route_id,
                 'Created',
                 TRUE,
                 :trip_date,
                 :trip_start_time,
                 TRUE,
                 'HD_Adhoc',
                 :updated_by,
                 :manual_rev_cost,
                 :actual_km,
                 timezone('Asia/Kolkata', NOW()),
                 timezone('Asia/Kolkata', NOW()),
                 :is_adhoc_fr,
                 :tot_trip_cost,
                 :actual_time,
                 :vehicle_id,
                 :contract_id,
                 :rate_id,
                 :adhoc_approval_status,
                 :rev_km)
            RETURNING trip_id, trip_reference, created_at
        """)
        if not is_fr:
            rate = None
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
                        "manual_rev_cost": rate,
                        "actual_km": estimated_km,
                        "tot_trip_cost": rate,
                        "actual_time": estimated_time,
                        "is_adhoc_fr": is_fr,
                        "vehicle_id": copied_vehicle_id,
                        "contract_id": copied_contract_id,
                        "rate_id": copied_rate_id,
                        "adhoc_approval_status": adhoc_approval_status,
                        "rev_km": estimated_km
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
            created_at_iso = str(created_at_db) if created_at_db is not None else datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat()

        if adhoc_approval_status == 'Approved':
             if payload.get("action") == "add_stops" and payload.get("trip_id"):
                 update_original_sql = text(f"""
                     UPDATE {secrets.SCHEMA}.trip
                     SET is_nonops = TRUE,
                        updated_by = :updated_by,
                        updated_at = timezone('Asia/Kolkata', NOW()),
                        trip_status = 'NonOps'
                     WHERE trip_id = :tid
                 """)
                 self.c.execute(update_original_sql, {"tid": payload.get("trip_id"), "updated_by": self.owner_user_id})

             self.c.commit()
             return {
                "tripId": trip_id,
                "tripReference": trip_reference,
                "routeId": route_id,
                "approvalStatus": "approved",
             }, 201

        preview_payload = payload.copy()
        preview_payload["trip_date"] = eff_from_str
        preview_payload["exclude_trip_id"] = trip_id
        if overlapping_trip_ids:
            preview_payload["overlappingTripIds"] = overlapping_trip_ids

        preview_data = self.preview_ad_hoc_trip(preview_payload)
            
        overlapping_trips_for_count = preview_data.get("overlappingTrips") or []
        overlapping_trips_count = len(overlapping_trips_for_count)
        
        overlapping_trip_ids = [
            tid for tid in overlapping_trip_ids 
            if str(tid) != str(trip_id)
        ]

        stops_detailed = self._enrich_stops_with_loc_details(stops)
        origin_city = stops_detailed[0]["name"] if stops_detailed else None

        route_details = self._fetch_route_details_for_adhoc(route_id)

        #Raise approval
        approval_payload = {
            "type": "adhoc_trip_resolution",

            "decision": decision_raw, 
            "tripId": trip_id,
            "tripReference": trip_reference,
            "routeId": route_id,
            "overlappingTripIds": overlapping_trip_ids,

            "tripDate": eff_from_str,
            "tripTime": trip_time_str, 
            "createdAt": created_at_iso,
            "originCity": origin_city,
            "overlappingTripsCount": overlapping_trips_count,

            "stopsDetailed": stops_detailed,

            "previewData": preview_data,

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
