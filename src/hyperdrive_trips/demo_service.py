import json
import logging
import random
from datetime import datetime
from sqlalchemy import text
from config import postgres_c, HYPERDRIVE_SCHEMA, s3_client, S3_BUCKET
from utils.http_response import to_proxy_response, error_response
from config import S3_BUCKET, S3_FOLDER

logger = logging.getLogger(__name__)

def get_initial_demo_state(trip_id, user_id):
    """Returns a fresh JSON state for a new demo trip matching the actual flow response."""
    tid = int(trip_id)
    now_str = datetime.now().strftime('%Y-%m-%d')
    
    return {
        "vendorId": None,
        "vendorName": "Demo Logistics Ltd.",
        "contractId": None,
        "contractDetails": None,
        "tripId": tid,
        "vehicleId": None,
        "driverPhNo": None,
        "breakdownVehicleId": None,
        "isActive": True,
        "isAdhoc": False,
        "tripStatus": "Created",
        "preloadS3FilePath": None,
        "postloadS3FilePath": None,
        "padlockVehImg": None,
        "proposedDistanceImg": None,
        "freightMethod": None,
        "routeId": 43323,
        "routeName": "Hyderabad Local Delivery",
        "sourceLocCode": 342,
        "sourceLocName": "Hyderabad Dry DC",
        "sourceLocLatitude": "17.3850",
        "sourceLocLongitude": "78.4867",
        "dcCity": "Hyderabad",
        "isCoLoc": False,
        "colocs": [],
        "dcName": None,
        "sinkLocCode": 342,
        "sinkLocName": "Hyderabad Dry DC",
        "sinkLocLatitude": "17.3911",
        "sinkLocLongitude": "78.5534",
        "estKm": 153.98,
        "estTime": 245.0,
        "frequency": ["Mon", "Tue", "Wed", "Thu", "Fri"],
        "tollCost": 0.0,
        "effectiveFrom": now_str,
        "padlockAssigned": False,
        "stops": [
            {
                "status": "Pending",
                "trackId": 1,
                "isActive": True,
                "latitude": "17.4399",
                "stopCode": 3230,
                "stopName": "Kaman Circle Karim Nagar",
                "longitude": "78.4983",
                "nonOpsReason": None,
                "arrivalActual": None,
                "sequenceOrder": 1,
                "departureActual": None
            },
            {
                "status": "Pending",
                "trackId": 2,
                "isActive": True,
                "latitude": "17.4126",
                "stopCode": 1964,
                "stopName": "SM Hyderabad Jyotinagar",
                "longitude": "78.4358",
                "nonOpsReason": None,
                "arrivalActual": None,
                "sequenceOrder": 2,
                "departureActual": None
            }
        ],
        "documents": [],
        "tripReference": f"DEMO-{tid:04d}",
        "tripDate": now_str,
        "progressPercentage": 0
    }

def _inject_demo_presigned_urls(state):
    """
    Dynamically generates fresh presigned URLs for all S3 keys in the state.
    Modifies the state dictionary in place.
    """
    key_mapping = {
        "preloadS3FilePath": "preloadS3DownloadUrl",
        "postloadS3FilePath": "postloadS3DownloadUrl",
        "padlockVehImg": "padlockDownloadUrl",
        "proposedDistanceImg": "proposedDistanceUrl"
    }

    def get_url(s3_key):
        if not s3_key: return ""
        try:
            return s3_client.generate_presigned_url('get_object', Params={'Bucket': S3_BUCKET, 'Key': s3_key}, ExpiresIn=3600)
        except Exception:
            return f"https://{S3_BUCKET}.s3.amazonaws.com/{s3_key}?X-Amz-Signature=expired"

    for s3_field, download_field in key_mapping.items():
        if state.get(s3_field):
            state[download_field] = get_url(state[s3_field])

    docs = state.get("documents")
    if isinstance(docs, dict):
        for key, val in docs.items():
            if isinstance(val, dict):
                sub_keys = ["ewayBills", "delChallans", "taxInvoices"]
                if any(k in val for k in sub_keys):
                    for sk in sub_keys:
                        for item in val.get(sk, []):
                            if item.get("s3Key"):
                                item["url"] = get_url(item["s3Key"])
                elif key in ["ewayBill", "taxInvoice", "deliveryChallan"] and "details" in val:
                    for detail in val["details"]:
                        if detail.get("s3Key"):
                            detail["downloadUrl"] = get_url(detail["s3Key"])
    elif isinstance(docs, list):
        for doc in docs:
            if "s3Key" in doc:
                doc["downloadUrl"] = get_url(doc["s3Key"])
    
    return state

