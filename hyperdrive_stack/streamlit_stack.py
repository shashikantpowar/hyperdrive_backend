from aws_cdk import (
    Stack,
    aws_ec2 as ec2,
    aws_ecs as ecs,
    aws_ecs_patterns as ecs_patterns,
    aws_ecr_assets as ecr_assets,
)
from constructs import Construct


class StreamlitEcsStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        # Use existing VPC from cdk.json
        vpc_id = self.node.try_get_context("vpc_id")
        vpc = ec2.Vpc.from_lookup(self, "ImportedVpc", vpc_id=vpc_id)

        # Use existing security group from cdk.json
        sg_id = self.node.try_get_context("security_group_id")
        sg = ec2.SecurityGroup.from_security_group_id(
            self,
            "ImportedSG",
            security_group_id=sg_id,
            mutable=False,
        )

        # ECS cluster in that VPC
        cluster = ecs.Cluster(
            self,
            "StreamlitCluster",
            vpc=vpc,
        )

        # CDK builds Dockerfile & pushes to its own ECR repo
        image_asset = ecr_assets.DockerImageAsset(
            self,
            "StreamlitImage",
            directory=".",  # folder with Dockerfile
        )

        # Fargate + ALB
        svc = ecs_patterns.ApplicationLoadBalancedFargateService(
            self,
            "StreamlitFargateService",
            cluster=cluster,
            cpu=512,
            memory_limit_mib=1024,
            desired_count=1,
            public_load_balancer=True,
            task_image_options=ecs_patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_docker_image_asset(image_asset),
                container_port=8080,
                security_groups=[sg],
            ),
        )

        svc.target_group.configure_health_check(
            path="/",
            healthy_http_codes="200-399",
        )
