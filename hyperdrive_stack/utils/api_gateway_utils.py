# hyperdrive_stack/utils/api_gateway_utils.py
from aws_cdk import (
    aws_apigateway as apigw,
    aws_lambda as _lambda
)
from constructs import Construct


def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
    cors_params = {
        'method.response.header.Access-Control-Allow-Origin': "'*'",
        'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
        'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
    }

    # Helper to render an error JSON from errorMessage "CODE:Message..."
    error_template = {
        "application/json": """
#set($msg = $input.path('$.errorMessage'))
#if($msg.contains(':'))
  #set($firstColon = $msg.indexOf(':'))
  #set($code = $msg.substring(0, $firstColon))
  #set($text = $msg.substring($firstColon + 1))
#else
  #set($code = "500")
  #set($text = $msg)
#end
{
  "error": "$util.escapeJavaScript($text.trim())",
  "code": "$code"
}
"""
    }

    return apigw.LambdaIntegration(
        lambda_function,
        proxy=False,
        allow_test_invoke=False,
        integration_responses=[
            # Success path (Lambda returned normally)
            apigw.IntegrationResponse(
                status_code="200",
                response_parameters=cors_params,
                response_templates={"application/json": "$input.body"}
            ),

            apigw.IntegrationResponse(status_code="401",
                selection_pattern=".*\\b401:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="400",
                selection_pattern=".*\\b400:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="403",
                selection_pattern=".*\\b403:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="404",
                selection_pattern=".*\\b404:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="409",
                selection_pattern=".*\\b409:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="422",
                selection_pattern=".*\\b422:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(status_code="500",
                selection_pattern=".*\\b5\\d\\d:.*",
                response_parameters=cors_params,
                response_templates=error_template
            ),
            apigw.IntegrationResponse(
                status_code="502",
                selection_pattern=".*",
                response_parameters=cors_params,
                response_templates=error_template
            ),            
        ],
        request_templates={
            "application/json": '''#set($allParams = $input.params())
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
  "http-method" : "$context.httpMethod",
  "stage" : "$context.stage",
  "resource-path" : "$context.resourcePath"
}
}'''
        },
    )

def create_method_response():
    # Enumerate all status codes you will return so API GW will pass them through.
    base_headers = {
        'method.response.header.Access-Control-Allow-Origin': True,
        'method.response.header.Access-Control-Allow-Headers': True,
        'method.response.header.Access-Control-Allow-Methods': True
    }
    codes = ["200","400","401","403","404","409","422","500","502"]
    return [apigw.MethodResponse(status_code=c, response_parameters=base_headers) for c in codes]

# def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
#     """
#     Creates a non-proxy Lambda integration with a default mapping template
#     and configured CORS headers.
#     """
#     return apigw.LambdaIntegration(
#         lambda_function, 
#         proxy=False,
#         allow_test_invoke=False,
#         integration_responses=[
#             apigw.IntegrationResponse(
#                 status_code="200",
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'"
#                 },
#                 response_templates={"application/json": ""},
#             ),
#             apigw.IntegrationResponse(
#                 status_code="400",
#                 selection_pattern="^4.*", # Match any Lambda response starting with 4xx
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'"
#                 },
#                 response_templates={"application/json": "$input.body"}
#             )
#         ],
#         request_templates={
#             "application/json": '''
# #set($allParams = $input.params())
# {
# "body-json" : $input.json('$'),
# "params" : {
# #foreach($type in $allParams.keySet())
#     #set($params = $allParams.get($type))
# "$type" : {
#     #foreach($paramName in $params.keySet())
#     "$paramName" : "$util.escapeJavaScript($params.get($paramName))"
#         #if($foreach.hasNext),#end
#     #end
# }
#     #if($foreach.hasNext),#end
# #end
# },
# "stage-variables" : {
# #foreach($key in $stageVariables.keySet())
# "$key" : "$util.escapeJavaScript($stageVariables.get($key))"
#     #if($foreach.hasNext),#end
# #end
# },
# "context" : {
#     "account-id" : "$context.identity.accountId",
#     "api-id" : "$context.apiId",
#     "api-key" : "$context.identity.apiKey",
#     "authorizer-principal-id" : "$context.authorizer.principalId",
#     "caller" : "$context.identity.caller",
#     "cognito-authentication-provider" : "$context.identity.cognitoAuthenticationProvider",
#     "cognito-authentication-type" : "$context.identity.cognitoAuthenticationType",
#     "cognito-identity-id" : "$context.identity.cognitoIdentityId",
#     "cognito-identity-pool-id" : "$context.identity.cognitoIdentityPoolId",
#     "http-method" : "$context.httpMethod",
#     "stage" : "$context.stage",
#     "source-ip" : "$context.identity.sourceIp",
#     "user" : "$context.identity.user",
#     "user-agent" : "$context.identity.userAgent",
#     "user-arn" : "$context.identity.userArn",
#     "request-id" : "$context.requestId",
#     "resource-id" : "$context.resourceId",
#     "resource-path" : "$context.resourcePath"
#     }
# }'''
#         },
#     )

# def create_method_response():
#     """Creates a standard MethodResponse with CORS headers."""
#     return [
#         apigw.MethodResponse(
#             status_code="200",
#             response_parameters={
#                 'method.response.header.Access-Control-Allow-Origin': True,
#                 'method.response.header.Access-Control-Allow-Headers': True,
#                 'method.response.header.Access-Control-Allow-Methods': True
#             }
#         ),
#         apigw.MethodResponse(
#             status_code="400",
#             response_parameters={
#                 'method.response.header.Access-Control-Allow-Origin': True,
#                 'method.response.header.Access-Control-Allow-Headers': True,
#                 'method.response.header.Access-Control-Allow-Methods': True
#             }
#         )
#     ]

