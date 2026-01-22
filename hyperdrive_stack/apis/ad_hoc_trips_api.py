from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class AdhocTripsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, trips_lambda: _lambda.Function):
        super().__init__(scope, id)

        trips_lambda_integration = create_proxy_integration(trips_lambda)
        method_response = create_method_response()
        
        version = api_v1_resource
        
        ad_hoc_trips_resource = version.add_resource("ad_hoc_trips")

        ad_hoc_locations = ad_hoc_trips_resource.add_resource("locations")
        ad_hoc_locations.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.searchKey": False
            },
            method_responses=method_response
        )