# --- DATABASE OPERATIONS ---

def get_or_create_demo_session(trip_id, user_id):
    """Fetches existing session or initializes a new one in Aurora. trip_id is INTEGER."""
    tid = int(trip_id)
    with postgres_c.begin() as conn:
        sel = text(f"SELECT trip_state FROM {HYPERDRIVE_SCHEMA}.demo_trip_sessions WHERE user_id = :uid AND trip_id = :tid")
        row = conn.execute(sel, {"uid": user_id, "tid": tid}).mappings().first()
        
        if row:
            state = row["trip_state"]
            if isinstance(state, str):
                state = json.loads(state)
            state["tripId"] = tid
            return state
        
        new_state = get_initial_demo_state(tid, user_id)
        ins = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.demo_trip_sessions (user_id, trip_id, trip_state)
            VALUES (:uid, :tid, :state)
            ON CONFLICT (user_id, trip_id) DO UPDATE SET trip_state = :state
        """)
        conn.execute(ins, {
            "uid": user_id,
            "tid": tid,
            "state": json.dumps(new_state)
        })
        return new_state

def save_demo_session(trip_id, user_id, state):
    tid = int(trip_id)
    with postgres_c.begin() as conn:
        upsert = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.demo_trip_sessions (user_id, trip_id, trip_state, updated_at)
            VALUES (:uid, :tid, :state, NOW())
            ON CONFLICT (user_id, trip_id) 
            DO UPDATE SET trip_state = :state, updated_at = NOW()
        """)
        conn.execute(upsert, {"uid": user_id, "tid": tid, "state": json.dumps(state)})

def get_all_demo_sessions(user_id):
    """Retrieves all demo trips started by this user ordered by ID."""
    with postgres_c.begin() as conn:
        sel = text(f"SELECT trip_state FROM {HYPERDRIVE_SCHEMA}.demo_trip_sessions WHERE user_id = :uid ORDER BY trip_id ASC")
        rows = conn.execute(sel, {"uid": user_id}).mappings().all()
        trips = []
        for row in rows:
            st = row["trip_state"]
            if isinstance(st, str):
                st = json.loads(st)
            trips.append(st)
        return trips

def _get_next_demo_id():
    """Returns the next available integer ID from the demo sessions table."""
    with postgres_c.begin() as conn:
        sel = text(f"SELECT COALESCE(MAX(trip_id), 0) FROM {HYPERDRIVE_SCHEMA}.demo_trip_sessions")
        res = conn.execute(sel).scalar()
        return (res or 0) + 1

# --- MOCK API HANDLERS ---

def handle_demo_get_trips(trip_id, user_id):
    """Mocks the /v1/trips/tripsList response. Returns one or all demo trips, creating a new one if needed."""
    if int(trip_id) == 0:
        trips = get_all_demo_sessions(user_id)
        
        if not trips or trips[-1].get("tripStatus") in ["Ended", "NonOps"]:
            new_tid = _get_next_demo_id()
            new_state = get_or_create_demo_session(new_tid, user_id)
            if not trips:
                trips = [new_state]
            else:
                trips.append(new_state)
    else:
        state = get_or_create_demo_session(trip_id, user_id)
        trips = [state]
    
    formatted_trips = []
    for t in trips:
        _inject_demo_presigned_urls(t)
        stops = t.get("stops", [])
        s_count = sum(1 for s in stops if s.get("isActive") is True)
        n_count = sum(1 for s in stops if s.get("isActive") is False)
        
        trip_record = {
            **t,
            "stopsCount": s_count,
            "nonOpsCount": n_count,
            "stops": [s.get("stopCode") for s in stops]
        }
        formatted_trips.append(trip_record)
        
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": {
            "totalRecords": str(len(formatted_trips)),
            "page": "1",
            "pageSize": "10",
            "trips": formatted_trips
        }
    })

