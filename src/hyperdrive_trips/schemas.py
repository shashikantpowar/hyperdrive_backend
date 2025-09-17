TRIPS = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "properties": {
        "page": {
            "type": "integer",
            "minimum": 1
        },
        "page_size": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
        },
        "order": {
            "type": "string",
            "enum": ["asc", "desc"]
        },
        "user": {
            "type": "string"
        },
        "trip_date": {
            "type": "string"
        },
        "origin": {
            "type": "string"
        },
        "destination": {
            "type": "string"
        },
        "status": {
            "type": "string"
        }
    },
    "required": [],
    "additionalProperties": False
}