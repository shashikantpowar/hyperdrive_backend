import boto3
import json 
from datetime import datetime
import pandas as pd
from sqlalchemy import text, insert, MetaData
from sqlalchemy.dialects.postgresql import insert as pg_insert
import logging
from config import *
from util import snack_to_camel_case
import math

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# --- Correct SQLAlchemy Setup ---
# 1. Initialize the metadata object
metadata = MetaData()
# 2. Reflect the tables from your database into the metadata object
# Assumes 'postgres_c' is a valid SQLAlchemy engine
metadata.reflect(bind=postgres_c, schema=HYPERDRIVE_SCHEMA)

# You can add this line for debugging to see which tables were found
# logger.info(f"Reflected tables: {list(metadata.tables.keys())}")

def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'msg': message,
        'result': detail
        }


def get_locs(event):
    """
    Retrieves a list of active locations with optional filtering.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        params = {}
        where_clauses = ["l.close_date IS NULL AND l.inactive_date IS NULL AND l.open_date::DATE < CURRENT_DATE"]

        # FIX: Conditionally add WHERE clauses and parameters correctly
        if 'locCode' in query_params:
            where_clauses.append("l.loc::TEXT ILIKE :loc_code_param")
            params['loc_code_param'] = f"%{query_params['locCode']}%"
        if 'locName' in query_params:
            where_clauses.append("l.loc_name::TEXT ILIKE :loc_name_param")
            params['loc_name_param'] = f"%{query_params['locName']}%"

        where_clause_str = " AND ".join(where_clauses)
        
        # FIX: The SQL query is now a clean string
        loc_sql = text(f"""
        SELECT
            l.loc AS loc_code,
            l.loc_name AS loc_name
        FROM
            master.loc l
        WHERE
            {where_clause_str}
        """) 

        logger.info(f"Executing location retrieval query with params: {params}")

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection, params=params)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_contracts(event):
    """
    Retrieves a list of active contracts.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        freight_method = query_params.get('freightMethod')

        loc_sql = text(f"""
        SELECT
            cm.contract_id,
            cm.contract_details,
            cm.vendor_id,
            supp.sup_name,
            cm.freight_method
        FROM
            {HYPERDRIVE_SCHEMA}.contract_mast cm
        LEFT JOIN master.supplier supp ON cm.vendor_id=supp.supplier
        WHERE
            cm.is_active IS TRUE
        AND cm.freight_method = '{freight_method}'
        """) 

        logger.info("Executing contracts retrieval query.")

        with postgres_c.begin() as connection:
            locs_df = pd.read_sql(loc_sql, con=connection)

        locs_df.columns = [snack_to_camel_case(col) for col in locs_df.columns]

        response_data = locs_df.to_dict("records")

        logger.info(f"Successfully retrieved {len(response_data)} locations")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
            }

    except Exception as e:
        logger.error(f"Error retrieving locations: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")


def get_rates(event):
    """
    Retrieves a list of active freight rates.
    Handles optional contract_id filter and converts NaN/inf to None for JSON safety.
    """
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    contract_id = query_params.get('contractId')

    try:
        where_clauses = ["cm.is_active IS TRUE"]
        params = {}

        if contract_id:
            where_clauses.append("cm.contract_id = :contract_id")
            params['contract_id'] = int(contract_id)

        where_clause_str = " AND ".join(where_clauses)

        rate_sql = text(f"""
        SELECT
            rm.rate_id,
            cm.contract_details,
            cm.vendor_id,
            supp.sup_name,
            rm.vehicle_type_primary,
            rm.trip_rate,
            rm.per_km_rate,
            rm.min_guarantee_km,
            rm.mg_amount
        FROM
            {HYPERDRIVE_SCHEMA}.rate_mast rm
        INNER JOIN {HYPERDRIVE_SCHEMA}.contract_mast cm ON cm.contract_id = rm.contract_id
        LEFT JOIN master.supplier supp ON cm.vendor_id = supp.supplier
        WHERE
            {where_clause_str}
        """)

        logger.info(f"Executing rates retrieval query with params: {params}")

        with postgres_c.begin() as connection:
            rates_df = pd.read_sql(rate_sql, con=connection, params=params)

        # Convert column names to camelCase
        rates_df.columns = [snack_to_camel_case(col) for col in rates_df.columns]

        # Convert to list of dicts
        records = rates_df.to_dict(orient="records")

        # Clean up NaN, NaT, inf values recursively
        def clean_value(v):
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                return None
            elif isinstance(v, dict):
                return {k: clean_value(x) for k, x in v.items()}
            elif isinstance(v, list):
                return [clean_value(x) for x in v]
            return v

        response_data = [clean_value(r) for r in records]

        logger.info(f"Successfully retrieved {len(response_data)} rates")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": response_data
        }

    except Exception as e:
        logger.error(f"Error retrieving rates: {str(e)}")
        return _error_response("Failed", 500, detail=f"An unexpected error occurred: {str(e)}")

    