def handle_demo_get_route(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    _inject_demo_presigned_urls(state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": state
    })

def handle_demo_assign_vehicle(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    print(state , "STATE")
    state["tripStatus"] = "Assigned"
    state["vehicleId"] = payload.get("vehicleId")
    state["driverPhNo"] = payload.get("driverPhNo")
    state["vendorId"] = payload.get("vendorId")
    state["contractId"] = payload.get("contractId")
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": "Vehicle assigned (Demo Mode)", 
        "result": {
            "tripId": int(trip_id),
            "vehicleId": payload.get("vehicleId"),
            "rateId": 1001,
            "driverPhNo": payload.get("driverPhNo"),
            "tripStatus": "Assigned",
            "updatedBy": user_id
        }
    })

def handle_demo_update_status(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    new_status = payload.get("status") 
    state["tripStatus"] = new_status
    
    if new_status == "InTransit":
        source_loc = state.get("sourceLocCode")
        is_limited = source_loc in [342, 833, "342", "833"]
        is_coloc = state.get("isCoLoc", False)
        
        for stop in state.get("stops", []):
            # For non-coloc, source (sequence 1) gets pl_open = True
            if not is_coloc:
                if stop.get("sequenceOrder") == 1:
                    stop["lockOpen"] = True
                    stop["status"] = "Completed"
            else:
                # For coloc, Hub trips get pl_open = True for sequence 1 & 2
                if stop.get("sequenceOrder") in [1, 2]:
                    stop["status"] = "Completed"
                    if is_limited:
                        stop["lockOpen"] = True

    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": f"Status updated to {new_status} (Demo Mode)", 
        "result": {
            "tripId": int(trip_id),
            "tripStatus": new_status
        }
    })

def handle_demo_end_trip(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    state["tripStatus"] = "Ended"
    state["progressPercentage"] = 100
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": "Success", 
        "result": {
            "tripId": int(trip_id),
            "tripStatus": "Ended"
        }
    })

def handle_demo_update_track(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    track_id = payload.get("track_id") or payload.get("trackId")
    status = payload.get("status")
    photo_type = payload.get("photoType")
    s3_key = payload.get("s3Key")
    locked_padlock_url = None
    
    if photo_type == "lockedPadlock" and s3_key:
        try:
            locked_padlock_url = s3_client.generate_presigned_url(
                'get_object',
                Params={'Bucket': S3_BUCKET, 'Key': s3_key},
                ExpiresIn=3600
            )
        except Exception:
            locked_padlock_url = None

    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    for stop in state.get("stops", []):
        # Compare as strings to ensure matching despite type differences
        if str(stop.get("trackId")) == str(track_id):
            if status == "arrived":
                stop["status"] = "Arrived"
                stop["arrivalActual"] = now_str
            elif status == "dispatched":
                stop["status"] = "Completed"
                stop["departureActual"] = now_str
                if photo_type == "lockedPadlock":
                    stop["lockedPadlockS3DownloadUrl"] = s3_key
            break
            
    stops = state.get("stops", [])
    if stops:
        completed = sum(1 for s in stops if s["status"] == "Completed")
        # Recalculate progress: completed / total * 100
        state["progressPercentage"] = int((completed / len(stops)) * 100)
    
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": "Success", 
        "result": {
            "tripId": int(trip_id), 
            "trackId": track_id, 
            "status": status, 
            "tripImageId": None, 
            "lockedPadlockS3DownloadUrl": locked_padlock_url 
        }
    })

