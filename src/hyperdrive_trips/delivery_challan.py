import json
import pandas as pd
import logging
import json 
from config import *
from sqlalchemy import text
from concurrent.futures import ThreadPoolExecutor, as_completed
from utils.funcs import *
from utils.http_response import *
import requests
from datetime import datetime

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def generate_challan(event, token_data=None, auth=None, trip_id=None):
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo')
    auth = auth
    
    try:
        # 1. SECURE QUERY: Item and Shipment Details
        rms_sql = text(f"""
            SELECT 
                s.item, s.expected_qty as qty, i.item_desc, i.hsn, i.uom, ROUND(s.unit_cost,2) AS rate, 
                ROUND(s.unit_cost * s.expected_qty,2) AS taxable_val, 
                0 AS igst_pr,
                0 AS igst_amt,
                ROUND(s.unit_cost * s.expected_qty, 2) AS total_val,
                s.from_loc, s.to_loc, COALESCE(s.invoice_date, CURRENT_DATE)::DATE AS invoice_date, s.order_no
            FROM {TRAN_SCHEMA}.shipment s
            LEFT JOIN master.item i ON s.item = i.item 
            LEFT JOIN master.gst gst ON i.tax_cat = gst.tax_cat 
                AND i.hsn = gst.hsn AND gst.from_taxpayer_type = 'R' AND gst.to_taxpayer_type = 'R'
            WHERE s.bol_no = :bol_no_param AND s.expected_qty <> '0'
        """)
        
        with postgres_c.connect() as conn:
            items_df = pd.read_sql(rms_sql, con=conn, params={'bol_no_param': bol_no})
        
        if items_df.empty:
            return error_response(error="Failed", status_code=404, details=f"Data not available for BOL No. {bol_no}")

        # Prepare location parameters
        from_loc_code = int(items_df["from_loc"].iloc[0])
        to_loc_code = int(items_df["to_loc"].iloc[0])

        seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,replace(bill_addr, E'\n', '') as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,taxpayer_type,bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{from_loc_code}' """
        buyer_details = f"""select gstin,gst_region,replace(bill_addr, E'\n', '') as bill_addr,bill_city,bill_pincode, loc as TO_LOC,taxpayer_type, bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{to_loc_code}' """

        with postgres_c.connect() as conn:
            seller_df = pd.read_sql(seller_details, con=conn)
            buyer_df = pd.read_sql(buyer_details, con=conn)

        if seller_df['seller_gstin'].values[0] != buyer_df['gstin'].values[0]:
            return error_response(error='Failed', details=f"Tax invoice generation is required for bol_no {bol_no} as buyer and seller GSTINs are not same {from_loc_code}: {seller_df['seller_gstin'].values[0]}, {to_loc_code}: {buyer_df['gstin'].values[0]}", status_code=404)

        # 2. SECURE QUERY: From Location Details
        from_loc_details_sql = text("""
            SELECT bill_state AS floc_state, loc AS floc_code, loc_name AS floc_name, bill_contact_name AS fcontact_name,
            replace(bill_addr, E'\n', '') AS f_addr1, concat(bill_city,',',bill_state,',',bill_country,'-',bill_pincode) AS f_addr2,
            bill_city AS f_bill_city, bill_state AS f_bill_state, bill_pincode AS f_bill_pincode,
            gstin AS f_gstin
            FROM master.loc WHERE loc = :floc_code
        """)
        with postgres_c.connect() as conn:
            from_loc_df = pd.read_sql(from_loc_details_sql, con=conn, params={'floc_code': from_loc_code})

        # 3. SECURE QUERY: To Location Details
        to_loc_details_sql = text("""
            SELECT loc AS tloc_code, loc_name AS tloc_name, ship_contact_name AS tcontact_name,
            replace(ship_addr, E'\n', '') AS to_addr1, concat(ship_city,',',ship_state,',',ship_country,'-',ship_pincode) AS to_addr2,
            ship_city AS t_ship_city, ship_state AS t_ship_state, ship_pincode AS t_ship_pincode,
            gstin AS t_gstin
            FROM master.loc WHERE loc = :tloc_code
        """)
        with postgres_c.connect() as conn:
            to_loc_df = pd.read_sql(to_loc_details_sql, con=conn, params={'tloc_code': to_loc_code})
        
        # --- END DATABASE TRANSACTION ---

        # Data extraction and preparation
        total_invoice_val = items_df['total_val'].sum()
        invoice_date = str(items_df["invoice_date"].iloc[0])
        to_no = items_df["order_no"].iloc[0]
        
        items_df.drop(columns=['from_loc', 'to_loc', 'invoice_date', 'order_no'], errors='ignore', inplace=True)
        ItemList = items_df.to_dict('records')
        
        # Prepare PDF payload dictionary (using safe .iloc[0] access after checking for empty df earlier)
        dc_payload = {
            "action": "generate_challan",
            "user_id": token_data.get('domain_id'),
            "module_name": SUPERTAX_URL_ENV,
            "doc_type": "DCN",
            #"tags": [str(trip_id)],
            "pdf_data": {
                "items": ItemList,
                "total_invoice_val": total_invoice_val,
                "invoice_date": invoice_date,
                "tax_invoice_no": bol_no,
                "request_id": bol_no,
                
                "floc_state": from_loc_df["floc_state"].iloc[0],
                "floc_code": from_loc_df["floc_code"].iloc[0],
                "floc_name": from_loc_df["floc_name"].iloc[0],
                "fcontact_name": from_loc_df["fcontact_name"].iloc[0],
                "f_addr1": from_loc_df["f_addr1"].iloc[0],
                "f_addr2": from_loc_df["f_addr2"].iloc[0],
                "f_bill_city": from_loc_df["f_bill_city"].iloc[0],
                "f_bill_state": from_loc_df["f_bill_state"].iloc[0],
                "f_bill_pincode": from_loc_df["f_bill_pincode"].iloc[0],
                "f_gstin": from_loc_df["f_gstin"].iloc[0],

                "shift_to_loc": to_loc_df["tloc_code"].iloc[0],
                "tloc_code": to_loc_df["tloc_code"].iloc[0],
                "tloc_name": to_loc_df["tloc_name"].iloc[0],
                "tcontact_name": to_loc_df["tcontact_name"].iloc[0],
                "to_addr1": to_loc_df["to_addr1"].iloc[0],
                "to_addr2": to_loc_df["to_addr2"].iloc[0],
                "t_ship_city": to_loc_df["t_ship_city"].iloc[0],
                "t_ship_state": to_loc_df["t_ship_state"].iloc[0],
                "t_ship_pincode": to_loc_df["t_ship_pincode"].iloc[0],
                "t_gstin": to_loc_df["t_gstin"].iloc[0],
            }
        }

        # Sanitize the entire payload
        dc_payload = sanitize_for_json(dc_payload)
        
        # --- LOG REQUEST BEFORE API CALL ---
        user_id = token_data.get('domain_id') if token_data else 'system'
        service = 'generate_delivery_challan'
        source = 'supertax'
        log_id = log_supertax_request(service, source, user_id, dc_payload, postgres_c)

        start_time = datetime.now()
        # Invoke the Supertax Lambda ASYNCHRONOUSLY
        res = requests.post(SUPERTAX_URL, json=dc_payload, headers={"x-api-key": SUPERTAX_API_KEY})
        logger.info(f"invocation of Supertax initiated for delivery challan generation for BOL {bol_no}")

        # Calculate response time
        end_time = datetime.now()
        response_time_ms = int((end_time - start_time).total_seconds() * 1000)
        
        # Parse response
        try:
            response_data = res.json()
        except ValueError:
            response_data = {"error": "Invalid JSON response", "text": res.text}
        
        # --- LOG RESPONSE AFTER API CALL ---
        if log_id:
            log_supertax_response(
                log_id=log_id,
                response_payload=response_data,
                response_time_stamp=end_time,
                postgres_c=postgres_c
            )
        
        logger.info(f"Supertax API response for BOL {bol_no}: status={res.status_code}, time={response_time_ms}ms")
        
        # Return based on status
        # Return based on status
        if response_data.get('status') == 'POSTED' or response_data.get('status') == 'PENDING' or response_data.get('status') == 'SUCCESS':
            return {
                'status': 'Success',
                'bolNo': bol_no,
                'data': response_data
            }
        else:
            return {
                'status': 'Failed',
                'bolNo': bol_no,
                'statusCode': 500
            }
        

    except Exception as e:
        logger.error(f"Error in generate_challan: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=str(e))
    
def generate_single_dc_wrapper(event, bol_no, token_data, trip_id):
    """
    Helper function to adapt the existing logic for threading.
    """
    try:
        # Construct a synthetic event
        mock_event = {
            'queryStringParameters': {'bolNo': str(bol_no)},
            'params': {'querystring': {'bolNo': str(bol_no)}} 
        }
        auth = event.get("headers").get("Authorization")
        result = generate_challan(mock_event, token_data, auth, trip_id)
        
        status = 'PENDING' if result.get('status') == 'Success' else 'Failed'
        
        return {
            'bolNo': bol_no,
            'status': status,
            'url': None
            #'details': result
        }

    except Exception as e:
        logger.error(f"Thread error for BOL {bol_no}: {str(e)}")
        return {
            'bolNo': bol_no,
            'status': 'Failed',
            'error': str(e)
        }

def generate_bulk_dcs(event, token_data=None):
    """
    Generates Delivery Challans for all the shipments in a trip concurrently.
    """
    try:
        # 1. Parse Input
        # Support both proxy (body) and non-proxy (queryStringParameters) inputs
        trip_id = None
        if 'body' in event:
            try:
                body = json.loads(event.get('body', '{}'))
                trip_id = body.get('tripId')
                from_loc = body.get('fromLoc')
            except:
                pass
        
        if not trip_id:
             # Fallback to query params
             query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
             trip_id = query_params.get('tripId')
             from_loc = query_params.get('fromLoc')

        if not trip_id:
            return error_response(
                error="Failed", 
                status_code=400, 
                details="Missing required parameter: tripId"
            )

        # Use employee_id from token_data
        user_id = token_data.get('domain_id') if token_data else 'unknown'

        # 2. Get Distinct BOLs for the Trip
        bol_sql = text(f"""
            SELECT DISTINCT s.bol_no
            FROM {TRAN_SCHEMA}.shipment s
            LEFT JOIN master.loc sl ON s.from_loc = sl.loc
            LEFT JOIN master.loc bl ON s.to_loc = bl.loc
            WHERE s.trip_id = :trip_id
            AND (s.from_loc = ANY(:from_loc)
                            OR s.to_loc = ANY (
                            ARRAY(
                                SELECT DISTINCT loc
                                FROM {HYPERDRIVE_SCHEMA}.trip_track
                                WHERE is_active IS TRUE
                                    AND loc_type = 'stop'
                                    AND trip_id = :trip_id
                            )
                        ))
            AND s.bol_no IS NOT NULL
            AND sl.gstin = bl.gstin
            AND bl.loc_type NOT IN ('SECTOR')
			AND NOT EXISTS (
				SELECT
					1
				FROM
					{SSP_SCHEMA}.transfer_doc td
				WHERE
					td.request_id = s.bol_no
					AND td.doc_type = 'DCN'
			)
        """)
        with postgres_c.connect() as connection:
            bol_df = pd.read_sql(bol_sql, con=connection, params={'trip_id': str(trip_id), 'from_loc': from_loc})

        bol_list = bol_df['bol_no'].tolist()
        
        if not bol_list:
            return error_response(
                error="Failed", 
                status_code=404, 
                details=f"No shipments found for Trip ID {trip_id}"
            )

        logger.info(f"Found {len(bol_list)} BOLs for Trip {trip_id}: {bol_list}. Starting parallel generation.")

        # 3. Execute in Parallel using ThreadPool
        results = []
        with ThreadPoolExecutor(max_workers=10) as executor:
            # Submit all tasks
            future_to_bol = {
                executor.submit(generate_single_dc_wrapper, event, bol, token_data, trip_id): bol 
                for bol in bol_list
            }
            
            # Gather results as they complete
            for future in as_completed(future_to_bol):
                bol = future_to_bol[future]
                try:
                    data = future.result()
                    results.append(data)
                except Exception as exc:
                    logger.error(f"BOL {bol} generated an exception: {exc}")
                    results.append({'bolNo': bol, 'status': 'Failed', 'error': str(exc)})

        # 4. Summarize Results
        success_count = sum(1 for r in results if r['status'] == 'Success')
        
        response_data = {
            "tripId": trip_id,
            "totalBols": len(bol_list),
            "successCount": success_count,
            "failedCount": len(bol_list) - success_count,
            "details": results
        }
        
        res = {
            "statusCode": 200,
            "msg": "Processing Complete",
            "result": response_data
        }
        return to_proxy_response(res)

    except Exception as e:
        logger.error(f"Error in bulk generation: {str(e)}", exc_info=True)
        return error_response(
            error="Failed", 
            status_code=500, 
            details=f"Failed to process bulk Delivery Challans: {str(e)}"
        )