from sqlalchemy import text
from utils.helper import snake_to_camel_case, camel_to_snake_case
from app_config.secrets import secrets


class FleetNotFound(Exception):
    pass


class FleetService:
    def __init__(self, conn, owner_user_id):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload):
        payload["updated_by"] = str(self.owner_user_id)
        payload.setdefault("rc_doc_id", None)
        payload.setdefault("insurance_doc_id", None)
        
        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.fleet_mast
                (vehicle_num, vendor_id, vehicle_type, payload_wt, payload_vol,
                 length_ft, width_ft, height_ft, volume_cft, km_type,
                 gps_provider, gps_device_number, is_gps_enabled,
                 manufac_year, reg_date, rc_doc_id, insurance_doc_id, is_active, updated_by)
            VALUES
                (:vehicle_num, :vendor_id, :vehicle_type, :payload_wt, :payload_vol,
                 :length_ft, :width_ft, :height_ft, :volume_cft, :km_type,
                 :gps_provider, :gps_device_number, :is_gps_enabled,
                 :manufac_year, :reg_date, rc_doc_id, insurance_doc_id, true, :updated_by)
            RETURNING fleet_id, vehicle_num, vendor_id, vehicle_type,
                      gps_device_number, is_gps_enabled, is_active,
                      created_at::varchar, updated_at::varchar
        """)

        row = self.c.execute(sql, payload).mappings().first()
        if not row:
            raise FleetNotFound("Failed to create fleet entry.")

        self.c.commit()
        return {snake_to_camel_case(k): v for k, v in row.items()}, 200


    def update(self, payload):
        fleet_id = payload.get("fleet_id")
        if not fleet_id:
            raise Exception("fleet_id is required for update.")

        payload["updated_by"] = str(self.owner_user_id)

        excluded = {"fleet_id", "created_at"}
        update_fields = [f"{k} = :{k}" for k in payload.keys() if k not in excluded]

        if not update_fields:
            raise Exception("No fields provided for update.")

        sql = text(f"""
            UPDATE {secrets.SCHEMA}.fleet_mast
            SET {', '.join(update_fields)}, updated_at = NOW()
            WHERE fleet_id = :fleet_id
            RETURNING fleet_id, vehicle_num, vehicle_type,
                      payload_wt, payload_vol, is_gps_enabled,
                      rc_doc_id, insurance_doc_id,
                      updated_at::varchar
        """)

        row = self.c.execute(sql, payload).mappings().first()
        if not row:
            raise FleetNotFound(f"Fleet ID {fleet_id} not found.")

        self.c.commit()
        return {snake_to_camel_case(k): v for k, v in row.items()}, 200


    def list(self, params, limit=10, offset=1, search=""):
        where = ["1=1"]
        query_params = {}

        if vendor_id := params.get("vendor_id"):
            where.append("vendor_id = :vendor_id")
            query_params["vendor_id"] = vendor_id

        if vehicle_type := params.get("vehicle_type"):
            where.append("vehicle_type ILIKE :vehicle_type")
            query_params["vehicle_type"] = f"%{vehicle_type}%"

        if search:
            where.append("(vehicle_num ILIKE :search OR gps_device_number ILIKE :search)")
            query_params["search"] = f"%{search}%"

        if is_active := params.get("is_active"):
            where.append("is_active = :is_active")
            query_params["is_active"] = is_active.lower() == "true"

        sort_by = params.get("sort_by", "updated_at")
        sort_order = params.get("sort_order", "desc")

        where_sql = " AND ".join(where)
        order_sql = f"{camel_to_snake_case(sort_by)} {sort_order}"

        q = text(f"""
            SELECT fleet_id, vehicle_num, vendor_id, vehicle_type, payload_wt, payload_vol,
                   gps_provider, gps_device_number, is_gps_enabled, is_active,
                   created_at::varchar, updated_at::varchar
            FROM {secrets.SCHEMA}.fleet_mast
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        query_params.update({"limit": limit, "offset": (offset - 1) * limit})
        c = text(f"SELECT COUNT(*) FROM {secrets.SCHEMA}.fleet_mast WHERE {where_sql}")
        total = self.c.execute(c, query_params).scalar() or 0

        fleet_list = [
            {snake_to_camel_case(k): v for k, v in dict(r).items()}
            for r in self.c.execute(q, query_params).mappings().all()
        ]

        result = [{"fleetList": fleet_list, "count": int(total)}]
        return result, "success", 200


    # def delete(self, payload):
    #     fleet_id = payload.get("fleet_id")
    #     if not fleet_id:
    #         raise Exception("fleet_id is required to delete.")

    #     sql = text(f"""
    #         UPDATE {secrets.SCHEMA}.fleet_mast
    #         SET is_active = :is_active, updated_by = :updated_by, updated_at = NOW()
    #         WHERE fleet_id = :fleet_id
    #         RETURNING fleet_id, is_active, updated_at::varchar
    #     """)
    #     row = self.c.execute(sql, {
    #         "fleet_id": fleet_id,
    #         "is_active": payload.get("is_active", False),
    #         "updated_by": str(self.owner_user_id)
    #     }).mappings().first()

    #     if not row:
    #         raise FleetNotFound(f"Fleet ID {fleet_id} not found.")
    #     self.c.commit()

    #     return {snake_to_camel_case(k): v for k, v in row.items()}, 200
