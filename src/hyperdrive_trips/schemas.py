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
        "sortOrder": {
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
      "enum": ["preload", "postload", "padlock", "proposedDistance", "lockedPadlock"]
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

RATE_DETAILS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "rateId": {
      "type": "number"
    }
  },
  "required": [ "rateId"]
}

ROUTE_DETAILS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "routeId": {
      "type": "number"
    }
  },
  "required": [ "routeId"]
}

MARK_NON_OPS_ROUTE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "sequenceOrder": {
      "type": "number"
    },
    "stopCode": {
      "type": "number"
    },
    "nonopsReason": {
      "type": "string"
    },
    "type":
    {
      "type": "string",
      "enum": ["route", "trip"]
    },
    "isActive":
    {
      "type": "boolean"
    }
  },
  "required": [ "tripId", "sequenceOrder", "stopCode", "type", "isActive"]
}

MARK_NON_OPS_TRIP={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "sequenceOrder": {
      "type": "number"
    },
    "stopCode": {
      "type": "number"
    },
    "nonopsReason": {
      "type": "string"
    },
    "type":
    {
      "type": "string",
      "enum": ["route", "trip"]
    },
    "isActive":
    {
      "type": "boolean"
    }
  },
  "required": [ "tripId", "type", "isActive"]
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
    },
    "vendorId": {
      "type": "number"
    },
    "contractId": {
      "type": "number"
    }
  },
  "required": [ "tripId", "vehicleId", "vendorId", "contractId"]
}

UPDATE_S3_KEY={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "s3Key": {
      "type": "string"
    },
    "photoType": {
      "type": "string",
      "enum": ["preload", "postload", "padlock", "proposedDistance"]
    }
  },
  "required": [ "tripId", "s3Key", "photoType"]
}

CREATE_AD_HOC_TRIP={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "title": "Trip Creation Schema",
  "description": "Schema for validating trip creation data.",
  "properties": {
    "tripName": {
      "type": "string",
      "minLength": 1
    },
    "locations": {
      "type": "array",
      "minItems": 2,
      "description": "Must have at least a source and a destination.",
      "items": {
        "type": "object",
        "required": [
          "locCode",
          "locName",
          "sequenceOrder"
        ],
        "properties": {
          "locCode": {
            "type": "integer"
          },
          "locName": {
            "type": "string"
          },
          "sequenceOrder": {
            "type": "integer"
          }
        }
      }
    },
    "estimatedKm": {
      "type": "number"
    },
    "estimatedCost": {
      "type": "number"
    },
    "tollCost": {
      "type": "number"
    },
    "tripDate": {
      "type": "string",
      "format": "date"
    },
    "contractId": {
      "type": "integer"
    },
    "rateId": {
      "type": "integer"
    },
    "vehicleId": {
      "type": "integer"
    },
    "estimatedTime": {
      "type": "string"
    },
    "createAdhocDeactivateTrips":
    {
      "type": "boolean"
    },
    "forceCreate":
    {
      "type": "boolean"
    },
    "createAdhocDeactivateTripsList":
    {
      "type": "array",
      "items": {
        "type": "integer"
      }
    },
    "stopsToMarkNonOps": {
      "type": "array",
      "items": {
        "type": "object",
        "required": [
          "tripId",
          "sequenceId",
          "storeId"
        ],
        "properties": {
          "tripId": {
            "type": "integer"
          },
          "sequenceId": {
            "type": "integer"
          },
          "storeId": {
            "type": "integer"
          }
        }
      }
    }
  },
  "required": [
    "tripName",
    "locations",
    "estimatedKm",
    "estimatedCost",
    "tripDate",
    "contractId",
    "rateId",
    "vehicleId",
    "createAdhocDeactivateTrips",
    "forceCreate"
  ]
}

CHECK_LOC_IN_TRIPS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "locCode": {
      "type": "number"
    }
  },
  "required": ["locCode"]
}

GET_AVAILABLE_VEHICLES={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    }
  },
  "required": ["tripId"]
}

TRIP_PROGRESS_DETAILS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    }
  },
  "required": ["tripId"]
}

