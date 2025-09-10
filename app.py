import aws_cdk as cdk
from hyperdrive_stack.hyperdrive_uat_stack import HyperdriveUatStack

app = cdk.App()
HyperdriveUatStack(app, "HyperdriveUatStack")
app.synth()