import os
import aws_cdk as cdk
from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    aws_lambda as _lambda,
    aws_efs as efs,
    aws_iam as iam,
    aws_apigateway as apigw,
    CfnOutput
)

from .apis import MasterCreationApi, TripsApi, LocationsApi, S3MappingApi, ApprovalApi, GeneralApplicationApi, TripsApiExtended, AdhocTripsApi
from .models import master_creation_api_models, trips_api_models, locations_api_models, s3_mapping_models, ad_hoc_trips_api_models
from constructs import Construct

class HyperdriveUatStack(Stack):
    def __init__(self, app: cdk.App, construct_id: str, **kwargs) -> None:
        super().__init__(app, construct_id, **kwargs)

        vpc_id = self.node.try_get_context("vpc_id")
        security_group_id = self.node.try_get_context("security_group_id")
        lambda_role_arn = self.node.try_get_context("lambda_role_arn")
        ddr_layer_arn = self.node.try_get_context("ddr_layer_arn")
        more_sso_layer_arn = self.node.try_get_context("more_sso_layer_arn")
        aws_lambda_powertools_layer_arn = self.node.try_get_context("aws_lambda_powertools_layer_arn")
        hyperdrive_layer_arn = self.node.try_get_context("hyperdrive_layer_arn")
        
        efs_id = self.node.try_get_context("efs_id")
        efs_ap_id = self.node.try_get_context("efs_ap_id")

        vpc = ec2.Vpc.from_vpc_attributes(self, "MRL-Analytics-Prod-VPC", vpc_id=vpc_id, availability_zones=cdk.Fn.get_azs(),
                                          private_subnet_ids=["subnet-0aaa819c4ade8271f", "subnet-0385a23b0e90ecdb3"])
        security_grp = ec2.SecurityGroup.from_security_group_id(self, "COMMON_LAMBDA_SG", security_group_id=security_group_id)
        hyperdrive_uat_lambda_role = iam.Role.from_role_arn(self, "hyperdriveUatRole", role_arn=lambda_role_arn)
        ddr_layer = _lambda.LayerVersion.from_layer_version_arn(self, "ddr_layer", layer_version_arn=ddr_layer_arn)
        more_sso_layer = _lambda.LayerVersion.from_layer_version_arn(self, "more_sso_layer", layer_version_arn=more_sso_layer_arn)
        aws_lambda_powertools_layer = _lambda.LayerVersion.from_layer_version_arn(self, "aws_lambda_powertools_layer", layer_version_arn=aws_lambda_powertools_layer_arn)
        hyperdrive_layer = _lambda.LayerVersion.from_layer_version_arn(self, "hyperdrive_layer", layer_version_arn=hyperdrive_layer_arn)

        hyperdrive_master_creation_uat_lambda = _lambda.Function(
            self,
            "hyperdrive_master_creation_uat",
            function_name="hyperdrive_master_creation_uat",
            code=_lambda.Code.from_asset("./src/hyperdrive_master_creation"),
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_function.main",
            description="Hyperdrive Master Data UAT Lambda",
            memory_size=256,
            timeout=cdk.Duration.seconds(500),
            vpc=vpc,
            layers=[hyperdrive_layer,aws_lambda_powertools_layer],
            role=hyperdrive_uat_lambda_role,
            security_groups=[security_grp],
            environment={
                "SECRET_NAME": "hyperdrive_uat",
                "SCHEMA": "hyperdrive_dev",
                "REGION": "ap-south-1",
                "ENV": "Uat",
                "JWT_SECRET_KEY": "hyperdrive",
                "VERIFY_GPS_DEVICE_STATUS": "TRUE",
                "HYPERDRIVE_BUCKET": "more-hyperdrive",
                "BASE_URL": "https://fleet.dev.more.in/",
                "SSO_AUDIENCE": "fleet_uat",
                "HYPERDRIVE_FOLDER": "hyperdrive_uat",
                "DOCUVERSE_API_URL" : "https://dev.internal.api.more.in/doc/"
            }
        )
        
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Env", "Uat")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Name", "hyperdrive_master_creation_uat")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Owner", "Anurag/Vikas/Rahul")
        cdk.Tags.of(hyperdrive_master_creation_uat_lambda).add("Project", "Hyperdrive")

        # --- EFS Configuration (Imported) ---
        if efs_id and efs_ap_id:

            file_system = efs.FileSystem.from_file_system_attributes(self, "ImportedEfs",
                file_system_id=efs_id,
                security_group=security_grp
            )
            
            access_point = efs.AccessPoint.from_access_point_attributes(self, "ImportedAp",
                access_point_id=efs_ap_id,
                file_system=file_system
            )
        else:
            file_system = None
            access_point = None

        hyperdrive_trips_uat_lambda = _lambda.Function(
            self,
            "hyperdrive_trips_uat",
            function_name="hyperdrive_trips_uat",
            code=_lambda.Code.from_asset("./src/hyperdrive_trips"),
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_function.main",
            description="Hyperdrive Trips UAT Lambda",
            memory_size=512,
            timeout=cdk.Duration.seconds(500),
            vpc=vpc,
            layers=[hyperdrive_layer],
            role=hyperdrive_uat_lambda_role,
            security_groups=[security_grp],
            filesystem=_lambda.FileSystem.from_efs_access_point(access_point, "/mnt/hyperdrive") if access_point else None,
            environment={
                "SECRET_NAME": "hyperdrive_uat",
                "HYPERDRIVE_SCHEMA": "hyperdrive_dev",
                "TRAN_SCHEMA": "tran_dev",
                "REGION": "ap-south-1",
                "JWT_SECRET_KEY": "hyperdrive",
                "S3_BUCKET": "more-hyperdrive",
                "S3_FOLDER": "hyperdrive_uat",
                "APP_NAME": "hyperdrive_trips_uat",
                "WMS_SCHEMA": "wmsplus_dev",
                "MORE_SSO_AUDIENCE": "fleet_uat",
                "ENV": "UAT",
                "SUPERTAX_LAMBDA": "supertax",
                "TRAN_SCHEMA": "tran_dev",
                "WMS_SCHEMA": "wmsplus_dev",
                "SSP_SCHEMA": "ssp_dev",
                "SUPERTAX_URL": "https://dev.internal.api.more.in/ssp/ssp_supertax_uat",
                "SUPERTAX_CALL_ENV": "fleet_uat"
            }
        )

        cdk.Tags.of(hyperdrive_trips_uat_lambda).add("Env", "Uat")
        cdk.Tags.of(hyperdrive_trips_uat_lambda).add("Name", "hyperdrive_trips_uat")
        cdk.Tags.of(hyperdrive_trips_uat_lambda).add("Owner", "Anurag/Vikas/Rahul")
        cdk.Tags.of(hyperdrive_trips_uat_lambda).add("Project", "Hyperdrive")
        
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
        
        # Create the shared 'v1' resource once
        api_v1_resource = hyperdrive_uat_api.root.add_resource("v1")

        api_request_validator = apigw.RequestValidator(
            self, "HyperdriveRequestValidator",
            rest_api=hyperdrive_uat_api,
            request_validator_name="hyperdrive-uat-validator",
            validate_request_body=True,
            validate_request_parameters=True
        )

        locations_resource = api_v1_resource.add_resource("locations")
        
        # --- Grant consolidated permissions (Solution to 20480 byte limit) ---
        # FIX 1: Correctly use the add_permission method syntax
        hyperdrive_master_creation_uat_lambda.add_permission(
            "ApiGatewayInvokeMaster",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=hyperdrive_uat_api.arn_for_execute_api("*", "/*")
        )

        # FIX 2: Apply the correct syntax to the Trips Lambda as well
        hyperdrive_trips_uat_lambda.add_permission(
            "ApiGatewayInvokeTrips",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            source_arn=hyperdrive_uat_api.arn_for_execute_api("*", "/*")
        )
        # --- END Consolidated Permissions ---

        # --- Define API Key ---
        wms_api_key = apigw.ApiKey(self, "WmsApiKey",
            api_key_name="HyperdriveWmsKey",
            description="Key for WMS access to specific endpoints"
        )

        wms_usage_plan = apigw.UsagePlan(self, "WmsUsagePlan",
            name="WmsAccessPlan",
            throttle=apigw.ThrottleSettings(
                rate_limit=100,  # 100 requests per second
                burst_limit=30,  # 30 requests burst capacity
            ),
            quota=apigw.QuotaSettings(
                limit=500000,  # 500,000 requests per month
                period=apigw.Period.MONTH,
            ),
            api_stages=[
                apigw.UsagePlanPerApiStage(
                    api=hyperdrive_uat_api,
                    stage=hyperdrive_uat_api.deployment_stage
                )
            ]
        )

        # Associate the key with the plan
        wms_usage_plan.add_api_key(wms_api_key)

        # Now pass this shared resource to each API construct
        MasterCreationApi(self, "MasterCreationApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            master_lambda=hyperdrive_master_creation_uat_lambda
        )

        TripsApi(self, "TripsApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            trips_lambda=hyperdrive_trips_uat_lambda,
            required_api_key=wms_api_key
        )

        LocationsApi(self, "LocationsApi",
            rest_api=hyperdrive_uat_api,
            locations_resource=locations_resource,
            request_validator=api_request_validator,
            trips_lambda=hyperdrive_trips_uat_lambda
        )

        AdhocTripsApi(self, "AdhocTripsApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            trips_lambda=hyperdrive_trips_uat_lambda
        )

        S3MappingApi(self, "S3MappingApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            trips_lambda=hyperdrive_trips_uat_lambda
        )

        ApprovalApi(self, "ApprovalApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            master_lambda=hyperdrive_master_creation_uat_lambda
        )
        
        GeneralApplicationApi(self, "GeneralApplicationApi",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            master_lambda=hyperdrive_master_creation_uat_lambda
        )     

        TripsApiExtended(self, "TripsApiExtended",
            rest_api=hyperdrive_uat_api,
            api_v1_resource=api_v1_resource,
            request_validator=api_request_validator,
            master_lambda=hyperdrive_master_creation_uat_lambda
        )     

        CfnOutput(self, "ApiGatewayEndpoint", description="API Gateway Endpoint for Hyperdrive UAT/PROD Lambda", value=hyperdrive_uat_api.url)
        
        cdk.Tags.of(hyperdrive_uat_api).add("Env", "Uat")
        cdk.Tags.of(hyperdrive_uat_api).add("Name", "hyperdrive_apis")
        cdk.Tags.of(hyperdrive_uat_api).add("Owner", "Anurag/Vikas/Rahul")
        cdk.Tags.of(hyperdrive_uat_api).add("Project", "Hyperdrive")