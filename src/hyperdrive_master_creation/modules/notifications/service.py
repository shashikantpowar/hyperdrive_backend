from sqlalchemy import text
from sqlalchemy.engine import Connection
from typing import Dict, Any, Tuple, List
import json
from utils.helper import snake_to_camel_case
import json
from googleapiclient.discovery import build
from google.oauth2 import service_account
from app_config.secrets import secrets

class NotificationService:
    def __init__(self, conn: Connection, user_id: int):
        self.c = conn
        self.user_id = user_id
        self._DM_CACHE = {}

    def create(
        self,
        *,
        target_user_id: int,
        actor_user_id: int | None,
        entity_type: str,
        entity_id: int,
        action_type: str,
        title: str,
        message: str,
        redirect_url: str | None = None,
        payload: dict | None = None,
        send_chat: bool = True,
        db_message: str | None = None,
    ) -> int:

        q = text(f"""
            INSERT INTO {secrets.SCHEMA}.app_notification (
                user_id, actor_user_id,
                entity_type, entity_id, action_type,
                title, message, payload_json, redirect_url
            )
            VALUES (
                :user_id, :actor_user_id,
                :entity_type, :entity_id, :action_type,
                :title, :message, :payload_json, :redirect_url
            )
            RETURNING id
        """)

        nid = self.c.execute(q, {
            "user_id": target_user_id,
            "actor_user_id": actor_user_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action_type": action_type,
            "title": title,
            "message": db_message or message,
            "payload_json": json.dumps(payload or {}),
            "redirect_url": redirect_url,
        }).scalar()

        if send_chat:
            self._register_delivery(nid, "chat")

        return nid

    def _register_delivery(self, notification_id: int, channel: str):
        self.c.execute(text(f"""
            INSERT INTO {secrets.SCHEMA}.notification_delivery (
                notification_id, channel, status
            )
            VALUES (:nid, :channel, 'pending')
            ON CONFLICT DO NOTHING
        """), {
            "nid": notification_id,
            "channel": channel
        })
    def list(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        unread_only: bool = False
    ) -> Tuple[Dict[str, Any], str, int]:

        where = ["an.user_id = :uid"]
        params = {"uid": self.user_id, "limit": limit, "offset": offset}

        if unread_only:
            where.append("an.is_read = FALSE")

        where_sql = " AND ".join(where)

        count_q = text(f"""
            SELECT COUNT(*)
            FROM {secrets.SCHEMA}.app_notification an
            WHERE {where_sql}
        """)

        total = self.c.execute(count_q, params).scalar() or 0

        q = text(f"""
            SELECT
                an.id,
                entity_type,
                entity_id,
                action_type,
                an.title,
                message,
                redirect_url,
                payload_json,
                is_read,
                an.created_at::varchar,
                an.user_id,
                mu.profile_uri
            FROM {secrets.SCHEMA}.app_notification an
            LEFT JOIN master_dev.ad ad ON ad.employeeid = an.user_id::varchar
            LEFT JOIN master_dev.user mu ON mu.identifier = ad.samaccountname
            WHERE {where_sql}
            ORDER BY created_at DESC
            LIMIT :limit OFFSET :offset
        """)

        rows = self.c.execute(q, params).mappings().all()

        notifications = [
            {snake_to_camel_case(k): v for k, v in r.items()}
            for r in rows
        ]

        return {
            "notifications": notifications,
            "count": int(total)
        }, "success", 200

    def mark_read(self, notification_id: int):
        self.c.execute(text(f"""
            UPDATE {secrets.SCHEMA}.app_notification
            SET is_read = TRUE
            WHERE id = :nid
              AND user_id = :uid
        """), {
            "nid": notification_id,
            "uid": self.user_id
        })



class ChatDispatcher:
    _DM_CACHE = {}

    def __init__(self, hyperdrive_secret: str):
        service_account_info = json.loads(hyperdrive_secret)

        chat_creds = service_account.Credentials.from_service_account_info(
            service_account_info,
            scopes=secrets.CHAT_SCOPE
        )

        dir_creds = service_account.Credentials.from_service_account_info(
            service_account_info,
            scopes=secrets.DIR_SCOPE
        ).with_subject(secrets.ADMIN_EMAIL)

        self.chat_client = build(
            "chat", "v1", credentials=chat_creds, cache_discovery=False
        )
        self.directory_client = build(
            "admin", "directory_v1", credentials=dir_creds, cache_discovery=False
        )

    def send_message_only(self, email: str, message: str) -> None:
        """
        Sends the message via Google Chat API. 
        Does NOT interact with DB.
        Raises exception on failure.
        """
        if email not in self._DM_CACHE:
            user = self.directory_client.users().get(
                userKey=email, fields="id"
            ).execute()

            dm_space = self.chat_client.spaces().findDirectMessage(
                name=f"users/{user['id']}"
            ).execute()

            self._DM_CACHE[email] = dm_space["name"]

        self.chat_client.spaces().messages().create(
            parent=self._DM_CACHE[email],
            body={"text": message}
        ).execute()

    def send(self, conn, *, notification_id: int, email: str, message: str):
        try:
            self.send_message_only(email, message)
            self._mark_sent(conn, notification_id)
        except Exception as e:
            print("ChatDispatcher send error:", e)
            self._mark_failed(conn, notification_id, str(e))

    def _mark_sent(self, conn, notification_id: int):
        conn.execute(text(f"""
            UPDATE {secrets.SCHEMA}.notification_delivery
            SET status = 'sent',
                sent_at = timezone('Asia/Kolkata', NOW()),
                last_attempt_at = timezone('Asia/Kolkata', NOW()),
                attempt_count = attempt_count + 1
            WHERE notification_id = :nid
              AND channel = 'chat'
        """), {"nid": notification_id})

    def _mark_failed(self, conn, notification_id: int, error: str):
        conn.execute(text(f"""
            UPDATE {secrets.SCHEMA}.notification_delivery
            SET status = 'failed',
                error_message = :err,
                last_attempt_at = timezone('Asia/Kolkata', NOW()),
                attempt_count = attempt_count + 1
            WHERE notification_id = :nid
              AND channel = 'chat'
        """), {
            "nid": notification_id,
            "err": error[:500]
        })
