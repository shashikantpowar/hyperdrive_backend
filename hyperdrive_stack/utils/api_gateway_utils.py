# hyperdrive_stack/utils/api_gateway_utils.py
from aws_cdk import (
    aws_apigateway as apigw,
    aws_lambda as _lambda
)
from constructs import Construct

def create_proxy_integration(lambda_function: _lambda.Function) -> apigw.LambdaIntegration:
    return apigw.LambdaIntegration(
        lambda_function,
        proxy=True,               # ← key change
        allow_test_invoke=False
    )

def attach_default_gateway_responses(rest_api: apigw.RestApi):
    # Ensure CORS headers are present on default 4XX/5XX from API Gateway itself
    cors_headers = {
        "Access-Control-Allow-Origin": "'*'",
        "Access-Control-Allow-Headers": "'Content-Type,X-Api-Key,Authorization'",
        "Access-Control-Allow-Methods": "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
    }
    apigw.GatewayResponse(
        rest_api, "Default4XX",
        type=apigw.ResponseType.DEFAULT_4XX,
        response_headers=cors_headers
    )
    apigw.GatewayResponse(
        rest_api, "Default5XX",
        type=apigw.ResponseType.DEFAULT_5XX,
        response_headers=cors_headers
    )

def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
    """
    Creates a non-proxy Lambda integration with a default mapping template
    and configured CORS headers.
    """
    return apigw.LambdaIntegration(
        lambda_function, 
        proxy=False,
        allow_test_invoke=False,
        integration_responses=[
            apigw.IntegrationResponse(
                status_code="200",
                response_parameters={
                    'method.response.header.Access-Control-Allow-Origin': "'*'",
                    'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
                    'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'"
                },
                response_templates={"application/json": ""},
            ),
            apigw.IntegrationResponse(
                status_code="400",
                selection_pattern="^4.*", # Match any Lambda response starting with 4xx
                response_parameters={
                    'method.response.header.Access-Control-Allow-Origin': "'*'",
                    'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
                    'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'"
                },
                response_templates={"application/json": "$input.body"}
            )
        ],
        request_templates={
            "application/json": '''
#set($allParams = $input.params())
{
"body-json" : $input.json('$'),
"params" : {
#foreach($type in $allParams.keySet())
    #set($params = $allParams.get($type))
"$type" : {
    #foreach($paramName in $params.keySet())
    "$paramName" : "$util.escapeJavaScript($params.get($paramName))"
        #if($foreach.hasNext),#end
    #end
}
    #if($foreach.hasNext),#end
#end
},
"stage-variables" : {
#foreach($key in $stageVariables.keySet())
"$key" : "$util.escapeJavaScript($stageVariables.get($key))"
    #if($foreach.hasNext),#end
#end
},
"context" : {
    "account-id" : "$context.identity.accountId",
    "api-id" : "$context.apiId",
    "api-key" : "$context.identity.apiKey",
    "authorizer-principal-id" : "$context.authorizer.principalId",
    "caller" : "$context.identity.caller",
    "cognito-authentication-provider" : "$context.identity.cognitoAuthenticationProvider",
    "cognito-authentication-type" : "$context.identity.cognitoAuthenticationType",
    "cognito-identity-id" : "$context.identity.cognitoIdentityId",
    "cognito-identity-pool-id" : "$context.identity.cognitoIdentityPoolId",
    "http-method" : "$context.httpMethod",
    "stage" : "$context.stage",
    "source-ip" : "$context.identity.sourceIp",
    "user" : "$context.identity.user",
    "user-agent" : "$context.identity.userAgent",
    "user-arn" : "$context.identity.userArn",
    "request-id" : "$context.requestId",
    "resource-id" : "$context.resourceId",
    "resource-path" : "$context.resourcePath"
    }
}'''
        },
    )

def create_method_response():
    """Creates a standard MethodResponse with CORS headers."""
    return [
        apigw.MethodResponse(
            status_code="200",
            response_parameters={
                'method.response.header.Access-Control-Allow-Origin': True,
                'method.response.header.Access-Control-Allow-Headers': True,
                'method.response.header.Access-Control-Allow-Methods': True
            }
        ),
        apigw.MethodResponse(
            status_code="400",
            response_parameters={
                'method.response.header.Access-Control-Allow-Origin': True,
                'method.response.header.Access-Control-Allow-Headers': True,
                'method.response.header.Access-Control-Allow-Methods': True
            }
        )
    ]