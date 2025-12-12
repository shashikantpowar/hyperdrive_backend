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
from utils.funcs import snack_to_camel_case

class BreakdownProcess():
    
    def __init__(self, session, user_id, allowed_locations=None):
        self.session = session
        self.user_id = user_id
        self.allowed_locations = allowed_locations or []
    
    def _get_trip(self, trip_id):
        q = text(f"""
            SELECT  t.*, ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) as routes  
            -- trip_id, vehicle_id, breakdown_vehicle_id, t.is_active, ARRAY_AGG(ssm.loc ORDER BY ssm.sequence_order) as routes, trip_status
            FROM {HYPERDRIVE_SCHEMA}.trip t
            INNER JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm on ssm.route_id = t.route_id
            WHERE trip_id = :t
            GROUP BY 1
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"t": trip_id}).mappings().fetchone()

    def _get_all_trip_track(self, trip_id):
        q = text(f"""
            SELECT *
            FROM {HYPERDRIVE_SCHEMA}.trip_track
            WHERE trip_id = :t
            ORDER BY sequence_order
        """)
        return self.session.execute(q, {"t": trip_id}).mappings().fetchall()  
  
    def _get_contract(self, contract_id):
        q = text(f"""
            SELECT contract_name, freight_method
            FROM {HYPERDRIVE_SCHEMA}.contract_mast 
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
        if self.allowed_locations:
            if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
                raise Exception("Permission denied for assigning breakdown vehicle")
        
        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot assign breakdown vehicle.")
        
        # if trip.get("vehicle_id") is None:
        #     raise Exception("Primary vehicle not yet assigned.")

        if trip.get("trip_status").upper() not in ["CREATED", "ASSIGNED"]:
            raise Exception(f"""Cannot process breakdown now. Trip status - {trip.get("trip_status")}""")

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

        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}

        return result

    def remove(self, trip_id, contract_id):

        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip does not exist.")
        if self.allowed_locations:
            if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
                raise Exception("Permission denied for removing breakdown vehicle")        
        if not trip.get("is_active"):
            raise Exception("Trip is inactive; cannot remove breakdown vehicle.")
        if trip.get("trip_status").upper() not in ["CREATED", "ASSIGNED"]:
            raise Exception(f"""Cannot process removal of breakdown now. Trip status - {trip.get("trip_status")}""")        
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
        row = {"trip_id": trip_id,"removed": True,"previous_breakdown_vehicle": trip.get("breakdown_vehicle_id")}
        result = {snack_to_camel_case(k): v for k, v in dict(row).items()} if row else {}

        return result

    def _insert_trip(self, payload):
        sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip
            (trip_reference, route_id, trip_status, is_active, 
            trip_date, trip_start_time, 
            is_adhoc, trip_source, updated_by, trip_brkdwn_id)
            VALUES
            (:trip_reference, :route_id, 'Created', TRUE,
            :trip_date, :trip_start_time, TRUE, 'fleet', :updated_by, :trip_id)
            RETURNING trip_id, trip_reference, created_at
        """)
        return self.session.execute(sql, payload).mappings().first()
    
    def _insert_trip_track(self, row, new_trip_id, new_seq):
        sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip_track
            (trip_id, loc, loc_arr_act, loc_dep_act, updated_at, updated_by,
            status, is_active, sequence_order, loc_type, pl_open, is_doc_gen_req)
            VALUES
            (:trip_id, :loc, :loc_arr_act, :loc_dep_act, NOW(), :updated_by,
            :status, :is_active, :sequence_order, :loc_type, :pl_open, :is_doc_gen_req)
        """)
        payload = {
            "trip_id": new_trip_id,
            "loc": row["loc"],
            "loc_arr_act": row["loc_arr_act"],
            "loc_dep_act": row["loc_dep_act"],
            "updated_by": self.user_id,
            "status": row["status"],
            "is_active": row["is_active"],
            "sequence_order": new_seq,
            "loc_type": row["loc_type"],
            "pl_open": row["pl_open"],
            "is_doc_gen_req": row["is_doc_gen_req"],
        }        
        self.session.execute(sql, payload)


    def create_breakdown_trip(self, trip_id):
        
        trip = self._get_trip(trip_id)
        if not trip:
            raise Exception("Trip not found")

        tracks = self._get_all_trip_track(trip_id)
        if not tracks:
            raise Exception("Trip tracks not found")

        breakdown_row = next(
            (r for r in tracks if r["is_active"] and r["status"].lower() != "completed"),
            None
        )

        if not breakdown_row:
            raise Exception("No breakdown row found — all stops completed")

        breakdown_seq = breakdown_row["sequence_order"]

        filtered_rows = []

        for r in tracks:
            seq = r["sequence_order"]

            if seq < breakdown_seq:
                if r["is_active"]:
                    filtered_rows.append(r)
            else:
                filtered_rows.append(r)

        new_trip_payload = {
            "trip_reference": f"Breakdown - {trip['trip_reference']}",
            "route_id": trip["route_id"],
            "trip_date": trip["trip_date"],
            "trip_start_time": trip["trip_start_time"],
            "updated_by": self.user_id,
            "trip_id": trip_id
        }

        new_trip = self._insert_trip(new_trip_payload)
        new_trip_id = new_trip["trip_id"]

        new_seq = 1
        for row in filtered_rows:
            self._insert_trip_track(row, new_trip_id, new_seq)
            new_seq += 1

        self.session.commit()

        return {
            "message": "Breakdown trip created successfully",
            "originalTripId": trip_id,
            "newTripId": new_trip_id,
            "rowsCopied": len(filtered_rows)
        }
    
    # def create_breakdown_trip(self, trip_id):
        
    #     trip = self._get_trip(trip_id)
    #     trip_track_details = self._get_trip_track_details(trip_id)
    #     print("🐍 File: breakdown/service.py | Line: 191 | create_breakdown_trip ~ trip_track_details",trip_track_details)

    #     if trip:
    #         trip_payload = {
    #             "trip_reference": f"Breakdown - {trip.get('trip_reference')}",
    #             "route_id": trip.get("route_id"),
    #             "updated_by": self.owner_user_id,
    #             "trip_date": trip.get("trip_date"),
    #             "trip_start_time": trip.get("trip_start_time"),
    #             "trip_id": trip_id
    #         }
    #         self.create_trip(trip_payload)
    #         trip_track_payload = {}

    #         self.create_trip_track(payload)



