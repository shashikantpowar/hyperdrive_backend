from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.master_creation_api_models import master_creation_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response

class MasterCreationApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        master_lambda_integration = create_non_proxy_integration(self, rest_api, master_lambda)
        method_response = create_method_response()

        # Create models once and store them
        models = master_creation_models(self, rest_api)

        version = api_v1_resource
        
        module1 = version.add_resource("module1")
        module1_path1 = module1.add_resource("path1")
        module1_path1.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.param1": True, "method.request.querystring.param2": True},
            method_responses=method_response
        )
        module1_path1.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["post_v1"]},  # Use cached models
            method_responses=method_response
        )
        
        module2 = version.add_resource("module2")
        module2_path2 = module2.add_resource("path2")
        module2_path2.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.param1": True, "method.request.querystring.param2": True},
            method_responses=method_response
        )
        module2_path2.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["post_v1"]},  # Use cached models
            method_responses=method_response
        )

        module3 = version.add_resource("module3")
        module3_pathA = module3.add_resource("pathA")
        module3_pathA.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={"method.request.querystring.startDate": True, "method.request.querystring.endDate": True, "method.request.querystring.limit": False},
            method_responses=method_response
        )

        module4 = version.add_resource("module4")
        module4_pathB = module4.add_resource("pathB")
        module4_pathB.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["post_v2"]},  # Use cached models
            method_responses=method_response
        )