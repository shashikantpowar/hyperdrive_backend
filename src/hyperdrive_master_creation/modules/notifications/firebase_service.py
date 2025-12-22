
import firebase_admin
from firebase_admin import credentials, messaging
from typing import List, Dict, Any
import json
import logging
from sqlalchemy import text
from app_config.secrets import secrets

logger = logging.getLogger(__name__)

class FirebaseService:
    _instance = None
    _app = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(FirebaseService, cls).__new__(cls)
        return cls._instance

    def __init__(self):
        if not FirebaseService._app:
            self._initialize_app()

    def _initialize_app(self):
        """Initializes the Firebase Admin SDK using credentials from secrets."""
        try:
            if not secrets.FIREBASE_SERVICE_ACCOUNT:
                logger.error("FIREBASE_SERVICE_ACCOUNT not found in secrets. Firebase init skipped.")
                return

            creds_data = secrets.FIREBASE_SERVICE_ACCOUNT
            if isinstance(creds_data, str):
                try:
                    creds_data = json.loads(creds_data)
                except json.JSONDecodeError:
                    logger.error("FIREBASE_SERVICE_ACCOUNT string is not valid JSON.")
                    return
            
            cred = credentials.Certificate(creds_data)
            FirebaseService._app = firebase_admin.initialize_app(cred, name="hyperdrive")
            logger.info("Firebase Admin SDK initialized successfully.")
        except ValueError:
            try:
                FirebaseService._app = firebase_admin.get_app("hyperdrive")
                logger.info("Retrieved existing Firebase app instance.")
            except Exception as e:
                logger.error(f"Failed to initialize Firebase app: {e}")
        except Exception as e:
            logger.error(f"Unexpected error initializing Firebase: {e}")

    def send_multicast(self, conn, user_ids: List[int], title: str, body: str, data: Dict[str, str] = None) -> None:
        """
        Sends a multicast message to all devices registered for the given user_ids.
        """
        if not user_ids:
            return

        if not FirebaseService._app:
            logger.warning("Firebase app not initialized. Cannot send notification.")
            return

        try:
            # 1. Fetch tokens for these users
            # Convert user_ids to string for query if column is varchar, or adapt as needed.
            # Based on previous code, user_id handling seems to vary (str vs int). 
            # My setup script used VARCHAR(50) for flexibility.
            
            # Ensure unique IDs and convert to appropriate type if needed
            uids = list(set(user_ids))
            
            # This query assumes connection 'conn' is an SQLAlchemy connection
            # and that user_fcm_tokens table exists.
            query = text(f"""
                SELECT fcm_token 
                FROM {secrets.SCHEMA}.user_fcm_tokens
                WHERE user_id IN :uids
            """)
            
            # Handling params for IN clause might vary by driver; passing tuple is standard for pg
            rows = conn.execute(query, {"uids": tuple(map(str, uids))}).mappings().all()
            tokens = [row['fcm_token'] for row in rows if row.get('fcm_token')]

            if not tokens:
                logger.info(f"No FCM tokens found for users: {uids}")
                return

            str_data = {k: str(v) for k, v in (data or {}).items()}
            
            message = messaging.MulticastMessage(
                notification=messaging.Notification(
                    title=title,
                    body=body
                ),
                data=str_data,
                tokens=tokens
            )
            
            response = messaging.send_multicast(message, app=FirebaseService._app)
            
            logger.info(f"FCM Multicast sent. Success: {response.success_count}, Failure: {response.failure_count}")
            
            if response.failure_count > 0:
                responses = response.responses
                failed_tokens = []
                for idx, resp in enumerate(responses):
                    if not resp.success:
                        failed_tokens.append(tokens[idx])
                        logger.error(f"Failed to send to token {tokens[idx]}: {resp.exception}")
                
                self._prune_invalid_tokens(conn, failed_tokens)

        except Exception as e:
            logger.exception(f"Error sending FCM multicast: {e}")

    def _prune_invalid_tokens(self, conn, tokens: List[str]):
        """Removes invalid tokens from DB."""
        if not tokens:
            return
        try:
            logger.info(f"Pruning {len(tokens)} potentially invalid tokens...")
            delete_sql = text(f"""
                DELETE FROM {secrets.SCHEMA}.user_fcm_tokens
                WHERE fcm_token IN :tokens
            """)
            conn.execute(delete_sql, {"tokens": tuple(tokens)})
            conn.commit()
        except Exception as e:
            logger.error(f"Error pruning tokens: {e}")

    def register_token(self, conn, user_id: str, token: str, device_type: str = "unknown"):
        """Registers or updates a device token for a user."""
        try:
            sql = text(f"""
                INSERT INTO {secrets.SCHEMA}.user_fcm_tokens (user_id, fcm_token, device_type, updated_at)
                VALUES (:uid, :token, :dtype, NOW())
                ON CONFLICT (user_id, fcm_token) 
                DO UPDATE SET updated_at = NOW(), device_type = EXCLUDED.device_type
            """)
            conn.execute(sql, {"uid": str(user_id), "token": token, "dtype": device_type})
            logger.info(f"Registered FCM token for user {user_id}")
        except Exception as e:
            logger.error(f"Error registering FCM token: {e}")
            raise
