from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.master_creation_api_models import master_creation_models

class MasterCreationApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        request_validator = apigw.RequestValidator(
            self, "MasterCreationRequestValidator",
            rest_api=rest_api,
            request_validator_name="master-creation-validator",
            validate_request_body=True,
            validate_request_parameters=True
        )

        models = master_creation_models(self, rest_api)
        create_loc_request_model = models["create_loc"]
        post_model_v1 = models["post_v1"]
        post_model_v2 = models["post_v2"]

        master_lambda_integration = apigw.LambdaIntegration(master_lambda, proxy=True)
        
        # Now using the passed-in v1 resource
        version = api_v1_resource
        
        # All the master creation routes
        module1 = version.add_resource("module1")
        module1_path1 = module1.add_resource("path1")
        module1_path1.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.param1": True, "method.request.querystring.param2": True}
        )
        module1_path1.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v1}
        )
        
        module2 = version.add_resource("module2")
        module2_path2 = module2.add_resource("path2")
        module2_path2.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.param1": True, "method.request.querystring.param2": True}
        )
        module2_path2.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v1}
        )

        module3 = version.add_resource("module3")
        module3_pathA = module3.add_resource("pathA")
        module3_pathA.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.startDate": True, "method.request.querystring.endDate": True, "method.request.querystring.limit": False}
        )

        module4 = version.add_resource("module4")
        module4_pathB = module4.add_resource("pathB")
        module4_pathB.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v2}
        )

        locations_resource = rest_api.root.add_resource("locations")
        locations_resource.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": create_loc_request_model}
        )