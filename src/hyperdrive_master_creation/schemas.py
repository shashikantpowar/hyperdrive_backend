CONTRACT_CREATE_INPUT = {
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "vendorId": {
      "type": "integer",
      "minLength": 1
    },
    "contractDetails": {
      "type": "string",
      "minLength": 1
    },
    "effectiveFrom": {
      "type": "string",
      "minLength": 1
    },
    "effectiveTo": {
      "type": "string",
      "minLength": 1
    }  
  },
  "required": ["vendorId", "effectiveFrom", "effectiveTo"]
}
