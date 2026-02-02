import json
import logging
from datetime import datetime
from sqlalchemy import text
from config import postgres_c, HYPERDRIVE_SCHEMA
from utils.http_response import to_proxy_response, error_response

logger = logging.getLogger(__name__)

def get_initial_demo_state(trip_id, user_id):
    """Returns a fresh JSON state for a new demo trip."""
    tid = int(trip_id)
    return {
        "tripId": tid,
        "tripReference": f"DEMO-{tid:04d}",
        "tripDate": datetime.now().strftime('%Y-%m-%d'),
        "tripStatus": "Created",
        "routeName": "Hyderabad Local Delivery",
        "sourceLocCode": 501,
        "sourceLocName": "Hyderabad DC",
        "sinkLocCode": 504,
        "sinkLocName": "Uppal Store",
        "vehicleId": None,
        "driverPhNo": None,
        "vendorName": "Demo Logistics Ltd.",
        "progressPercentage": 0,
        "stops": [
            {
                "track_id": 1,
                "stop_code": 501,
                "stop_name": "Store 1",
                "sequence_order": 1,
                "status": "Pending",
                "is_active": True,
                "latitude": "17.3850",
                "longitude": "78.4867",
                "arrival_actual": None,
                "departure_actual": None
            },
            {
                "track_id": 2,
                "stop_code": 502,
                "stop_name": "Store 2",
                "sequence_order": 2,
                "status": "Pending",
                "is_active": True,
                "latitude": "17.4399",
                "longitude": "78.4983",
                "arrival_actual": None,
                "departure_actual": None
            },
            {
                "track_id": 3,
                "stop_code": 503,
                "stop_name": "Store 3",
                "sequence_order": 3,
                "status": "Pending",
                "is_active": True,
                "latitude": "17.4126",
                "longitude": "78.4358",
                "arrival_actual": None,
                "departure_actual": None
            },
            {
                "track_id": 4,
                "stop_code": 504,
                "stop_name": "Store 4",
                "sequence_order": 4,
                "status": "Pending",
                "is_active": True,
                "latitude": "17.3911",
                "longitude": "78.5534",
                "arrival_actual": None,
                "departure_actual": None
            }
        ],
        "documents": {
            "502": {"eway_bills": [], "tax_invoices": [], "del_challans": []},
            "503": {"eway_bills": [], "tax_invoices": [], "del_challans": []},
            "504": {"eway_bills": [], "tax_invoices": [], "del_challans": []}
        }
    }

# --- DATABASE OPERATIONS ---

def get_or_create_demo_session(trip_id, user_id):
    """Fetches existing session or initializes a new one in Aurora. trip_id is INTEGER."""
    tid = int(trip_id)
    with postgres_c.begin() as conn:
        sel = text(f"SELECT trip_state FROM {HYPERDRIVE_SCHEMA}.demo_trip_sessions WHERE user_id = :uid AND trip_id = :tid")
        row = conn.execute(sel, {"uid": user_id, "tid": str(tid)}).mappings().first()
        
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
        upd = text(f"UPDATE {HYPERDRIVE_SCHEMA}.demo_trip_sessions SET trip_state = :state WHERE user_id = :uid AND trip_id = :tid")
        conn.execute(upd, {"uid": user_id, "tid": tid, "state": json.dumps(state)})

def get_all_demo_sessions(user_id):
    """Retrieves all demo trips started by this user."""
    with postgres_c.begin() as conn:
        sel = text(f"SELECT trip_state FROM {HYPERDRIVE_SCHEMA}.demo_trip_sessions WHERE user_id = :uid")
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
        max_id = conn.execute(sel).scalar()
        return (max_id or 0) + 1

# --- MOCK API HANDLERS ---

