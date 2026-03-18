import json
import pandas as pd
import boto3
import logging
from config import *
from sqlalchemy import text
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from utils.funcs import *

IST = timezone(timedelta(hours=5, minutes=30))
from utils.http_response import *
import io
from collections import defaultdict
import requests

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

def rt_function(s,c,i,ce,ad):
    txtrt = str(s)+"+"+str(c)+"+"+str(i)+"+"+str(ce)+"+"+str(ad)
    # print(txtrt)
    return txtrt

def generate_ewaybill(event, token_data=None, auth=None, trip_id=None):
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo')
    auth = auth
    
    try:
        vendor_query = f"""SELECT sh.bol_no, sh.trip_id, s.supplier, s.sup_name, f.vehicle_num
        FROM {TRAN_SCHEMA}.shipment sh
        LEFT JOIN {HYPERDRIVE_SCHEMA}.trip t ON sh.trip_id = t.trip_id::TEXT
        LEFT JOIN {HYPERDRIVE_SCHEMA}.fleet_mast f ON t.vehicle_id = f.fleet_id
        LEFT JOIN master.supplier s ON f.vendor_id = s.supplier
        WHERE sh.bol_no = '{bol_no}'"""

        with postgres_c.connect() as conn:
            vendor_df = pd.read_sql(vendor_query, con=conn)

        trip_id = None
        if not vendor_df.empty:
            trip_id = vendor_df['trip_id'].iloc[0]

        tName = vendor_df['sup_name'][0]
        tvNum = vendor_df['vehicle_num'][0]
        # irn = response_payload['irn']

        # tName = 'M.NARAYANA REDDY'
        # tvNum = 'TS12UD1249'
        #irn = 'UP14RT1291'
        irn = ''

        rms_query = f"""select s.shipment,s.bol_no,s.ship_date,s.to_loc,s.from_loc, s.item,s.unit_cost,s.expected_qty,i.item_desc as product_name
            from {TRAN_SCHEMA}.shipment s
            left join master.item i ON s.item = i.item 
            where bol_no = '{bol_no}' and expected_qty <> '0'"""
        with postgres_c.connect() as conn:
            df = pd.read_sql(rms_query, con=conn)
        df.columns = df.columns.str.upper()
        df.rename(columns = {'EXPECTED_QTY':'QTY_EXPECTED'}, inplace = True)

        seller_loc = df['FROM_LOC'][0]
        buyer_loc = df['TO_LOC'][0]

        df['FROM_LOC'] = seller_loc
        df['TO_LOC'] = buyer_loc

        seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,replace(bill_addr, E'\n', '') as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,gst_region_desc,sc.state_code as state_code,taxpayer_type 
        from master.loc l
        INNER JOIN master.state_code sc ON l.ship_state = sc.bill_state_code
        where loc = '{seller_loc}' """
        buyer_details = f"""select gstin,gst_region,replace(bill_addr, E'\n', '') as bill_addr,bill_city,bill_pincode, loc as TO_LOC,gst_region_desc,COALESCE(sc.state_code, l.bill_state) as state_code,taxpayer_type
        from master.loc l
        LEFT JOIN master.state_code sc ON l.ship_state = sc.bill_state_code
        where loc = '{buyer_loc}' """
        with postgres_c.connect() as conn:
            seller_df = pd.read_sql(seller_details, con=conn)
            buyer_df = pd.read_sql(buyer_details, con=conn)

        seller_state = seller_df['state_code'][0].upper()
        buyer_state = buyer_df['state_code'][0].upper()

        # seller_state = seller_df['gst_region_desc'][0].upper()
        # buyer_state = buyer_df['gst_region_desc'][0].upper()

        if seller_state == buyer_state:
            subtype = "Others"
            doc_type = "CHL"
            sub_supply_reason = "For Own Used"
        else:
            subtype = "Supply"
            doc_type = "INV"
            sub_supply_reason = "For Own Used"
            
        seller_df.rename(columns = {'from_loc':'FROM_LOC'}, inplace = True)
        buyer_df.rename(columns = {'to_loc':'TO_LOC'}, inplace = True)

        df2 = pd.merge(df,seller_df, how='left',on='FROM_LOC')
        df3 = pd.merge(df2,buyer_df, how='left',on='TO_LOC')

        datetime_object = datetime.date(df['SHIP_DATE'][0])

        df3['Typ'] = "INV"
        df3['SupTyp'] = "B2B"
        df3["LglNm"] = "More Retail Private Limited"
        df3["BUYER_POS"] = df3["gstin"][0][:2]
        df3["Dt"] = datetime.date(df3['SHIP_DATE'][0])
        df3["Seller_LglNm"] = "More Retail Private Limited"
        df3["Buyer_LglNm"] = "More Retail Private Limited"


        item_str = str(tuple(str(i) for i in df3.ITEM.unique())).replace(',)',')')


        item_query = f"""select hsn as HSN , tax_cat as TAX_CAT ,uom as UOM ,item as ITEM from master.item where item in {item_str}"""
        with postgres_c.connect() as conn:
            item_df = pd.read_sql(item_query, con=conn)
        item_cat_str=str(tuple(str(i) for i in item_df.tax_cat.unique())).replace(',)',')')
        item_hsn_str=str(tuple(str(i) for i in item_df.hsn.unique())).replace(',)',')')

        tax_item_query = f"""select igst AS IGST,
                                        cgst AS CGST,
                                        sgst  AS SGST ,cess as CESS ,vat as VAT ,ad_valorem as ADVLRM_AMOUNT,hsn as HSN,tax_cat as TAX_CAT 
                                        from master.gst 
                                        where tax_cat in {item_cat_str} and hsn in {item_hsn_str} and from_taxpayer_type = '{seller_df['taxpayer_type'][0]}'  and to_taxpayer_type= '{buyer_df['taxpayer_type'][0]}'"""


        with postgres_c.connect() as conn:
            tax_df = pd.read_sql(tax_item_query, con=conn)
        tax_df = tax_df.fillna(0)
        if seller_df['seller_gst_region'][0]  == buyer_df['gst_region'][0] : 
            tax_df[['cgst', 'sgst', 'igst', 'cess', 'vat', 'ad_valorem']] = 0
        if seller_df['seller_gst_region'][0]  != buyer_df['gst_region'][0] : 
            tax_df[['cgst', 'sgst']] = 0
                
                
        item_tax_df = pd.merge(item_df, tax_df, how="left", on=["hsn","tax_cat"]) 
        item_tax_df = item_tax_df.fillna(0)
        item_tax_df.columns = item_tax_df.columns.str.upper()

        final_df = pd.merge(df3,item_tax_df,how="left",on = 'ITEM')  # final_df
        final_df.columns = final_df.columns.str.upper()

        final_df = final_df.assign(GST_RATE = lambda x: (x['SGST']+x['CGST']+x['IGST']))
        final_df = final_df.assign(TOTAL_AMNT = lambda x: (x['UNIT_COST'] * x['QTY_EXPECTED']))
        final_df = final_df.assign(SGST_AMNT = lambda x: ((x['SGST']/100)*x['TOTAL_AMNT']))
        final_df = final_df.assign(CGST_AMNT = lambda x: ((x['CGST']/100)*x['TOTAL_AMNT']))
        final_df = final_df.assign(IGST_AMNT = lambda x: ((x['IGST']/100)*x['TOTAL_AMNT']))
        final_df = final_df.assign(CESS_AMNT = lambda x: ((x['CESS']/100)*x['TOTAL_AMNT']))
        # import pdb;pdb.set_trace();
        final_df = final_df.assign(ADVLRM_AMOUNT = lambda x: (x['ADVLRM_AMOUNT'] * x['QTY_EXPECTED']))

        final_df['HSN_CODE']=final_df['HSN'].apply(lambda x: str(x).zfill(8))
        # final_df['HSN_CODE'] = final_df['HSN_CODE'].str[:4]
        final_df['HSN_CODE'] = final_df['HSN_CODE']

        final_df = final_df.assign(ADVLRM_RATE = lambda x : (x['ADVLRM_AMOUNT']/x['TOTAL_AMNT'])*100)
        final_df['TAX_RATE'] = final_df.apply(lambda x : rt_function(x['SGST'],x['CGST'],x['IGST'],x['CESS'],x['ADVLRM_RATE']), axis=1)

        final_df.loc[final_df['UOM'] == "Kg", "UOM"] = "KGS"
        final_df.loc[final_df['UOM'] == "KG", "UOM"] = "KGS"
        final_df.loc[final_df['UOM'] == "EA", "UOM"] = "NUMBERS"
        #final_df.to_csv('befor_1710.csv',index=False)
        final_df = final_df.groupby(['HSN_CODE','PRODUCT_NAME','BOL_NO','SHIP_DATE','SELLER_LGLNM','SELLER_GSTIN','SELLER_BILL_ADDR','SELLER_BILL_CITY','SELLER_BILL_PINCODE','BUYER_LGLNM','GSTIN','BILL_ADDR','BILL_CITY','BILL_PINCODE','TYP','SUPTYP','BUYER_POS','UOM','TAX_RATE','CESS','GST_RATE']).agg({'QTY_EXPECTED':'sum','TOTAL_AMNT':'sum','UNIT_COST':'sum','CESS_AMNT':'sum','SGST_AMNT':'sum','CGST_AMNT':'sum','IGST_AMNT':'sum','ADVLRM_AMOUNT':'sum'}).reset_index()

        final_df['AssessibleValue'] = final_df['TOTAL_AMNT']

        final_df = final_df.assign(UNIT_PRICE = lambda x: (x['TOTAL_AMNT']/x['QTY_EXPECTED']))
        final_df = final_df.assign(TOTAL_ITEM_VALUE = lambda x: ((x['TOTAL_AMNT'])+(((x['GST_RATE'])/100)*x['TOTAL_AMNT'])+x['ADVLRM_AMOUNT']+x['CESS_AMNT']))
        final_df['FINAL_INVOICE_VALUE'] =  final_df['TOTAL_ITEM_VALUE'].sum()
        final_df['TOTAL_ASSESSABLE_VALUE'] =  final_df['TOTAL_AMNT'].sum()
        final_df['TOTAL_CESS_VALUE'] =  final_df['CESS_AMNT'].sum()
        final_df['StateCesAmt'] = 0
        

        final_item_df= final_df[['HSN_CODE','PRODUCT_NAME','QTY_EXPECTED','UOM','UNIT_PRICE','TOTAL_AMNT','AssessibleValue','TAX_RATE','CESS','CESS_AMNT','ADVLRM_AMOUNT','StateCesAmt','TOTAL_ITEM_VALUE','SGST_AMNT','IGST_AMNT','CGST_AMNT']]


        final_item_df.rename(columns = {'HSN_CODE':'hsn_sac','PRODUCT_NAME': 'product_name','QTY_EXPECTED':'qty',
        'UOM':'uqc','UNIT_PRICE':'UnitPrice','TOTAL_AMNT':'txval','AssessibleValue':'AssAmt','TAX_RATE':'rt','CESS':'CesRt','CESS_AMNT':'csamt','SGST_AMNT':'samt',
        'CGST_AMNT':'camt','IGST_AMNT':'iamt','ADVLRM_AMOUNT':'item_other_charges','TOTAL_ITEM_VALUE':'TotItemVal'}, inplace = True)


        final_item_df = final_item_df.assign(tmode='Road')
        final_item_df = final_item_df.assign(tdistance=0)
        final_item_df = final_item_df.assign(ttin='')
        final_item_df = final_item_df.assign(tname=tName)
        final_item_df = final_item_df.assign(tinum=bol_no)
        final_item_df = final_item_df.assign(tdate=datetime.now(IST).strftime("%d/%m/%Y"))
        final_item_df = final_item_df.assign(tvnum=tvNum)
        final_item_df = final_item_df.assign(tvtype='R')
        # final_item_df = final_item_df.assign(product_name='product')
        # final_item_df = final_item_df.assign(desc='desc')
        final_item_df['item_other_charges'] = final_item_df['item_other_charges'].astype(float)
        final_item_df['StateCesAmt'] = final_item_df['StateCesAmt'].astype(float)
        final_item_df['tdistance'] = final_item_df['tdistance'].astype(float)

        final_item_df=final_item_df.round(2)
        ItemList = final_item_df.to_dict('records')

        ewaybillInvoice = {}
        ewaybillInvoice["company_name"] = "More Retail Private Limited"
        ewaybillInvoice["supply_type"] = "Outward"
        ewaybillInvoice["supply_subtype"] = subtype
        ewaybillInvoice["sub_supply_reason"] = sub_supply_reason
        ewaybillInvoice["doc_type"] = doc_type
        ewaybillInvoice["inum"] = bol_no
        ewaybillInvoice["idt"] = datetime_object.strftime('%d/%m/%Y')
        ewaybillInvoice["other_charges"] = round(final_item_df['item_other_charges'].sum(),2) #final_df['ADVLRM_AMOUNT'].sum()
        ewaybillInvoice["val"] =  round(final_df['FINAL_INVOICE_VALUE'][0], 2)
        ewaybillInvoice["vname"] = "More Retail Private Limited"
        ewaybillInvoice["v_address_1"] = final_df['SELLER_BILL_ADDR'][0]
        ewaybillInvoice["v_address_2"] = ""
        ewaybillInvoice["v_place"] = final_df['SELLER_BILL_CITY'][0]
        ewaybillInvoice["v_pin_code"] = final_df['SELLER_BILL_PINCODE'][0]
        ewaybillInvoice["v_state"] = seller_state
        ewaybillInvoice["vtin"] = seller_df['seller_gstin'][0]
        ewaybillInvoice["cname"] = "More Retail Private Limited"
        ewaybillInvoice["ctin"] = buyer_df['gstin'][0]
        ewaybillInvoice["c_address_1"] = buyer_df['bill_addr'][0][:99]
        ewaybillInvoice["c_address_2"] = ""
        ewaybillInvoice["c_place"] = buyer_df['bill_city'][0]
        ewaybillInvoice["c_pin_code"] = buyer_df['bill_pincode'][0]
        ewaybillInvoice["c_state"] = buyer_state
        ewaybillInvoice["items"] = ItemList

        ewaybillInvoiceList = []
        ewaybillInvoiceList.append(ewaybillInvoice)
        
        ewb_payload = {}
        ewb_payload["auto_generate_ewaybill_through_api"] = "true"
        ewb_payload["auto_generate_ewaybill_pdf_through_api"] = "true"
        ewb_payload["gstin"] =seller_df['seller_gstin'][0]
        ewb_payload["invoices"] = ewaybillInvoiceList
        
        payload = {}
        payload["ewb_payload"] = ewb_payload
        payload["user_id"] = token_data.get('domain_id') if token_data else 'system'
        payload["action"] = "generate_ewb"
        payload["module_name"] = SUPERTAX_URL_ENV
        payload["request_id"] = bol_no
        payload["doc_type"] = "EWB"
        #payload["tags"] = [str(trip_id)]

        # Sanitize the entire payload
        payload = sanitize_for_json(payload)
        
        # --- LOG REQUEST BEFORE API CALL ---
        user_id = token_data.get('domain_id') if token_data else 'system'
        service = 'generate_ewaybill'
        source = 'supertax'
        log_id = log_supertax_request(service, source, user_id, payload, postgres_c)

        start_time = datetime.now()
        res = requests.post(SUPERTAX_URL, json=payload, headers={"x-api-key": SUPERTAX_API_KEY})
        logger.info(f"invocation of Supertax initiated for eway-bill generation for BOL {bol_no}")
        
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
        logger.error(f"Error in generate_eway_bill: {str(e)}", exc_info=True)
        return error_response(error="Failed", status_code=500, details=str(e))

def generate_single_ewaybill_wrapper(event, bol_no, token_data, trip_id):
    """
    Helper function to adapt the existing logic for threading.
    It creates a mock event and passes the user_id in claims.
    """
    try:
        # Construct a synthetic event
        mock_event = {
            'queryStringParameters': {'bolNo': str(bol_no)},
            # We don't need to mock complex auth context here if we pass claims explicitly below
            'params': {'querystring': {'bolNo': str(bol_no)}} 
        }
        
        # Construct mock claims
        #mock_claims = {'employee_id': user_id}
        auth = event.get("headers").get("Authorization")
        
        # Call the existing function
        # IMPORTANT: generate_ewaybill must be able to handle the 'claims' argument
        result = generate_ewaybill(mock_event, token_data, auth, trip_id)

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

def generate_bulk_ewaybills(event, token_data=None):
    """
    Generates E-Way Bills for all shipments in a trip concurrently.
    """
    try:
        # 1. Parse Input
        # Support both proxy (body) and non-proxy (queryStringParameters) inputs
        trip_id = None
        from_loc = None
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
            AND bl.loc_type NOT IN ('SECTOR')
			AND NOT EXISTS (
				SELECT
					1
				FROM
					{SSP_SCHEMA}.transfer_doc td
				WHERE
					td.request_id = s.bol_no
					AND td.doc_type = 'EWB'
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
        # max_workers=10 is usually safe for Lambda IO-bound tasks
        with ThreadPoolExecutor(max_workers=10) as executor:
            # Submit all tasks
            future_to_bol = {
                executor.submit(generate_single_ewaybill_wrapper, event, bol, token_data, trip_id): bol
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
            details=f"Failed to process bulk e-way bills: {str(e)}"
        )
    

def generate_excel(json_data):

    try:
        s3 = boto3.client("s3")
        BUCKET_NAME = "more-hyperdrive"

        df = pd.DataFrame(json_data)
        excel_stream = io.BytesIO()
        df.to_excel(excel_stream, index=False)
        excel_stream.seek(0)

        file_name = f"exports/data_{datetime.now(IST).timestamp()}.xlsx"

        s3.put_object(
            Bucket=BUCKET_NAME,
            Key=file_name,
            Body=excel_stream.getvalue(),
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        # Generate a presigned URL valid for 1 hour
        url = s3.generate_presigned_url(
            ClientMethod="get_object",
            Params={"Bucket": BUCKET_NAME, "Key": file_name},
            ExpiresIn=3600
        )
        return url
    except Exception as error:
        print("🐍 File: hyperdrive_trips/eway_bill.py | Line: 471 | generate_excel ~ error",error)
        return None
    

    # return stream 



BAD_CHARS_REGEX = r"[&$#:'?+=\{\[\]–]"


def generate_manual_ewaybill(payload):
    loc = payload.get("loc")
    trip_id = payload.get("trip_id")

    with postgres_c.begin() as connection:

        rms_query = f"""
            SELECT
                shipment,
                bol_no,
                ship_date,
                to_loc,
                from_loc,
                item,
                unit_cost,
                expected_qty
            FROM {TRAN_SCHEMA}.shipment
            WHERE from_loc = %s
              AND trip_id =  %s
              AND expected_qty <> '0'
        """

        df = pd.read_sql_query(
            rms_query,
            con=connection,
            params=(loc, str(trip_id))
        )

        if df.empty:
            return to_proxy_response(error_response("No shipment data found", 404))

        df.columns = df.columns.str.upper()
        df.rename(columns={"EXPECTED_QTY": "QTY_EXPECTED"}, inplace=True)

        seller_loc = df["FROM_LOC"].iloc[0]
        buyer_loc = df["TO_LOC"].iloc[0]

        df["FROM_LOC"] = seller_loc
        df["TO_LOC"] = buyer_loc

        loc_query = """
            SELECT
                l.loc,
                l.gstin,
                l.gst_region,
                l.bill_addr,
                l.bill_city,
                l.bill_pincode,
                l.taxpayer_type,
                s.description AS state_name
            FROM master.loc l
            JOIN fms_prod.state s
              ON s.state = l.ship_state
            WHERE l.loc IN (%s, %s)
        """

        loc_df = pd.read_sql(
            loc_query,
            con=connection,
            params=(int(seller_loc), int(buyer_loc))
        )

        loc_df.columns = loc_df.columns.str.upper()

        seller = loc_df[loc_df["LOC"] == seller_loc].iloc[0]
        buyer = loc_df[loc_df["LOC"] == buyer_loc].iloc[0]

        seller_state = seller["STATE_NAME"].upper()
        buyer_state = buyer["STATE_NAME"].upper()

        subtype, doc_type = (
            ("Others", "Delivery Challan")
            if seller_state == buyer_state
            else ("Supply", "Invoice")
        )

        item_query = """
            SELECT
                item AS ITEM,
                hsn AS HSN,
                tax_cat AS TAX_CAT,
                uom AS UOM,
                item_desc AS DESCRIPTION
            FROM master.item
            WHERE item = ANY(%s)
        """

        items = [str(i) for i in df["ITEM"].unique()]

        item_df = pd.read_sql(
            item_query,
            con=connection,
            params=(items,)
        )
        
        tax_df = pd.read_sql(
            """
            SELECT
                igst AS IGST,
                cgst AS CGST,
                sgst AS SGST,
                cess AS CESS,
                ad_valorem AS ADVLRM_AMOUNT,
                hsn AS HSN,
                tax_cat AS TAX_CAT
            FROM master.gst
            WHERE from_taxpayer_type = %s
              AND to_taxpayer_type = %s
            """,
            con=connection,
            params=(seller["TAXPAYER_TYPE"], buyer["TAXPAYER_TYPE"])
        )

        for _df in (item_df, tax_df):
            _df.columns = _df.columns.str.upper()

        final_df = (
            df.merge(item_df, on="ITEM", how="left")
              .merge(tax_df, on=["HSN", "TAX_CAT"], how="left")
              .fillna(0)
        )

        final_df["TOTAL_AMNT"] = final_df["UNIT_COST"] * final_df["QTY_EXPECTED"]
        final_df["GST_RATE"] = final_df["SGST"] + final_df["CGST"] + final_df["IGST"]
        final_df["CESS_AMNT"] = (final_df["CESS"] / 100) * final_df["TOTAL_AMNT"]
        final_df["HSN_CODE"] = final_df["HSN"].astype(str).str.zfill(8)

        final_df = (
            final_df.groupby(
                ["BOL_NO", "HSN_CODE", "ITEM", "DESCRIPTION", "UOM"],
                as_index=False,
            )
            .agg(
                QTY=("QTY_EXPECTED", "sum"),
                TOTAL_AMNT=("TOTAL_AMNT", "sum"),
                CESS_AMNT=("CESS_AMNT", "sum"),
            )
        )

        final_df["UNIT_PRICE"] = final_df["TOTAL_AMNT"] / final_df["QTY"]
        final_df["TOTAL_ITEM_VALUE"] = final_df["TOTAL_AMNT"] + final_df["CESS_AMNT"]

        final_df["PRODUCT"] = final_df["ITEM"]
        final_df["DOC_NO"] = final_df["BOL_NO"]
        final_df["DOC_TYPE"] = doc_type
        final_df["SUB_TYPE"] = subtype
        final_df["FROM_STATE"] = seller_state
        final_df["TO_STATE"] = buyer_state

        clean_from_addr = (
            str(seller["BILL_ADDR"])
            .replace("&", "")
            .replace("$", "")
            .replace("#", "")
            .replace(":", "")
            .replace("'", "")
            .replace("?", "")
            .replace("+", "")
            .replace("=", "")
            .replace("{", "")
            .replace("[", "")
            .replace("–", "")
        )

        final_df["FROM_ADDRESS1"] = clean_from_addr
        clean_to_addr = (
            str(buyer["BILL_ADDR"])
            .replace("&", "")
            .replace("$", "")
            .replace("#", "")
            .replace(":", "")
            .replace("'", "")
            .replace("?", "")
            .replace("+", "")
            .replace("=", "")
            .replace("{", "")
            .replace("[", "")
            .replace("–", "")
        )

        final_df["TO_ADDRESS1"] = clean_to_addr        
        # final_df["TO_ADDRESS1"] = (
        #     buyer["BILL_ADDR"]
        #     .astype(str)
        #     .str.replace(BAD_CHARS_REGEX, "", regex=True)
        # )

        bol_groups = defaultdict(list)
        for row in final_df.to_dict("records"):
            bol_groups[row["BOL_NO"]].append(row)

        def _gen_excel(bol_no, records):
            url = generate_excel(records)
            return {"bolNo": bol_no, "url": url} if url else None

        files = []

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [
                executor.submit(_gen_excel, bol, rows)
                for bol, rows in bol_groups.items()
            ]

            for f in futures:
                res = f.result()
                if res:
                    files.append(res)

        if not files:
            return to_proxy_response(error_response("E-way bill generation failed", 500))

        return to_proxy_response(
            success_response(
                msg="Updated successfully",
                result={"files": files},
            )
        )


# def generate_manual_ewaybill(payload):
#     loc = payload.get('loc')
#     trip_id = payload.get('trip_id')

#     with postgres_c.begin() as connection:
#         rms_query = f"""select shipment,bol_no,ship_date,to_loc,from_loc, item,unit_cost,expected_qty from {TRAN_SCHEMA}.shipment where from_loc = '{loc}' and trip_id = '{trip_id}' and expected_qty <> '0' """
#         print("🐍 File: hyperdrive_trips/eway_bill.py | Line: 452 | generate_manual_ewaybill ~ rms_query",rms_query)
#         df = pd.read_sql_query(rms_query,con=connection)

#         if df.empty:
#             return to_proxy_response(
#                 error_response("No shipment data found", 404)
#             )

#         df.columns = df.columns.str.upper()
#         df.rename(columns = {'EXPECTED_QTY':'QTY_EXPECTED'}, inplace = True)    

#         seller_loc = df['FROM_LOC'][0]
#         buyer_loc = df['TO_LOC'][0]

#         df['FROM_LOC'] = seller_loc
#         df['TO_LOC'] = buyer_loc

#         seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,bill_addr as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,gst_region_desc,ship_state,taxpayer_type from master.loc where loc = '{seller_loc}' """
#         buyer_details = f"""select gstin,gst_region,bill_addr,bill_city,bill_pincode, loc as TO_LOC,gst_region_desc,ship_state,taxpayer_type from master.loc where loc = '{buyer_loc}' """
        