PROPOSE_UPDATED_DISTANCE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "updatedKm": {
      "type": "number"
    },
    "reason": {
      "type": "string"
    }
  },
  "required": [ "tripId", "updatedKm", "reason"]
}

GET_LOCS = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "searchKey": {
      "type": "string"
    }
  },
  "required": []
}

GET_CONTRACTS = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "freightMethod": {
      "type": "string",
      "enum": ["FR", "PKM", "MGPKM"]
    }
  },
  "required": ["freightMethod"]
}

UPDATE_TRIP_TRACK={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "storeId": {
      "type": "number"
    },
    "status": {
      "type": "string",
      "enum": ["dispatched", "arrived"]
    }
  },
  "required": [ "tripId", "status"]
}

UPDATE_TRIP_STATUS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "status": {
      "type": "string",
      "enum": ["Created", "InTransit", "Assigned", "Ended", "NonOps", "R2D"]
    }
  },
  "required": [ "tripId", "status"]
}

DOC_GENERATION={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "bolNo": {
      "type": "number"
    },
    "docType": {
      "type": "string"
    },
    "mode": {
      "type": "string"
    }    
  },
  "required": [ "bolNo", "docType"]
}

WMS_TRIPS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "loc": {
      "type": "string"
    }
  }
}

CHECK_LOC_SHIPMENT={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "locCode": {
      "type": "number"
    },
    "tripId": {
      "type": "number"
    }
  },
  "required": ["locCode", "tripId"]
}

CHECK_GEO_FENCING={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "locCode": {
      "type": "number"
    },
    "userLatitude": {
      "type": "number"
    },
    "userLongitude": {
      "type": "number"
    }
  },
  "required": ["locCode", "userLatitude", "userLongitude"]
}

END_TRIP={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "delayReason": {
      "type": "string"
    } 
  },
  "required": ["tripId"]
}

DOC_GEN_STATUS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    }
  },
  "required": ["tripId"]
}

IS_DOC_GEN_REQUIRED={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "locCode": {
      "type": "number"
    }
  },
  "required": ["tripId", "locCode"]
}

SUPPLIER_CONTRACTS={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "vendorId": {
      "type": "number"
    }
  },
  "required": ["vendorId"]
}

DELETE_TRIP_IMAGE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "photoType": {
      "type": "string",
      "enum": ["preload", "postload", "padlock", 'proposedDistance']
    }
  },
  "required": ["tripId", "photoType"]
}

UPDATE_TRIP_SEQUENCE = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "stopUpdates": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "properties": {
          "stopCode": {"type": "number"},
          "currentSequence": {"type": "number"},
          "newSequence": {"type": "number"}
        },
        "required": ["stopCode", "currentSequence", "newSequence"]
      }
    }
  },
  "required": ["tripId", "stopUpdates"]
}

TRIP_STATUS_WEBHOOK = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "newStatus": {
      "type": "string",
      "enum": ["R2D"] 
    },
    "source": {
      "type": "string"
    },
    "fromLoc": {
      "type": "number"
    }
  },
  "required": ["tripId", "newStatus", "source", "fromLoc"]
}

LOC_IN_TRIP_VALIDATION = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": { "type": "integer" },
    "locCodes": {
      "type": "array",
      "minItems": 1,
      "items": { "type": "integer" }
    },
    "source": { "type": "string" }
  },
  "required": ["tripId", "locCodes", "source"]
}

DOC_GEN_STATUS_WEBHOOK = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    },
    "bolNo": {
      "type": "string"
    },
    "documentType": {
      "type": "string"
    },
    "irnNo": {
      "type": "string"
    },
    "ewayBillNo": {
      "type": "string"
    },
    "ewayBillPath": {
      "type": "string"
    },
    "ewayBillDate": {
      "type": "string"
    },
    "deliveryChallanPath": {
      "type": "string"
    },
    "taxInvoicePath": {
      "type": "string"
    },
    "ewayBillStatus": {
      "type": "string"
    },
    "dcStatus": {
      "type": "string"
    },
    "taxInvoiceStatus": {
      "type": "string"
    }
  },
  "required": ["tripId", "bolNo", "documentType"]
} 

WMS_TRIP_VALIDATE={
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "tripId": {
      "type": "number"
    }
  },
  "required": ["tripId"]
}