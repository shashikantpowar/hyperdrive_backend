from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from app_config.secrets import secrets
from utils.helper import snake_to_camel_case

class PadlockService:
    def __init__(self, conn, user_id):
        self.c = conn
        self.user_id = user_id

    def upsert(self, payload):
        asset_id = payload.get("asset_id")
        device_id = payload.get("device_id")
        lock_id = payload.get("lock_id")
        # battery_perc = payload.get("battery_perc", 100)
        
        check_sql = text(f"""
            SELECT id FROM {secrets.SCHEMA}.padlock_mast 
            WHERE asset_id = :asset_id 
        """)
        
        existing = self.c.execute(check_sql, {"asset_id": asset_id}).mappings().fetchone()

        if existing:
            update_sql = text(f"""
                UPDATE {secrets.SCHEMA}.padlock_mast 
                SET device_id = :device_id,
                    lock_id = :lock_id,
                WHERE id = :id
                RETURNING id
            """)
            self.c.execute(update_sql, {
                "device_id": device_id,
                "lock_id": lock_id,
                "id": existing["id"]
            })
            return {"id": existing["id"], "action": "updated"}
        else:
            insert_sql = text(f"""
                INSERT INTO {secrets.SCHEMA}.padlock_mast 
                (device_id, asset_id, lock_id, is_active)
                VALUES 
                (:device_id, :asset_id, :lock_id, TRUE)
                RETURNING id
            """)
            
            new_id = self.c.execute(insert_sql, {
                "device_id": device_id,
                "asset_id": asset_id,
                "lock_id": lock_id,
            }).scalar()
            
            return {"id": new_id, "action": "created"}
