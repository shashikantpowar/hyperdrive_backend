from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def master_creation_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    contract_create_model = apigw.Model(
        scope, "ContractCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["vendorId", "effectiveFrom", "effectiveTo" ],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )


    return {
        "contract_create_model": contract_create_model,
    }