def check_active_trips(event):
    """
    Checks for overlapping active trips based on a list of locations.
    The query is now secure and logically correct.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})
        
        locations = payload.get('locations', [])
        stop_codes_list = [loc.get('locCode') for loc in locations]

        with postgres_c.begin() as connection:
            overlapping_count_sql = text(f"""
                SELECT COUNT(DISTINCT(t.trip_id))
                FROM {HYPERDRIVE_SCHEMA}.trip t
                LEFT JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON t.route_id = ssm.route_id
                WHERE t.trip_status IN ('Created', 'InTransit', 'Assigned')
                AND ssm.loc IN :stop_codes
                --AND t.created_at::DATE > CURRENT_DATE-2 
            """) # adjust the date condition before going to prod
            
            params = { 'stop_codes': tuple(stop_codes_list) }

            overlapping_trips_df = pd.read_sql(overlapping_count_sql, con=connection, params=params)
            overlapping_count = int(overlapping_trips_df.iloc[0, 0])

            if overlapping_count == 0:
                 return {
                    "statusCode": 200,
                    "msg": "Success",
                    "result": {
                        "overlappingTripsCount": 0,
                        "overlappingTrips": []
                    }
                }

            overlapping_trips_sql = text(f"""
                SELECT
                    t.trip_id,
                    t.trip_reference,
                    ru.route_id,
                    ru.route_name,
                    ru.source_loc AS source_loc_code,
                    sl.loc_name AS source_loc_name,
                    ru.sink_dest AS sink_loc_code,
                    dl.loc_name AS sink_dest_name,
                    json_agg(jsonb_build_object(
                        'sequenceId', ssm.sequence_id,
                        'stopCode', ssm.loc,
                        'stopName', ssml.loc_name,
                        'sequenceOrder', ssm.sequence_order
                    ) ORDER BY ssm.sequence_order) AS stops
                FROM {HYPERDRIVE_SCHEMA}.trip t
                LEFT JOIN {HYPERDRIVE_SCHEMA}.route_mast ru ON t.route_id = ru.route_id
                LEFT JOIN master.loc sl ON ru.source_loc = sl.loc
                LEFT JOIN master.loc dl ON ru.sink_dest = dl.loc
                LEFT JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON ru.route_id = ssm.route_id
                LEFT JOIN master.loc ssml ON ssm.loc = ssml.loc
                WHERE t.trip_status IN ('Created', 'InTransit', 'Assigned')
                AND ssm.loc IN :stop_codes
                --AND t.created_at::DATE > CURRENT_DATE-2
                GROUP BY 
                    t.trip_id, t.trip_reference, ru.route_id, ru.route_name, ru.source_loc, sl.loc_name, ru.sink_dest, dl.loc_name
            """)
            # adjust the date condition before going to prod
            
            # Use the corrected params dictionary
            overlapping_trips_df = pd.read_sql(overlapping_trips_sql, con=connection, params=params)

            # FIX: Remove the json.loads() call
            overlapping_trips_df['stops'] = overlapping_trips_df['stops'].apply(lambda x: x if x else [])
            overlapping_trips_df.columns = [snack_to_camel_case(col) for col in overlapping_trips_df.columns]
            response_data = overlapping_trips_df.to_dict("records")

        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "overlappingTripsCount": overlapping_count,
                    "overlappingTrips": response_data
                }
            }

    except Exception as e:
        logger.error(f"Error checking for active trips: {str(e)}")
        return _error_response("Failed to check active trips", 500, detail=f"An unexpected error occurred: {str(e)}")


def create_adhoc_trip(event, claims=None):
    try:
        #payload = get_payload(event)
        payload = event.get('body-json', {}) or event.get('body', {})

        # 1. First, validate the payload against the schema
        # validate(event=payload, schema=schemas.AD_HOC_TRIP_CREATE)
        
        # Unpack the payload
        trip_name = payload.get('tripName')
        locations = payload.get('locations')
        estimated_km = payload.get('estimatedKm')
        estimated_cost = payload.get('estimatedCost')
        toll_cost = payload.get('tollCost')
        trip_date = payload.get('tripDate')
        contract_id = payload.get('contractId')
        rate_id = payload.get('rateId')
        vehicle_id = payload.get('vehicleId')
        estimated_time = payload.get('estimatedTime')
        
        source_loc_id = locations[0]['locCode']
        source_loc_name = locations[0]['locName']
        destination_loc_id = locations[-1]['locCode']
        destination_loc_name = locations[-1]['locName']
        
        # ALL database operations are now in a single, atomic transaction
        with postgres_c.begin() as connection:            
            # --- 3. Perform the Inserts ---
            route_mast_data = [{
                "route_name": f"Ad-Hoc - {source_loc_name} to {destination_loc_name}",
                "source_loc": source_loc_id,
                "sink_dest": destination_loc_id,
                "toll_cost": toll_cost,
                "est_km": estimated_km,
                "est_cost": estimated_cost,
                "contract_id": contract_id,
                "is_adhoc": True
            }]
            route_df = pd.DataFrame(route_mast_data)
            route_df.to_sql('route_mast', if_exists='append', schema=HYPERDRIVE_SCHEMA, con=connection, index=False)

            route_id_sql = text(f"""
                SELECT route_id FROM {HYPERDRIVE_SCHEMA}.route_mast
                WHERE source_loc = :source_loc AND sink_dest = :sink_dest
                ORDER BY created_at DESC LIMIT 1
            """)
            route_id_df = pd.read_sql(route_id_sql, con=connection, params={'source_loc': source_loc_id, 'sink_dest': destination_loc_id})
            new_route_id = int(route_id_df.iloc[0]['route_id'])
            
            store_sequence_mast_data = [
                {'route_id': new_route_id, 'loc': loc['locCode'], 'sequence_order': i + 1}
                for i, loc in enumerate(locations)
            ]
            store_sequence_df = pd.DataFrame(store_sequence_mast_data)
            store_sequence_df.to_sql('store_sequence_mast', if_exists='append', schema=HYPERDRIVE_SCHEMA, con=connection, index=False)

            trip_data = [{
                'trip_reference': trip_name,
                'route_id': new_route_id,
                'vehicle_id': vehicle_id,
                'rate_id': rate_id,
                'trip_date': trip_date,
                'is_adhoc': True,
                'trip_status': 'Created'
            }]
            trip_df = pd.DataFrame(trip_data)
            trip_df.to_sql('trip', if_exists='append', schema=HYPERDRIVE_SCHEMA, con=connection, index=False)
            
            # --- 4. Retrieve and Return All Data in a Single Response ---
            new_trip_id_sql = text(f"""
                SELECT trip_id FROM {HYPERDRIVE_SCHEMA}.trip
                WHERE trip_reference = :trip_reference
                ORDER BY created_at DESC LIMIT 1
            """)
            new_trip_id_df = pd.read_sql(new_trip_id_sql, con=connection, params={'trip_reference': trip_name})
            new_trip_id = int(new_trip_id_df.iloc[0]['trip_id'])
                    
            return {
                "statusCode": 200,
                "msg": "Success",
                "result": payload
            }

    except Exception as e:
        logger.error(f"Error creating ad-hoc trip: {str(e)}")
        return _error_response("Failed to create ad-hoc trip", 500, detail=str(e))


def create_adhoc_trip_mark_non_ops_trip(event, claims=None):
    """
    Creates an ad-hoc trip and marks a list of other trips as non-ops,
    all in a single, atomic transaction.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})
        
        # --- 1. Get and validate payload ---
        trip_name = payload.get('tripName')
        locations = payload.get('locations')
        estimated_km = payload.get('estimatedKm')
        estimated_cost = payload.get('estimatedCost')
        toll_cost = payload.get('tollCost')
        trip_date = payload.get('tripDate')
        contract_id = payload.get('contractId')
        rate_id = payload.get('rateId')
        vehicle_id = payload.get('vehicleId')
        
        create_adhoc_deactivate_trips_list = payload.get('createAdhocDeactivateTripsList', [])

        # if not all([trip_name, locations, trip_date, vehicle_id]):
        #     return _error_response("Missing required parameters.", 400)

        source_loc_name = locations[0]['locName']
        destination_loc_name = locations[-1]['locName']
        source_loc_id = locations[0]['locCode']
        destination_loc_id = locations[-1]['locCode']
        
        with postgres_c.begin() as connection:
            # --- 2. Insert the new route (using secure SQLAlchemy insert) ---
            route_insert_stmt = insert(
                metadata.tables[f'{HYPERDRIVE_SCHEMA}.route_mast']
            ).values(
                route_name=f"Ad-Hoc - {source_loc_name} to {destination_loc_name}",
                source_loc=source_loc_id,
                sink_dest=destination_loc_id,
                toll_cost=toll_cost,
                est_km=estimated_km,
                est_cost=estimated_cost,
                contract_id=contract_id,
                is_adhoc=True
            ).returning(metadata.tables[f'{HYPERDRIVE_SCHEMA}.route_mast'].c.route_id)
            
            result = connection.execute(route_insert_stmt).scalar()
            new_route_id = int(result)

            # --- 3. Insert all stops ---
            store_sequence_records = [
                {'route_id': new_route_id, 'loc': loc['locCode'], 'sequence_order': i + 1}
                for i, loc in enumerate(locations)
            ]
            connection.execute(
                insert(metadata.tables[f'{HYPERDRIVE_SCHEMA}.store_sequence_mast']),
                store_sequence_records
            )

            # --- 4. Insert the new trip ---
            trip_insert_stmt = insert(
                metadata.tables[f'{HYPERDRIVE_SCHEMA}.trip']
            ).values(
                trip_reference=trip_name,
                route_id=new_route_id,
                vehicle_id=vehicle_id,
                rate_id=rate_id,
                trip_date=trip_date,
                is_adhoc=True,
                trip_status='Created'
            ).returning(metadata.tables[f'{HYPERDRIVE_SCHEMA}.trip'].c.trip_id)

            result = connection.execute(trip_insert_stmt).scalar()
            new_trip_id = int(result)
            
            # --- 5. Deactivate the overlapping trips ---
            if create_adhoc_deactivate_trips_list:
                deactivate_trips_sql = text(f"""
                    UPDATE {HYPERDRIVE_SCHEMA}.trip
                    SET is_active = False, trip_status = 'Cancelled'
                    WHERE trip_id IN :trip_ids
                    AND is_active IS TRUE
                """)
                connection.execute(deactivate_trips_sql, {'trip_ids': tuple(create_adhoc_deactivate_trips_list)})
            
            # --- 6. Fetch the newly created record for the response ---
            final_select_sql = text(f"""
                SELECT
                    t.trip_id,
                    t.trip_reference,
                    t.trip_date,
                    t.trip_status
                FROM {HYPERDRIVE_SCHEMA}.trip t
                WHERE t.trip_id = :trip_id
            """)
            final_df = pd.read_sql(final_select_sql, con=connection, params={'trip_id': new_trip_id})
            
            final_df.columns = [snack_to_camel_case(col) for col in final_df.columns]
            final_df['tripDate'] = final_df['tripDate'].astype(str)
            final_response_data = final_df.to_dict("records")[0]
            
            return {
                "statusCode": 200,
                "msg": "Success",
                "result": final_response_data
            }

    except Exception as e:
        logger.error(f"Error creating ad-hoc trip: {str(e)}")
        return _error_response("Failed to create ad-hoc trip", 500, detail=str(e))


