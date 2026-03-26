# services/contracts.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.engine import Row, Connection
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timezone, timedelta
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

class InvalidRoute(Exception):
    pass

class SameRouteError(Exception):
    pass

class RouteNameAlreadyExist(Exception):
    pass

class ConsecutiveStopsError(Exception):
    pass

class RouteService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def _as_int_loc(self, stop):
        return int(stop["loc"]) if isinstance(stop, dict) else int(stop)

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        payload["created_by"] = self.owner_user_id
        print("🐍 File: route/service.py | create ~ payload", payload)
        stops = payload.get("stops", [])

        if not stops or len(stops) < 2:
            raise InvalidRoute

        ordered_locs = [self._as_int_loc(s) for s in stops]
        
        for i in range(len(ordered_locs) - 1):
            if ordered_locs[i] == ordered_locs[i+1]:
                raise ConsecutiveStopsError

        new_store_set = set(ordered_locs)
        # new_stores = {int(stop["loc"]) if isinstance(stop, dict) else int(stop) for stop in stops}
        new_seq = ordered_locs
        
        if len(new_seq) == 2 and new_seq[0] == new_seq[-1]:
            raise SameRouteError

        eff_from = datetime.strptime(payload["effective_from"], "%Y-%m-%d").date() if payload.get("effective_from") else None
        eff_to   = datetime.strptime(payload["effective_to"],   "%Y-%m-%d").date() if payload.get("effective_to")   else None

        existing_routes_sql = text(f"""
            SELECT s.route_id,
                ARRAY_AGG(s.loc ORDER BY s.sequence_order) AS store_seq,
                r.effective_from::date AS eff_from,
                r.effective_to::date   AS eff_to
            FROM {secrets.SCHEMA}.store_sequence_mast s
            JOIN {secrets.SCHEMA}.route_mast r ON r.route_id = s.route_id
            AND NOT (:eff_to < r.effective_from OR :eff_from > r.effective_to)
            GROUP BY s.route_id, r.effective_from, r.effective_to
        """)
        existing_routes = self.c.execute(existing_routes_sql,{"eff_from": eff_from, "eff_to": eff_to}).mappings().all()
        print("🐍 File: route/service.py | Line: 59 | create ~ existing_routes",existing_routes)

        for r in existing_routes:
            existing_seq = list(r["store_seq"] or [])
            if not existing_seq:
                continue
            
            overlap = not (eff_to < r["eff_from"] or eff_from > r["eff_to"])

            # if overlap and set(new_seq) == set(existing_seq) and len(new_seq) == len(existing_seq):
            #     print(f"⚠️ Overlapping route set found: {r['route_id']} with stops {existing_seq}")            
            if overlap and new_seq == existing_seq:
                print(f"⚠️ Overlapping route found: {r['route_id']} with stops {existing_seq}")
                raise RouteAlreadyExist
            # if new_stores.issubset(existing_stores) or new_stores == existing_stores:
            #     raise RouteAlreadyExist
            
        # source_loc = list(ordered_locs)[0]
        # sink_dest = list(ordered_locs)[-1]

        if len(ordered_locs) > 2:
            source_loc = list(ordered_locs)[0]
            sink_dest = list(ordered_locs)[-1]
        else:
            source_loc = list(ordered_locs)[0]
            sink_dest = list(ordered_locs)[1]


        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name, est_km, toll_cost, frequency,
                effective_from, effective_to,
                is_active, created_by,  updated_by, source_loc, sink_dest, est_time, created_at, updated_at, google_km)
            VALUES
                (:route_name, :est_km, :toll_cost, :frequency,
                :effective_from, :effective_to,
                TRUE, :created_by, :updated_by, :source_loc, :sink_dest, :est_time, timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW()), :google_km
            RETURNING route_id, route_name, est_km::float, toll_cost::float,
                    frequency, effective_from::varchar, effective_to::varchar,
                    is_active, source_loc, sink_dest, est_time,
                    created_at::varchar, updated_at::varchar, created_by, google_km
        """)

        try:
            row = self.c.execute(
                sql,
                {
                    "route_name": payload["route_name"],
                    "est_km": payload.get("estimated_km"),
                    "toll_cost": payload.get("toll_cost", 0),
                    "frequency": json.dumps(payload.get("frequency")),
                    "effective_from": payload.get("effective_from"),
                    "effective_to": payload.get("effective_to"),
                    "updated_by": payload["updated_by"],
                    "source_loc": source_loc,
                    "sink_dest": sink_dest,
                    "est_time": payload.get("estimated_time"),
                    "created_by": payload["created_by"],
                    "google_km": payload.get("google_km")
                },
            ).mappings().first()
        except IntegrityError as e:
            self.c.rollback()
            error_text = str(e.orig)        
            if "uniq_route_name" in error_text:
                raise RouteAlreadyExist
            raise

        if not row:
            raise RouteNotFound("Route could not be created.")

        route = {snake_to_camel_case(k): v for k, v in row.items()}
        route_id = route["routeId"]

        insert_stop_sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.store_sequence_mast
                (route_id, loc, sequence_order, distance_prev, time_prev, updated_by)
            VALUES
                (:route_id, :loc, :sequence_order, :distance_prev, :time_prev, :updated_by)
        """)

        for i, stop in enumerate(stops, start=1):
            loc = int(stop["loc"]) if isinstance(stop, dict) else int(stop)
            distance_prev = float(stop.get("distancePrev", 0)) if isinstance(stop, dict) else 0.0
            time_prev = int(stop.get("timePrev", 0)) if isinstance(stop, dict) else 0

            self.c.execute(
                insert_stop_sql,
                {
                    "route_id": int(route["routeId"]),
                    "loc": loc,
                    "sequence_order": i,
                    "distance_prev": distance_prev,
                    "time_prev": time_prev,
                    "updated_by": payload["updated_by"],
                },
            )

        # ---- Raise Approval ----
        approval_svc = ApprovalService(self.c, self.owner_user_id)
        approval_svc.raise_approval(
            entity_type="route",
            entity_id=route_id,
            action_type="create",
            payload_json=payload,
            approver_id=None
        )
        self.c.commit()
        return route, 200

      
    def list(
        self,
        params: Dict[str, Any],
        limit: int = 10,
        offset: int = 1,
        search: str = ""
    ) -> Tuple[List[Dict[str, Any]], str, int]:

        where = ["approval_status in ('approved','Approved') and is_adhoc is not TRUE"]
        query_params = {}

        contract_id = params.get("contract_id")
        freight_method = params.get("freight_method")
        dc_city = params.get("dc_city")
        is_active = params.get("is_active")
        start_date = params.get("effective_from")
        end_date = params.get("effective_to")
        source_loc = params.get("source")
        dest_loc = params.get("destination")
        frequency = params.get("frequency")
        stop_id = params.get("stop")
        dc_city_list = params.get("dc_city_list")

        sort_by = params.get("sort_by")
        sort_order = params.get("sort_order")

        if sort_by and sort_order:
            order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
        else:
            order_sql = "created_at desc"
        route_filter_cte = ""
        route_filter_join = ""
        if dc_city_list:
            city_filter_clause = ""
            query_params_city = {}

            if dc_city_list:
                city_filter_clause = "ml.dc_city IN :dc_city_list"
                query_params_city["dc_city_list"] = tuple(dc_city_list)

            # Build CTE of matching routes
            route_filter_cte = f"""
                WITH city_routes AS (
                    SELECT DISTINCT ssm.route_id
                    FROM {secrets.SCHEMA}.store_sequence_mast ssm
                    JOIN master.loc ml ON ml.loc = ssm.loc
                    WHERE {city_filter_clause}
                )
            """
            route_filter_join = "JOIN city_routes cr ON cr.route_id = rm.route_id"
            query_params.update(query_params_city)

        # --- Filters ---
        # if contract_id:
        #     where.append("rm.contract_id = :contract_id")
        #     query_params["contract_id"] = contract_id

        if dc_city:
            where.append("rm.dc_city = :dc_city")
            query_params["dc_city"] = dc_city

        if is_active is not None:
            where.append("rm.is_active = :is_active")
            query_params["is_active"] = is_active

        if start_date:
            where.append("rm.effective_from >= :start_date")
            query_params["start_date"] = start_date

        if end_date:
            where.append("rm.effective_to <= :end_date")
            query_params["end_date"] = end_date

        if search:
            where.append("rm.route_name ILIKE :search")
            query_params["search"] = f"%{search}%"

        if is_active is not None:
            if isinstance(is_active, str):
                is_active_bool = str(is_active).strip().lower() in ("true", "1", "yes")
            else:
                is_active_bool = bool(is_active)
            where.append("rm.is_active = :is_active")
            query_params["is_active"] = is_active_bool
        
        # --- Contract / Freight Method Join ---
        # if freight_method:
        #     join_sql = f"INNER JOIN {secrets.SCHEMA}.contract_mast cm ON cm.contract_id = rm.contract_id"
        #     where.append("cm.freight_method = :freight_method")
        #     query_params["freight_method"] = freight_method
        # else:
        #     join_sql = ""
        join_sql = ""
        # --- Stop / Source / Destination Filters ---
        if source_loc or dest_loc or stop_id:
            join_sql += f" INNER JOIN {secrets.SCHEMA}.store_sequence_mast sfilter ON sfilter.route_id = rm.route_id"

            if source_loc and dest_loc:
                # Must match both first and last stop
                where.append(f"""
                    EXISTS (
                        SELECT 1 FROM {secrets.SCHEMA}.store_sequence_mast s1
                        WHERE s1.route_id = rm.route_id
                        AND s1.loc = :source_loc
                        AND s1.sequence_order = 1
                    )
                    AND EXISTS (
                        SELECT 1 FROM {secrets.SCHEMA}.store_sequence_mast s2
                        WHERE s2.route_id = rm.route_id
                        AND s2.loc = :dest_loc
                        AND s2.sequence_order = (
                            SELECT MAX(sequence_order)
                            FROM {secrets.SCHEMA}.store_sequence_mast s3
                            WHERE s3.route_id = rm.route_id
                        )
                    )
                """)
                query_params.update({
                    "source_loc": source_loc,
                    "dest_loc": dest_loc
                })

            elif source_loc:
                where.append("(sfilter.loc = :source_loc AND sfilter.sequence_order = 1)")
                query_params["source_loc"] = source_loc

            elif dest_loc:
                where.append(f"""
                    (sfilter.loc = :dest_loc AND sfilter.sequence_order = (
                        SELECT MAX(sequence_order)
                        FROM {secrets.SCHEMA}.store_sequence_mast s2
                        WHERE s2.route_id = rm.route_id
                    ))
                """)
                query_params["dest_loc"] = dest_loc

            elif stop_id:
                where.append("sfilter.loc = :stop_id")
                query_params["stop_id"] = stop_id

        # --- Frequency Filter (AND condition) ---
        if frequency:
            freq_list = [f.strip() for f in frequency.split(",") if f.strip()]
            if freq_list:
                freq_conditions = []
                for i, f in enumerate(freq_list):
                    freq_conditions.append(
                        f"(rm.frequency ILIKE :freq_{i} OR rm.frequency::text ILIKE :freq_json_{i})"
                    )
                    query_params[f"freq_{i}"] = f"%{f}%"
                    query_params[f"freq_json_{i}"] = f"%{json.dumps(f)}%"
                # Use AND between all frequency filters
                where.append("(" + " AND ".join(freq_conditions) + ")")

        where_sql = " AND ".join(where)
        offset = (int(offset) - 1) * limit
        query_params.update({"limit": limit, "offset": offset})

        # --- DISTINCT ON Logic ---
        inner_order = "rm.route_id, rm.created_at DESC"
        outer_order = order_sql or "created_at desc"

        q = text(f"""
            {route_filter_cte}
            SELECT * FROM (
                SELECT DISTINCT ON (rm.route_id)
                    rm.route_id, rm.route_name, est_km, toll_cost::float, frequency,
                    rm.effective_from::varchar, rm.effective_to::varchar,
                    rm.is_active, rm.created_at::varchar, rm.updated_at::varchar,
                    rm.updated_by, est_time, rm.created_by,
                    CASE 
                        WHEN EXISTS (
                            SELECT 1 
                            FROM {secrets.SCHEMA}.approval_queue aq
                            WHERE aq.entity_id = rm.route_id 
                            AND LOWER(aq.status) = 'pending'
                        ) THEN 'pending'
                        ELSE COALESCE(rm.approval_status, 'Approved')
                    END AS approval_status                    
                FROM {secrets.SCHEMA}.route_mast rm
                {route_filter_join}
                {join_sql}
                WHERE {where_sql}
                ORDER BY {inner_order}
            ) t
            ORDER BY {outer_order}
            LIMIT :limit OFFSET :offset
        """)
        print(q, "QUERY")
        c = text(f"""
            {route_filter_cte}
            SELECT COUNT(DISTINCT rm.route_id) AS c
            FROM {secrets.SCHEMA}.route_mast rm
            {route_filter_join}
            {join_sql}
            WHERE {where_sql}
        """)

        total = self.c.execute(c, query_params).scalar() or 0
        rows = self.c.execute(q, query_params).mappings().all()

        # --- Format Results ---
        route_list = []
        for row in rows:
            record = {snake_to_camel_case(k): v for k, v in dict(row).items()}

            # Parse frequency array if stored as JSON
            freq_value = record.get("frequency")
            if isinstance(freq_value, str):
                try:
                    record["frequency"] = json.loads(freq_value)
                except json.JSONDecodeError:
                    record["frequency"] = [freq_value]

            # Fetch stops for each route
            stops_q = text(f"""
                SELECT s.loc, l.loc_name AS name, l.latitude, l.longitude, s.sequence_order AS order
                FROM {secrets.SCHEMA}.store_sequence_mast s
                JOIN master.loc l ON l.loc = s.loc
                WHERE s.route_id = :route_id
                ORDER BY s.sequence_order
            """)
            stops = [
                dict(r)
                for r in self.c.execute(stops_q, {"route_id": record["routeId"]}).mappings().all()
            ]

            record["stops"] = stops
            record["totalStops"] = len(stops)
            record["firstStop"] = stops[0]["loc"] if stops else None
            record["lastStop"] = stops[-1]["loc"] if stops else None

            route_list.append(record)

        result = {"routeList": route_list, "count": int(total)}
        return result, "success", 200

    def update(self, payload):
        DIRECT_UPDATE_FIELDS = {
            "route_name",
        }        
        route_id = payload.get("route_id")
        if not route_id:
            raise Exception("route_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)
        approver_id = payload.get("approver_id")

        existing_sql = text(f"""
            SELECT route_id, route_name, est_km::float, toll_cost::float, frequency, effective_from::varchar, effective_to::varchar,
                   is_active, source_loc, sink_dest, est_time
            FROM {secrets.SCHEMA}.route_mast
            WHERE route_id = :rid
        """)
        existing = self.c.execute(existing_sql, {"rid": route_id}).mappings().first()
        if not existing:
            raise RouteNotFound(f"Route ID {route_id} not found.")
        existing_dict = dict(existing)

        start_date = payload.get("effective_from") or existing_dict["effective_from"]
        end_date = payload.get("effective_to") or existing_dict["effective_to"]

        if start_date and end_date:
            overlap_q = text(f"""
                SELECT route_id, route_name, effective_from, effective_to
                FROM {secrets.SCHEMA}.route_mast
                WHERE route_id <> :route_id
                  AND is_active = TRUE
                  AND ((:start_date, :end_date) OVERLAPS (effective_from, effective_to))
                LIMIT 1
            """)
            overlap = self.c.execute(overlap_q, {
                "route_id": route_id,
                "start_date": start_date,
                "end_date": end_date,
            }).mappings().first()

            # if overlap:
            #     return {
            #         "error": f"Overlapping active route exists: {overlap['route_name']} "
            #                  f"({overlap['effective_from']} → {overlap['effective_to']})"
            #     }, 409

        stops = payload.get("stops", [])
        if stops:
            ordered_locs = [self._as_int_loc(s) for s in stops]
            for i in range(len(ordered_locs) - 1):
                if ordered_locs[i] == ordered_locs[i+1]:
                    raise ConsecutiveStopsError

            payload["source_loc"] = stops[0]["loc"]
            payload["sink_dest"] = stops[-1]["loc"]

        diff_dict = compute_diff_dict(existing_dict, payload)
        if not diff_dict:
            print("⚠️ No differences detected, skipping approval creation.")
            return {"message": "No changes detected."}, 200

        allowed_update_keys = DIRECT_UPDATE_FIELDS & payload.keys()
        set_cols = ", ".join(f"{k} = :{k}" for k in allowed_update_keys)
        remaining_update = None
        if set_cols:
            upd_sql = text(f"""
                UPDATE {secrets.SCHEMA}.route_mast
                SET {set_cols}, updated_at = timezone('Asia/Kolkata', NOW()), updated_by = :updated_by
                WHERE route_id = :rid
            """)
            params = {**payload, "updated_by": payload["updated_by"], "rid": route_id}
            try:
                self.c.execute(upd_sql, params)
            except IntegrityError as e:
                self.c.rollback()
                error_text = str(e.orig)
                if (
                    "uniq_route_name" in error_text
                    or "uniq_route_dc_name" in error_text
                ):
                    return {
                        "error": f"Route name '{payload.get('route_name')}' already exists."
                    }, 409

                raise            
        remaining_update = payload.keys() - DIRECT_UPDATE_FIELDS
        self.c.commit()  
        if remaining_update:
            approval_svc = ApprovalService(self.c, self.owner_user_id)
            approval_svc.raise_approval(
                entity_type="route",
                entity_id=route_id,
                action_type="update",
                payload_json=payload,
                diff_json=diff_dict,
                approver_id=approver_id,
            )

            print(f"✅ Approval raised for route ID {route_id}, skipping immediate DB update.")
            return {"status": "pending", "routeId": route_id, "diff": diff_dict}, 202
        return remaining_update, 200
    