#         seller_df = pd.read_sql_query(seller_details,con=connection)
#         buyer_df = pd.read_sql_query(buyer_details,con=connection)
        
#         state_details=f"""select * from fms_prod.state"""
#         state_df=pd.read_sql_query(state_details,con=connection)
        
#         seller_df1= pd.merge(seller_df, state_df, left_on="ship_state",right_on="state")
#         buyer_df1=pd.merge(buyer_df,state_df,left_on="ship_state",right_on="state")
        
#         seller_state = seller_df1['description'][0].upper()
#         buyer_state = buyer_df1['description'][0].upper()

#         if seller_state == buyer_state:
#             subtype = "Others"
#             doc_type = "Delivery Challan"
#         else:
#             subtype = "Supply"
#             doc_type = "Invoice"
            

#         seller_df.rename(columns = {'from_loc':'FROM_LOC'}, inplace = True)
#         buyer_df.rename(columns = {'to_loc':'TO_LOC'}, inplace = True)

#         df2 = pd.merge(df,seller_df, how='left',on='FROM_LOC')
#         df3 = pd.merge(df2,buyer_df, how='left',on='TO_LOC')
        
#         datetime_object = datetime.date(df['SHIP_DATE'][0])
        
#         df3['Typ'] = "INV"
#         df3['SupTyp'] = "B2B"
#         df3["LglNm"] = "More Retail Private Limited"
#         df3["BUYER_POS"] = df3["gstin"][0][:2]
#         df3["Dt"] = datetime.date(df3['SHIP_DATE'][0])
#         df3["Seller_LglNm"] = "More Retail Private Limited"
#         df3["Buyer_LglNm"] = "More Retail Private Limited"