def create_adhoc_trip_mark_non_ops_stores(event, claims=None):
    """
    Creates an ad-hoc trip and marks a list of overlapping stops in other trips as non-ops,
    all in a single, atomic transaction.
    """
    try:
        payload = event.get('body-json', {}) or event.get('body', {})
        
        # --- 1. Get and validate payload ---
        trip_name = payload.get('tripName')
        locations = payload.get('locations')
        stops_to_mark_non_ops = payload.get('stopsToMarkNonOps')
        estimated_km = payload.get('estimatedKm')
        estimated_cost = payload.get('estimatedCost')
        toll_cost = payload.get('tollCost')
        trip_date = payload.get('tripDate')
        contract_id = payload.get('contractId')
        rate_id = payload.get('rateId')
        vehicle_id = payload.get('vehicleId')
        
        create_adhoc_deactivate_trips_list = payload.get('createAdhocDeactivateTripsList', [])

        # if not all([trip_name, locations, trip_date, vehicle_id]):
        #     return _error_response("Missing required parameters.", 400)

        source_loc_name = locations[0]['locName']
        destination_loc_name = locations[-1]['locName']
        source_loc_id = locations[0]['locCode']
        destination_loc_id = locations[-1]['locCode']
        
        with postgres_c.begin() as connection:
            # --- 2. Insert the new route (using secure SQLAlchemy insert) ---
            route_insert_stmt = insert(
                metadata.tables[f'{HYPERDRIVE_SCHEMA}.route_mast']
            ).values(
                route_name=f"Ad-Hoc - {source_loc_name} to {destination_loc_name}",
                source_loc=source_loc_id,
                sink_dest=destination_loc_id,
                toll_cost=toll_cost,
                est_km=estimated_km,
                est_cost=estimated_cost,
                contract_id=contract_id,
                is_adhoc=True
            ).returning(metadata.tables[f'{HYPERDRIVE_SCHEMA}.route_mast'].c.route_id)
            
            result = connection.execute(route_insert_stmt).scalar()
            new_route_id = int(result)

            # --- 3. Insert all stops ---
            store_sequence_records = [
                {'route_id': new_route_id, 'loc': loc['locCode'], 'sequence_order': i + 1}
                for i, loc in enumerate(locations)
            ]
            connection.execute(
                insert(metadata.tables[f'{HYPERDRIVE_SCHEMA}.store_sequence_mast']),
                store_sequence_records
            )

            # --- 4. Insert the new trip ---
            trip_insert_stmt = insert(
                metadata.tables[f'{HYPERDRIVE_SCHEMA}.trip']
            ).values(
                trip_reference=trip_name,
                route_id=new_route_id,
                vehicle_id=vehicle_id,
                rate_id=rate_id,
                trip_date=trip_date,
                is_adhoc=True,
                trip_status='Created'
            ).returning(metadata.tables[f'{HYPERDRIVE_SCHEMA}.trip'].c.trip_id)

            result = connection.execute(trip_insert_stmt).scalar()
            new_trip_id = int(result)
            
            # --- 5. Deactivate the overlapping stops in given trips ---
            store_non_ops_records = [
                {'trip_id': loc['tripId'], 'sequence_id': loc['sequenceId'], 'store_id': loc['storeId']}
                for i, loc in enumerate(stops_to_mark_non_ops)
            ]

            store_nonops_table = metadata.tables[f'{HYPERDRIVE_SCHEMA}.store_nonops']

            upsert_stmt = pg_insert(store_nonops_table).values(store_non_ops_records)
            upsert_stmt = upsert_stmt.on_conflict_do_nothing(
                index_elements=['trip_id', 'sequence_id', 'store_id']
            )

            connection.execute(upsert_stmt)
            
            # --- 6. Fetch the newly created record for the response ---
            final_select_sql = text(f"""
                SELECT
                    t.trip_id,
                    t.trip_reference,
                    t.trip_date,
                    t.trip_status
                FROM {HYPERDRIVE_SCHEMA}.trip t
                WHERE t.trip_id = :trip_id
            """)
            final_df = pd.read_sql(final_select_sql, con=connection, params={'trip_id': new_trip_id})
            
            final_df.columns = [snack_to_camel_case(col) for col in final_df.columns]
            final_df['tripDate'] = final_df['tripDate'].astype(str)
            final_response_data = final_df.to_dict("records")[0]
            
            return {
                "statusCode": 200,
                "msg": "Success",
                "result": final_response_data
            }

    except Exception as e:
        logger.error(f"Error creating ad-hoc trip: {str(e)}")
        return _error_response("Failed to create ad-hoc trip", 500, detail=str(e))


