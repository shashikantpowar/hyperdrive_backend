from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

# No models needed for GET requests, so this file can be empty.
# You can add models here later for POST requests.
def trips_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the trips microservice.
    Currently empty as the only defined route uses a query parameter.
    """
    return {}