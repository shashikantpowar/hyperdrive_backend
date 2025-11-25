import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
import math
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip
from math import radians, sin, cos, sqrt, atan2


class BreakdownProcess():
    
    def __init__(self, session, user_id, allowed_locations=None):
        self.session = session
        self.user_id = user_id
        self.allowed_locations = allowed_locations or []
    
    def _get_trip(self, trip_id):
        q = text(f"""
            SELECT trip_id, vehicle_id, breakdown_vehicle_id, t.is_active, ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) as routes, trip_status
            FROM {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN hyperdrive_dev.store_sequence_mast ssm on ssm.route_id = t.route_id
            WHERE trip_id = :t
            GROUP BY 1,2,3,4
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"t": trip_id}).mappings().fetchone()

    
    def _get_contract(self, contract_id):
        q = text(f"""
            SELECT contract_name, freight_method
            FROM {HYPERDRIVE_SCHEMA}.contract 
            WHERE contract_id = :c and is_active = True and approval_status = 'approved'
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"c": contract_id}).mappings().fetchone()    

    def _get_fleet(self, fleet_id):
        q = text(f"""
            SELECT fleet_id, vehicle_num, is_active
            FROM {HYPERDRIVE_SCHEMA}.fleet_mast
            WHERE fleet_id = :f
        """)
        return self.session.execute(q, {"f": fleet_id}).mappings().fetchone()

    def assign(self, fleet_id, trip_id, contract_id):
        
        trip = self._get_trip(trip_id)
        print("🐍 File: breakdown/service.py | Line: 41 | assign ~ trip",trip.get("routes")[0])
        if not trip:
            raise Exception("Trip does not exist.")
        if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
            raise Exception("Permission denied for assigning breakdown vehicle")
        
        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot assign breakdown vehicle.")
        
        # if trip.get("vehicle_id") is None:
        #     raise Exception("Primary vehicle not yet assigned.")
       
        if trip.get("status").upper() not in ["CREATED", "ASSIGNED"]:
            raise Exception(f"""Cannot process breakdown now. Trip status - {trip.get("status")}""")

        if trip.get("breakdown_vehicle_id") is not None:
            raise Exception("Breakdown vehicle already assigned for this trip.")
        if trip.get("vehicle_id") == fleet_id:
            raise Exception("Already selected as primary vehicle")

        fleet = self._get_fleet(fleet_id)
        if not fleet:
            raise Exception("Breakdown vehicle does not exist.")
        if not fleet.is_active:
            raise Exception("Breakdown vehicle is inactive.")
        
        contract = self._get_contract(contract_id)
        if not contract:
            raise Exception("Contract does not exist.")        
        if contract.get("freight_method").upper() != "MGPKM":
            raise Exception(f"""Contract - {contract.get("contract_name")} does not allow breakdown.""")        

        update_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip 
            SET breakdown_vehicle_id = :f,
            updated_by = :u, updated_at = NOW()            
            WHERE trip_id = :t AND is_active = TRUE
            RETURNING trip_id, vehicle_id, breakdown_vehicle_id, updated_at::varchar;
        """)
        row = self.session.execute(update_q,{"f": fleet_id, "t": trip_id,"u": str(self.user_id)}).mappings().fetchone()
        self.session.commit()
        return dict(row) if row else None

    def remove(self, trip_id, contract_id):

        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
            raise Exception("Permission denied for removing breakdown vehicle")        
        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot remove breakdown vehicle.")
        if trip.get("status").upper() not in ["CREATED", "ASSIGNED"]:
            raise Exception(f"""Cannot process removal of breakdown now. Trip status - {trip.get("status")}""")        
        if trip.get("breakdown_vehicle_id") is None:
            raise Exception("No breakdown vehicle assigned to this trip.")

        contract = self._get_contract(contract_id)
        if not contract:
            raise Exception("Contract does not exist.")        
        if contract.get("freight_method").upper() != "MGPKM":
            raise Exception(f"""Contract - {contract.get("contract_name")} does not allow breakdown removal""")        

        update_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip
            SET breakdown_vehicle_id = NULL,
            updated_by = :u, updated_at = NOW()      
            WHERE trip_id = :t AND is_active = TRUE
        """)
        self.session.execute(update_q,{"t": trip_id, "u": str(self.user_id)})
        self.session.commit()
        return {"trip_id": trip_id,"removed": True,"previous_breakdown_vehicle": trip.get("breakdown_vehicle_id")}

    

