from aws_cdk import (
    aws_apigateway as apigw
)
from constructs import Construct

def trips_api_models(scope: Construct, rest_api: apigw.RestApi) -> dict:
    """
    Defines and returns all API Gateway request models for the trips microservice.
    """
    
    presigned_url_model = apigw.Model(
        scope, "PresignedUrlModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["trip_id", "photo_type", "content_type"],
            properties={
                "trip_id": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "photo_type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["preload", "postload", "padlock", "proposedDistance", "lockedPadlock", "vehicle", "sourceSeal", "stopSeal"]),
                "content_type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    mark_non_ops_model = apigw.Model(
        scope, "MarkNonOpsModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "isActive", "type"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "sequenceOrder": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "stopCode": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "nonopsReason": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "nonopsDetails": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "isActive": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "type": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["trip", "route"])
            }
        )
    )

    assign_vehicle_model = apigw.Model(
        scope, "AssignVehicleModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "vehicleId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "contractId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "driverPhNo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    propose_updated_distance_model = apigw.Model(
        scope, "ProposeUpdatedDistanceModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "updatedKm", "reason"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "updatedKm": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "reason": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "tollCost": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "otherCharges": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)
            }
        )
    )

    update_trip_track_model = apigw.Model(
        scope, "UpdateTripTrackModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "trackId", "status"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "storeId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "status": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["dispatched", "arrived"]),
                "trackId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "photoType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["preload", "postload", "padlock", "proposedDistance", "lockedPadlock", "vehicle", "sourceSeal", "stopSeal"]),
                "s3Key": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)                
            }
        )
    )
    
    update_trip_status_model = apigw.Model(
        scope, "UpdateTripStatusModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "status"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "status": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["Created", "InTransit", "Assigned", "Ended", "NonOps", "R2D"])
            }
        )
    )

    end_trip_model = apigw.Model(
        scope, "EndTripModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "delayReason": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    update_trip_breakdown_vehicle_model = apigw.Model(
        scope, "updateTripBreakdownVehicle",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "vehicleId", "contractId", "action"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "action": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["assign", "remove"])
            }
        )
    )
    
    update_sequence_model = apigw.Model(
        scope, "UpdateSequenceModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "stopUpdates"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "stopUpdates": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    min_items=1,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["stopCode", "currentSequence", "newSequence"],
                        properties={
                            "stopCode": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                            "currentSequence": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                            "newSequence": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)
                        }
                    )
                )
            }
        )
    )
    
    assign_padlock_model = apigw.Model(
        scope, "assignPadlockModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["assetId", "tripId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "assetId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
            }
        )
    )

    unassign_padlock_model = apigw.Model(
        scope, "unassignPadlockModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER)
            }
        )
    )

    open_padlock_model = apigw.Model(
        scope, "openPadlockModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId"],
            properties={
                "loc": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "lat": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "lng": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "trackId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER)
            }
        )
    )

    update_padlock_status_model = apigw.Model(
        scope, "updatePadlockStatusModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId"],
            properties={
                "loc": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "trackId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "sdkResponse": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "status": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "batteryPercentage": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "lat": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "lng": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )
    
    trip_status_webhook_model = apigw.Model(
        scope, "TripStatusWebhookModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "newStatus"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "newStatus": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "source": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING), 
                "fromLoc": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)
            }
        )
    )

    create_brkdown_trip_model = apigw.Model(
        scope, "createBrkdownTrip",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId","coveredKms"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "coveredKms": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "newVehicleNumber": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )
    
    doc_gen_model = apigw.Model(
        scope, "docGenModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "documentType"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "fromLoc": apigw.JsonSchema(type=apigw.JsonSchemaType.ARRAY, items=apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)),
                "documentType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["deliveryChallan", "ewayBill", "taxInvoice", "all"]),
                "mode": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )
    
    doc_gen_status_webhook_model = apigw.Model(
        scope, "DocGenStatusWebhookModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "bolNo", "documentType"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "bolNo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "documentType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING, enum=["deliveryChallan", "ewayBill", "taxInvoice"]),
                "irnNo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "ewayBillNo": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "ewayBillPath": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "ewayBillDate": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "deliveryChallanPath": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "taxInvoicePath": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "ewayBillStatus": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "dcStatus": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "taxInvoiceStatus": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    add_stops_model = apigw.Model(
        scope, "AddStopsModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=[
                "tripId", "stops","estimatedKm"
            ],
            properties={
                "tripId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER,
                    description="tripId"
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
            }
        )
    )
    
    add_market_vehicle_model = apigw.Model(
        scope, "addMarketVehicleModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "vehicleNum", "vendorId"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleNum": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "vendorId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "vehicleType": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "payloadWt": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "volumeCft": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER)
            }
        )
    )

    store_padlock_open_log_model = apigw.Model(
        scope, "storePadlockOpenLogModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "sdkResponse", "status"],
            properties={
                "tripId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "trackId": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "loc": apigw.JsonSchema(type=apigw.JsonSchemaType.INTEGER),
                "sdkResponse": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "status": apigw.JsonSchema(type=apigw.JsonSchemaType.BOOLEAN),
                "batteryPercentage": apigw.JsonSchema(type=apigw.JsonSchemaType.NUMBER),
                "lat": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING),
                "lng": apigw.JsonSchema(type=apigw.JsonSchemaType.STRING)
            }
        )
    )

    veh_loading_model = apigw.Model(
        scope,
        "vehLoadingModel",
        rest_api=rest_api,
        content_type="application/json",
        schema=apigw.JsonSchema(
            type=apigw.JsonSchemaType.OBJECT,
            required=["tripId", "loc", "store", "details"],
            properties={
                "tripId": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "loc": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "store": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.INTEGER
                ),
                "details": apigw.JsonSchema(
                    type=apigw.JsonSchemaType.ARRAY,
                    items=apigw.JsonSchema(
                        type=apigw.JsonSchemaType.OBJECT,
                        required=["lpn", "qty"],
                        properties={
                            "lpn": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.STRING
                            ),
                            "qty": apigw.JsonSchema(
                                type=apigw.JsonSchemaType.INTEGER
                            )
                        }
                    )
                )
            }
        )
    )

    
    return {
        "presigned_url": presigned_url_model,
        "mark_non_ops": mark_non_ops_model,
        "assign_vehicle": assign_vehicle_model,
        "propose_updated_distance": propose_updated_distance_model,
        "update_trip_track": update_trip_track_model,
        "update_trip_status": update_trip_status_model,
        "end_trip": end_trip_model,
        "update_trip_breakdown_vehicle_model": update_trip_breakdown_vehicle_model,
        "update_sequence": update_sequence_model,
        "assign_padlock_model": assign_padlock_model,
        "open_padlock_model": open_padlock_model,
        "update_padlock_status_model": update_padlock_status_model,
        "trip_status_webhook": trip_status_webhook_model,
        "create_brkdown_trip_model": create_brkdown_trip_model,
        "doc_gen_model": doc_gen_model,
        "doc_gen_status_webhook_model": doc_gen_status_webhook_model,
        "unassign_padlock_model": unassign_padlock_model,
        "add_stops": add_stops_model,
        "store_padlock_open_log_model": store_padlock_open_log_model,
        "add_market_vehicle": add_market_vehicle_model,
        "veh_loading_model": veh_loading_model
    }