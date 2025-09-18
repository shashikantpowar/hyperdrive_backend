# hyperdrive_stack/models/locations_api_models.py
from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def locations_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models for the locations microservice."""

    # You would define models for POST/PUT requests here
    # Example:
    # create_location_model = apigw.Model(...)

    return {
        # "create_location": create_location_model
    }