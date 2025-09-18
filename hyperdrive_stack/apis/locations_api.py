from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.master_creation_api_models import master_creation_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response

class LocationsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, locations_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        master_lambda_integration = create_non_proxy_integration(self, rest_api, master_lambda)
        method_response = create_method_response()
        
        locations_resource.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.loc_type": True},
            method_responses=method_response
        )
        
        locations_resource.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": master_creation_models(self, rest_api)["create_loc"]},
            method_responses=method_response
        )