class PadlockProcess():
    
    def __init__(self, session, user_id):
        self.session = session
        self.user_id = user_id
    
    def _get_trip(self, trip_id):
        q = text(f"""
            SELECT trip_id, fleet_id, padlock_id, status, is_active, loc
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE trip_id = :t
        """)
        return self.session.execute(q, {"t": trip_id}).fetchone()

    def _get_padlock(self, asset_id):
        q = text(f"""
            SELECT id, asset_id, device_id
            FROM {HYPERDRIVE_SCHEMA}.padlock_mast
            WHERE padlock_id = :a AND is_active = TRUE
        """)
        return self.session.execute(q, {"a": asset_id}).fetchone() 

    def _get_padlock_assigned_trip(self, padlock_id):
        q = text(f"""
            SELECT trip_id, trip_reference
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE padlock_id = :pid AND is_active = TRUE
            LIMIT 1
        """)
        return self.session.execute(q, {"pid": padlock_id}).fetchone()

    def assign(self, trip_id, asset_id):
        
        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if not trip.is_active:
            raise Exception("Trip is inactive; cannot assign breakdown vehicle.")
    
        padlock_id = self._get_padlock(asset_id)
        if not padlock_id:
            raise Exception("Asset Id Invalid")
        is_padlock_already_assigned = self._get_padlock_assigned(padlock_id)
        if is_padlock_already_assigned:
            raise Exception(f"Lock already assigned to the active trip - {is_padlock_already_assigned.trip_reference}")
        
        update_q = f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip 
            SET padlock_id = :f,
            updated_by = :u, updated_at = NOW()            
            WHERE trip_id = :t AND is_active = TRUE
            RETURNING trip_id, padlock_id, status, updated_at;
        """
        row = self.session.execute(update_q,{"f": padlock_id.id, "t": trip_id,"u": str(self.user_id)}).fetchone()
        self.session.commit()
        return dict(row) if row else None

    def _get_store_latlng(self, store_id):
        q = text(f"""
            SELECT latitude, longitude
            FROM master_dev.loc
            WHERE loc = :l
        """)
        return self.session.execute(q, {"l": store_id}).fetchone()

    @staticmethod
    def haversine(lat1, lon1, lat2, lon2):
        R = 6371
        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)

        a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1 - a))
        return R * c


    def open(self, payload):
        asset_id = payload.get("asset_id")
        trip_id = payload.get("trip_id")
        lat = float(payload.get("lat"))
        lng = float(payload.get("lng"))
        store_id = payload.get("loc")

        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if not trip.is_active:
            raise Exception("Trip is inactive; cannot assign breakdown vehicle.")
            
        padlock = self._get_padlock(asset_id)
        if not padlock:
            raise Exception("Invalid padlock asset ID.")
        
        assigned = self._get_padlock_assigned_trip(padlock.id)
        if not assigned:
            raise Exception("Padlock is not assigned to any active trip.")
        if assigned.trip_id != trip_id:
            raise Exception(f"Padlock is attached to another trip: {assigned.trip_reference}")

        store = self._get_store_latlng(store_id)
        if not store:
            raise Exception("Invalid store/location.")
                
        distance_m = self.haversine(lat, lng, store.latitude, store.longitude) * 1000

        if distance_m > 5000:
            raise Exception(f"Location too far: {int(distance_m)}m")
        result = {
            "tripId": trip_id,
            "padlockId": padlock.id,
            "allowed": True
        }
        return success_response(msg="Success", result=result)


