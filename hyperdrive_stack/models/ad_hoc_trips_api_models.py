from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def ad_hoc_trips_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the ad_hoc_trips microservice.
    """
    ad_hoc_trip_create_model = apigw.Model(
        scope, "AdHocTripCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripName", "locations", "tripDate", "vehicleId"],
            properties={
                "tripName": {"type": "string", "minLength": 1},
                "locations": {
                    "type": "array",
                    "minItems": 2, # Must have at least a source and a destination
                    "items": {
                        "type": "object",
                        "required": ["loc", "sequenceOrder"],
                        "properties": {
                            "loc": {"type": "integer"},
                            "sequenceOrder": {"type": "integer"}
                        }
                    }
                },
                "estimatedKm": {"type": "number"},
                "estimatedCost": {"type": "number"},
                "tollCost": {"type": "number"},
                "tripDate": {"type": "string", "format": "date"},
                "contractId": {"type": "integer"},
                "rateId": {"type": "integer"},
                "vehicleId": {"type": "integer"},
                "estimatedTime": {"type": "string"}
            }
        )
    )

    return {
        "ad_hoc_trip_create": ad_hoc_trip_create_model
    }