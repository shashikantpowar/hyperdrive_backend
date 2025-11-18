from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.trips_api_models import trips_api_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class TripsApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, trips_lambda: _lambda.Function, required_api_key: apigw.ApiKey):
        super().__init__(scope, id)

        # trips_lambda_integration = create_non_proxy_integration(self, rest_api, trips_lambda)
        trips_lambda_integration = create_proxy_integration(trips_lambda)
        method_response = create_method_response()
        
        version = api_v1_resource
        
        trips_resource = version.add_resource("trips")
        trips_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.page_size": False,
                "method.request.querystring.order": False,
                "method.request.querystring.user": False,
                "method.request.querystring.trip_date": False,
                "method.request.querystring.origin": False,
                "method.request.querystring.destination": False,
                "method.request.querystring.trip_status": False
            },
            method_responses=method_response
        )

        presigned_url_resource = trips_resource.add_resource("presigned_url")
        models = trips_api_models(self, rest_api)
        presigned_url_model = models["presigned_url"]
        presigned_url_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": presigned_url_model},
            method_responses=method_response
        )

        vehicle_list_resource = trips_resource.add_resource("vehicle_list")
        vehicle_list_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_parameters={
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )

        trip_route_resource = trips_resource.add_resource("trip_route")
        trip_route_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.trip_id": True
            },
            method_responses=method_response
        )

        vehicle_details_resource = trips_resource.add_resource("vehicle_details")
        vehicle_details_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.fleet_id": True
            },
            method_responses=method_response
        )

        mark_non_ops_resource = trips_resource.add_resource("mark_non_ops")
        mark_non_ops_model = models["mark_non_ops"]
        mark_non_ops_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": mark_non_ops_model},
            method_responses=method_response
        )

        assign_vehicle_resource = trips_resource.add_resource("assign_vehicle")
        assign_vehicle_model = models["assign_vehicle"]
        assign_vehicle_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": assign_vehicle_model},
            method_responses=method_response
        )

        route_details_resource = trips_resource.add_resource("route_details")
        route_details_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.routeId": True
            },
            method_responses=method_response
        )

        rate_details_resource = trips_resource.add_resource("rate_details")
        rate_details_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.rateId": True
            },
            method_responses=method_response
        )

        get_trip_vehicle_details = trips_resource.add_resource("get_trip_vehicle_details")
        get_trip_vehicle_details.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )

        trip_progress_details = trips_resource.add_resource("trip_progress_details")
        trip_progress_details.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )

        propose_updated_distance_resource = trips_resource.add_resource("propose_updated_distance")
        propose_updated_distance_model = models["propose_updated_distance"]
        propose_updated_distance_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": propose_updated_distance_model},
            method_responses=method_response
        )

        update_trip_track_resource = trips_resource.add_resource("update_trip_track")
        update_trip_track_model = models["update_trip_track"]
        update_trip_track_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_trip_track_model},
            method_responses=method_response
        )

        update_trip_status_resource = trips_resource.add_resource("update_trip_status")
        update_trip_status_model = models["update_trip_status"]
        update_trip_status_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_trip_status_model},
            method_responses=method_response
        )

        doc_generation_resource = trips_resource.add_resource("doc_generation")
        doc_generation_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.bolNo": True,
                "method.request.querystring.docType": True
            },
            method_responses=method_response
        )

        wms_trips_resource = trips_resource.add_resource("wms_trips")
        wms_trips_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            api_key_required=True,
            request_parameters={
                "method.request.querystring.loc": False
            },
            method_responses=method_response
        )

        check_loc_shipment_resource = trips_resource.add_resource("check_loc_shipment")
        check_loc_shipment_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.locCode": True,
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )

        check_geo_fencing_resource = trips_resource.add_resource("check_geo_fencing")
        check_geo_fencing_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.locCode": True,
                "method.request.querystring.userLatitude": True,
                "method.request.querystring.userLongitude": True
            },
            method_responses=method_response
        )

        end_trip_resource = trips_resource.add_resource("end_trip")
        end_trip_model = models["end_trip"]
        end_trip_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": end_trip_model},
            method_responses=method_response
        )

        doc_gen_status_resource = trips_resource.add_resource("doc_gen_status")
        doc_gen_status_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )
        
        is_doc_gen_required_resource = trips_resource.add_resource("is_doc_gen_required")
        is_doc_gen_required_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True,
                "method.request.querystring.locCode": True
            },
            method_responses=method_response
        )

        fms_vendor_resource = trips_resource.add_resource("fms_vendor_list")
        fms_vendor_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            method_responses=method_response
        )

        contracts_resource = trips_resource.add_resource("contracts")
        contracts_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.vendorId": True
            },
            method_responses=method_response
        )