#         item_str = str(tuple(str(i) for i in df3.ITEM.unique())).replace(',)',')')

#         item_query = f"""select hsn as HSN , tax_cat as TAX_CAT ,uom as UOM ,item as ITEM, item_desc as DESCRIPTION from master.item where item in {item_str}"""    
#         item_df = pd.read_sql_query(item_query,con=connection)
        
#         item_cat_str=str(tuple(str(i) for i in item_df.tax_cat.unique())).replace(',)',')')
#         item_hsn_str=str(tuple(str(i) for i in item_df.hsn.unique())).replace(',)',')')

#         tax_item_query = f"""select igst AS IGST,
#                                         cgst AS CGST,
#                                         sgst  AS SGST ,cess as CESS ,vat as VAT ,ad_valorem as ADVLRM_AMOUNT,hsn as HSN,tax_cat as TAX_CAT 
#                                         from master.gst 
#                                         where tax_cat in {item_cat_str} and hsn in {item_hsn_str} and from_taxpayer_type = '{seller_df['taxpayer_type'][0]}'  and to_taxpayer_type= '{buyer_df['taxpayer_type'][0]}'"""


#         tax_df = pd.read_sql_query(tax_item_query,con=connection) # tax_df
#         tax_df = tax_df.fillna(0)
        
