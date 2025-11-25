import json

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

