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

class RouteNotFound(Exception):
    pass


class RouteService:
    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload["updated_by"] = str(self.owner_user_id)

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.route_mast
                (route_name, est_km, toll_cost, frequency,
                 effective_from, effective_to,
                 is_active, updated_by, contract_id)
            VALUES
                (:route_name, :est_km, :toll_cost, :frequency,
                 :effective_from, :effective_to,
                 true, :updated_by, :contract_id)
            RETURNING route_id, route_name, est_km, toll_cost,
                      frequency, effective_from::varchar, effective_to::varchar,
                      is_active, contract_id, created_at::varchar, updated_at::varchar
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
                },
            ).mappings().first()

            if not row:
                raise RouteNotFound("Route could not be created.")

            self.c.commit()
            route = {snake_to_camel_case(k): v for k, v in row.items()}

            stops = payload.get("stops", [])
            if stops:
                insert_stop_sql = text(f"""
                    INSERT INTO {secrets.SCHEMA}.store_sequence_map
                        (route_id, loc, sequence_order, updated_by)
                    VALUES
                        (:route_id, :loc, :sequence_order, :updated_by)
                """)
                for i, stop_id in enumerate(stops, start=1):
                    self.c.execute(
                        insert_stop_sql,
                        {
                            "route_id": route["routeId"],
                            "loc": stop_id,
                            "sequence_order": i,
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

    # def list(
    #     self,
    #     params,
    #     limit: int = 10,
    #     offset: int = 0,
    #     search: str = ""
    # ) -> Dict[str, Any]:

    #     where = ["effective_to >= CURRENT_DATE"]
    #     vendor_id  = params.get("vendor_id")
    #     freight_type  = params.get("freight_type")
    #     dc_city = params.get("dc_city")
        
    #     sort_by = params.get("sort_by")
    #     sort_order = params.get("sort_order")

    #     if (sort_by and not sort_order) or (sort_order and not sort_by):
    #         raise
        
    #     if sort_by and sort_order:
    #         order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"
    #     else:
    #         order_sql = f"effective_to desc"

    #     if vendor_id is not None:
    #         where.append("vendor_id = :vendor_id")
    #         params["vendor_id"] = vendor_id
        
    #     if search:
    #         where.append("contract_name ILIKE :search")
    #         params["search"] = f"%{search}%" 

    #     if freight_type:
    #         where.append("freight_method = :freight_type")
    #         params["freight_type"] = freight_type

    #     if dc_city:
    #         where.append("dc_city = :dc_city")
    #         params["dc_city"] = dc_city

    #     where_sql = " AND ".join(where)
        

    #     q = text(f"""
    #         SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
    #                approval_date::varchar, effective_from::varchar, effective_to::varchar,
    #                is_active, created_at::varchar, updated_at::varchar, doc_id, dc_city
    #         FROM {secrets.SCHEMA}.contract_mast
    #         WHERE {where_sql}
    #         ORDER BY {order_sql}
    #         LIMIT :limit OFFSET :offset
    #     """)
    #     # params.update({"limit": limit, "offset": offset})
    #     params.update({"limit": limit, "offset": (int(offset) - 1) * limit})

    #     c = text(f"SELECT COUNT(*) AS c FROM {secrets.SCHEMA}.contract_mast WHERE {where_sql}")
    #     total = self.c.execute(c, params).scalar() or 0
    #     contract_list = [{snake_to_camel_case(k): v for k, v in dict(r).items()} for r in self.c.execute(q, params).mappings().all()]
    #     result=[{"contractList": contract_list, "count": int(total)}]
    #     return result, "success", 200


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

