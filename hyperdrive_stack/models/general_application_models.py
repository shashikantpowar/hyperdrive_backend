from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct


def general_application_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""
    pass

