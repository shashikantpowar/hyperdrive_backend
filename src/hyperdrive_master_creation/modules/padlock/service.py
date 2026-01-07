from sqlalchemy import text
from app_config.secrets import secrets
from utils.helper import snake_to_camel_case

class PadlockService:
    def __init__(self, conn, user_id):
        self.c = conn
        self.user_id = user_id

    def upsert(self, payload):
        asset_id = payload.get("asset_id")
        lock_id = payload.get("lock_id")

        
        check_sql = text(f"""
            SELECT id FROM {secrets.SCHEMA}.padlock_mast 
            WHERE lock_id = :lock_id  and asset_id = :asset_id
        """)
        
        existing = self.c.execute(check_sql, {"lock_id": lock_id, "asset_id": asset_id}).mappings().fetchone()

        if existing:
            update_sql = text(f"""
                UPDATE {secrets.SCHEMA}.padlock_mast 
                SET asset_id = NULL,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE id = :id
                RETURNING id
            """)
            self.c.execute(update_sql, {
                "id": existing["id"]
            })
            return {"id": existing["id"], "action": "updated"}
        else:
            update_sql = text(f"""
                UPDATE {secrets.SCHEMA}.padlock_mast 
                SET asset_id = :asset_id,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE lock_id = :lock_id
                RETURNING id
            """)
            self.c.execute(update_sql, {
                "asset_id": asset_id,
                "lock_id": lock_id
            })
            return {"id": existing["id"], "action": "updated"}