def handle_demo_progress_details(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    fr_methods = ["FR","PKM","MGPKM"]
    freight_method = random.choice(fr_methods)
    response_data = {
        **state,
        "vendorId": 5001,
        "contractId": 9001,
        "contractName": "Demo Annual Contract",
        "freightMethod": freight_method,
        "sourceLat": state.get("sourceLocLatitude", "17.3850"),
        "sourceLong": state.get("sourceLocLongitude", "78.4867"),
        "sinkLat": state.get("sinkLocLatitude", "17.3911"),
        "sinkLong": state.get("sinkLocLongitude", "78.5534"),
        "isCoLoc": False,
        "colocs": [],
        "actualKm": 150.5,
        "actualCost": 4500.0,
        "totTripCost": 4500.0,
        "tollCost": 0.0,
        "otherCharges": 0.0,
        "padlockId": state.get("padlockId"),
        "behindSchedule": False,
        "tripBrkdwnId": state.get("tripBrkdwnId"),
        "breakdownChildTripIds": state.get("breakdownChildTripIds"),
        "hasBreakdownChildTrip": bool(state.get("breakdownChildTripIds")),
        "displayPadlock": False
    }

    child_ids = state.get("breakdownChildTripIds")
    if child_ids and isinstance(child_ids, list) and len(child_ids) > 0:
        child_id = child_ids[0]
        child_state = get_or_create_demo_session(child_id, user_id)
        brk_stop_reached = False
        for stop in child_state.get("stops", []):
            if stop.get("locType") == "breakdown" and stop.get("arrivalActual"):
                brk_stop_reached = True
                break
        response_data["displayPadlock"] = not brk_stop_reached
    
    formatted_stops = []
    for s in state.get("stops", []):
        stop_locked_url = None
        s3_key = s.get("lockedPadlockS3DownloadUrl")
        if s3_key:
            try:
                stop_locked_url = s3_client.generate_presigned_url(
                    'get_object',
                    Params={'Bucket': S3_BUCKET, 'Key': s3_key},
                    ExpiresIn=3600
                )
            except Exception:
                stop_locked_url = None
                
        formatted_stops.append({
            "stopCode": s["stopCode"],
            "stopName": s["stopName"],
            "sequenceOrder": s["sequenceOrder"],
            "isCompleted": s["status"] == "Completed",
            "actualArrivalTime": s["arrivalActual"],
            "actualDepartureTime": s["departureActual"],
            "status": s["status"],
            "isActive": s["isActive"],
            "lockOpen": s.get("lockOpen", False),
            "lockedPadlockS3DownloadUrl": stop_locked_url,
            "trackId": s["trackId"],
            "lat": s["latitude"],
            "long": s["longitude"]
        })
    response_data["stops"] = formatted_stops
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": response_data
    })

def handle_demo_assign_padlock(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    asset_id = payload.get("assetId")
    state["padlockId"] = asset_id or 12345
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Assigned successfully (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "padlockId": state["padlockId"],
            "tripStatus": state["tripStatus"],
            "updatedAt": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    })

def handle_demo_unassign_padlock(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    state["padlockId"] = None
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": "Unassigned successfully (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "padlockId": None,
            "tripStatus": state["tripStatus"]
        }
    })

def handle_demo_open_padlock(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success (Demo Mode)",
        "result": {"tripId": int(trip_id), "padlockId": state.get("padlockId"), "plOpen": True}
    })

def handle_demo_update_padlock_status(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    status = payload.get("status", False)
    track_id = payload.get("trackId")
    
    source_loc = state.get("sourceLocCode")
    is_limited = source_loc in [342, 833, "342", "833"]

    for stop in state.get("stops", []):
        if stop.get("trackId") == track_id:
            stop["lockOpen"] = status if is_limited else False
            break
            
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "padlockId": state.get("padlockId", 0),
            "plOpen": status if is_limited else False,
            "updatedAt": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    })

def handle_demo_store_padlock_open_log(trip_id, user_id, payload):
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Log stored successfully (Demo Mode)",
        "result": {"logId": random.randint(1000, 9999)}
    })

def handle_demo_update_breakdown_vehicle(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    fleet_id = payload.get("vehicleId")
    action = payload.get("action")
    
    if action == "assign":
        state["breakdownVehicleId"] = fleet_id
        msg = "Breakdown vehicle assigned (Demo Mode)"
    else:
        state["breakdownVehicleId"] = None
        msg = "Breakdown vehicle removed (Demo Mode)"
        
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": msg,
        "result": {
            "tripId": int(trip_id),
            "vehicleId": state.get("breakdownVehicleId"),
            "tripStatus": state["tripStatus"]
        }
    })


