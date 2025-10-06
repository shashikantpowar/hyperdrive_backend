# hyperdrive_stack/utils/api_gateway_utils.py
from aws_cdk import (
    aws_apigateway as apigw,
    aws_lambda as _lambda
)
from constructs import Construct

def create_non_proxy_integration(scope: Construct, rest_api: apigw.RestApi, lambda_function: _lambda.Function):
    return apigw.LambdaIntegration(
        lambda_function,
        proxy=False,
        request_templates={
            # keep your JSON template if you still need it:
            "application/json": '''
#set($allParams = $input.params())
{
  "body": $input.json('$'),
  "headers": {
  #foreach($h in $allParams.header.keySet())
    "$h": "$util.escapeJavaScript($allParams.header.get($h))"#if($foreach.hasNext),#end
  #end
  },
  "queryStringParameters": {
  #foreach($q in $allParams.querystring.keySet())
    "$q": "$util.escapeJavaScript($allParams.querystring.get($q))"#if($foreach.hasNext),#end
  #end
  },
  "pathParameters": {
  #foreach($p in $allParams.path.keySet())
    "$p": "$util.escapeJavaScript($allParams.path.get($p))"#if($foreach.hasNext),#end
  #end
  },
  "requestContext": { "httpMethod": "$context.httpMethod", "resourcePath": "$context.resourcePath", "requestId": "$context.requestId" },
  "isJson": true
}
''',

            # NEW: multipart/form-data — base64 encode raw body
            "multipart/form-data": '''
#set($allParams = $input.params())
{
  "body": "$util.base64Encode($input.body)",
  "headers": {
    "Content-Type": "$util.escapeJavaScript($allParams.header.get('Content-Type'))"
    #foreach($h in $allParams.header.keySet())
      #if($h != 'Content-Type'),"$h":"$util.escapeJavaScript($allParams.header.get($h))"#end
    #end
  },
  "queryStringParameters": {
  #foreach($q in $allParams.querystring.keySet())
    "$q": "$util.escapeJavaScript($allParams.querystring.get($q))"#if($foreach.hasNext),#end
  #end
  },
  "pathParameters": {
  #foreach($p in $allParams.path.keySet())
    "$p": "$util.escapeJavaScript($allParams.path.get($p))"#if($foreach.hasNext),#end
  #end
  },
  "requestContext": { "httpMethod": "$context.httpMethod", "resourcePath": "$context.resourcePath", "requestId": "$context.requestId" },
  "isBase64Encoded": true,
  "isJson": false
}
''',
        },
        integration_responses=[
            apigw.IntegrationResponse(
                status_code="200",
                response_parameters={
                    "method.response.header.Access-Control-Allow-Origin": "'*'",
                    "method.response.header.Access-Control-Allow-Headers": "'Content-Type,X-Api-Key,Authorization'",
                    "method.response.header.Access-Control-Allow-Methods": "'OPTIONS,POST,GET,PUT,PATCH,DELETE'",
                },
                response_templates={"application/json": ""},
            ),
        ],
        # optional: allow passthrough for other content-types
        # passthrough_behavior=apigw.PassthroughBehavior.WHEN_NO_TEMPLATES,
    )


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
# }''',
#             "multipart/form-data": "$input.body"
#         },
#     )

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
        )
    ]