def handle_ad_hoc_trip_create(event, claims=None):
    try:
        payload = event.get('body-json', {}) or event.get('body', {})
        force_create = payload.get('forceCreate')

        overlapping_info = check_active_trips(event)
        if overlapping_info["result"]["overlappingTripsCount"] > 0 and not force_create:
            return {
                "statusCode": 409,
                "msg": "Conflict",
                "result": overlapping_info
            }
        else:
            create_adhoc_deactivate_trips = payload.get('createAdhocDeactivateTrips')
            if create_adhoc_deactivate_trips and force_create:
                return create_adhoc_trip_mark_non_ops_trip(event)
            elif not create_adhoc_deactivate_trips and force_create:
                return create_adhoc_trip_mark_non_ops_stores(event)
            else:
                return create_adhoc_trip(event)
    except Exception as e:
        logger.error(f"Error creating ad-hoc trip: {str(e)}")
        return _error_response("Failed to create ad-hoc trip", 500, detail=str(e))


def check_loc_in_trips(event, claims=None):
    """
    Checks for the number of active trips for a specific location code and returns their IDs.
    """
    try:
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        loc_code = int(query_params.get('locCode'))

        if not loc_code:
            return _error_response("Missing required parameter 'locCode' in payload.", 400)
            
        active_statuses = ('Created', 'InTransit', 'Assigned')
        
        # FIX: The SQL query now selects the distinct trip_id instead of a count
        overlapping_trips_sql = text(f"""
            SELECT DISTINCT(t.trip_id)
            FROM {HYPERDRIVE_SCHEMA}.trip t
            LEFT JOIN {HYPERDRIVE_SCHEMA}.store_sequence_mast ssm ON t.route_id = ssm.route_id
            WHERE t.trip_status IN :active_statuses
            AND ssm.loc = :loc_code
        """)
        
        params = { 'loc_code': loc_code, 'active_statuses': active_statuses }

        logger.info(f"Checking for active trips at location: {loc_code}")

        with postgres_c.begin() as connection:
            overlapping_trips_df = pd.read_sql(overlapping_trips_sql, con=connection, params=params)
            
            # FIX: Get the list of trip IDs from the DataFrame
            trip_ids = overlapping_trips_df['trip_id'].tolist()
            overlapping_count = len(trip_ids)

        # FIX: The return statement now includes the list of trip IDs
        return {
            "statusCode": 200,
            "msg": "Success",
            "result": {
                    "overlappingTripsCount": overlapping_count,
                    "overlappingTripIds": trip_ids
                }
            }

    except Exception as e:
        logger.error(f"Error checking for active trips: {str(e)}")
        return _error_response("Failed to check active trips", 500, detail=f"An unexpected error occurred: {str(e)}")