def handle_demo_presigned_url(trip_id, user_id, payload):
    """Mocks the /v1/trips/presignedUrl response."""
    photo_type = payload.get("photo_type", "unknown")
    mock_key = f"demo/trips/2026/02/09/{photo_type}/{trip_id}_mock.jpg"
    content_type = payload.get("content_type", "image/jpeg")
    import uuid
    ymd_path = datetime.now().strftime('%Y-%m-%d')
    final_key = f"{S3_FOLDER}/trips/demo/{ymd_path}/{photo_type}/{trip_id}_{uuid.uuid4()}.jpg"

    # --- Generate presigned POST ---
    try:
        response = s3_client.generate_presigned_post(
            Bucket=S3_BUCKET,
            Key=final_key,
            Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}],
            ExpiresIn=1800, 
        )

        res = {
            "statusCode": 200,
            "msg": "Success",
            "result": response
        }
        return to_proxy_response(res)
    except Exception as exc:
        logger.exception("S3 presigned URL generation issue")
        return error_response(
            error="Failed",
            status_code=500,
            details=f"Failed to generate presigned URL: {exc}"
        )


def handle_demo_update_s3_key(trip_id, user_id, payload):
    """Mocks the /v1/updateS3Key response. Updates internal state with the mock URL."""
    state = get_or_create_demo_session(trip_id, user_id)
    photo_type = payload.get("photoType")
    s3_key = payload.get("s3Key")
    
    # Generate a real presigned URL for the mock key 
    # Even if file doesn't exist, this provides a "properly signed" URL structure for the frontend
    try:
        mock_view_url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': S3_BUCKET, 'Key': s3_key},
            ExpiresIn=3600
        )
    except Exception as e:
        logger.error(f"Error generating demo presigned URL: {e}")
        mock_view_url = f"https://{S3_BUCKET}.s3.amazonaws.com/{s3_key}?X-Amz-Signature=demo_mode"
    
    if photo_type == "preload":
        state["preloadS3FilePath"] = s3_key
        state["tripStatus"] = "R2D"
    elif photo_type == "postload":
        state["postloadS3FilePath"] = s3_key
    elif photo_type == "padlock":
        state["padlockVehImg"] = s3_key
    elif photo_type == "proposedDistance":
        state["proposedDistanceImg"] = s3_key
    elif photo_type == "lockedPadlock":
        state["lockedPadlockS3DownloadUrl"] = s3_key
    elif photo_type == "vehicle":
        state["vehicleDownloadUrl"] = s3_key
            
    save_demo_session(trip_id, user_id, state)
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "S3 Key updated (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "s3Key": s3_key,
            "photoType": photo_type,
            "presignedUrl": mock_view_url
        }
    })

