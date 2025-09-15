from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.trips_api_models import trips_api_models

class TripsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, trips_lambda: _lambda.Function):
        super().__init__(scope, id)

        request_validator = apigw.RequestValidator(
            self, "TripsRequestValidator",
            rest_api=rest_api,
            request_validator_name="trips-validator",
            validate_request_body=True,
            validate_request_parameters=True
        )

        trips_lambda_integration = apigw.LambdaIntegration(trips_lambda, proxy=True)
        
        # Now using the passed-in v1 resource
        version = api_v1_resource
        
        # All the trips routes
        trips_resource = version.add_resource("trips")
        trips_get_created_resource = trips_resource.add_resource("get_created")
        trips_get_created_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.dc": True}
        )
        
        # Add a catch-all ANY method for any other paths under /v1/trips
        trips_resource.add_method(
            "ANY",
            trips_lambda_integration,
            request_validator=request_validator
        )