#         if seller_df['seller_gst_region'][0]  == buyer_df['gst_region'][0] : 
#             tax_df[['cgst', 'sgst', 'igst', 'cess', 'vat', 'ad_valorem']] = 0
#         if seller_df['seller_gst_region'][0]  != buyer_df['gst_region'][0] : 
#             tax_df[['cgst', 'sgst']] = 0

#         item_tax_df = pd.merge(item_df, tax_df, how="left", on=["hsn","tax_cat"]) 
#         item_tax_df = item_tax_df.fillna(0)
#         item_tax_df.columns = item_tax_df.columns.str.upper()
        
#         final_df = pd.merge(df3,item_tax_df,how="left",on = 'ITEM')  # final_df
#         final_df.columns = final_df.columns.str.upper()
        
#         final_df = final_df.assign(GST_RATE = lambda x: (x['SGST']+x['CGST']+x['IGST']))
#         final_df = final_df.assign(TOTAL_AMNT = lambda x: (x['UNIT_COST'] * x['QTY_EXPECTED']))
#         final_df = final_df.assign(SGST_AMNT = lambda x: ((x['SGST']/100)*x['TOTAL_AMNT']))
#         final_df = final_df.assign(CGST_AMNT = lambda x: ((x['CGST']/100)*x['TOTAL_AMNT']))
#         final_df = final_df.assign(IGST_AMNT = lambda x: ((x['IGST']/100)*x['TOTAL_AMNT']))
#         final_df = final_df.assign(CESS_AMNT = lambda x: ((x['CESS']/100)*x['TOTAL_AMNT']))
#         final_df = final_df.assign(ADVLRM_AMOUNT = lambda x: (x['ADVLRM_AMOUNT'] * x['QTY_EXPECTED']))

