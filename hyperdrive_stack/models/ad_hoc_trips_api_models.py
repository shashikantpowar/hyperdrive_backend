from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def ad_hoc_trips_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the ad_hoc_trips microservice.
    """
    

    return {
        "presigned_url": None
    }