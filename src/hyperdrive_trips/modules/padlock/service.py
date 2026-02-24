
import boto3
import json 
from datetime import datetime, timezone, timedelta
import pandas as pd
from sqlalchemy import text
import logging
from config import *
from utils.funcs import *
from utils.http_response import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip
from math import radians, sin, cos, sqrt, atan2



class PadlockProcess():
    
    def __init__(self, session, user_id, allowed_locations):
        self.session = session
        self.user_id = user_id
        self.allowed_locations = allowed_locations
    
    def _get_trip(self, trip_id):
        q = text(f"""
            SELECT trip_id, vehicle_id, breakdown_vehicle_id, 
                 t.is_active, trip_status, pm.device_id, t.padlock_id, pm.device_id, t.trip_status,
                 ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) as routes
            FROM {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm on ssm.route_id = t.route_id
            LEFT JOIN {HYPERDRIVE_SCHEMA}.padlock_mast pm on pm.id = t.padlock_id
            WHERE trip_id = :t
            GROUP BY 1,2,3,4,5,6,7,8, 9
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"t": trip_id}).mappings().fetchone()

    def _get_trip_track_details(self, trip_id=None, track_id=None, store_id=None):
        if track_id:
            q = text(f"""
                SELECT latitude, longitude, loc_type, status
                FROM {HYPERDRIVE_SCHEMA}.trip_track t
                WHERE track_id = :t
            """)
            print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
            return self.session.execute(q, {"t": track_id}).mappings().fetchone()
        
        if trip_id and store_id:
            q = text(f"""
                SELECT latitude, longitude, loc_type, status, sequence_order, loc
                FROM {HYPERDRIVE_SCHEMA}.trip_track t
                WHERE trip_id = :t AND loc = :l and loc_type = 'sink'
                ORDER BY sequence_order
            """)
            return self.session.execute(q, {"t": trip_id, "l": store_id}).mappings().fetchone()
        return None

    def _get_padlock(self, asset_id):
        q = text(f"""
            SELECT id, asset_id, device_id, battery_perc, updated_at
            FROM {HYPERDRIVE_SCHEMA}.padlock_mast
            WHERE asset_id = :a AND is_active = TRUE
        """)
        return self.session.execute(q, {"a": str(asset_id)}).mappings().fetchone() 

    def _get_padlock_assigned_trip(self, padlock_id):
        q = text(f"""
            SELECT trip_id, trip_reference
            FROM {HYPERDRIVE_SCHEMA}.trip
            WHERE padlock_id = :pid AND is_active = TRUE and trip_status != 'Ended'
            LIMIT 1
        """)
        return self.session.execute(q, {"pid": padlock_id}).mappings().fetchone()

    def assign(self, trip_id, asset_id):
        
        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if self.allowed_locations:
            if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
                raise Exception("You do not have enough permissions to assign the padlock for this trip.")

        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot assign padlock")
    
        padlock_record = self._get_padlock(asset_id)
        if not padlock_record:
            raise Exception("Asset Id Invalid")

        is_padlock_already_assigned = self._get_padlock_assigned_trip(padlock_record.get("id"))
        if is_padlock_already_assigned:
            raise Exception(f"""Lock already assigned to the active trip - {is_padlock_already_assigned.get('trip_reference')}""")

        # Battery check: Block assignment if battery < 18% and updated within last 48 hours
        battery = padlock_record.get("battery_perc")
        updated_at = padlock_record.get("updated_at")
        if battery is not None and updated_at:
            current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
            if isinstance(updated_at, str):
                updated_at = datetime.fromisoformat(updated_at)
            last_updated_date = updated_at.date()
            days_diff = (current_date - last_updated_date).days
            if days_diff <= 1:
                if battery < 18:
                    raise Exception(f"Low battery ({battery}%). Please charge the device before assigning.")
            elif days_diff <= 10:
                if battery < 25:
                    raise Exception(f"Low battery ({battery}%). Please charge the device before assigning.")

        
        update_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip 
            SET padlock_id = :f,
            updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
            WHERE trip_id = :t AND is_active = TRUE
            RETURNING trip_id, padlock_id, trip_status, updated_at::varchar;
        """)
        row = self.session.execute(update_q,{"f": padlock_record.get("id"), "t": trip_id,"u": str(self.user_id)}).mappings().fetchone()
        self.session.commit()
        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
        return result    


    def unassign(self, trip_id, asset_id):
        
        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if self.allowed_locations:
            if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
                raise Exception("You do not have enough permissions to un assign the padlock for this trip.")

        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot assign padlock")
    
        # padlock_record = self._get_padlock(asset_id)
        # if not padlock_record:
        #     raise Exception("Asset Id Invalid")
        if trip.get("padlock_id") is None:
            raise Exception("Lock is not assigned to this trip")

        is_padlock_already_assigned = self._get_padlock_assigned_trip(trip.get("padlock_id"))
        if is_padlock_already_assigned.trip_id != trip_id:
            raise Exception("Lock is not assigned to this trip")

        update_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip 
            SET padlock_id = NULL,
            updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
            WHERE trip_id = :t AND is_active = TRUE
            RETURNING trip_id, padlock_id, trip_status, updated_at::varchar;
        """)
        row = self.session.execute(update_q,{"t": trip_id,"u": str(self.user_id)}).mappings().fetchone()
        self.session.commit()
        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
        return result    


    def _get_store_latlng(self, store_id):
        q = text(f"""
            SELECT latitude, longitude
            FROM master.loc
            WHERE loc = :l
        """)
        row = self.session.execute(q, {"l": store_id}).mappings().fetchone()
        if not row:
            return None        
        lat = float(row["latitude"]) if row["latitude"] is not None else None
        lng = float(row["longitude"]) if row["longitude"] is not None else None
                
        return {"latitude": lat, "longitude": lng}

    @staticmethod
    def haversine(lat1, lon1, lat2, lon2):

        R = 6371
        dlat = radians(lat2 - lat1)
        dlon = radians(lon2 - lon1)

        a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1 - a))
        return R * c


    def open(self, payload):
        trip_id = payload.get("trip_id")
        lat = float(payload.get("lat"))
        lng = float(payload.get("lng"))
        store_id = payload.get("loc")
        track_id = payload.get("track_id")
        loc_type = "stop"
        trip = self._get_trip(trip_id)
        is_sink = False
        if trip.get("trip_status").lower() == "breakdown":
            row = {"trip_id": trip_id, "padlock_id": trip.get("device_id"), "pl_open": True}
            result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
            return result
        if store_id:
            if self.allowed_locations and str(store_id) not in self.allowed_locations:
                raise Exception("You do not have enough permissions to open the padlock for this store.")
            store = self._get_store_latlng(store_id)
            if not store:
                raise Exception("Invalid store/location.")
            trip_track_details = self._get_trip_track_details(trip_id=trip_id,store_id=store_id)
            if trip_track_details:
                loc = trip_track_details.get("loc")
                if store_id == loc:
                    is_sink = True
        else:
            if track_id:
                trip_track_details = self._get_trip_track_details(track_id=track_id)
                if not trip_track_details:
                    raise Exception("Invalid track.")
                if trip_track_details.get("loc_type").lower() == "breakdown":
                    row = {"trip_id": trip_id, "padlock_id": trip.get("device_id"), "pl_open": True}
                    result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
                    return result
                lat = float(trip_track_details.get("latitude"))
                lng = float(trip_track_details.get("longitude"))
                loc_type = trip_track_details.get("loc_type")
                status = trip_track_details.get("status")
                store_id = trip_track_details.get("loc")

        if not trip:
            raise Exception("Trip does not exist.")
        if not trip.is_active:
            raise Exception("Trip is inactive; cannot open padlock now.")            
        if not trip.get("padlock_id"):
            raise Exception("No padlock assigned to the following trip")

        assigned = self._get_padlock_assigned_trip(trip.get("padlock_id"))
        if not assigned:
            raise Exception("Padlock is not assigned to any active trip.")
        if assigned.trip_id != trip_id:
            raise Exception(f"Padlock is attached to another trip: {assigned.get('trip_reference')}")
        
        if is_sink:
            distance_m = self.haversine(float(lat), float(lng), store.get("latitude"), store.get("longitude")) * 1000
            print(distance_m, "DISTANCE")
            if distance_m > 2000:
                raise Exception(f"Location is too far from the store. Please try again from the correct location.")
        row = {"trip_id": trip_id, "padlock_id": trip.get("device_id"), "pl_open": True}
        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
        return result    

    def update(self, payload):
        trip_id = payload.get("trip_id")
        store_id = payload.get("loc", None)
        track_id = payload.get("track_id")
        sdk_response = payload.get("sdk_response")
        status = payload.get("status", False)
        battery_percentage = payload.get("battery_percentage")
        lat = float(payload.get("lat")) if payload.get("lat") else None
        lng = float(payload.get("lng")) if payload.get("lng") else None

        print("🐍 File: padlock/service.py | Line: 177 | update ~ sdk_response",sdk_response)

        trip = self._get_trip(trip_id)
            
        if store_id:
            if self.allowed_locations and str(store_id) not in self.allowed_locations:
                raise Exception("You do not have enough permissions to open the padlock for this store.")
        if not trip:
            raise Exception("Trip does not exist.")
        if not trip.is_active:
            raise Exception("Trip is inactive.")            
        
        # if not status:
        #     raise Exception(f"No devices found nearby")        

        # source = 'sdk' if status else 'manual'
        
        limited_locations = [833, 342]
        trip_source = trip.get("routes")[0] if trip.get("routes") else None
        is_limited_loc = (trip_source is not None and int(trip_source) in limited_locations)
        if not is_limited_loc:
            source = None
            if store_id:
                store = self._get_store_latlng(store_id)
                if not store:
                    raise Exception("Invalid store/location.")
                distance_m = self.haversine(float(lat), float(lng), store.get("latitude"), store.get("longitude")) * 1000
                # if distance_m > 2000:
                #     raise Exception(f"Location is too far from the store. Please try again from the correct location.")

        else:
            source = 'sdk' if status else 'manual'
            if not trip.get("padlock_id"):
                raise Exception("No padlock assigned to the following trip")

            assigned = self._get_padlock_assigned_trip(trip.get("padlock_id"))
            if not assigned:
                raise Exception("Padlock is not assigned to any active trip.")
            if assigned.trip_id != trip_id:
                raise Exception(f"Padlock is attached to another trip: {assigned.get('trip_reference')}")                
        
        if trip.get("trip_status").lower() == "breakdown":
            if not is_limited_loc:
                padlock_id = None
                pl_open = False
            else:
                padlock_id = trip.get("padlock_id")
                pl_open = True

            update_existing_q = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip 
                SET padlock_id = NULL,
                updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
                WHERE trip_id = :t AND is_active = TRUE
                RETURNING trip_id, padlock_id, trip_status, updated_at::varchar;
            """)
            row = self.session.execute(update_existing_q,{"t": trip_id,"u": str(self.user_id)}).mappings().fetchone()
            self.session.commit()

            update_new_trip_q = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip 
                SET padlock_id = :p,
                updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
                WHERE is_active = TRUE AND trip_brkdwn_id = :t AND is_adhoc = TRUE
                RETURNING trip_id, padlock_id, trip_status, updated_at::varchar;
            """)
            row = self.session.execute(update_new_trip_q,{"t": trip_id,"u": str(self.user_id), "p": padlock_id}).mappings().fetchone()
            self.session.commit()


            update_new_trip_q = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track 
                SET loc_arr_act = timezone('Asia/Kolkata', NOW()),
                pl_open = :plOpen,
                updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
                WHERE trip_id = :t AND loc_type = 'breakdown'
            """)
            # self.session.execute(update_new_trip_q,{"t": trip_id,"u": str(self.user_id)})
            if row and row.get("trip_id"):
                self.session.execute(update_new_trip_q,{"t": row["trip_id"],"u": str(self.user_id), "plOpen": pl_open})            

            self.session.commit()

            result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
            return result


        last_stop_sql = text(f"""
            SELECT loc, track_id
            FROM {HYPERDRIVE_SCHEMA}.trip_track
            WHERE trip_id = :trip_id 
            AND is_active = TRUE
            ORDER BY sequence_order DESC
            LIMIT 1;
        """)

        last_stop = self.session.execute(last_stop_sql, {"trip_id": trip_id}).mappings().fetchone()

        last_loc = last_stop["loc"]
        last_track_id = last_stop["track_id"]
        
        is_last_stop = (int(store_id) == int(last_loc) and int(track_id) == int(last_track_id))

        if is_last_stop:
            if not status and is_limited_loc:
                raise Exception(f"No devices found nearby")        

            update_q = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET loc_arr_act = timezone('Asia/Kolkata', NOW()),
                    loc_dep_act = timezone('Asia/Kolkata', NOW()),
                    {f"pl_open = {status}," if is_limited_loc else "pl_open = FALSE,"}
                    source = :src,
                    updated_by = :u,
                    updated_at = timezone('Asia/Kolkata', NOW()),
                    status = 'Completed'
                WHERE trip_id = :t AND is_active = TRUE 
                AND loc = :l AND track_id = :tid
                RETURNING trip_id as tripId, pl_open as plOpen, loc_arr_act::varchar as locArrAct,loc_dep_act::varchar as locDepAct,updated_at::varchar as updatedAt;
            """)            
        else:
            update_q = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.trip_track
                SET loc_arr_act = timezone('Asia/Kolkata', NOW()),
                    {f"pl_open = TRUE," if is_limited_loc else "pl_open = FALSE,"}
                    source = :src,
                    updated_by = :u,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE trip_id = :t AND is_active = TRUE and track_id = :tid
                RETURNING trip_id as tripId, pl_open as plOpen, loc_arr_act::varchar as locArrAct, updated_at::varchar as updatedAt;
            """)
        
        row = self.session.execute(update_q,{"t": trip_id,"l": store_id, "u": str(self.user_id), "src": source, "tid": track_id}).mappings().fetchone()
        
        if battery_percentage is not None and trip.get("padlock_id") and source == "sdk":
            update_padlock_sql = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.padlock_mast
                SET battery_perc = :bp,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE id = :pid
            """)
            self.session.execute(update_padlock_sql, {"bp": battery_percentage, "pid": trip.get("padlock_id")})

        self.session.commit()

        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}
        return result

    def store_open_call(self, payload):
        trip_id = payload.get("trip_id")
        track_id = payload.get("track_id")
        loc = payload.get("loc")
        sdk_response = payload.get("sdk_response")
        status = payload.get("status", False)
        battery_percentage = payload.get("battery_percentage")
        lat = float(payload.get("lat")) if payload.get("lat") else None
        lng = float(payload.get("lng")) if payload.get("lng") else None

        insert_q = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.padlock_open_logs (
                trip_id, track_id, loc, sdk_response, battery_percentage, 
                latitude, longitude, status, created_by, created_at
            ) VALUES (
                :trip_id, :track_id, :loc, :sdk_response, :battery_percentage, 
                :latitude, :longitude, :status, :created_by, timezone('Asia/Kolkata', NOW())
            ) RETURNING id;
        """)
        
        row = self.session.execute(insert_q, {
            "trip_id": trip_id,
            "track_id": track_id,
            "loc": loc,
            "sdk_response": json.dumps(sdk_response) if isinstance(sdk_response, (dict, list)) else sdk_response,
            "battery_percentage": battery_percentage,
            "latitude": lat,
            "longitude": lng,
            "status": status,
            "created_by": str(self.user_id)
        }).mappings().fetchone()
        
        if battery_percentage is not None and status:
            trip = self._get_trip(trip_id)
            if trip and trip.get("padlock_id"):
                update_padlock_sql = text(f"""
                    UPDATE {HYPERDRIVE_SCHEMA}.padlock_mast
                    SET battery_perc = :bp,
                        updated_at = timezone('Asia/Kolkata', NOW())
                    WHERE id = :pid
                """)
                self.session.execute(update_padlock_sql, {"bp": battery_percentage, "pid": trip.get("padlock_id")})

        self.session.commit()
        return {"logId": row["id"]}




