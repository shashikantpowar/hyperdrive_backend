from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class LocationsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, locations_resource: apigw.IResource, request_validator: apigw.RequestValidator, trips_lambda: _lambda.Function):
        super().__init__(scope, id)

        locs_lambda_integration = create_proxy_integration(trips_lambda)
        method_response = create_method_response()
        
        locations_resource.add_method(
            "GET",
            locs_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.loc_type": True},
            method_responses=method_response
        )