from aws_cdk import (
    aws_lambda as _lambda,
    aws_apigateway as apigw
)
from constructs import Construct

from ..models.master_creation_api_models import master_creation_models
from ..models.approval_api_models import approval_creation_models
from ..models.general_application_models import general_application_models
from ..utils.api_gateway_utils import create_non_proxy_integration, create_method_response, create_proxy_integration

class MasterCreationApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        # master_lambda_integration = create_non_proxy_integration(self, rest_api, master_lambda)
        master_lambda_integration = create_proxy_integration(master_lambda)
        method_response = create_method_response()

        # Create models once and store them
        models = master_creation_models(self, rest_api)

        version = api_v1_resource
        
        master = version.add_resource("master")
        contract_create = master.add_resource("contractCreate")
        contract_create.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["contract_create_model"]},
            method_responses=method_response
        )

        supplier_list = master.add_resource("supplierList")
        supplier_list.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.activeContracts": False
            },
            method_responses=method_response
        )

        contract_list = master.add_resource("listContracts")
        contract_list.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.vendorId": False,
                "method.request.querystring.freightType": False,
                "method.request.querystring.dcCity": False,
                "method.request.querystring.sortBy": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.isActive": False
            },
            method_responses=method_response
        )

        update_contract = master.add_resource("updateContract")
        update_contract.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["update_contract_model"]},
            method_responses=method_response
        )
    

        dc_city_list = master.add_resource("dcCityList")
        dc_city_list.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False
            },
            method_responses=method_response
        )

        pre_signed_post = master.add_resource("preSignedPost")
        pre_signed_post.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["pre_signed_post_model"]},
            method_responses=method_response
        )   

        create_route = master.add_resource("createRoute")
        create_route.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["route_create_model"]},
            method_responses=method_response
        )           
        
        list_routes = master.add_resource("listRoutes")
        list_routes.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.contractId": False,
                "method.request.querystring.freightMethod": False,
                "method.request.querystring.dcCity": False,
                "method.request.querystring.isActive": False,
                "method.request.querystring.effectiveFrom": False,
                "method.request.querystring.effectiveTo": False,
                "method.request.querystring.sortBy": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.source": False,
                "method.request.querystring.destination": False,
                "method.request.querystring.frequency": False,
                "method.request.querystring.stops": False,
            },
            method_responses=method_response
        )        

        update_route = master.add_resource("updateRoute")
        update_route.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["update_route_model"]},
            method_responses=method_response
        )

        calculate_estimates = master.add_resource("calculateRouteEstimates")
        calculate_estimates.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["calculate_estimates_model"]},
            method_responses=method_response
        )        


        create_rate = master.add_resource("createRate")
        create_rate.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["rate_create_model"]},
            method_responses=method_response
        )

        list_rates = master.add_resource("listRates")
        list_rates.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.contractId": False,
                "method.request.querystring.vehicleType": False,
                "method.request.querystring.effectiveFrom": False,
                "method.request.querystring.effectiveTo": False,
                "method.request.querystring.sortBy": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.isActive": False,
                "method.request.querystring.rateId": False
            },
            method_responses=method_response
        )

        update_rate = master.add_resource("updateRate")
        update_rate.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["update_rate_model"]},
            method_responses=method_response
        )


        create_fleet = master.add_resource("createFleet")
        create_fleet.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["fleet_create_model"]},
            method_responses=method_response
        )


        update_fleet = master.add_resource("updateFleet")
        update_fleet.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["fleet_update_model"]},
            method_responses=method_response
        )


        list_fleet = master.add_resource("listFleet")
        list_fleet.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.vendorId": False,
                "method.request.querystring.vehicleType": False,
                "method.request.querystring.isActive": False,
                "method.request.querystring.sortBy": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.contractId": False,
                "method.request.querystring.frieghtMethod": False,
                "method.request.querystring.fleetId": False,
                "method.request.querystring.tripId": False,
                "method.request.querystring.isBreakdown": False
            },
            method_responses=method_response
        )

        verify_vehicle = master.add_resource("verifyVehicleDetails")
        verify_vehicle.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["verify_vehicle_details_model"]},
            method_responses=method_response
        )

        gps_vendor_list = master.add_resource("listGpsVendors")
        gps_vendor_list.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            method_responses=method_response
        )

        verify_gps_device_status = master.add_resource("verifyGpsDeviceStatus")
        verify_gps_device_status.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["verify_gps_device_status_model"]},
            method_responses=method_response
        )    

        refresh_vehicle_status = master.add_resource("refreshVehicleStatus")
        refresh_vehicle_status.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["refresh_vehicle_status"]},
            method_responses=method_response
        )    

        test = approvals.add_resource("test")
        test.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.status": False,
            },
            method_responses=method_response
        )

class ApprovalApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        master_lambda_integration = create_proxy_integration(master_lambda)
        method_response = create_method_response()

        models = approval_creation_models(self, rest_api)

        version = api_v1_resource
        
        approvals = version.add_resource("approval")

        list_approvals = approvals.add_resource("lists")
        list_approvals.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            request_parameters={
                "method.request.querystring.status": False,
                "method.request.querystring.entityType": False,
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.search": False,
                "method.request.querystring.sortBy": False,
                "method.request.querystring.sortOrder": False,
                "method.request.querystring.vendorId": False,
                "method.request.querystring.freightMethod": False,
                "method.request.querystring.dcCity": False,
            },
            method_responses=method_response
        )
        
        process_approval= approvals.add_resource("process")
        process_approval.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["process_approval_model"]},
            method_responses=method_response
        )   


class GeneralApplicationApi(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        master_lambda_integration = create_proxy_integration(master_lambda)
        method_response = create_method_response()

        models = general_application_models(self, rest_api)
        version = api_v1_resource

        sidebar = version.add_resource("sidebar")
        sidebar.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            method_responses=method_response
        )

        upload_documents = version.add_resource("uploadDocuments")
        upload_documents.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["upload_documents_model"]},
            method_responses=method_response
        )

        register_device_token = version.add_resource("registerDeviceToken")
        register_device_token.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["register_device_token_model"]},
            method_responses=method_response,
            request_parameters={
                "method.request.querystring.page": False,
                "method.request.querystring.pageSize": False,
                "method.request.querystring.unreadOnly": False,
            }
        )

        notifcations = version.add_resource("listNotifications")
        notifcations.add_method(
            "GET",
            master_lambda_integration,
            request_validator=request_validator,
            method_responses=method_response
        )

        mark_notification_read = version.add_resource("markNotificationRead")
        mark_notification_read.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["mark_notification_read_model"]},
            method_responses=method_response
        )

        create_padlock_master = version.add_resource("createPadlock")
        create_padlock_master.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["create_padlock_master_model"]},
            method_responses=method_response
        )        


class TripsApiExtended(Construct):
    def __init__(self, scope: Construct, id: str, *, rest_api: apigw.RestApi, api_v1_resource: apigw.IResource, request_validator: apigw.RequestValidator, master_lambda: _lambda.Function):
        super().__init__(scope, id)

        master_lambda_integration = create_proxy_integration(master_lambda)
        method_response = create_method_response()

        # Create models once and store them
        models = master_creation_models(self, rest_api)

        version = api_v1_resource
                
        adhoc_trips = version.add_resource("adHocTrips")


        preview_ad_hoc = adhoc_trips.add_resource("previewAdHoc")
        preview_ad_hoc.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["preview_adhoc_model"]},
            method_responses=method_response
        )

        create_ad_hoc = adhoc_trips.add_resource("createAdHoc")
        create_ad_hoc.add_method(
            "POST",
            master_lambda_integration,
            request_validator=request_validator,
            request_models={"application/json": models["create_adhoc_model"]},
            method_responses=method_response
        )
