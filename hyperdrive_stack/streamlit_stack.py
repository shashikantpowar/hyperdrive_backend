from constructs import Construct
from aws_cdk import (
    Stack,
    aws_ecr as ecr,
    aws_ecs as ecs,
    aws_ec2 as ec2,
    aws_ecs_patterns as ecs_patterns
)

import aws_cdk as cdk  


class StreamlitEcsStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        # Import existing VPC and SG
        vpc = ec2.Vpc.from_lookup(self, "ImportedVpc",
                                  vpc_id=self.node.try_get_context("vpc_id"))

        sg = ec2.SecurityGroup.from_security_group_id(
            self, "ImportedSG",
            security_group_id=self.node.try_get_context("security_group_id"),
            mutable=False,
        )

        # 1. CREATE NAMED ECR REPOSITORY
        repo = ecr.Repository(
            self,
            "StreamlitEcrRepo",
            repository_name="streamlit-app-test",      # <-- YOUR CUSTOM NAME
            removal_policy=cdk.RemovalPolicy.RETAIN,
            image_scan_on_push=True
        )

        # 2. ECS CLUSTER
        cluster = ecs.Cluster(self, "StreamlitCluster", vpc=vpc)

        # 3. FARGATE SERVICE USING IMAGE FROM ECR
        service = ecs_patterns.ApplicationLoadBalancedFargateService(
            self,
            "StreamlitFargateService",
            cluster=cluster,
            cpu=512,
            memory_limit_mib=1024,
            desired_count=1,
            public_load_balancer=True,
            task_image_options=ecs_patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_registry(
                    f"{repo.repository_uri}:latest"     # <-- IMAGE FROM NAMED REPO
                ),
                container_port=8080,
                security_groups=[sg],
            ),
        )

        service.target_group.configure_health_check(
            path="/",
            healthy_http_codes="200-399"
        )
