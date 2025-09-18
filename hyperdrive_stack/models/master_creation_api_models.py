from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def master_creation_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    post_model_v1 = apigw.Model(
        scope, "PostModelV1",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["key1", "key2"],
            properties={
                "key1": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "key2": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    post_model_v2 = apigw.Model(
        scope, "PostModelV2",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["id", "status"],
            properties={
                "id": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "status": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    return {
        "post_v1": post_model_v1,
        "post_v2": post_model_v2
    }