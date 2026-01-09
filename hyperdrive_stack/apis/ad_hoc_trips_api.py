from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.ad_hoc_trips_api_models import ad_hoc_trips_api_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class AdhocTripsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, trips_lambda: _lambda.Function):
        super().__init__(scope, id)

        trips_lambda_integration = create_proxy_integration(trips_lambda)
        method_response = create_method_response()
        
        version = api_v1_resource
        
        # ad_hoc_trips_resource = version.add_resource("ad_hoc_trips")

        # ad_hoc_contracts_resource = ad_hoc_trips_resource.add_resource("contracts")
        # ad_hoc_contracts_resource.add_method(
        #     "GET",
        #     trips_lambda_integration,
        #     request_validator=request_validator,
        #     request_parameters={
        #         "method.request.querystring.freightMethod": True
        #     },
        #     method_responses=method_response
        # )

        # ad_hoc_rates = ad_hoc_trips_resource.add_resource("rates")
        # ad_hoc_rates.add_method(
        #     "GET",
        #     trips_lambda_integration,
        #     request_validator=request_validator,
        #     request_parameters={
        #         "method.request.querystring.page": False
        #     },
        #     method_responses=method_response
        # )

        # ad_hoc_vehicles = ad_hoc_trips_resource.add_resource("vehicles")
        # ad_hoc_vehicles.add_method(
        #     "GET",
        #     trips_lambda_integration,
        #     request_validator=request_validator,
        #     request_parameters={
        #         "method.request.querystring.page": False
        #     },
        #     method_responses=method_response
        # )

        ad_hoc_locations = ad_hoc_trips_resource.add_resource("locations")
        ad_hoc_locations.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.searchKey": False
            },
            method_responses=method_response
        )

        # create_ad_hoc_trip = ad_hoc_trips_resource.add_resource("create_ad_hoc_trip")
        # models = ad_hoc_trips_api_models(self, rest_api)
        # ad_hoc_trip_create_model = models["ad_hoc_trip_create"]
        # create_ad_hoc_trip.add_method(
        #     "POST",
        #     trips_lambda_integration,
        #     request_validator=request_validator,
        #     request_models={"application/json": ad_hoc_trip_create_model},
        #     method_responses=method_response
        # )

        # check_loc_in_trips = ad_hoc_trips_resource.add_resource("check_loc_in_trips")
        # check_loc_in_trips.add_method(
        #     "GET",
        #     trips_lambda_integration,
        #     request_validator=request_validator,
        #     request_parameters={
        #         "method.request.querystring.locCode": True
        #     },
        #     method_responses=method_response
        # )