# services/contracts.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.engine import Row, Connection
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from app_config.secrets import secrets
from utils.helper import snake_to_camel_case, camel_to_snake_case
import boto3
import json
from typing import Dict, Any, Tuple, List
import traceback
from modules.approval.service import ApprovalService
class RouteNotFound(Exception):
    pass

class RouteAlreadyExist(Exception):
    pass

class RouteService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        print("🐍 File: route/service.py | create ~ payload", payload)
        stops = payload.get("stops", [])
        if not stops or len(stops) < 2:
            raise Exception("At least two stops are required to create a route.")

        new_stores = {int(stop["loc"]) if isinstance(stop, dict) else int(stop) for stop in stops}

        existing_routes_sql = text(f"""
            SELECT route_id, ARRAY_AGG(loc ORDER BY sequence_order) AS store_seq
            FROM {secrets.SCHEMA}.store_sequence_mast
            GROUP BY route_id
        """)
        existing_routes = self.c.execute(existing_routes_sql).mappings().all()

        for r in existing_routes:
            existing_stores = set(r["store_seq"] or [])
            if not existing_stores:
                continue

            if new_stores.issubset(existing_stores) or new_stores == existing_stores:
                raise RouteAlreadyExist
            
        source_loc = list(new_stores)[0]
        sink_dest = list(new_stores)[-1]

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name, est_km, toll_cost, frequency,
                effective_from, effective_to,
                is_active, updated_by, source_loc, sink_dest, est_time)
            VALUES
                (:route_name, :est_km, :toll_cost, :frequency,
                :effective_from, :effective_to,
                TRUE, :updated_by, :source_loc, :sink_dest, :est_time)
            RETURNING route_id, route_name, est_km::float, toll_cost::float,
                    frequency, effective_from::varchar, effective_to::varchar,
                    is_active, source_loc, sink_dest, est_time,
                    created_at::varchar, updated_at::varchar
        """)

        row = self.c.execute(
            sql,
            {
                "route_name": payload["route_name"],
                "est_km": payload.get("estimated_km"),
                "toll_cost": payload.get("toll_cost", 0),
                "frequency": json.dumps(payload.get("frequency")),
                "effective_from": payload.get("start_date"),
                "effective_to": payload.get("end_date"),
                "updated_by": payload["updated_by"],
                "source_loc": source_loc,
                "sink_dest": sink_dest,
                "est_time": payload.get("estimated_time"),
            },
        ).mappings().first()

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

        
    # def get(self, contract_id: int) -> Dict[str, Any]:
    #     sql = text(f"""
    #         SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
    #                approval_date::varchar, effective_from::varchar, effective_to::varchar,
    #                 is_active, dc_city, created_at::varchar, updated_at::varchar
    #         FROM {secrets.SCHEMA}.contract_mast
    #         WHERE contract_id = :id
    #           AND is_active = TRUE
    #     """)
    #     row = self.c.execute(sql, {"id": contract_id}).mappings().first()
    #     if not row:
    #         raise ContractNotFound()
    #     contract_list = [{snake_to_camel_case(k): v for k, v in dict(row).items()}]
    #     return contract_list, 200

    def list(
        self,
        params: Dict[str, Any],
        limit: int = 10,
        offset: int = 1,
        search: str = ""
    ) -> Tuple[List[Dict[str, Any]], str, int]:

        where = ["1=1"]
        query_params = {}

        contract_id = params.get("contract_id")
        freight_method = params.get("freight_method")
        dc_city = params.get("dc_city")
        is_active = params.get("is_active")
        start_date = params.get("start_date")
        end_date = params.get("end_date")
        source_loc = params.get("source")
        dest_loc = params.get("destination")
        frequency = params.get("frequency")
        stop_id = params.get("stop")

        sort_by = params.get("sort_by")
        sort_order = params.get("sort_order")

        if sort_by and sort_order:
            order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
        else:
            order_sql = "created_at desc"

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
            SELECT * FROM (
                SELECT DISTINCT ON (rm.route_id)
                    rm.route_id, rm.route_name, est_km, toll_cost::float, frequency,
                    rm.effective_from::varchar, rm.effective_to::varchar,
                    rm.is_active, rm.created_at::varchar, rm.updated_at::varchar,
                    rm.updated_by, rm.freight_method, est_time
                FROM {secrets.SCHEMA}.route_mast rm
                {join_sql}
                WHERE {where_sql}
                ORDER BY {inner_order}
            ) t
            ORDER BY {outer_order}
            LIMIT :limit OFFSET :offset
        """)

        c = text(f"""
            SELECT COUNT(DISTINCT rm.route_id) AS c
            FROM {secrets.SCHEMA}.route_mast rm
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

    # def update(self, payload: Dict[str, Any]) -> Dict[str, Any]:
    #     route_id = payload.get("route_id")
    #     if not route_id:
    #         raise Exception("route_id is required for update.")

    #     payload["updated_by"] = str(self.owner_user_id)

    #     stops = payload.get("stops", [])
    #     source_loc = stops[0]["loc"] if stops else None
    #     sink_dest = stops[-1]["loc"] if stops else None

    #     update_fields = []
    #     params = {"route_id": route_id, "updated_by": payload["updated_by"]}

    #     if "route_name" in payload:
    #         update_fields.append("route_name = :route_name")
    #         params["route_name"] = payload["route_name"]

    #     if "toll_cost" in payload:
    #         update_fields.append("toll_cost = :toll_cost")
    #         params["toll_cost"] = payload["toll_cost"]

    #     if "frequency" in payload:
    #         update_fields.append("frequency = :frequency")
    #         params["frequency"] = json.dumps(payload["frequency"])

    #     if "start_date" in payload:
    #         update_fields.append("effective_from = :effective_from")
    #         params["effective_from"] = payload["start_date"]

    #     if "end_date" in payload:
    #         update_fields.append("effective_to = :effective_to")
    #         params["effective_to"] = payload["end_date"]

    #     if "is_active" in payload:
    #         update_fields.append("is_active = :is_active")
    #         params["is_active"] = payload["is_active"]

    #     if source_loc:
    #         update_fields.append("source_loc = :source_loc")
    #         params["source_loc"] = source_loc

    #     if sink_dest:
    #         update_fields.append("sink_dest = :sink_dest")
    #         params["sink_dest"] = sink_dest

    #     if not update_fields:
    #         raise Exception("No valid fields to update.")

    #     if ("start_date" in payload or "end_date" in payload or payload.get("is_active") is True):
    #         start_date = payload.get("start_date")
    #         end_date = payload.get("end_date")

    #         overlap_q = text(f"""
    #             SELECT route_id, route_name, effective_from, effective_to
    #             FROM {secrets.SCHEMA}.route_mast
    #             WHERE route_id <> :route_id
    #             AND is_active = TRUE
    #             AND (
    #                 (:start_date, :end_date) OVERLAPS (effective_from, effective_to)
    #             )
    #             LIMIT 1
    #         """)

    #         overlap = self.c.execute(overlap_q, {
    #             "route_id": route_id,
    #             "start_date": start_date,
    #             "end_date": end_date
    #         }).mappings().first()

    #         if overlap:
    #             raise Exception(
    #                 f"Active route already exists for overlapping date range: {overlap['route_name']} "
    #                 f"({overlap['effective_from']} → {overlap['effective_to']})"
    #             )

    #     update_sql = text(f"""
    #         UPDATE {secrets.SCHEMA}.route_mast
    #         SET {', '.join(update_fields)}, updated_by = :updated_by, updated_at = NOW()
    #         WHERE route_id = :route_id
    #         RETURNING route_id, route_name, est_km::float, toll_cost::float, frequency,
    #                 effective_from::varchar, effective_to::varchar,
    #                 is_active, source_loc, sink_dest,
    #                 created_at::varchar, updated_at::varchar
    #     """)

    #     try:
    #         row = self.c.execute(update_sql, params).mappings().first()
    #         if not row:
    #             raise RouteNotFound(f"Route ID {route_id} not found.")
    #         self.c.commit()

    #         route = {snake_to_camel_case(k): v for k, v in row.items()}

    #         if stops:
    #             del_sql = text(f"DELETE FROM {secrets.SCHEMA}.store_sequence_mast WHERE route_id = :route_id")
    #             self.c.execute(del_sql, {"route_id": route_id})
    #             self.c.commit()

    #             insert_stop_sql = text(f"""
    #                 INSERT INTO {secrets.SCHEMA}.store_sequence_mast
    #                     (route_id, loc, sequence_order, distance_prev, time_prev, updated_by)
    #                 VALUES
    #                     (:route_id, :loc, :sequence_order, :distance_prev, :time_prev, :updated_by)
    #             """)

    #             for i, stop in enumerate(stops, start=1):
    #                 loc = int(stop["loc"]) if isinstance(stop, dict) else int(stop)
    #                 distance_prev = float(stop.get("distancePrev", 0)) if isinstance(stop, dict) else 0.0
    #                 time_prev = stop.get("timePrev", 0)
    #                 if isinstance(time_prev, str) and "h" in time_prev:
    #                     h, m = 0, 0
    #                     parts = time_prev.replace("m", "").split("h")
    #                     if parts[0]:
    #                         h = int(parts[0].strip())
    #                     if len(parts) > 1 and parts[1].strip():
    #                         m = int(parts[1].strip())
    #                     time_prev = h * 60 + m
    #                 elif isinstance(time_prev, str):
    #                     time_prev = int(time_prev.replace("m", "").strip() or 0)

    #                 self.c.execute(insert_stop_sql, {
    #                     "route_id": route_id,
    #                     "loc": loc,
    #                     "sequence_order": i,
    #                     "distance_prev": distance_prev,
    #                     "time_prev": time_prev,
    #                     "updated_by": payload["updated_by"],
    #                 })

    #             self.c.commit()

    #         return route, 200

    #     except Exception as e:
    #         self.c.rollback()
    #         raise e

    def update(self, payload):
        route_id = payload.get("route_id")
        if not route_id:
            raise Exception("route_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)
        approver_id = payload.get("approver_id")

        # --- Step 1: Get current data
        existing_sql = text(f"""
            SELECT route_id, route_name, est_km, toll_cost, frequency, effective_from, effective_to,
                   is_active, source_loc, sink_dest
            FROM {secrets.SCHEMA}.route_mast
            WHERE route_id = :rid
        """)
        existing = self.c.execute(existing_sql, {"rid": route_id}).mappings().first()
        if not existing:
            raise RouteNotFound(f"Route ID {route_id} not found.")

        # --- Step 2: Overlap validation
        start_date = payload.get("start_date") or existing["effective_from"]
        end_date = payload.get("end_date") or existing["effective_to"]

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

            if overlap:
                return {
                    "error": f"Overlapping active route exists: {overlap['route_name']} "
                             f"({overlap['effective_from']} → {overlap['effective_to']})"
                }, 409

        # --- Step 3: Stop processing for approval
        stops = payload.get("stops", [])
        if stops:
            payload["source_loc"] = stops[0]["loc"]
            payload["sink_dest"] = stops[-1]["loc"]

        # --- Step 4: Raise approval instead of updating immediately
        approval_svc = ApprovalService(self.c, self.owner_user_id)
        approval_res = approval_svc.raise_approval(
            entity_type="route",
            entity_id=route_id,
            action_type="update",
            payload_json=payload,
            approver_id=approver_id,
        )

        if isinstance(approval_res, tuple) and approval_res[1] != 202:
            return approval_res
        elif isinstance(approval_res, dict) and approval_res.get("status") != "pending":
            return approval_res

        print(f"✅ Approval raised for route ID {route_id}, skipping immediate DB update.")
        return approval_res