#         final_df['HSN_CODE']=final_df['HSN'].apply(lambda x: str(x).zfill(8))
#         # final_df['HSN_CODE'] = final_df['HSN_CODE'].str[:4]
#         final_df['HSN_CODE'] = final_df['HSN_CODE']

#         final_df = final_df.assign(ADVLRM_RATE = lambda x : (x['ADVLRM_AMOUNT']/x['TOTAL_AMNT'])*100)
#         final_df['TAX_RATE'] = final_df.apply(lambda x : rt_function(x['SGST'],x['CGST'],x['IGST'],x['CESS'],x['ADVLRM_RATE']), axis=1)

#         final_df.loc[final_df['UOM'] == "Kg", "UOM"] = "KILOGRAMS"
#         final_df.loc[final_df['UOM'] == "KG", "UOM"] = "KILOGRAMS"
#         final_df.loc[final_df['UOM'] == "EA", "UOM"] = "NUMBERS"
#         #final_df.to_csv('befor_1710.csv',index=False)
#         final_df = final_df.groupby(['HSN_CODE','ITEM', 'DESCRIPTION', 'BOL_NO','SHIP_DATE','SELLER_LGLNM','SELLER_GSTIN','SELLER_BILL_ADDR','SELLER_BILL_CITY','SELLER_BILL_PINCODE','BUYER_LGLNM','GSTIN','BILL_ADDR','BILL_CITY','BILL_PINCODE','TYP','SUPTYP','BUYER_POS','UOM','TAX_RATE','CESS','GST_RATE']).agg({'QTY_EXPECTED':'sum','TOTAL_AMNT':'sum','UNIT_COST':'sum','CESS_AMNT':'sum','SGST_AMNT':'sum','CGST_AMNT':'sum','IGST_AMNT':'sum','ADVLRM_AMOUNT':'sum'}).reset_index()