def handle_demo_bulk_doc_generation(trip_id, user_id, payload):
    """Mocks the /v1/trips/docGeneration/bulk response. Sets up stop-wise documents."""
    state = get_or_create_demo_session(trip_id, user_id)
    import uuid
    
    # Initialize documents as dict if it's currently a list (empty start state)
    current_docs = state.get("documents", {})
    if isinstance(current_docs, list):
        current_docs = {}

    # Identify requested from locations
    from_locs_payload = payload.get("fromLoc")
    if not from_locs_payload:
        return error_response("fromLoc is required", 400)
        
    target_from_loc = str(from_locs_payload[0]) if isinstance(from_locs_payload, list) else str(from_locs_payload)
    
    source_code = str(state.get("sourceLocCode", "501"))
    sink_code = str(state.get("sinkLocCode", "504"))
    
    # Construct full sequence of potential delivery targets (intermediate stops + sink)
    delivery_targets = []
    for s in state.get("stops", []):
        delivery_targets.append({"stopCode": str(s["stopCode"]), "stopName": s["stopName"]})
    delivery_targets.append({
        "stopCode": sink_code,
        "stopName": state.get("sinkLocName", "Sink Store")
    })

    start_index = 0
    if target_from_loc != source_code:
        found = False
        for i, target in enumerate(delivery_targets):
            if target["stopCode"] == target_from_loc:
                start_index = i + 1
                found = True
                break
        if not found:
            start_index = 0

    response_ewbs = []
    response_dcns = []
    response_invs = []

    for target in delivery_targets[start_index:]:
        sc = target["stopCode"]
        sc_str = str(sc)
        
        doc_from_loc = int(target_from_loc)

        # Mocking documents for this stop
        ewb = {
            "url": f"https://docuverse.more.in/documents/?docId={uuid.uuid4()}&filterUniversal=true",
            "bolNo": f"20022{random.randint(10000, 99999)}",
            "status": "Success",
            "docType": "EWB",
            "fromLoc": doc_from_loc,
            "stopCode": int(sc),
            "docuverseId": str(uuid.uuid4())
        }
        dcn = {
            "url": f"https://docuverse.more.in/documents/?docId={uuid.uuid4()}&filterUniversal=true",
            "bolNo": f"20022{random.randint(10000, 99999)}",
            "status": "Success",
            "docType": "DCN",
            "fromLoc": doc_from_loc,
            "stopCode": int(sc),
            "docuverseId": str(uuid.uuid4())
        }
        
        response_ewbs.append(ewb)
        response_dcns.append(dcn)

    # Store all generated docs for this from_loc hit under one key
    current_docs[target_from_loc] = {
        "ewayBills": response_ewbs,
        "delChallans": response_dcns,
        "taxInvoices": [],
        "ewayBillsPartB": []
    }

    state["documents"] = current_docs
    save_demo_session(trip_id, user_id, state)

    bulk_result = {
        "ewayBill": {"details": response_ewbs},
        "taxInvoice": {"details": response_invs},
        "deliveryChallan": {"details": response_dcns}
    }

    return to_proxy_response({
        "statusCode": 200,
        "msg": "Bulk Generation Complete",
        "result": bulk_result,
        "metadata": {
            "sameGstin": False,
            "generatedDocuments": ["ewayBill", "taxInvoice", "deliveryChallan"]
        }
    })

def handle_demo_propose_updated_distance(trip_id, user_id, payload):
    """Mocks the /v1/trips/proposeUpdatedDistance response."""
    state = get_or_create_demo_session(trip_id, user_id)
    
    updated_km = payload.get("updatedKm", 0)
    reason = payload.get("reason", "No reason provided")
    toll_cost = payload.get("tollCost", 0)
    other_charges = payload.get("otherCharges", 0)
    
    state["manual_rev_km"] = updated_km
    state["manual_rev_km_reason"] = reason
    state["tollCost"] = toll_cost
    state["otherCharges"] = other_charges
    
    fr_method = state.get("freightMethod", "FR")
    base_cost = state.get("actualCost", 4500.0)
    
    if fr_method == "PKM":
        calculated_cost = updated_km * 30.0
    elif fr_method == "MGPKM":
        calculated_cost = updated_km * 35.0
    else:
        calculated_cost = base_cost

    actual_km_state = state.get("actualKm", 150.5)
    
    if abs(updated_km - actual_km_state) < 100:
        status = "Approved"
        state["actualKm"] = updated_km
        state["actualCost"] = calculated_cost
        state["totTripCost"] = calculated_cost + toll_cost + other_charges
    else:
        status = "Pending Approval"
        
    save_demo_session(trip_id, user_id, state)
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": {
            "tripId": int(trip_id),
            "updatedKm": updated_km,
            "msg": f"Proposed updated distance {updated_km} km for trip ID {trip_id}, status: {status}"
        }
    })

def handle_demo_mark_non_ops(trip_id, user_id, payload):
    """Mocks the /v1/trips/markNonOps response."""
    state = get_or_create_demo_session(trip_id, user_id)
    req_type = payload.get("type")
    is_active = payload.get("isActive")
    
    if req_type == "trip":
        state["isActive"] = is_active
        if not is_active:
            state["tripStatus"] = "NonOps"
        else:
            if state.get("vehicleId"):
                state["tripStatus"] = "Assigned"
            else:
                state["tripStatus"] = "Created"
    
    elif req_type == "route":
        stop_code = payload.get("stopCode")
        reason = payload.get("nonopsReason")
        for stop in state.get("stops", []):
            if str(stop.get("stopCode")) == str(stop_code):
                stop["isActive"] = is_active
                stop["nonOpsReason"] = reason if not is_active else None
                break
                
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": {
            "tripId": int(trip_id),
            "isActive": is_active,
            "type": req_type
        }
    })

