from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct


def approval_creation_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    process_approval_model = apigw.Model(
        scope, "ProcessApprovalModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="ProcessApproval",
            type=apigw.JsonSchemaType.OBJECT,
            required=["approvalId", "status"],
            properties={
                "approvalId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="ID of the approval request"
                ),
                "status": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    enum=["approved", "rejected"],
                    description="Action taken by approver"
                ),
                "remarks": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Optional comments or justification"
                )
            }
        )
    )
   
    return {
        "process_approval_model": process_approval_model

    }


