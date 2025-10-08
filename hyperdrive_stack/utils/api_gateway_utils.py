# hyperdrive_stack/utils/api_gateway_utils.py
from aws_cdk import (
    aws_apigateway as apigw,
    aws_lambda as _lambda
)
from constructs import Construct

from aws_cdk import aws_apigateway as apigw, aws_lambda as _lambda
from constructs import Construct

def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
    return apigw.LambdaIntegration(
        lambda_function,
        proxy=False,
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
                selection_pattern="^BadRequest:.*",
                response_parameters={
                    'method.response.header.Access-Control-Allow-Origin': "'*'",
                    'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
                    'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
                },
                response_templates={
                    "application/json": """
#set($err = $input.path('$.errorMessage'))
$util.parseJson($err.substring(11))   ## strip 'BadRequest: '
"""
                },
            ),
            apigw.IntegrationResponse(
                status_code="404",
                selection_pattern="^NotFound:.*",
                response_parameters={
                    'method.response.header.Access-Control-Allow-Origin': "'*'",
                    'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
                    'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
                },
                response_templates={
                    "application/json": """
#set($err = $input.path('$.errorMessage'))
$util.parseJson($err.substring(9))    ## strip 'NotFound: '
"""
                },
            ),
            # 409 Conflict
            apigw.IntegrationResponse(
                status_code="409",
                selection_pattern="^Conflict:.*",
                response_parameters={
                    "method.response.header.Access-Control-Allow-Origin": "'*'",
                    "method.response.header.Access-Control-Allow-Headers": "'Content-Type,X-Api-Key,Authorization'",
                    "method.response.header.Access-Control-Allow-Methods": "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
                },
                response_templates={
                    "application/json": """
            #set($err = $input.path('$.errorMessage'))
            $util.parseJson($err.replaceFirst('^Conflict:\\s*', ''))
            """
                },
            ),

            apigw.IntegrationResponse(
                status_code="500",
                selection_pattern="^InternalError:.*|^Exception:.*|^Error:.*",
                response_parameters={
                    'method.response.header.Access-Control-Allow-Origin': "'*'",
                    'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
                    'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
                },
                response_templates={
                    "application/json": """
#set($err = $input.path('$.errorMessage'))
#if($err.startsWith("InternalError: "))
  $util.parseJson($err.substring(14))  ## strip 'InternalError: '
#else
  { "msg": "Something went wrong", "result": { "raw": $util.escapeJavaScript($err) } }
#end
"""
                },
            ),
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
    cors = {
        'method.response.header.Access-Control-Allow-Origin': True,
        'method.response.header.Access-Control-Allow-Headers': True,
        'method.response.header.Access-Control-Allow-Methods': True
    }
    return [
        apigw.MethodResponse(status_code="200", response_parameters=cors),
        apigw.MethodResponse(status_code="400", response_parameters=cors),
        apigw.MethodResponse(status_code="404", response_parameters=cors),
        apigw.MethodResponse(status_code="409", response_parameters=cors),
        apigw.MethodResponse(status_code="500", response_parameters=cors),
    ]

# def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
#     """
#     Creates a non-proxy Lambda integration with a default mapping template
#     and configured CORS headers.
#     """
#     return apigw.LambdaIntegration(
#         lambda_function, 
#         proxy=False,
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
#             # 🔴 400 Bad Request: Lambda raises an error starting with "BadRequest:"
#             apigw.IntegrationResponse(
#                 status_code="400",
#                 selection_pattern="^BadRequest:.*",
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
#                 },
#                 response_templates={"application/json": ""},
#             ),

#             # 🔎 404 Not Found
#             apigw.IntegrationResponse(
#                 status_code="404",
#                 selection_pattern="^NotFound:.*",
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
#                 },
#                 response_templates={"application/json": ""},
#             ),

#             # 🚫 409 Conflict
#             apigw.IntegrationResponse(
#                 status_code="409",
#                 selection_pattern=".*CONFLICT.*",
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
#                 },
#                 response_templates={"application/json": ""},
#             ),

#             # 💥 500 Internal Error (catch-all)
#             apigw.IntegrationResponse(
#                 status_code="500",
#                 selection_pattern="^InternalError:.*|^Exception:.*|^Error:.*",
#                 response_parameters={
#                     'method.response.header.Access-Control-Allow-Origin': "'*'",
#                     'method.response.header.Access-Control-Allow-Headers': "'Content-Type,X-Api-Key,Authorization'",
#                     'method.response.header.Access-Control-Allow-Methods': "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
#                 },
#                 response_templates={"application/json": ""},
#             ),            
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
#         )
#     ]