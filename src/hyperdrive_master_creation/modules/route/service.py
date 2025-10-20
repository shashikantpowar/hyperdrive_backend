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


class RouteNotFound(Exception):
    pass


class RouteService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload["updated_by"] = str(self.owner_user_id)
        print("🐍 File: route/service.py | Line: 27 | create ~ payload",payload)
        stops = payload.get("stops", [])

        source_loc = stops[0].get("loc")
        sink_dest = stops[-1].get("loc")

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name, est_km, toll_cost, frequency,
                 effective_from, effective_to,
                 is_active, updated_by, contract_id, source_loc, sink_dest, est_time)
            VALUES
                (:route_name, :est_km, :toll_cost, :frequency,
                 :effective_from, :effective_to,
                 true, :updated_by, :contract_id, :source_loc, :sink_dest, :est_time)
            RETURNING route_id, route_name, est_km, toll_cost,
                      frequency, effective_from::varchar, effective_to::varchar,
                      is_active, contract_id, source_loc, sink_dest, est_time, created_at::varchar, updated_at::varchar
        """)

        try:
            row = self.c.execute(
                sql,
                {
                    "route_name": payload["route_name"],
                    "est_km": payload.get("estimated_km"),
                    "toll_cost": payload.get("tollCost", 0),
                    "frequency": json.dumps(payload.get("frequency")),
                    "effective_from": payload.get("start_date"),
                    "effective_to": payload.get("end_date"),
                    "updated_by": payload["updated_by"],
                    "contract_id": payload["contract_id"],
                    "source_loc": source_loc,
                    "sink_dest": sink_dest,  
                    "est_time":payload.get('estimated_time')
                },
            ).mappings().first()

            if not row:
                raise RouteNotFound("Route could not be created.")

            route = {snake_to_camel_case(k): v for k, v in row.items()}

            if stops:
                insert_stop_sql = text(f"""
                    INSERT INTO {secrets.SCHEMA}.store_sequence_mast
                        (route_id, loc, sequence_order, distance_prev, time_prev, updated_by)
                    VALUES
                        (:route_id, :loc, :sequence_order, :distance_prev, :time_prev, :updated_by)
                """)

                for i, stop in enumerate(stops, start=1):
                    # handle dict or raw integer loc
                    loc = int(stop["loc"]) if isinstance(stop, dict) else int(stop)
                    # safely coerce numeric values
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

            self.c.commit()

            return route, 200

        except Exception as e:
            self.c.rollback()
            raise e

        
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

        where = ["1=1"]  # start with always-true condition
        query_params = {}

        contract_id = params.get("contractId")
        freight_method = params.get("freightMethod")
        dc_city = params.get("dcCity")
        is_active = params.get("isActive")
        start_date = params.get("startDate")
        end_date = params.get("endDate")

        sort_by = params.get("sortBy")
        sort_order = params.get("sortOrder")

        # --- Dynamic sorting ---
        if sort_by and sort_order:
            order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
        else:
            order_sql = "created_at desc"

        # --- Filters ---
        if contract_id:
            where.append("contract_id = :contract_id")
            query_params["contract_id"] = contract_id

        if freight_method:
            where.append("freight_method = :freight_method")
            query_params["freight_method"] = freight_method

        if dc_city:
            where.append("dc_city = :dc_city")
            query_params["dc_city"] = dc_city

        if is_active is not None:
            where.append("is_active = :is_active")
            query_params["is_active"] = is_active

        if start_date:
            where.append("effective_from >= :start_date")
            query_params["start_date"] = start_date

        if end_date:
            where.append("effective_to <= :end_date")
            query_params["end_date"] = end_date

        if search:
            where.append("route_name ILIKE :search")
            query_params["search"] = f"%{search}%"

        where_sql = " AND ".join(where)

        query_params.update({
            "limit": limit,
            "offset": (offset - 1) * limit
        })

        q = text(f"""
            SELECT route_id, route_name, est_km, toll_cost, frequency, 
                   effective_from::varchar, effective_to::varchar,
                   is_active, created_at::varchar, updated_at::varchar,
                   updated_by, contract_id, freight_method, est_time
            FROM {secrets.SCHEMA}.route_mast
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        c = text(f"SELECT COUNT(*) AS c FROM {secrets.SCHEMA}.route_mast WHERE {where_sql}")

        total = self.c.execute(c, query_params).scalar() or 0
        rows = self.c.execute(q, query_params).mappings().all()

        route_list = [
            {snake_to_camel_case(k): v for k, v in dict(row).items()}
            for row in rows
        ]

        result = [{
            "routeList": route_list,
            "count": int(total)
        }]

        return result, "success", 200

    # def update(self, contract_id: int, body: Dict[str, Any]) -> Dict[str, Any]:
    #     fields = {
    #         "vendor_id": body.get("vendor_id"),
    #         "freight_method": (body.get("freight_method") or "").upper() if body.get("freight_method") else None,
    #         "contract_details": body.get("contract_details"),
    #         "effective_from": body.get("effective_from"),
    #         "effective_to": body.get("effective_to"),
    #         "is_active": body.get("is_active"),
    #         "contract_name": body.get("contract_name"),
    #         "dc_city": body.get("dc_city")
    #     }

    #     # Build dynamic SET
    #     set_parts = []
    #     params = {"id": contract_id}
    #     for col, val in fields.items():
    #         if val is not None:
    #             set_parts.append(f"{col} = :{col}")
    #             params[col] = val
    #     if not set_parts:
    #         # nothing to update
    #         return self.get(contract_id)

    #     set_parts.append("updated_at = NOW()")
    #     set_sql = ", ".join(set_parts)

    #     try:
    #         sql = text(f"""
    #             UPDATE {secrets.SCHEMA}.contract_mast
    #             SET {set_sql}
    #             WHERE contract_id = :id
    #             RETURNING contract_id, contract_name, vendor_id, freight_method, contract_details,
    #                     approval_date::varchar, effective_from::varchar, effective_to::varchar,
    #                     is_active, dc_city, created_at::varchar, updated_at::varchar
    #         """)
    #         row = self.c.execute(sql, params).mappings().first()
    #         self.c.commit()
    #     except IntegrityError as e:
    #         self.c.rollback()
    #         if 'uniq_vendor_freight_dc_active_contract' in str(e.orig):
    #             return None, 409
    #         else:
    #             raise
    #     if not row:
    #         raise ContractNotFound()
        
    #     contract_list = {snake_to_camel_case(k): v for k, v in dict(row).items()}
    #     return contract_list, 200

