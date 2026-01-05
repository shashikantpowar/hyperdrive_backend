from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct


def general_application_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    upload_documents_model = apigw.Model(
        scope, "UploadDocumentsModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="UploadDocuments",
            type=apigw.JsonSchemaType.OBJECT,
            required=["entity", "s3FileName"],
            properties={
                "entity": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Entity name to which the document is associated with",
                    enum=["trip_docs"]
                ),
                "s3FileName": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="S3 path where the document is uploaded"
                ),
                "tripId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="Trip ID"
                ),  
                "bolNo": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Bol No"
                )       
            }
        )
    )
    
    register_device_token_model = apigw.Model(
        scope, "RegisterDeviceTokenModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="RegisterDeviceToken",
            type=apigw.JsonSchemaType.OBJECT,
            required=["token", "deviceType"],
            properties={
                "token": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Device token"
                ),
                "deviceType": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Device type"
                )
            }
        )
    )
    
    mark_notification_read_model = apigw.Model(
        scope, "MarkNotificationReadModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="MarkNotificationRead",
            type=apigw.JsonSchemaType.OBJECT,
            required=["notificationId"],
            properties={
                "notificationId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="Notification ID"
                )
            }
        )
    )

    create_padlock_master_model = apigw.Model(
        scope, "CreatePadlockMasterModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="CreatePadlockMaster",
            type=apigw.JsonSchemaType.OBJECT,
            required=["assetId", "lockId", "deviceId"],
            properties={
                "assetId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Asset ID"
                ),
                "lockId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Lock ID"
                ),
                "deviceId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Device ID"
                )
            }
        )
    )

    return {
        "upload_documents_model": upload_documents_model,
        "register_device_token_model": register_device_token_model,
        "mark_notification_read_model": mark_notification_read_model,
        "create_padlock_master_model": create_padlock_master_model
    }

