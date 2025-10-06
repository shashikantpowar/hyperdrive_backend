from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def master_creation_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    if "multipart/form-data" not in rest_api.binary_media_types:
        rest_api.add_binary_media_type("multipart/form-data")
        
    contract_create_model = apigw.Model(
        scope, "ContractCreateModel",
        rest_api=rest_api,
        content_type="multipart/form-data",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["vendorId", "freightMethod", "effectiveFrom", "effectiveTo" ],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "freightMethod": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["FR", "PKM", "MGPKM"]),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date-time"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date-time"),
                "attachment": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="binary")                
            }
        )
    )


    return {
        "contract_create_model": contract_create_model,
    }