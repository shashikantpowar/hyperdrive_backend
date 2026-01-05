import json
import pandas as pd
import numpy as np
from config import *
import logging
from sqlalchemy import text
from datetime import datetime


# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)


def snack_to_camel_case(text: str):
    """
    Function created to convert snack case to camel case.
    """
    return "".join([w.title() if i > 0 else w for i, w in enumerate(text.split("_"))])

def get_payload(event):
    """
    Parse and return the JSON payload from the event's body,
    handling both proxy ('body') and non-proxy ('body-json') integrations.
    """
    try:
        # Check for proxy integration first
        if 'body' in event and event['body']:
            return json.loads(event['body'])
        # Fallback to non-proxy integration
        elif 'body-json' in event:
            return event['body-json']
        else:
            return {}
    except Exception as e:
        raise ValueError(f"Error parsing JSON body: {str(e)}")
    
def camel_to_snake_case(text: str):
    """
    Function created to convert camel case into snake case.
    """
    return "".join(
        [
            f"_{char.lower()}" if (char.isupper() and idx != 0) else char.lower()
            for idx, char in enumerate(text)
        ]
    ).replace("/", "")


def sanitize_for_json(obj):
    """Convert numpy/pandas types to JSON-serializable types"""
    if isinstance(obj, dict):
        return {key: sanitize_for_json(value) for key, value in obj.items()}
    elif isinstance(obj, list):
        return [sanitize_for_json(item) for item in obj]
    elif isinstance(obj, tuple):
        return tuple(sanitize_for_json(item) for item in obj)
    elif isinstance(obj, (np.integer, np.int64, np.int32, np.int16, np.int8)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float64, np.float32, np.float16)):
        return float(obj)
    elif isinstance(obj, (np.bool_, np.bool)):
        return bool(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif pd.isna(obj):
        return None
    elif hasattr(obj, 'item'):  # Covers other numpy scalars
        return obj.item()
    return obj

def log_supertax_request(bol_no, user_id, request_payload, postgres_c):
    """
    Log the Supertax API request to database before making the call.
    Returns the log_id for updating later.
    """
    try:
        insert_sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.supertax_api_log 
            (bol_no, user_id, request_payload, request_timestamp, processing_status)
            VALUES 
            (:bol_no, :user_id, :request_payload, :request_timestamp, 'PENDING')
            RETURNING id
        """)
        
        with postgres_c.begin() as connection:
            result = connection.execute(
                insert_sql,
                {
                    'bol_no': bol_no,
                    'user_id': user_id,
                    'request_payload': json.dumps(request_payload),
                    'request_timestamp': datetime.now()
                }
            )
            log_id = result.fetchone()[0]
            logger.info(f"Logged Supertax request for BOL {bol_no}, log_id: {log_id}")
            return log_id
    except Exception as e:
        logger.error(f"Failed to log Supertax request for BOL {bol_no}: {str(e)}")
        return None


def log_supertax_response(log_id, response_payload, status_code, processing_status, error_message, response_time_ms,  postgres_c):
    """
    Update the log entry with response details after API call.
    """
    try:
        update_sql = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.supertax_api_log
            SET 
                response_payload = :response_payload,
                response_status_code = :response_status_code,
                response_timestamp = :response_timestamp,
                processing_status = :processing_status,
                error_message = :error_message,
                response_time_ms = :response_time_ms,
                updated_at = :updated_at
            WHERE id = :log_id
        """)
        
        with postgres_c.begin() as connection:
            connection.execute(
                update_sql,
                {
                    'log_id': log_id,
                    'response_payload': json.dumps(response_payload) if response_payload else None,
                    'response_status_code': status_code,
                    'response_timestamp': datetime.now(),
                    'processing_status': processing_status,
                    'error_message': error_message,
                    'response_time_ms': response_time_ms,
                    'updated_at': datetime.now()
                }
            )
            logger.info(f"Updated Supertax response log for log_id: {log_id}")
    except Exception as e:
        logger.error(f"Failed to log Supertax response for log_id {log_id}: {str(e)}")
