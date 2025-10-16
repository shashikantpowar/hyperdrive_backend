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
            required=["vendorId", "contractName", "freightMethod", "effectiveFrom", "effectiveTo", "dcCity" ],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "freightMethod": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["FR", "PKM", "MGPKM"]),
                "contractName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date"),
                "dcCity": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    update_contract_model = apigw.Model(
        scope, "UpdateContractModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["contractId"],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "freightMethod": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["FR", "PKM", "MGPKM"]),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING,format="date"),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "contractName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "dcCity": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    pre_signed_post_model = apigw.Model(
        scope, "PreSignedPostModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["key", "contentType"],
            properties={
                "key": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "contentType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )
    


    return {
        "contract_create_model": contract_create_model,
        "update_contract_model": update_contract_model,
        "pre_signed_post_model": pre_signed_post_model
    }