def handle_demo_create_breakdown_trip(trip_id, user_id, payload):
    old_state = get_or_create_demo_session(trip_id, user_id)
    
    new_tid = _get_next_demo_id()

    old_state["tripStatus"] = "Breakdown"
    old_state["isActive"] = False
    old_state["breakdownChildTripIds"] = [new_tid]
    save_demo_session(trip_id, user_id, old_state)
    
    new_state = json.loads(json.dumps(old_state))
    
    new_state["tripId"] = new_tid
    new_state["tripBrkdwnId"] = int(trip_id)
    new_state["breakdownChildTripIds"] = None
    new_state["tripReference"] = f"BD-{old_state.get('tripReference', 'DEMO')}"
    new_state["tripStatus"] = "InTransit"
    new_state["isActive"] = True
    
    new_vehicle_id = payload.get("vehicleId") or payload.get("vehicle_id")
    new_vehicle_number = payload.get("newVehicleNumber") or payload.get("new_vehicle_number")
    new_state["vehicleId"] = new_vehicle_id or 99999
    if new_vehicle_number:
        new_state["vehicleNumber"] = new_vehicle_number
    
    new_state["breakdownVehicleId"] = None
    
    old_stops = old_state.get("stops", [])
    remaining_stops = [s for s in old_stops if s.get("status") != "Completed"]
    
    is_limited = old_state.get("sourceLocCode") in [342, 833, "342", "833"]

    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    breakdown_marker = {
        "status": "Completed", 
        "trackId": 0,
        "isActive": True,
        "latitude": "17.4" + str(random.randint(10, 99)),
        "longitude": "78.4" + str(random.randint(10, 99)),
        "stopCode": None,
        "stopName": "Breakdown Location",
        "nonOpsReason": None,
        "arrivalActual": None,
        "sequenceOrder": 0,
        "departureActual": None,
        "locType": "breakdown",
        "lockOpen": is_limited
    }
    
    new_tracks = [breakdown_marker] + remaining_stops
    
    for i, t in enumerate(new_tracks, start=1):
        t["trackId"] = i
        t["sequenceOrder"] = i
        
    new_state["stops"] = new_tracks
    
    completed = sum(1 for s in new_tracks if s.get("status") == "Completed")
    new_state["progressPercentage"] = int((completed / len(new_tracks)) * 100) if new_tracks else 0
    
    save_demo_session(new_tid, user_id, new_state)
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Updated successfully",
        "result": {
            "tripId": new_tid,
            "oldTripId": int(trip_id)
        }
    })

