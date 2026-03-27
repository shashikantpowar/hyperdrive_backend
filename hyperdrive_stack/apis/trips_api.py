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
                "method.request.querystring.page": True,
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

        trips_list_resource = trips_resource.add_resource("tripsList")
        trips_list_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.user": False,
                "method.request.querystring.tripDate": False,
                "method.request.querystring.origin": False,
                "method.request.querystring.destination": False,
                "method.request.querystring.tripStatus": False
            },
            method_responses=method_response
        )

        presigned_url_resource = trips_resource.add_resource("presignedUrl")
        models = trips_api_models(self, rest_api)
        presigned_url_model = models["presigned_url"]
        presigned_url_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": presigned_url_model},
            method_responses=method_response
        )

        trip_route_resource = trips_resource.add_resource("tripRoute")
        trip_route_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.trip_id": True
            },
            method_responses=method_response
        )

        vehicle_details_resource = trips_resource.add_resource("vehicleDetails")
        vehicle_details_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.fleetId": True
            },
            method_responses=method_response
        )

        mark_non_ops_resource = trips_resource.add_resource("markNonOps")
        mark_non_ops_model = models["mark_non_ops"]
        mark_non_ops_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": mark_non_ops_model},
            method_responses=method_response
        )

        assign_vehicle_resource = trips_resource.add_resource("assignVehicle")
        assign_vehicle_model = models["assign_vehicle"]
        assign_vehicle_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": assign_vehicle_model},
            method_responses=method_response
        )

        route_details_resource = trips_resource.add_resource("routeDetails")
        route_details_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.routeId": True
            },
            method_responses=method_response
        )

        trip_progress_details = trips_resource.add_resource("tripProgressDetails")
        trip_progress_details.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": False,
                "method.request.querystring.driverPhNo": False
            },
            method_responses=method_response
        )

        propose_updated_distance_resource = trips_resource.add_resource("proposeUpdatedDistance")
        propose_updated_distance_model = models["propose_updated_distance"]
        propose_updated_distance_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": propose_updated_distance_model},
            method_responses=method_response
        )

        update_trip_track_resource = trips_resource.add_resource("updateTripTrack")
        update_trip_track_model = models["update_trip_track"]
        update_trip_track_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_trip_track_model},
            method_responses=method_response
        )

        update_trip_status_resource = trips_resource.add_resource("updateTripStatus")
        update_trip_status_model = models["update_trip_status"]
        update_trip_status_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_trip_status_model},
            method_responses=method_response
        )

        doc_generation_resource = trips_resource.add_resource("docGeneration")
        doc_generation_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.bolNo": False,
                "method.request.querystring.docType": True,
                "method.request.querystring.mode": True,
                "method.request.querystring.loc": True,
                "method.request.querystring.tripId": True
            },
            method_responses=method_response
        )
        
        bulk_doc_gen_resource = doc_generation_resource.add_resource("bulk")
        doc_gen_model = models["doc_gen_model"]
        bulk_doc_gen_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": doc_gen_model},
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

        wms_trips_check_resource = trips_resource.add_resource("wms_trip_validate")
        wms_trips_check_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            api_key_required=True,
            request_parameters={
                "method.request.querystring.tripId": False
            },
            method_responses=method_response
        )

        check_loc_shipment_resource = trips_resource.add_resource("checkLocShipment")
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

        check_geo_fencing_resource = trips_resource.add_resource("checkGeoFencing")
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

        end_trip_resource = trips_resource.add_resource("endTrip")
        end_trip_model = models["end_trip"]
        end_trip_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": end_trip_model},
            method_responses=method_response
        )
        
        is_doc_gen_required_resource = trips_resource.add_resource("isDocGenRequired")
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

        fms_vendor_resource = trips_resource.add_resource("fmsVendorList")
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

        delete_trip_image_resource = trips_resource.add_resource("deleteTripImage")
        delete_trip_image_resource.add_method(
            "DELETE",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True,
                "method.request.querystring.photoType": True
            },
            method_responses=method_response
        )


        update_trip_breakdown_vehicle_resource = trips_resource.add_resource("updateTripBreakdownVehicle")
        update_trip_breakdown_vehicle_model = models["update_trip_breakdown_vehicle_model"]
        update_trip_breakdown_vehicle_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_trip_breakdown_vehicle_model},
            method_responses=method_response
        )
        
        update_seq_resource = trips_resource.add_resource("updateSequence")
        update_sequence_model = models["update_sequence"]
        update_seq_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_sequence_model},
            method_responses=method_response
        )

        assign_padlock_resource = trips_resource.add_resource("assignPadlock")
        assign_padlock_model = models["assign_padlock_model"]
        assign_padlock_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": assign_padlock_model},
            method_responses=method_response
        )  

        unassign_padlock_resource = trips_resource.add_resource("unassignPadlock")
        unassign_padlock_model = models["unassign_padlock_model"]
        unassign_padlock_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": unassign_padlock_model},
            method_responses=method_response
        )

        open_padlock_resource = trips_resource.add_resource("openPadlock")
        open_padlock_model = models["open_padlock_model"]
        open_padlock_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": open_padlock_model},
            method_responses=method_response
        )                

        update_padlock_status_resource = trips_resource.add_resource("updatePadlockStatus")
        update_padlock_status_model = models["update_padlock_status_model"]
        update_padlock_status_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": update_padlock_status_model},
            method_responses=method_response
        )
        
        store_padlock_open_log_resource = trips_resource.add_resource("storePadlockOpenLog")
        store_padlock_open_log_model = models["store_padlock_open_log_model"]
        store_padlock_open_log_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": store_padlock_open_log_model},
            method_responses=method_response
        )
        
        # ---WMS Webhook Resource ---
        webhook_resource = trips_resource.add_resource("webhook")
        status_webhook_resource = webhook_resource.add_resource("status")
        webhook_model = models["trip_status_webhook"]
        status_webhook_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            api_key_required=True,
            request_models={"application/json": webhook_model},
            method_responses=method_response
        )

        loc_in_trip_validation_resource = trips_resource.add_resource("locInTripValidation")
        loc_in_trip_validation_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            api_key_required=True,
            request_parameters={
                "method.request.querystring.tripId": True,
                "method.request.querystring.locCodes": True,
                "method.request.querystring.source": True
            },
            method_responses=method_response
        )

        create_brkdown_trip_resource = trips_resource.add_resource("createBrkdownTrip")
        create_brkdown_trip_model = models["create_brkdown_trip_model"]
        create_brkdown_trip_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": create_brkdown_trip_model},
            method_responses=method_response
        )

        add_stops_resource = trips_resource.add_resource("addStops")
        add_stops_model = models["add_stops"]
        add_stops_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": add_stops_model},
            method_responses=method_response
        )

        add_market_vehicle_resource = trips_resource.add_resource("addMarketVehicle")
        add_market_vehicle_model = models["add_market_vehicle"]
        add_market_vehicle_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": add_market_vehicle_model},
            method_responses=method_response
        )

        live_tracking_resource = trips_resource.add_resource("liveTracking")
        live_tracking_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True,
            },
            method_responses=method_response
        )

        unloaded_lpn_store_resource = trips_resource.add_resource("unloadedLpnStore")
        unloaded_lpn_store_resource.add_method(
            "GET",
            trips_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.tripId": True,
                "method.request.querystring.loc": True,
                "method.request.querystring.store": True
            },
            method_responses=method_response
        )

        add_veh_loading_resource = trips_resource.add_resource("addVehLoading")
        add_veh_loading_model = models["veh_loading_model"]
        add_veh_loading_resource.add_method(
            "POST",
            trips_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": add_veh_loading_model},
            method_responses=method_response
        )