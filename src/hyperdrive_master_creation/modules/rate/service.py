from sqlalchemy import text
from utils.helper import snake_to_camel_case, camel_to_snake_case
from app_config.secrets import secrets
import json


class RateNotFound(Exception):
    pass


class RateService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.rate_mast
                (contract_id, vehicle_type_primary, vehicle_type_alternate,
                 payload_capacity_min, payload_capacity_max, trip_rate,
                 trip_rate_route_id, per_km_rate, min_guarantee_km, mg_amount,
                 waiting_charge_per_hour, effective_from, effective_to,
                 pri_fleet_id, sec_fleet_id, doc_id, updated_by)
            VALUES
                (:contract_id, :vehicle_type_primary, :vehicle_type_alternate,
                 :payload_capacity_min, :payload_capacity_max, :trip_rate,
                 :trip_rate_route_id, :per_km_rate, :min_guarantee_km, :mg_amount,
                 :waiting_charge_per_hour, :effective_from, :effective_to,
                 :pri_fleet_id, :sec_fleet_id, :doc_id, :updated_by)
            RETURNING rate_id, contract_id, vehicle_type_primary,
                      trip_rate, per_km_rate, doc_id, effective_from::varchar, effective_to::varchar,
                      created_at::varchar, updated_at::varchar
        """)

        row = self.c.execute(sql, {
            "contract_id": payload["contract_id"],
            "vehicle_type_primary": payload.get("vehicle_type_primary"),
            "vehicle_type_alternate": payload.get("vehicle_type_alternate"),
            "payload_capacity_min": payload.get("payload_capacity_min"),
            "payload_capacity_max": payload.get("payload_capacity_max"),
            "trip_rate": payload.get("trip_rate"),
            "trip_rate_route_id": payload.get("trip_rate_route_id"),
            "per_km_rate": payload.get("per_km_rate"),
            "min_guarantee_km": payload.get("min_guarantee_km"),
            "mg_amount": payload.get("mg_amount"),
            "waiting_charge_per_hour": payload.get("waiting_charge_per_hour"),
            "effective_from": payload.get("effective_from"),
            "effective_to": payload.get("effective_to"),
            "pri_fleet_id": payload.get("pri_fleet_id"),
            "sec_fleet_id": payload.get("sec_fleet_id"),
            "updated_by": payload["updated_by"],
            "doc_id": payload.get("doc_id"),
        }).mappings().first()

        if not row:
            raise RateNotFound("Failed to create rate entry.")

        self.c.commit()
        return {snake_to_camel_case(k): v for k, v in row.items()}, 200
    
    def update(self, payload):
        rate_id = payload.get("rate_id")
        if not rate_id:
            raise Exception("rate_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)

        excluded = {"rate_id", "created_at"}
        update_fields = [f"{k} = :{k}" for k in payload.keys() if k not in excluded]

        if not update_fields:
            raise Exception("No fields provided for update.")

        sql = text(f"""
            UPDATE {secrets.SCHEMA}.rate_mast
            SET {', '.join(update_fields)}, updated_at = NOW()
            WHERE rate_id = :rate_id
            RETURNING rate_id, contract_id, vehicle_type_primary, vehicle_type_alternate,
                      trip_rate, per_km_rate, mg_amount, waiting_charge_per_hour,
                      pri_fleet_id, sec_fleet_id, doc_id, updated_at::varchar
        """)

        row = self.c.execute(sql, payload).mappings().first()
        if not row:
            raise RateNotFound(f"Rate ID {rate_id} not found.")

        self.c.commit()
        return {snake_to_camel_case(k): v for k, v in row.items()}, 200

    def list(self, params, limit=10, offset=1, search=""):
        where = ["1=1"]
        query_params = {}

        if contract_id := params.get("contract_id"):
            where.append("contract_id = :contract_id")
            query_params["contract_id"] = contract_id

        if vehicle_type := params.get("vehicle_type"):
            where.append("vehicle_type_primary ILIKE :vehicle_type")
            query_params["vehicle_type"] = f"%{vehicle_type}%"

        if search:
            where.append("(vehicle_type_primary ILIKE :search OR vehicle_type_alternate ILIKE :search)")
            query_params["search"] = f"%{search}%"

        if start := params.get("effective_from"):
            where.append("effective_from >= :start")
            query_params["start"] = start

        if end := params.get("effective_to"):
            where.append("effective_to <= :end")
            query_params["end"] = end

        sort_by = params.get("sort_by", "updated_at")
        sort_order = params.get("sortOrder", "desc")

        where_sql = " AND ".join(where)
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"

        q = text(f"""
            SELECT rate_id, rm.contract_id, vehicle_type_primary, trip_rate, per_km_rate,
                   min_guarantee_km, mg_amount, rm.effective_from::varchar, rm.effective_to::varchar,
                   rm.created_at::varchar, rm.updated_at::varchar
            FROM {secrets.SCHEMA}.rate_mast rm
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})

        c = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.rate_mast WHERE {where_sql}")
        total = self.c.execute(c, query_params).scalar() or 0

        result = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in self.c.execute(q, query_params).mappings().all()
        ]

        return {"rateList": result, "count": int(total)}, "success", 200
