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
            required=["tripName", "locations", "tripDate", "vehicleId", "createAdhocDeactivateTrips", "forceCreate", "stopsToMarkNonOps", "createAdhocDeactivateTripsList"],
            properties={
                "tripName": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    min_length=1
                ),
                "locations": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    min_items=2,  # Must have at least a source and a destination
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["locCode", "sequenceOrder"],
                        properties={
                            "locCode": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            ),
                            "locName": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.STRING
                            ),
                            "sequenceOrder": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            )
                        }
                    )
                ),
                "estimatedKm": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER
                ),
                "estimatedCost": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER
                ),
                "tollCost": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER
                ),
                "tripDate": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date"
                ),
                "contractId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "rateId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "vehicleId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "estimatedTime": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING
                ),
                "createAdhocDeactivateTrips": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.BOOLEAN
                ),
                "forceCreate": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.BOOLEAN
                ),
                "createAdhocDeactivateTripsList": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.INTEGER
                    )
                ),
                "stopsToMarkNonOps": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["tripId", "sequenceId", "storeId"],
                        properties={
                            "tripId": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            ),
                            "sequenceId": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            ),
                            "storeId": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            )
                        }
                    )
                )
            }
        )
    )

    return {
        "ad_hoc_trip_create": ad_hoc_trip_create_model
    }