from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def s3_mapping_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the trips microservice.
    """
    
    s3_mapping_model = apigw.Model(
        scope, "S3MappingModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "photoType", "s3Key"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "photoType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["preload", "postload", "padlock", "proposedDistance", "lockedPadlock", "vehicle", "sourceSeal", "stopSeal"]),
                "s3Key": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    return {
        "s3_mapping": s3_mapping_model,
    }