from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct


def master_creation_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """Defines and returns all API Gateway request models."""

    contract_create_model = apigw.Model(
        scope, "ContractCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=[
                "vendorId", "contractName", "freightMethod",
                "effectiveFrom", "effectiveTo", "dcCity"
            ],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "freightMethod": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["FR", "PKM", "MGPKM"]),
                "contractName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "dcCity": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    update_contract_model = apigw.Model(
        scope, "UpdateContractModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["contractId"],
            properties={
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "freightMethod": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["FR", "PKM", "MGPKM"]),
                "contractDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "contractName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "dcCity": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    pre_signed_post_model = apigw.Model(
        scope, "PreSignedPostModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["key", "contentType"],
            properties={
                "key": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "contentType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )
    route_create_model = apigw.Model(
        scope, "RouteCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=[
                "routeName", "stops",
                "estimatedKm",  "frequency",
                "effectiveFrom", "effectiveTo", "googleKm"
            ],
            properties={
                # "contractId": apigw.JsonSchema(
                #     type=apigw.JsonSchemaType.INTEGER,
                #     description="Associated contract ID for this route"
                # ),
                "routeName": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Name of the route"
                ),
                "stops": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    description="Ordered list of route stops with optional distance/time from previous stop",
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["loc"],
                        properties={
                            "loc": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.STRING,
                                description="Location ID of the stop"
                            ),
                            "distancePrev": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.NUMBER,
                                description="Distance from previous stop in km"
                            ),
                            "timePrev": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.NUMBER,
                                description="Travel time from previous stop in readable format (e.g., '1h 30m')"
                            )
                        }
                    )
                ),
                "estimatedKm": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Estimated total distance (in km)"
                ),
                "tollCost": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Total toll cost for the route"
                ),
                "frequency": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.STRING,
                        enum=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
                    ),
                    description="Operating days (e.g., [Mon, Tue, Wed])"
                ),
                "effectiveFrom": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="Effective start date"
                ),
                "effectiveTo": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="Effective end date"
                ),
                "googleKm": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Estimated total distance by google maps (in km)"
                ),

            }
        )
    )

    update_route_model = apigw.Model(
        scope, "UpdateRouteModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["routeId"],
            properties={
                "routeId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "routeName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "tollCost": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "frequency": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.STRING,
                        enum=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
                    )
                ),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "stops": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["loc"],
                        properties={
                            "loc": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                            "distancePrev": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                            "timePrev": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)
                        }
                    )
                )
            }
        )
    )

    calculate_estimates_model = apigw.Model(
        scope, "CalculateRouteEstimatesModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["stops"],
            properties={
                "stops": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                    description="List of stop IDs to calculate distance and time"
                )
            }
        )
    )

    rate_create_model = apigw.Model(
        scope, "RateCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["contractId", "payloadCapacityMin", "payloadCapacityMax", "effectiveFrom", "effectiveTo", "name"],
            properties={
                "contractId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleTypePrimary": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vehicleTypeAlternate": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "payloadCapacityMin": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "payloadCapacityMax": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "tripRate": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "tripRateRouteId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "perKmRate": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "minGuaranteeKm": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "mgAmount": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "waitingChargePerHour": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "priFleetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "secFleetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "name": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    update_rate_model = apigw.Model(
        scope, "UpdateRateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["rateId"],
            properties={
                "rateId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleTypePrimary": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vehicleTypeAlternate": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "payloadCapacityMin": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "payloadCapacityMax": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "tripRate": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "perKmRate": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "minGuaranteeKm": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "mgAmount": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "waitingChargePerHour": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "effectiveFrom": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "effectiveTo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "priFleetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "secFleetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "name": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    fleet_create_model = apigw.Model(
        scope, "FleetCreateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["vehicleNum", "vendorId", "gpsDeviceNumber"],
            properties={
                "vehicleNum": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "payloadWt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "payloadVol": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "lengthFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "widthFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "heightFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "volumeCft": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "kmType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "gpsProvider": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "gpsDeviceNumber": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "isGpsEnabled": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "manufacYear": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "regDate": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "insuranceUpto": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"), ###
                "makerDescription": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING), ###
                "makerModel": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING), ###
            }
        )
    )   

    fleet_update_model = apigw.Model(
        scope, "FleetUpdateModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["fleetId"],
            properties={
                "fleetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "payloadWt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "payloadVol": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "lengthFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "widthFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "heightFt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "volumeCft": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "kmType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "gpsProvider": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "isGpsEnabled": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "manufacYear": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "regDate": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, format="date"),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "s3FileName": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vehicleNum": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
            }
        )
    )     

    verify_vehicle_details_model = apigw.Model(
        scope, "VerifyVehicleDetailsModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["key"],
            properties={
                "key": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="S3 key of the vehicle RC document to be verified"
                )
            }
        )
    )

    verify_gps_device_status_model = apigw.Model(
        scope, "VerifyGpsDeviceStatusModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["vehicleNum", "gpsProvider"],
            properties={
                "vehicleNum": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Vehicle registration number to verify GPS activity for"
                ),
                "actionType": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Action to define the verification method"
                ),                
                "gpsProvider": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="GPS provider name (e.g., Fleetx, Loconav, AlphaTech, etc.)",
                    enum=[
                        "wheelsEye", "alphaTech", "compassTransight", "fleetx", "jtrack",
                        "hitecpoint", "apmkingstrack", "loconav", "kttelemetic",
                        "navilap", "gati", "volty", "pidge"
                    ]
                )
            }
        )
    )    

    process_approval_model = apigw.Model(
        scope, "ProcessApprovalModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            title="ProcessApproval",
            type=apigw.JsonSchemaType.OBJECT,
            required=["status"],
            properties={
                "approvalGroupId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="ID of the approval request"
                ),
                "approvalId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="ID of the approval request"
                ),
                "status": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    enum=["approved", "rejected"],
                    description="Action taken by approver"
                ),
                "remarks": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Optional comments or justification"
                )
            }
        )
    )

    refresh_vehicle_status = apigw.Model(
        scope, "RefreshVehicleStatus",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["vehicleNum"],
            properties={
                "vehicleNum": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Vehicle registration number"
                ),
            }
        )
    )    

    preview_adhoc_model =  apigw.Model(
        scope, "PreviewAdHocModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripName","stops","effectiveFrom","effectiveTo"],
            properties={
                "tripName": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Name of the adhoc trip being previewed"
                ),
                "effectiveFrom": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="Trip start date"
                ),
                "effectiveTo": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="Trip end date"
                ),
                "estimatedKm": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Estimated total distance (optional)"
                ),
                "estimatedTime": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Estimated total travel time in minutes (optional)"
                ),
                "tollCost": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Toll cost (optional)"
                ),
                "rate": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Rate (optional)"
                ),                
                "stops": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    description="Ordered stops of the adhoc trip",
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["loc"],
                        properties={
                            "loc": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.STRING,
                                description="Location ID"
                            ),
                            "sequenceOrder": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.NUMBER,
                                description="Sequence position of the stop"
                            )
                        }
                    )
                )
            }
        )
    )
    create_adhoc_model = apigw.Model(
        scope, "CreateAdHocModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=[
                "tripName", "stops",
                "estimatedKm", "effectiveFrom", "effectiveTo"
            ],
            properties={
                "tripName": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    description="Name of the adhoc trip"
                ),
                "stops": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    description="Ordered list of stops for the route",
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["loc"],
                        properties={
                            "loc": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.STRING,
                                description="Location ID"
                            ),
                            "distancePrev": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.NUMBER,
                                description="Distance from previous stop (km)"
                            ),
                            "timePrev": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.NUMBER,
                                description="Travel time from previous stop (minutes)"
                            )
                        }
                    )
                ),
                "estimatedKm": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Total estimated distance (km)"
                ),
                "tollCost": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Total toll cost"
                ),
                "effectiveFrom": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="Start date (YYYY-MM-DD)"
                ),
                "effectiveTo": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING,
                    format="date",
                    description="End date (YYYY-MM-DD)"
                ),
                "decision": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.STRING
                ),     
                "overlappingTripIds": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.INTEGER,
                    ),
                ),
                "rate": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.NUMBER,
                    description="Rate"
                ),
                "isFr": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.BOOLEAN,
                    description="isFr"
                ),  
                "tripId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="tripId"
                ),
                "action": apigw.JsonSchema(                    
                    type=apigw.JsonSchemaType.STRING,
                    enum=["add_stops"],
                    description="action"
                )
            }
        )
    )


    return {
        "contract_create_model": contract_create_model,
        "update_contract_model": update_contract_model,
        "pre_signed_post_model": pre_signed_post_model,
        "route_create_model": route_create_model,
        "update_route_model": update_route_model,
        "calculate_estimates_model": calculate_estimates_model,
        "rate_create_model": rate_create_model,
        "update_rate_model": update_rate_model,
        "fleet_create_model": fleet_create_model,
        "fleet_update_model": fleet_update_model,
        "verify_vehicle_details_model": verify_vehicle_details_model,
        "verify_gps_device_status_model": verify_gps_device_status_model,
        "process_approval_model": process_approval_model,
        "refresh_vehicle_status": refresh_vehicle_status,
        "create_adhoc_model": create_adhoc_model,
        "preview_adhoc_model": preview_adhoc_model

    }


