# hyperdrive_stack/api_models.py
from aws_cdk import (
    aws_apigateway as apigw,
    # This is the corrected import for CDK v2
    Construct 
)

def get_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    # Model for the CREATE_LOC payload
    create_loc_model = apigw.Model(
        scope,
        "CreateLocModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=[
                "languageCode", "storeCode", "title", "phoneNumbers", "categories", "storefrontAddress",
                "websiteUri", "regularHours", "labels", "latlng"
            ],
            properties={
                "languageCode": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, min_length=2, max_length=10),
                "storeCode": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, min_length=1),
                "title": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, min_length=1),
                "phoneNumbers": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["primaryPhone"], properties={"primaryPhone": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, pattern="^[0-9]{10}$")}),
                "categories": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["primaryCategory"], properties={"primaryCategory": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["name"], properties={"name": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, min_length=1)})}),
                "storefrontAddress": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["addressLines", "locality", "postalCode", "administrativeArea", "regionCode"], properties={"addressLines": apigw.JsonSchema(type=apigw.JsonSchemaType.ARRAY, min_items=1, items=apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)), "locality": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING), "postalCode": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, pattern="^[0-9]{6}$"), "administrativeArea": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING), "regionCode": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, min_length=2, max_length=2)}),
                "websiteUri": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="uri"),
                "regularHours": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["periods"], properties={"periods": apigw.JsonSchema(type=apigw.JsonSchemaType.ARRAY, min_items=1, items=apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["openDay", "openTime", "closeDay", "closeTime"], properties={"openDay": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]), "openTime": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["hours"], properties={"hours": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER)}), "closeDay": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]), "closeTime": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["hours"], properties={"hours": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER)})}))}),
                "labels": apigw.JsonSchema(type=apigw.JsonSchemaType.ARRAY, min_items=1, items=apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)),
                "latlng": apigw.JsonSchema(type=apigw.JsonSchemaType.OBJECT, required=["latitude", "longitude"], properties={"latitude": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER, minimum=-90, maximum=90), "longitude": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER, minimum=-180, maximum=180)})
            }
        )
    )

    # Model for the POST Request Body (v1)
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

    # A Second, Different Model for another POST Request Body (v2)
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
        "create_loc": create_loc_model,
        "post_v1": post_model_v1,
        "post_v2": post_model_v2
    }