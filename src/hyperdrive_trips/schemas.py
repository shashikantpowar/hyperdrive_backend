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
        "trip_status": {
            "type": "string"
        },
        "search_key": {
          "type": "string"
        }
    },
    "required": [],
    "additionalProperties": False
}

PRE_SIGNED_URL_POST={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "photo_type": {
      "type": "string",
      "enum": ["preload", "postload"]
    },
    "trip_id": {
      "type": "number"
    },
    "content_type": {
      "type": "string"
    }
  },
  "required": [ "photo_type", "trip_id"]
}

GET_LOCATIONS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "loc_type": {
      "type": "string",
      "enum": ["source_loc", "sink_dest"]
    }
  },
  "required": [ "loc_type"]
}

TRIP_ROUTE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "loc_type": {
      "trip_id": "string"
    }
  },
  "required": [ "trip_id"]
}

VEHICLE_DETAILS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "fleet_id": {
      "fleet_id": "number"
    }
  },
  "required": [ "fleet_id"]
}

MARK_NON_OPS_ROUTE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "sequenceId": {
      "type": "number"
    },
    "storeId": {
      "type": "number"
    },
    "nonopsreason": {
      "type": "string"
    },
    "type":
    {
      "type": "string",
      "enum": ["route", "trip"]
    },
    "tripIsActive":
    {
      "type": "boolean"
    }
  },
  "required": [ "tripId", "sequenceId", "storeId", "nonopsreason", "type"]
}

MARK_NON_OPS_TRIP={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "sequenceId": {
      "type": "number"
    },
    "storeId": {
      "type": "number"
    },
    "nonopsreason": {
      "type": "string"
    },
    "type":
    {
      "type": "string",
      "enum": ["route", "trip"]
    },
    "tripIsActive":
    {
      "type": "boolean"
    }
  },
  "required": [ "tripId", "sequenceId", "storeId", "nonopsreason", "type", "tripIsActive"]
}

ASSIGN_VEHICLE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "vehicleId": {
      "type": "number"
    }
  },
  "required": [ "tripId", "vehicleId"]
}