#         final_df['AssessibleValue'] = final_df['TOTAL_AMNT']
    
#         final_df = final_df.assign(UNIT_PRICE = lambda x: (x['TOTAL_AMNT']/x['QTY_EXPECTED']))
#         final_df = final_df.assign(TOTAL_ITEM_VALUE = lambda x: ((x['TOTAL_AMNT'])+(((x['GST_RATE'])/100)*x['TOTAL_AMNT'])+x['ADVLRM_AMOUNT']+x['CESS_AMNT']))
#         final_df['FINAL_INVOICE_VALUE'] =  final_df['TOTAL_ITEM_VALUE'].sum()
#         final_df['TOTAL_ASSESSABLE_VALUE'] =  final_df['TOTAL_AMNT'].sum()
#         final_df['TOTAL_CESS_VALUE'] =  final_df['CESS_AMNT'].sum()
#         final_df['StateCesAmt'] = 0
#         final_item_df= final_df[['HSN_CODE','ITEM','DESCRIPTION','QTY_EXPECTED','UOM','UNIT_PRICE','TOTAL_AMNT','AssessibleValue','TAX_RATE','CESS','CESS_AMNT','ADVLRM_AMOUNT','StateCesAmt','TOTAL_ITEM_VALUE','SGST_AMNT','IGST_AMNT','CGST_AMNT']]

