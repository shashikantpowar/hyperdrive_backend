from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.s3_mapping_models import s3_mapping_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class S3MappingApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, trips_lambda: _lambda.Function):
        super().__init__(scope, id)

        trips_lambda_integration = create_proxy_integration(trips_lambda)
        method_response = create_method_response()

        models = s3_mapping_models(self, rest_api)
        s3_mapping_model = models["s3_mapping"]

        version = api_v1_resource

        update_s3_key_resource = version.add_resource("updateS3Key")

        update_s3_key_resource.add_method(
             "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": s3_mapping_model},
            method_responses=method_response
        )

        