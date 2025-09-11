import os
import aws_cdk as cdk
from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    aws_lambda as _lambda,
    aws_iam as iam,
    aws_apigateway as apigw,
    CfnOutput
)

from .master_creation_api_models import master_creation_models

class HyperdriveUatStack(Stack):
    def __init__(self, app: cdk.App, construct_id: str, **kwargs) -> None:
        super().__init__(app, construct_id, **kwargs)

        vpc_id = self.node.try_get_context("vpc_id")
        security_group_id = self.node.try_get_context("security_group_id")
        lambda_role_arn = self.node.try_get_context("lambda_role_arn")
        ddr_layer_arn = self.node.try_get_context("ddr_layer_arn")
        
        vpc = ec2.Vpc.from_vpc_attributes(self, "MRL-Analytics-Prod-VPC", vpc_id=vpc_id, availability_zones=cdk.Fn.get_azs(),
                                          private_subnet_ids=["subnet-0aaa819c4ade8271f", "subnet-0385a23b0e90ecdb3"])
        security_grp = ec2.SecurityGroup.from_security_group_id(self, "COMMON_LAMBDA_SG", security_group_id=security_group_id)
        hyperdrive_uat_lambda_role = iam.Role.from_role_arn(self, "hyperdriveUatRole", role_arn=lambda_role_arn)
        ddr_layer = _lambda.LayerVersion.from_layer_version_arn(self, "ddr_layer", layer_version_arn=ddr_layer_arn)

        hyperdrive_master_creation_uat_lambda = _lambda.Function(
            self,
            "hyperdrive_master_creation_uat",
            function_name="hyperdrive_master_creation_uat",
            code=_lambda.Code.from_asset("./src/hyperdrive_master_creation"),
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_function.main",
            description="Hyperdrive UAT Lambda",
            memory_size=256,
            timeout=cdk.Duration.seconds(500),
            vpc=vpc,
            layers=[ddr_layer],
            role=hyperdrive_uat_lambda_role,
            security_groups=[security_grp],
            environment={
                "SECRET_NAME": "hyperdrive_uat",
                "SCHEMA": "hyperdrive_dev",
                "REGION": "ap-south-1",
                "ENV": "Uat",
                "JWT_SECRET_KEY": "hyperdrive",
            }
        )
        
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Env", "Uat")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Name", "hyperdrive_master_creation_uat")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Owner", "Anurag/Vikas/Rahul")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Project", "Hyperdrive")

        hyperdrive_uat_api = apigw.RestApi(
            self, "HyperdriveApi",
            rest_api_name="HyperdriveService",
            description="API Gateway for the Hyperdrive Lambdas",
            deploy_options=apigw.StageOptions(
                stage_name="dev", metrics_enabled=True, logging_level=apigw.MethodLoggingLevel.INFO, data_trace_enabled=True
            ),
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=apigw.Cors.ALL_ORIGINS, allow_methods=apigw.Cors.ALL_METHODS, allow_headers=["Content-Type", "Authorization", "X-Api-Key"]
            )
        )
        
        self.add_api_routes(hyperdrive_uat_api, hyperdrive_master_creation_uat_lambda)

        CfnOutput(self, "ApiGatewayEndpoint", description="API Gateway Endpoint for Hyperdrive UAT/PROD Lambda", value=hyperdrive_uat_api.url)
        
        cdk.Tags.of(hyperdrive_uat_api).add("Env", "Uat")
        cdk.Tags.of(hyperdrive_uat_api).add("Name", "hyperdrive_apis")
        cdk.Tags.of(hyperdrive_uat_api).add("Owner", "Anurag/Vikas/Rahul")
        cdk.Tags.of(hyperdrive_uat_api).add("Project", "Hyperdrive")

    def add_api_routes(self, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
        request_validator = apigw.RequestValidator(
            self, "HyperdriveRequestValidator",
            rest_api=rest_api,
            request_validator_name="hyperdrive-uat-validator",
            validate_request_body=True,
            validate_request_parameters=True
        )

        models = master_creation_models(self, rest_api)
        create_loc_request_model = models["create_loc"]
        post_model_v1 = models["post_v1"]
        post_model_v2 = models["post_v2"]

        lambda_integration = apigw.LambdaIntegration(lambda_function, proxy=True)
        version = rest_api.root.add_resource("v1")

        module1 = version.add_resource("module1")
        module1_path1 = module1.add_resource("path1")
        module1_path1.add_method(
            "GET",
            lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.param1": True,
                "method.request.querystring.param2": True,
            }
        )
        module1_path1.add_method(
            "POST",
            lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v1}
        )

        module2 = version.add_resource("module2")
        module2_path2 = module2.add_resource("path2")
        module2_path2.add_method(
            "GET",
            lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.param1": True,
                "method.request.querystring.param2": True,
            }
        )
        module2_path2.add_method(
            "POST",
            lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v1}
        )

        module3 = version.add_resource("module3")
        module3_pathA = module3.add_resource("pathA")
        module3_pathA.add_method(
            "GET",
            lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.startDate": True,
                "method.request.querystring.endDate": True,
                "method.request.querystring.limit": False
            }
        )

        module4 = version.add_resource("module4")
        module4_pathB = module4.add_resource("pathB")
        module4_pathB.add_method(
            "POST",
            lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": post_model_v2}
        )

        locations_resource = rest_api.root.add_resource("locations")
        locations_resource.add_method(
            "POST",
            lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": create_loc_request_model}
        )