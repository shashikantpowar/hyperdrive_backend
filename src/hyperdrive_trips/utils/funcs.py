import json
import pandas as pd
import numpy as np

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