def handle_demo_add_stops(trip_id, user_id, payload):
    """Mocks the /v1/trips/addStops response. Updates trip sequence and costs."""
    state = get_or_create_demo_session(trip_id, user_id)
    
    estimated_km = payload.get("estimatedKm") or payload.get("estimated_km")
    toll_payload = payload.get("tollCost") or payload.get("toll_cost")
    raw_stops = payload.get("stops") or []
    
    if len(raw_stops) < 2:
        return to_proxy_response({"statusCode": 400, "msg": "At least two stops are required"})

    last_val = None
    for s in raw_stops:
        current_val = int(s.get("loc") or s.get("stopCode")) if isinstance(s, dict) else int(s)
        if last_val is not None and current_val == last_val:
            return error_response(
                error=f"Consecutive stops cannot be the same (Stop {current_val}).",
                status_code=400,
                details=f"Consecutive stops cannot be the same (Stop {current_val})."
            )

        last_val = current_val

    if estimated_km is not None:
        state["estKm"] = float(estimated_km)
        fr_method = state.get("freightMethod", "FR")
        if fr_method == "PKM":
            state["actualCost"] = float(estimated_km) * 30.0
        elif fr_method == "MGPKM":
            state["actualCost"] = float(estimated_km) * 35.0
            
    if toll_payload is not None:
        state["tollCost"] = float(toll_payload)
    
    if "actualCost" in state:
        state["totTripCost"] = state["actualCost"] + state.get("tollCost", 0)

    source_loc = raw_stops[0]
    sink_loc = raw_stops[-1]
    intermediate_stops = raw_stops[1:-1]
    
    def get_sc(s):
        if isinstance(s, dict): return int(s.get("loc") or s.get("stopCode"))
        return int(s)

    all_stop_codes = list(set([get_sc(s) for s in raw_stops]))
    loc_meta = {}
    with postgres_c.begin() as conn:
        q = text("SELECT loc, loc_name, latitude, longitude FROM master.loc WHERE loc = ANY(:locs)")
        rows = conn.execute(q, {"locs": all_stop_codes}).mappings().fetchall()
        for r in rows:
            loc_meta[int(r["loc"])] = r

    src_sc = get_sc(source_loc)
    snk_sc = get_sc(sink_loc)
    state["sourceLocCode"] = src_sc
    state["sinkLocCode"] = snk_sc
    
    if src_sc in loc_meta:
        m = loc_meta[src_sc]
        state["sourceLocName"] = m["loc_name"]
        state["sourceLocLatitude"] = str(m["latitude"])
        state["sourceLocLongitude"] = str(m["longitude"])
        
    if snk_sc in loc_meta:
        m = loc_meta[snk_sc]
        state["sinkLocName"] = m["loc_name"]
        state["sinkLocLatitude"] = str(m["latitude"])
        state["sinkLocLongitude"] = str(m["longitude"])
    
    new_stops = []
    for i, s in enumerate(intermediate_stops):
        sc = get_sc(s)
        sequence = i + 1
        m = loc_meta.get(sc, {})
        new_stops.append({
            "status": "Pending",
            "trackId": sequence,
            "isActive": True,
            "latitude": str(m.get("latitude", "17.4")),
            "longitude": str(m.get("longitude", "78.4")),
            "stopCode": sc,
            "stopName": m.get("loc_name", f"{sc}"),
            "nonOpsReason": None,
            "arrivalActual": None,
            "sequenceOrder": sequence,
            "departureActual": None
        })
    
    state["stops"] = new_stops
    state["progressPercentage"] = 0
    
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Trip stops updated successfully.",
        "result": {"tripId": int(trip_id), "status": "updated"}
    })

def handle_demo_delete_trip_image(trip_id, user_id, payload):
    """Mocks the /v1/trips/deleteTripImage response."""
    state = get_or_create_demo_session(trip_id, user_id)
    photo_type = payload.get("photoType")
    
    if not photo_type:
        return error_response(
            error="Failed",
            status_code=400,
            details="Missing required parameter: photoType"
        )
        
    s3_path = None
    
    if photo_type == "preload":
        s3_path = state.get("preloadS3FilePath")
        state["preloadS3FilePath"] = None
    elif photo_type == "postload":
        s3_path = state.get("postloadS3FilePath")
        state["postloadS3FilePath"] = None
    elif photo_type == "padlock":
        s3_path = state.get("padlockVehImg")
        state["padlockVehImg"] = None
    elif photo_type == "proposedDistance":
        s3_path = state.get("proposedDistanceImg")
        state["proposedDistanceImg"] = None
    elif photo_type == "lockedPadlock":
        s3_path = state.get("lockedPadlockS3DownloadUrl")
        state["lockedPadlockS3DownloadUrl"] = None
        # Also check in stops
        for stop in state.get("stops", []):
            if stop.get("lockedPadlockS3DownloadUrl"):
                s3_path = stop["lockedPadlockS3DownloadUrl"]
                stop["lockedPadlockS3DownloadUrl"] = None
                stop["lockOpen"] = False
    elif photo_type == "vehicle":
        s3_path = state.get("vehicleDownloadUrl")
        state["vehicleDownloadUrl"] = None

    if not s3_path:
        return error_response(
            error="Failed",
            status_code=404,
            details=f"No {photo_type} image found for trip {trip_id} (Demo Mode)."
        )

    save_demo_session(trip_id, user_id, state)
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "photoType": photo_type,
            "deletedS3Path": s3_path,
            "message": f"{photo_type} image successfully deleted"
        }
    })
