import boto3
import json 
from datetime import datetime, timezone, timedelta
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
from eway_bill import generate_bulk_ewaybills_partb

class BreakdownProcess():
    
    def __init__(self, session, user_id, allowed_locations=None, token_data=None):
        self.session = session
        self.user_id = user_id
        self.allowed_locations = allowed_locations or []
        self.token_data = token_data
    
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
            SELECT contract_name, freight_method, vendor_id
            FROM {HYPERDRIVE_SCHEMA}.contract_mast 
            WHERE contract_id = :c and is_active = True and approval_status in ('approved','Approved')
        """)
        print("🐍 File: breakdown/service.py | Line: 28 | _get_trip ~ q",q)
        return self.session.execute(q, {"c": contract_id}).mappings().fetchone()    

    def _get_fleet(self, fleet_id):
        q = text(f"""
            SELECT fleet_id, vehicle_num, is_active, gps_provider, vendor_id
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
            updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())            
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
            updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW())      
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
            (trip_reference,  trip_status, is_active, 
            trip_date, trip_start_time, 
            is_adhoc, trip_source, updated_by, trip_brkdwn_id, dispatched_by)
            VALUES
            (:trip_reference, 'Created', TRUE,
            :trip_date, :trip_start_time, TRUE, 'HD_Breakdown', :updated_by, :trip_id, :updated_by)
            RETURNING trip_id, trip_reference, created_at
        """)
        return self.session.execute(sql, payload).mappings().first()
    
    def _insert_trip_with_vehicle(self, payload):
        """Insert breakdown trip with vehicle_id and padlock_id"""
        sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip
            (trip_reference, route_id, trip_status, is_active, 
            trip_date, trip_start_time, 
            is_adhoc, trip_source, updated_by, trip_brkdwn_id,
            vehicle_id, rate_id, contract_id)
            VALUES
            (:trip_reference, :route_id, 'InTransit', TRUE,
            :trip_date, :trip_start_time, TRUE, 'HD_Breakdown', :updated_by, :trip_id,
            :vehicle_id, :rate_id, :contract_id)
            RETURNING trip_id, trip_reference, created_at
        """)
        return self.session.execute(sql, payload).mappings().first()
    
    def _bulk_insert_trip_tracks(self, payloads):
        if not payloads:
            return

        sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip_track
            (trip_id, loc, latitude, longitude, loc_arr_act, loc_dep_act,
            created_at, updated_at, updated_by, status, is_active,
            sequence_order, loc_type, pl_open, is_doc_gen_req, nonops_reason)
            VALUES
            (:trip_id, :loc, :latitude, :longitude, :loc_arr_act, :loc_dep_act,
            timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW()), :updated_by, :status, :is_active,
            :sequence_order, :loc_type, :pl_open, :is_doc_gen_req, :nonops_reason)
        """)
        self.session.execute(sql, payloads)

    def _insert_trip_track(self, row, new_trip_id, new_seq):
        payload = {
            "trip_id": new_trip_id,
            "loc": row.get("loc"),
            "latitude": row.get("latitude"),
            "longitude": row.get("longitude"),
            "loc_arr_act": row.get("loc_arr_act"),
            "loc_dep_act": row.get("loc_dep_act"),
            "updated_by": self.user_id,
            "status": row.get("status"),
            "is_active": row.get("is_active"),
            "sequence_order": new_seq,
            "loc_type": row.get("loc_type"),
            "pl_open": row.get("pl_open"),
            "is_doc_gen_req": row.get("is_doc_gen_req"),
            "nonops_reason": row.get("nonops_reason"),
        }
        self._bulk_insert_trip_tracks([payload])

    def _insert_breakdown_row(self, payload):
        sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.trip_track
            (trip_id, loc, latitude, longitude, loc_arr_act, loc_dep_act,
            created_at, updated_at, updated_by, status, is_active,
            sequence_order, loc_type, pl_open, is_doc_gen_req, nonops_reason)
            VALUES
            (:trip_id, :loc, :latitude, :longitude, :loc_arr_act, :loc_dep_act,
            timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW()), :updated_by, :status, :is_active, :sequence_order,
            :loc_type, :pl_open, :is_doc_gen_req, :nonops_reason)
        """)

        self.session.execute(sql, payload)

    def _update_trip_to_breakdown(self, trip_id):
        """Update original trip to set is_active=False and trip_status='Breakdown'"""
        update_trip_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip 
            SET trip_status = 'Breakdown',
                updated_by = :u, 
                updated_at = timezone('Asia/Kolkata', NOW())            
            WHERE trip_id = :t
        """)
        
        self.session.execute(update_trip_q, {"t": trip_id, "u": self.user_id})
        
        update_track_q = text(f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip_track
            SET status = 'Breakdown',
                updated_by = :u,
                updated_at = timezone('Asia/Kolkata', NOW())
            WHERE trip_id = :t
              AND is_active = TRUE
              AND status IN ('Pending')
        """)
        
        self.session.execute(update_track_q, {"t": trip_id, "u": self.user_id})        
    
    def fetch_gps_location(self, fleet):
        lat, lng = 0.00, 0.00
        gps_provider = fleet.gps_provider
        vehicle_num = fleet.vehicle_num
        if not gps_provider or not vehicle_num:
            return lat, lng 

        provider_table_map = {
            "wheelseye": {"table": "gps_wheels_eye", "datetime_col": "created_date", "vehicle_num":"vehicle_num", "lat_col": "latitude", "lng_col": "longitude"},
            "alphatech": {"table": "gps_alphatech", "datetime_col": "datetime","vehicle_num":"vehicle_no", "lat_col": "latitude", "lng_col": "longitude"},
            "compasstransight": {"table": "gps_transight", "datetime_col": "time","vehicle_num":"vehicle", "lat_col": "latitude", "lng_col": "longitude"},
            "fleetx": {"table": "gps_fleetx", "datetime_col": "last_updated_at","vehicle_num":"vehicle_number", "lat_col": "latitude", "lng_col": "longitude"},
            "jtrack": {"table": "gps_jtrack", "datetime_col": "gps_datetime","vehicle_num":"vehicle_number", "lat_col": "lat_message", "lng_col": "lon_message"},
            "hitecpoint": {"table": "gps_hitecpoint", "datetime_col": "lastdate","vehicle_num":"veh_name", "lat_col": "latitude", "lng_col": "longitude"},
            "apmkingstrack": {"table": "gps_apm_kingstrack", "datetime_col": "timestamp","vehicle_num":"plate_no", "lat_col": "latitude", "lng_col": "longitude"},
            "loconav": {"table": "gps_loconav", "datetime_col": "location_timestamp","vehicle_num":"vehicle_number", "lat_col": "latitude", "lng_col": "longitude"},
            "kttelemetic": {"table": "gps_kttelemetic", "datetime_col": "timestamp","vehicle_num":"vehicle", "lat_col": "latitude", "lng_col": "longitude"},
            "navilap": {"table": "gps_navilap", "datetime_col": "timestamp","vehicle_num":"vehicle_no", "lat_col": "latitude", "lng_col": "longitude"},
            "gati": {"table": "gps_gati", "datetime_col": "last_update","vehicle_num":"name", "lat_col": "latitude", "lng_col": "longitude"},
            "volty": {"table": "gps_volty", "datetime_col": "time","vehicle_num":"regno", "lat_col": "lat", "lng_col": "lon"},
            "pidge": {"table": "gps_pidge", "datetime_col": "dttime","vehicle_num":"vname", "lat_col": "lat", "lng_col": "lngt"}
        }

        if gps_provider not in provider_table_map:
            return lat, lng

        provider_info = provider_table_map[gps_provider]
        table_name = provider_info["table"]
        datetime_col = provider_info["datetime_col"]
        vehicle_num_key = provider_info["vehicle_num"]
        latitude = provider_info["lat_col"]
        longitude = provider_info["lng_col"]

        try:
            with session_scope() as s:
                q = text(f"""
                    SELECT {datetime_col}, {latitude}, {longitude}
                    FROM fms_prod.{table_name}
                    WHERE {vehicle_num_key} = :vehicle_num
                    ORDER BY {datetime_col} DESC
                    LIMIT 1
                """)
                row = s.execute(q, {"vehicle_num": vehicle_num}).mappings().first()

                if not row or not row.get(datetime_col):
                    print(f"No GPS data found for vehicle '{vehicle_num}' in {gps_provider}.")
                    return lat, lng
                    # return error_response(
                    #     status_code=400,
                    #     error=f"No GPS data found for vehicle '{vehicle_num}' in {gps_provider}.",
                    # )

                last_signal_time = row[datetime_col]
                if isinstance(last_signal_time, str):
                    last_signal_time = datetime.fromisoformat(last_signal_time)

                current_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
                last_signal_date = last_signal_time.date()

                if current_date == last_signal_date:
                    lat =  row[latitude]
                    lng =  row[longitude]
            return lat, lng
        except Exception as error:
            return lat, lng

    def _get_or_create_fleet(self, vehicle_num, vendor_id):
        if not vehicle_num:
            raise Exception("Vehicle number is required for breakdown assignment")
            
        check_sql = text(f"""
            SELECT fleet_id, is_active FROM {HYPERDRIVE_SCHEMA}.fleet_mast 
            WHERE vehicle_num = :v LIMIT 1
        """)
        existing = self.session.execute(check_sql, {"v": vehicle_num}).mappings().fetchone()
        
        if existing:
            if not existing['is_active']:
                 update_sql = text(f"UPDATE {HYPERDRIVE_SCHEMA}.fleet_mast SET is_active = TRUE, updated_by = :u, updated_at = timezone('Asia/Kolkata', NOW()) WHERE fleet_id = :fid")
                 self.session.execute(update_sql, {"u": self.user_id, "fid": existing['fleet_id']})
            return existing['fleet_id']

        insert_sql = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.fleet_mast
            (vehicle_num, vendor_id, is_active, created_by, updated_by,  gps_device_number,
             vehicle_type, is_gps_enabled, approval_status, created_at, updated_at)
            VALUES
            (:v, :vid, TRUE, :u, :u, :gdn, 
             'Market Vehicle', FALSE, 'Approved', timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW()))
            RETURNING fleet_id
        """)
        
        new_fleet = self.session.execute(insert_sql, {
            "v": vehicle_num,
            "vid": vendor_id,
            "u": self.user_id,
            "gdn": ""
        }).mappings().fetchone()
        
        return new_fleet['fleet_id']

    def haversine_distance(self, lat1, lon1, lat2, lon2):
        """
        Calculate the great circle distance between two points 
        on the earth (specified in decimal degrees)
        Returns distance in kilometers
        """
        # Convert decimal degrees to radians
        lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
        
        # Haversine formula
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1-a))
        
        # Radius of earth in kilometers
        r = 6371
        
        return r * c

    def create_breakdown_trip(self, trip_id, vehicle_id, covered_kms=None, new_vehicle_number=None):
        
        trip = self._get_trip(trip_id)
        print(trip, "TRIP")
        if not trip:
            raise Exception("Trip not found")

        if self.allowed_locations:
            if trip.get("routes") and str(trip.get("routes")[0]) not in self.allowed_locations:
                 raise Exception("Permission denied for creating breakdown trip")

        if not vehicle_id and new_vehicle_number:
            contract_id = trip.get("contract_id")
            if not trip.get("is_adhoc_fr"):
                if not contract_id:
                    raise Exception("Original trip has no contract_id, cannot determine vendor for new vehicle.")
                
                contract = self._get_contract(contract_id)
                if not contract:
                    raise Exception("Contract not found for the trip.")
                    
                vendor_id = contract.get("vendor_id")
                if not vendor_id:
                    raise Exception("Vendor ID not found in contract.")
            else:
                fleet = self._get_fleet(trip.get("vehicle_id"))  
                vendor_id = fleet.vendor_id

            vehicle_id = self._get_or_create_fleet(new_vehicle_number, vendor_id)

        tracks = self._get_all_trip_track(trip_id)
        if not tracks:
            raise Exception("Trip tracks not found")
        veh_reached_store = False
        last_completed_row = None
        source_row = None
        for r in tracks:
            if r.get("loc_type") == "source":
                source_row = r
            if r["is_active"] and r["status"].lower() == "completed":
                last_completed_row = r
            if r["is_active"] and r["loc_arr_act"] is not None and r["loc_dep_act"] is None:
                veh_reached_store = True
        if veh_reached_store:
            raise Exception("Complete the vehicle dispatch to create a breakdown trip")            
        # Reference point for the breakdown: prefer last completed, fallback to source
        reference_row = last_completed_row or source_row
        if not reference_row:
            raise Exception("No completed stop or source location found: cannot determine breakdown position")
        
        original_vehicle_id = trip["vehicle_id"]
        original_padlock_id = trip.get("padlock_id")
        lat, lng = 0.0, 0.0
        if original_vehicle_id:
            fleet = self._get_fleet(original_vehicle_id) 
            # lat, lng =  12.85642, 77.60235
            lat, lng = self.fetch_gps_location(fleet)

        if not original_vehicle_id:
            raise Exception("No vehicle assigned to the active trip")

        # Fallback to covered_kms if GPS is unavailable
        is_using_manual_kms = (lat == 0.0 and lng == 0.0 and covered_kms is not None)
        
        breakdown_seq = reference_row["sequence_order"]

        filtered_rows = []
        for r in tracks:
            if r["status"].lower()  == "completed" and r["loc_type"] =='stop':
                continue
            if r["sequence_order"] <= breakdown_seq:
                if r["is_active"]:
                    filtered_rows.append(r)
            else:
                if r["is_active"]:
                    filtered_rows.append(r)
        
        # Breakdown marker - always insert after the last completed sequence found or at proper order
        gps_row = {
            "loc": None,
            "latitude": lat if not is_using_manual_kms else None,
            "longitude": lng if not is_using_manual_kms else None,
            "loc_arr_act": None,
            "loc_dep_act": None,
            "updated_by": self.user_id,
            "status": "Breakdown",
            "is_active": True,
            "sequence_order": None,
            "loc_type": "breakdown",
            "pl_open": False,
            "is_doc_gen_req": False,
        }

        # Find proper insertion index: first row that has sequence_order > breakdown_seq
        insert_index = next(
            (idx for idx, r in enumerate(filtered_rows)
             if r.get("sequence_order") and r["sequence_order"] > breakdown_seq),
            len(filtered_rows)
        )
        filtered_rows.insert(insert_index, gps_row)
        
        last_completed_loc_id = reference_row.get("loc")
        if not last_completed_loc_id:
             raise Exception("Active trip has no valid reference stop to determine location.")

        trip_source_loc_id = next((t["loc"] for t in tracks if t["loc_type"] == "source"), None)

        if not trip_source_loc_id:
             raise Exception("Active trip has no valid source location defined.")

        ewb_payload = {
            "trip_id": trip_id,
            "vehicle_no": fleet.vehicle_num,
            "source": trip_source_loc_id,
            "reason": "DuetoBreakDown",
            "remark": "Vehicle Breakdown"
        }
        
        logger.info(f"Initiating EWB Part B update for Trip {trip_id}, Vehicle {fleet.vehicle_num}")
        ewb_resp = generate_bulk_ewaybills_partb(ewb_payload, self.token_data)
        
        # Exception will be raised by generate_bulk_ewaybills_partb if anything fails
        logger.info(f"EWB Part B update success: {ewb_resp}")
        new_trip_payload = {
            "trip_reference": f"Breakdown - {trip['trip_reference']}",
            "route_id": trip["route_id"],
            "trip_date": trip["trip_date"],
            "trip_start_time": trip["trip_start_time"],
            "updated_by": self.user_id,
            "trip_id": trip_id,
            "vehicle_id": vehicle_id,
            "rate_id": trip.get("rate_id"),
            "contract_id": trip.get("contract_id")
        }
        
        self._update_trip_to_breakdown(trip_id)
        new_trip = self._insert_trip_with_vehicle(new_trip_payload)
        new_trip_id = new_trip["trip_id"]

        new_seq = 1
        track_payloads = []
        for row in filtered_rows:
            p = {
                "trip_id": new_trip_id,
                "loc": row.get("loc"),
                "latitude": row.get("latitude"),
                "longitude": row.get("longitude"),
                "loc_arr_act": row.get("loc_arr_act"),
                "loc_dep_act": row.get("loc_dep_act"),
                "updated_by": self.user_id,
                "status": row.get("status"),
                "is_active": row.get("is_active"),
                "sequence_order": new_seq,
                "loc_type": row.get("loc_type"),
                "pl_open": row.get("pl_open"),
                "is_doc_gen_req": row.get("is_doc_gen_req"),
                "nonops_reason": row.get("nonops_reason"),
            }
            track_payloads.append(p)
            new_seq += 1
        
        self._bulk_insert_trip_tracks(track_payloads)

        # --- Cost Allocation Logic ---
        if trip.get("manual_rev_km") is not None and trip.get("manual_rev_km") != 0:
            original_actual_km = float(trip.get("manual_rev_km"))
        elif trip.get("nonops_rev_km") is not None and trip.get("nonops_rev_km") != 0:
            original_actual_km = float(trip.get("nonops_rev_km"))
        else:
            original_actual_km = float(trip.get("actual_km"))

        if trip.get("manual_rev_cost") is not None and trip.get("manual_rev_cost") != 0:
            original_actual_cost = float(trip.get("manual_rev_cost"))
        elif trip.get("nonops_rev_cost") is not None and trip.get("nonops_rev_cost") != 0:
            original_actual_cost = float(trip.get("nonops_rev_cost"))
        else:
            original_actual_cost = float(trip.get("actual_cost"))
        
        toll_cost = float(trip.get("toll_cost") or 0)

        distance_to_breakdown = 0
        distance_from_breakdown = 0

        if is_using_manual_kms:
            # Case 1: Use coveredKms from payload
            distance_to_breakdown = float(covered_kms)
            distance_from_breakdown = original_actual_km - distance_to_breakdown
            if distance_from_breakdown < 0:
                distance_from_breakdown = 0            
        
        elif lat and lng and original_actual_km > 0:
            # Case 2: Use GPS coordinates (Haversine)
            last_completed_loc_code = reference_row.get("loc")
            
            loc_query = text(f"""
                SELECT latitude, longitude FROM master.loc WHERE loc = :loc_code
            """)
            loc_result = self.session.execute(loc_query, {'loc_code': last_completed_loc_code}).fetchone()
            
            if loc_result:
                last_completed_lat = float(loc_result[0])
                last_completed_lng = float(loc_result[1])
                distance_to_breakdown = self.haversine_distance(last_completed_lat, last_completed_lng, lat, lng)
                
                remaining_stops = [
                    r for r in tracks 
                    if r["sequence_order"] > breakdown_seq and r["is_active"] and r["loc"] is not None
                ]
                remaining_stops.sort(key=lambda x: x["sequence_order"])
                
                loc_codes = list(set([stop["loc"] for stop in remaining_stops if stop.get("loc")]))
                loc_map = {}
                if loc_codes:
                    locs_q = text("SELECT loc, latitude, longitude FROM master.loc WHERE loc = ANY(:locs)")
                    locs_res = self.session.execute(locs_q, {"locs": loc_codes}).fetchall()
                    loc_map = {r[0]: (float(r[1]), float(r[2])) for r in locs_res if r[1] and r[2]}

                current_lat, current_lng = lat, lng
                for stop in remaining_stops:
                    coords = loc_map.get(stop["loc"])
                    if coords:
                        stop_lat, stop_lng = coords
                        distance_from_breakdown += self.haversine_distance(current_lat, current_lng, stop_lat, stop_lng)
                        current_lat, current_lng = stop_lat, stop_lng

        # Allocation calculation
        if original_actual_km > 0:
            total_calc_dist = distance_to_breakdown + distance_from_breakdown
            if total_calc_dist > 0:
                percentage_to_breakdown = (distance_to_breakdown / total_calc_dist) * 100
                original_trip_cost = round((original_actual_cost * percentage_to_breakdown) / 100, 2)
                breakdown_trip_cost = round(original_actual_cost - original_trip_cost, 2)

                # Update database
                update_existing_cost_sql = text(f"""
                    UPDATE {HYPERDRIVE_SCHEMA}.trip
                    SET manual_rev_km = :km, manual_rev_cost = :cost, toll_cost = 0, tot_trip_cost = :cost
                    WHERE trip_id = :tid
                """)
                
                self.session.execute(update_existing_cost_sql, {
                    'km': distance_to_breakdown, 'cost': original_trip_cost, 'tid': trip_id
                })
                
                update_cost_sql = text(f"""
                    UPDATE {HYPERDRIVE_SCHEMA}.trip
                    SET actual_km = :km, actual_cost = :cost, toll_cost = :tc, tot_trip_cost = :tot_trip_cost
                    WHERE trip_id = :tid
                """)
                
                self.session.execute(update_cost_sql, {
                    'km': distance_from_breakdown, 'cost': breakdown_trip_cost, 'tc': toll_cost, 'tid': new_trip_id,
                    "tot_trip_cost": breakdown_trip_cost + toll_cost
                })
                
                print(f"Allocated Costs: Original={original_trip_cost}, Breakdown={breakdown_trip_cost}")
        
        # --- End Cost Allocation ---
        self.session.commit()

        return {
            "message": "Breakdown trip created successfully",
            "originalTripId": trip_id,
            "newTripId": new_trip_id,
            "rowsCopied": len(filtered_rows),
            "vehicleId": vehicle_id,
            "padlockId": original_padlock_id,
            "status": "Breakdown"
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