def handle_demo_get_trips(trip_id, user_id):
    """Mocks the /v1/trips/tripsList response. Returns one or all demo trips."""
    if int(trip_id) == 0:
        trips = get_all_demo_sessions(user_id)
        if not trips:
            trips = [get_or_create_demo_session(1, user_id)]
    else:
        state = get_or_create_demo_session(trip_id, user_id)
        trips = [state]
        
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": {
            "totalRecords": str(len(trips)),
            "page": "1",
            "pageSize": "10",
            "trips": trips
        }
    })

def handle_demo_get_route(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success",
        "result": state
    })

def handle_demo_assign_vehicle(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    state["tripStatus"] = "Assigned"
    state["vehicleId"] = payload.get("vehicleId")
    state["driverPhNo"] = payload.get("driverPhNo")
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
    track_id = payload.get("track_id")
    status = payload.get("status")
    
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    for stop in state.get("stops", []):
        if stop.get("track_id") == track_id:
            if status == "arrived":
                stop["status"] = "Arrived"
                stop["arrivalActual"] = now_str
            elif status == "dispatched":
                stop["status"] = "Completed"
                stop["departureActual"] = now_str
            break
            
    completed = sum(1 for s in state["stops"] if s["status"] == "Completed")
    state["progressPercentage"] = int((completed / (len(state["stops"]) + 1)) * 100)
    
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200, 
        "msg": "Success", 
        "result": {
            "tripId": int(trip_id), 
            "trackId": track_id, 
            "status": status, 
            "tripImageId": None, 
            "lockedPadlockS3DownloadUrl": None 
        }
    })

def handle_demo_progress_details(trip_id, user_id):
    state = get_or_create_demo_session(trip_id, user_id)
    
    response_data = {
        **state,
        "vendorId": 5001,
        "contractId": 9001,
        "contractName": "Demo Annual Contract",
        "freightMethod": "FR",
        "sourceLat": "17.3850",
        "sourceLong": "78.4867",
        "sinkLat": "17.3911",
        "sinkLong": "78.5534",
        "isCoLoc": False,
        "colocs": [],
        "actualKm": 150.5,
        "actualCost": 4500.0,
        "totTripCost": 4500.0,
        "tollCost": 0.0,
        "otherCharges": 0.0,
        "padlockId": state.get("padlockId"),
        "behindSchedule": False
    }
    
    formatted_stops = []
    for s in state.get("stops", []):
        formatted_stops.append({
            "stopCode": s["stop_code"],
            "stopName": s["stop_name"],
            "sequenceOrder": s["sequence_order"],
            "isCompleted": s["status"] == "Completed",
            "actualArrivalTime": s["arrival_actual"],
            "actualDepartureTime": s["departure_actual"],
            "status": s["status"],
            "isActive": s["is_active"],
            "lockOpen": s.get("lock_open", False),
            "trackId": s["track_id"],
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
    
    for stop in state.get("stops", []):
        if stop.get("track_id") == track_id:
            stop["lock_open"] = status
            break
            
    save_demo_session(trip_id, user_id, state)
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Success (Demo Mode)",
        "result": {
            "tripId": int(trip_id),
            "padlockId": state.get("padlockId", 0),
            "plOpen": status,
            "updatedAt": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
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

def handle_demo_create_breakdown_trip(trip_id, user_id, payload):
    state = get_or_create_demo_session(trip_id, user_id)
    state["tripStatus"] = "Breakdown"
    
    new_trip_id = _get_next_demo_id()
    new_state = get_initial_demo_state(new_trip_id, user_id)
    new_state["tripReference"] = f"BRK-{state['tripReference']}"
    new_state["vehicleId"] = payload.get("vehicleId") or 999
    new_state["tripStatus"] = "Assigned"
    
    save_demo_session(trip_id, user_id, state)
    save_demo_session(new_trip_id, user_id, new_state)
    
    return to_proxy_response({
        "statusCode": 200,
        "msg": "Breakdown trip created (Demo Mode)",
        "result": {
            "originalTripId": int(trip_id),
            "newTripId": new_trip_id,
            "status": "Success"
        }
    })