#         final_item_df.rename(columns = {'QTY_EXPECTED':'QTY',
#         'UOM':'UNITS','UNIT_PRICE':'UnitPrice','AssessibleValue':'ASSESSABLE_VALUE','CesRt':'CESS','CESS_AMNT':'CESS_AMOUNT','SGST_AMNT':'SGST_AMOUNT',
#         'CGST_AMNT':'CGST_AMOUNT','IGST_AMNT':'IGST_AMOUNT','ITEM': 'PRODUCT', 'DESCRIPTION':'DESCRIPTION'}, inplace = True)

#         final_item_df["tmode"] = "Road"
#         final_item_df["tdistance"] = 0
#         final_item_df["ttin"] = ''
#         # final_item_df["tname"] = tName
#         final_item_df["tinum"] = final_df["BOL_NO"]
#         final_item_df["tdate"] = datetime.now(IST).strftime("%d/%m/%Y")
#         final_item_df["product_name"] = "Test"
#         final_item_df["desc"] = "desc"
#         final_item_df["FROM_OTHERPARTYNAME"] = "More Retail Private Limited"
#         final_item_df["TO_OTHERPARTYNAME"] = "More Retail Private Limited"
#         final_item_df["SUPPLY_TYPE"] = "Outward"
#         final_item_df["SUB_TYPE"] = subtype
#         final_item_df["DOC_TYPE"] = doc_type
#         final_item_df["DOC_NO"] = final_df["BOL_NO"]
#         final_item_df["DOC_DATE"] = datetime_object.strftime('%d/%m/%Y')
#         final_item_df["TRANSACTION_TYPE"]="Regular"
#         final_item_df["TOTAL_INVOICE_VALUE"] =  round(final_df['FINAL_INVOICE_VALUE'][0], 2)
#         final_item_df["vname"] = "More Retail Private Limited"
#         final_item_df["FROM_ADDRESS1"] = final_df['SELLER_BILL_ADDR'][0]
#         final_item_df["FROM_ADDRESS2"] = ""
#         final_item_df["FROM_PLACE"] = final_df['SELLER_BILL_CITY'][0]
#         final_item_df["FROM_PIN_CODE"] = final_df['SELLER_BILL_PINCODE'][0]
#         final_item_df["FROM_STATE"] = seller_state
#         final_item_df["DISPATCH_STATE"]=seller_state
#         final_item_df["FROM_GSTIN"] = seller_df['seller_gstin'][0]
#         final_item_df["cname"] = "More Retail Private Limited"
#         final_item_df["TO_GSTIN"] = buyer_df['gstin'][0]
#         final_item_df["TO_ADDRESS1"] = buyer_df['bill_addr'][0][:99]
#         final_item_df["TO_ADDRESS2"] = ""
#         final_item_df["TO_PLACE"] = buyer_df['bill_city'][0]
#         final_item_df["TO_PIN_CODE"] = buyer_df['bill_pincode'][0]
#         final_item_df["TO_STATE"] = buyer_state
#         final_item_df["SHIP_TO_STATE"]=buyer_state
#         final_item_df["EINVOICE_APPLICABILITY"]="Not Applicable"
#         final_item_df["EINVOICE_GENERATED"]="Not Applicable"
#         final_item_df["IRN"]="Not Applicable"
#         final_item_df["EWAY_BILL_GENERATION_SOURCE"]="NIC Portal"
#         final_item_df=final_item_df.round(2)
#         print("🐍 File: hyperdrive_trips/eway_bill.py | Line: 669 | generate_manual_ewaybill ~ final_item_df",final_item_df)
#         ItemList = final_item_df.to_dict('records')
#         resultList = ItemList
#         distinct_bol_nos = (final_df["BOL_NO"].dropna().astype(str).unique().tolist())
#         if len(resultList):
#             for data in resultList:
#                 # data['PRODUCT'] = str(data.get('ITEM', '')).strip()
#                 data['DESCRIPTION'] = str(data.get('DESCRIPTION', '')).strip()
#                 data["FROM_ADDRESS1"] = data['FROM_ADDRESS1'].replace("&","").replace("$","").replace("#","").replace("à",'a').replace(":","").replace("'","").replace("?","").replace("+","").replace("=","").replace("{","").replace("[","").replace(" "" ","").replace("–","") if 'FROM_ADDRESS1' in resultList[0] else ""
#                 data["FROM_ADDRESS2"] = data['FROM_ADDRESS2'].replace("&","").replace("$","").replace("#","").replace("à",'a').replace(":","").replace("'","").replace("?","").replace("+","").replace("=","").replace("{","").replace("[","").replace(" "" ","").replace("–","") if 'FROM_ADDRESS2' in resultList[0] else ""
#                 data["TO_ADDRESS1"] = data['TO_ADDRESS1'].replace("&","").replace("$","").replace("#","").replace("à",'a').replace(":","").replace("'","").replace("?","").replace("+","").replace("=","").replace("{","").replace("[","").replace(" "" ","").replace("–","") if 'TO_ADDRESS1' in resultList[0] else ""
#                 data["TO_ADDRESS2"] = data['TO_ADDRESS2'].replace("&","").replace("$","").replace("#","").replace("à",'a').replace(":","").replace("'","").replace("?","").replace("+","").replace("=","").replace("{","").replace("[","").replace(" "" ","").replace("–","") if 'TO_ADDRESS2' in resultList[0] else ""

#         if resultList:
#             bol_wise_records = defaultdict(list)
#             for row in resultList:
#                 bol_no = str(row.get("DOC_NO") or row.get("tinum"))
#                 bol_wise_records[bol_no].append(row)

#             files = []

#             for bol_no, records in bol_wise_records.items():
#                 url = generate_excel(records)
#                 if url:
#                     files.append({
#                         "bolNo": bol_no,
#                         "url": url
#                     })

#             if files:
#                 res = success_response(msg="Updated successfully",result={"files": files})
#             else:
#                 res = error_response("E-way bill generation failed.", 500)
#         else:
#             res = error_response("E-way bill generation failed.", 500)

#         return to_proxy_response(res)


