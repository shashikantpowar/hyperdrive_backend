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
        trips_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.page_size": False,
                "method.request.querystring.order": False,
                "method.request.querystring.user": False,
                "method.request.querystring.trip_date": False,
                "method.request.querystring.origin": False,
                "method.request.querystring.destination": False,
                "method.request.querystring.trip_status": False
            }
        )

        # New: Resource for generating presigned URLs
        presigned_url_resource = trips_resource.add_resource("presigned_url")
        
        # Get the new model for the presigned URL request body
        models = trips_api_models(self, rest_api)
        presigned_url_model = models["presigned_url"]

        # POST method to generate a presigned URL
        presigned_url_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": presigned_url_model}
        )
        