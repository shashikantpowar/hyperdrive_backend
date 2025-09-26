from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def trips_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the trips microservice.
    """
    
    presigned_url_model = apigw.Model(
        scope, "PresignedUrlModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["trip_id", "photo_type", "content_type"],
            properties={
                "trip_id": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "photo_type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["preload", "postload"]),
                "content_type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    mark_non_ops_model = apigw.Model(
        scope, "MarkNonOpsModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "sequenceId", "storeId", "nonopsreason"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "sequenceId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "storeId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "nonopsreason": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "nonopsdetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["trip", "route"]),
                "tripIsActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN)
            }
        )
    )

    assign_vehicle_model = apigw.Model(
        scope, "AssignVehicleModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "vehicleId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER)
            }
        )
    )

    return {
        "presigned_url": presigned_url_model,
        "mark_non_ops": mark_non_ops_model,
        "assign_vehicle": assign_vehicle_model
    }