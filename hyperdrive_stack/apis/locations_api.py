# hyperdrive_stack/apis/locations_api.py
from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

# Import the models from the dedicated models file
from ..models.master_creation_api_models import master_creation_models

class LocationsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, locations_resource: apigw.IResource, api_authorizer: apigw.RequestAuthorizer, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        request_validator = apigw.RequestValidator(
            self, "LocationsRequestValidator",
            rest_api=rest_api,
            request_validator_name="locations-validator",
            validate_request_body=True,
            validate_request_parameters=True
        )

        # We'll share the master creation model since both APIs might use it
        master_models = master_creation_models(self, rest_api)
        create_loc_request_model = master_models["create_loc"]

        master_lambda_integration = apigw.LambdaIntegration(master_lambda, proxy=True)
        
        # Add the GET method to the shared /v1/locations resource
        locations_resource.add_method(
            "GET",
            master_lambda_integration,
            authorizer=api_authorizer,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.loc_type": True
            }
        )
        
        # Add the POST method to the shared /v1/locations resource
        locations_resource.add_method(
            "POST",
            master_lambda_integration,
            authorizer=api_authorizer,
            request_validator=request_validator,
            request_models={"application/json": create_loc_request_model}
        )