def generate_bulk_ewaybills_partb(event, token_data=None):
    trip_id = event.get('trip_id')
    new_vehicle_no = event.get('vehicle_no')
    from_loc_id = event.get('source')
    reason_code = event.get('reason', 'Due To Transhipment')
    remark = event.get('remark', 'Vehicle Breakdown')
    user_id = token_data.get('domain_id') if token_data else 'system'

    if not trip_id or not new_vehicle_no:
        raise ValueError("Missing tripId or vehicleNo")

    with postgres_c.begin() as connection:
        # Fetch BOL numbers for logging
        bol_sql = text(f"""
            SELECT DISTINCT bol_no
            FROM {TRAN_SCHEMA}.shipment
            WHERE trip_id = :trip_id
            AND from_loc = :from_loc
            AND bol_no IS NOT NULL
        """)
        bol_rows = connection.execute(bol_sql, {'trip_id': str(trip_id), 'from_loc': str(from_loc_id)}).mappings().all()
        bol_list = [r['bol_no'] for r in bol_rows]
        bol_no = bol_list[0] if bol_list else "UNKNOWN"

        if not bol_list:
             raise ValueError(f"No valid BOLs found for trip {trip_id} from location {from_loc_id}")

        loc_sql = text(f"""
            SELECT l.bill_city, s.description as state_name
            FROM master.loc l
            JOIN fms_prod.state s ON l.ship_state = s.state
            WHERE l.loc = :loc
        """)
        loc_row = connection.execute(loc_sql, {"loc": str(from_loc_id)}).mappings().first()
        
        if not loc_row:
             raise ValueError(f"Invalid fromLocId: {from_loc_id}")
        
        from_place = loc_row['bill_city']
        from_state = loc_row['state_name'].upper()

        ewb_sql = text(f"""
            SELECT td.ewb_no, td.request_id
            FROM {SSP_SCHEMA}.transfer_doc td
            WHERE td.request_id IN :bol_list
              AND td.doc_type = 'EWB'
              AND td.status = 'POSTED'
        """)
        ewb_rows = connection.execute(ewb_sql, {"bol_list": tuple(bol_list)}).mappings().all()

    if not ewb_rows:
        logger.info(f"No active E-Way Bills found for trip {trip_id}. Skipping Part B update.")
        raise Exception(f"No active E-Way Bills found for trip {trip_id}")

    ewaybill_list = []
    for row in ewb_rows:
        if not row['ewb_no']: 
            continue
        
        ewaybill_list.append({
            "request_id": row['request_id'],
            "ewaybill_no": str(row['ewb_no']),
            "vehicle_no": new_vehicle_no,
            "from_place": from_place,
            "from_state": from_state,
            "trans_mode": "ROAD",
            "trans_doc_no": row['request_id'],
            "trans_doc_date": datetime.now(IST).strftime("%d/%m/%Y"),
            "reason": reason_code,
            "remark": remark
        })

    if not ewaybill_list:
         raise Exception("No valid EWB numbers found")

    def _single_ewb_partb_update(ewb, user_id, bol_no):
        payload = {
            "action": "update_ewb_partb",
            "user_id": user_id,
            "module_name": "fleet_prod",
            "doc_type": "EWB PartB",
            "ewb_partb_payload": {
                "ewaybill": [ewb]
            }
        }
        payload = sanitize_for_json(payload)
        
        headers = {
            "Content-Type": "application/json",
            "x-api-key": SUPERTAX_API_KEY
        }
        
        # --- LOG REQUEST BEFORE API CALL ---
        print(payload, "PAYLOADD")
        log_id = log_supertax_request('generate_ewaybill', 'supertax', user_id, payload, postgres_c)
        start_time = datetime.now()
        
        try:
            res = requests.post(SUPERTAX_URL, json=payload, headers=headers)
            res.raise_for_status()
            response_data = res.json()
        except requests.exceptions.RequestException as req_err:
            err_details = str(req_err)
            if req_err.response is not None:
                err_details = req_err.response.text
                try:
                    response_data = req_err.response.json()
                except:
                    response_data = {"error": err_details}
            else:
                response_data = {"error": err_details}
            
            end_time = datetime.now()
            if log_id:
                log_supertax_response(log_id=log_id, response_payload=response_data, response_time_stamp=end_time, postgres_c=postgres_c)
            return {"success": False, "error": err_details, "ewb_no": ewb['ewaybill_no']}

        end_time = datetime.now()
        if log_id:
            log_supertax_response(log_id=log_id, response_payload=response_data, response_time_stamp=end_time, postgres_c=postgres_c)
        
        # Check status in response
        is_failed = False
        if isinstance(response_data, list):
            for item in response_data:
                if item.get('status') is False or item.get('status') == 'error':
                    is_failed = True
                    break
        elif isinstance(response_data, dict):
            if response_data.get('status') is False or response_data.get('status') == 'error':
                is_failed = True

        if is_failed:
             return {"success": False, "error": response_data, "ewb_no": ewb['ewaybill_no']}
             
        return {"success": True, "result": response_data, "ewb_no": ewb['ewaybill_no']}

    results = []
    with ThreadPoolExecutor(max_workers=5) as executor:
        future_to_ewb = {executor.submit(_single_ewb_partb_update, ewb, user_id, bol_no): ewb for ewb in ewaybill_list}
        for future in as_completed(future_to_ewb):
            results.append(future.result())
            print(results, "RESULTS")

    failed_results = [r for r in results if not r['success']]
    if failed_results:
        logger.info(f"Part B Update Failed for some EWBs: {failed_results}")
        raise Exception(f"E-way bill Part B update failed for: {', '.join([r['ewb_no'] for r in failed_results])}")

    return {
        "statusCode": 200,
        "msg": "Part B updated successfully",
        "result": results,
        "success": True
    }
