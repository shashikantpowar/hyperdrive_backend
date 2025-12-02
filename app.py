#!/usr/bin/env python3
import os

import aws_cdk as cdk
from aws_cdk import Tags

from hyperdrive_stack.hyperdrive_uat_stack import HyperdriveUatStack
from hyperdrive_stack.hyperdrive_prod_stack import HyperdriveProdStack
from hyperdrive_stack.streamlit_stack import StreamlitEcsStack
app = cdk.App()
# Development environment
hyperdrive_uat_stack = HyperdriveUatStack(
    app,
    "HyperdriveUatStack",
    env=cdk.Environment(
        account=os.environ["CDK_DEFAULT_ACCOUNT"],
        region=os.environ["CDK_DEFAULT_REGION"].format(),
    ),
    description="Hyperdrive UAT stack for development environment",
)
Tags.of(hyperdrive_uat_stack).add("Name", "HyperdriveUatStack")
Tags.of(hyperdrive_uat_stack).add("Owner", "Anurag/Vikas/Rahul")
Tags.of(hyperdrive_uat_stack).add("Project", "hyperdrive")
Tags.of(hyperdrive_uat_stack).add("Env", "Uat")

# Production environment
hyperdrive_prod_stack = HyperdriveProdStack(
    app,
    "HyperdriveProdStack",
    env=cdk.Environment(
        account=os.environ["CDK_DEFAULT_ACCOUNT"],
        region=os.environ["CDK_DEFAULT_REGION"].format(),
    ),
    description="Hyperdrive Prod stack getting use to create project for production environment",
)
Tags.of(hyperdrive_prod_stack).add("Name", "HyperdriveProdStack")
Tags.of(hyperdrive_prod_stack).add("Owner", "Anurag/Vikas/Rahul")
Tags.of(hyperdrive_prod_stack).add("Project", "hyperdrive")
Tags.of(hyperdrive_prod_stack).add("Env", "Prod")


StreamlitEcsStack(
    app,
    "StreamlitEcsStack",
    env=cdk.Environment(
        account=os.environ["CDK_DEFAULT_ACCOUNT"],
        region=os.environ["CDK_DEFAULT_REGION"]
    ),
)


app.synth()
