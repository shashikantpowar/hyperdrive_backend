import json
import pandas as pd
import logging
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

def generate_pdf_payload(bol_no):

    with postgres_c.begin() as connection:
        # 1. SECURE QUERY: Item and Shipment Details
        rms_sql = text(f"""
            SELECT
                s.item, i.item_desc, i.hsn, i.uom, ROUND(s.unit_cost,2) AS rate,
                s.expected_qty AS qty,
                ROUND(s.unit_cost * s.expected_qty,2) AS taxable_val,
                ROUND(s.unit_cost * s.expected_qty,2) AS ass_amt,
                ROUND(COALESCE(gst.igst, 0),2) AS igst_pr,
                ROUND(COALESCE(gst.igst, 0) * s.unit_cost * s.expected_qty / 100,2) AS igst_amt,
                ROUND(s.unit_cost * s.expected_qty + COALESCE(gst.igst, 0) * s.unit_cost * s.expected_qty / 100,2) AS total_val,
                s.from_loc, s.to_loc, COALESCE(s.invoice_date, CURRENT_DATE)::DATE AS invoice_date, s.order_no
            FROM {TRAN_SCHEMA}.shipment s
            LEFT JOIN master.item i ON s.item = i.item
            LEFT JOIN master.gst gst ON i.tax_cat = gst.tax_cat
                AND i.hsn = gst.hsn AND gst.from_taxpayer_type = 'R' AND gst.to_taxpayer_type = 'R'
            WHERE s.bol_no = :bol_no_param AND s.expected_qty <> '0'
        """)
        
        items_df = pd.read_sql(rms_sql, con=connection, params={'bol_no_param': bol_no})
        
        if items_df.empty:
            return error_response(error='Failed', details=f"Data not available for BOL No. {bol_no}", status_code=404)
        
        # Prepare location parameters
        from_loc_code = int(items_df["from_loc"].iloc[0])
        to_loc_code = int(items_df["to_loc"].iloc[0])
        
        # 2. SECURE QUERY: From Location Details
        from_loc_details_sql = text("""
            SELECT bill_state AS floc_state, loc AS floc_code, loc_name AS floc_name, bill_contact_name AS fcontact_name,
            replace(bill_addr, E'\n', '') AS f_addr1, concat(bill_city,',',bill_state,',',bill_country,'-',bill_pincode) AS f_addr2,
            bill_city AS f_bill_city, bill_state AS f_bill_state, bill_pincode AS f_bill_pincode,
            gstin AS f_gstin
            FROM master.loc WHERE loc = :floc_code
        """)
        from_loc_df = pd.read_sql(from_loc_details_sql, con=connection, params={'floc_code': from_loc_code})

        # 3. SECURE QUERY: To Location Details
        to_loc_details_sql = text("""
            SELECT loc AS tloc_code, loc_name AS tloc_name, ship_contact_name AS tcontact_name,
            replace(ship_addr, E'\n', '') AS to_addr1, concat(ship_city,',',ship_state,',',ship_country,'-',ship_pincode) AS to_addr2,
            ship_city AS t_ship_city, ship_state AS t_ship_state, ship_pincode AS t_ship_pincode,
            gstin AS t_gstin
            FROM master.loc WHERE loc = :tloc_code
        """)
        to_loc_df = pd.read_sql(to_loc_details_sql, con=connection, params={'tloc_code': to_loc_code})
    
    # --- END DATABASE TRANSACTION ---

    # Data extraction and preparation
    total_invoice_val = items_df['total_val'].sum()
    invoice_date = str(items_df["invoice_date"].iloc[0])
    to_no = items_df["order_no"].iloc[0]
    
    items_df.drop(columns=['from_loc', 'to_loc', 'invoice_date', 'order_no'], errors='ignore', inplace=True)
    ItemList = items_df.to_dict('records')
    
    # Prepare PDF payload dictionary (using safe .iloc[0] access after checking for empty df earlier)
    pdf_data = {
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
            "tcontact_name": to_loc_df["tcontact_name"].iloc[0],
            "to_addr1": to_loc_df["to_addr1"].iloc[0],
            "to_addr2": to_loc_df["to_addr2"].iloc[0],
            "t_ship_city": to_loc_df["t_ship_city"].iloc[0],
            "t_ship_state": to_loc_df["t_ship_state"].iloc[0],
            "t_ship_pincode": to_loc_df["t_ship_pincode"].iloc[0],
            "t_gstin": to_loc_df["t_gstin"].iloc[0],
        }

    return pdf_data
    

def generate_tax_invoice(event, token_data=None, auth=None):

    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo')
    auth = auth
    
    try:
        pdf_data = generate_pdf_payload(bol_no)
        rms_query = f"""select shipment,bol_no, ship_date::date,to_loc,from_loc, item,unit_cost,expected_qty from {TRAN_SCHEMA}.shipment where bol_no = '{bol_no}' and expected_qty <> '0'"""

        with postgres_c.begin() as connection:
            df = pd.read_sql(rms_query, con=connection)
            if len(df) == 0:
                return error_response(error='Failed', details=f"Data not available for bol_no {bol_no}", status_code=404)
            df.columns = df.columns.str.upper()
            df.rename(columns = {'EXPECTED_QTY':'QTY_EXPECTED'}, inplace = True)

        seller_loc = int(df['FROM_LOC'][0])
        buyer_loc = int(df['TO_LOC'][0])

        seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,replace(bill_addr, E'\n', '') as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,taxpayer_type,bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{seller_loc}' """
        buyer_details = f"""select gstin,gst_region,replace(bill_addr, E'\n', '') as bill_addr,bill_city,bill_pincode, loc as TO_LOC,taxpayer_type, bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{buyer_loc}' """

        with postgres_c.begin() as connection:
            seller_df = pd.read_sql_query(seller_details,con=connection)
            buyer_df = pd.read_sql_query(buyer_details,con=connection)

        if seller_df['seller_gstin'].values[0] == buyer_df['gstin'].values[0]:
            return error_response(error='Failed', details=f"Tax invoice generation is not required for bol_no {bol_no} as buyer and seller GSTINs are the same {seller_loc}: {seller_df['seller_gstin'].values[0]}, {buyer_loc}: {buyer_df['gstin'].values[0]}", status_code=404)

        seller_df.rename(columns = {'from_loc':'FROM_LOC'}, inplace = True)
        buyer_df.rename(columns = {'to_loc':'TO_LOC'}, inplace = True)

        df2 = pd.merge(df,seller_df, how='left',on='FROM_LOC')
        df3 = pd.merge(df2,buyer_df, how='left',on='TO_LOC')

        datetime_object = df['SHIP_DATE'][0]

        DocDtls = {"Typ": "INV", "No": bol_no,
                "Dt": datetime_object.strftime('%d/%m/%Y')}
        df3['Typ'] = "INV"
        df3['SupTyp'] = "B2B"
        df3["LglNm"] = "More Retail Private Limited"
        df3["BUYER_POS"] = df3["gstin"][0][:2]
        df3["Dt"] = df3['SHIP_DATE'][0]
        df3["Seller_LglNm"] = "More Retail Private Limited"
        df3["Buyer_LglNm"] = "More Retail Private Limited"

        SellerDtls = {"Gstin": seller_df['seller_gstin'][0], "LglNm": "More Retail Private Limited",
                "Addr1": seller_df['seller_bill_addr'][0][:99], "Addr2": "",
                "Loc": seller_df['seller_bill_city'][0], "Pin": seller_df['seller_bill_pincode'][0],
                "Em": seller_df['em'][0], "Ph": seller_df['ph'][0], "State": seller_df['state'][0], "TrdNm": seller_df['trdnm'][0]}

        BuyerDtls = {"Gstin": buyer_df['gstin'][0], "LglNm": "More Retail Private Limited",
            "Addr1": buyer_df['bill_addr'][0][:99], "Addr2": "",
            "Loc": buyer_df['bill_city'][0], "Pin": buyer_df['bill_pincode'][0], "Pos": buyer_df['gstin'][0][:2],
            "Em": buyer_df['em'][0], "Ph": buyer_df['ph'][0], "State": buyer_df['state'][0], "TrdNm": buyer_df['trdnm'][0]}

        item_str = str(tuple(str(i) for i in df3.ITEM.unique())).replace(',)',')')
        
        item_query = f"""select item_desc AS PrdDesc, hsn as HSN , tax_cat as TAX_CAT ,uom as UOM ,item as ITEM from master.item where item in {item_str}"""    
        with postgres_c.begin() as connection:
            item_df = pd.read_sql_query(item_query,con=connection)

        item_cat_str=str(tuple(str(i) for i in item_df.tax_cat.unique())).replace(',)',')')
        item_hsn_str=str(tuple(str(i) for i in item_df.hsn.unique())).replace(',)',')')

        tax_item_query = f"""select igst AS IGST,
                                        cgst AS CGST,
                                        sgst  AS SGST ,cess as CESS ,vat as VAT ,ad_valorem as ADVLRM_AMOUNT,hsn as HSN,tax_cat as TAX_CAT 
                                        from master.gst 
                                        where tax_cat in {item_cat_str} and hsn in {item_hsn_str} and from_taxpayer_type = '{seller_df['taxpayer_type'][0]}'  and to_taxpayer_type= '{buyer_df['taxpayer_type'][0]}'"""

        with postgres_c.begin() as connection:
            tax_df = pd.read_sql_query(tax_item_query,con=connection)

        tax_df = tax_df.fillna(0)
        if seller_df['seller_gst_region'][0]  == buyer_df['gst_region'][0] : 
            tax_df[['cgst', 'sgst', 'igst', 'cess', 'vat', 'ad_valorem']] = 0
        if seller_df['seller_gst_region'][0]  != buyer_df['gst_region'][0] : 
            tax_df[['cgst', 'sgst']] = 0

        item_tax_df = pd.merge(item_df, tax_df, how="left", on=["hsn","tax_cat"])
        item_tax_df.columns = item_tax_df.columns.str.upper()

        final_df = pd.merge(df3,item_tax_df,how="left",on = 'ITEM')
        final_df=final_df.fillna(0)
        final_df.columns = final_df.columns.str.upper()
        final_df = final_df.assign(GST_RATE = lambda x: (x['SGST']+x['CGST']+x['IGST']))
        final_df = final_df.assign(TOTAL_AMNT = lambda x: (x['UNIT_COST'] * x['QTY_EXPECTED']))
        final_df = final_df.assign(CESS_AMNT = lambda x: ((x['CESS']/100)*x['TOTAL_AMNT']))
        final_df = final_df.assign(ADVLRM_AMOUNT = lambda x: (x['ADVLRM_AMOUNT'] * x['QTY_EXPECTED']))

        final_df['HSN_CODE']=final_df['HSN'].apply(lambda x: str(x).zfill(8))
        final_df['HSN_CODE'] = final_df['HSN_CODE']

        final_df = final_df.assign(TAX_RATE = lambda x : x['SGST']+x['CGST']+x['IGST']+x['CESS'])

        final_df = final_df.assign(IS_SERVICE = lambda x:"Y" if len(str(x['HSN']))<=6 else "N")
        final_df.loc[final_df['UOM'] == "Kg", "UOM"] = "KGS"
        final_df.loc[final_df['UOM'] == "KG", "UOM"] = "KGS"
        final_df.loc[final_df['UOM'] == "EA", "UOM"] = "NOS"
        final_df = final_df.groupby(['HSN_CODE','BOL_NO','SHIP_DATE','SELLER_LGLNM','SELLER_GSTIN','SELLER_BILL_ADDR','SELLER_BILL_CITY','SELLER_BILL_PINCODE','BUYER_LGLNM','GSTIN','BILL_ADDR','BILL_CITY','BILL_PINCODE','TYP','SUPTYP','BUYER_POS','UOM','TAX_RATE','IS_SERVICE','CGST','SGST','IGST','PRDDESC', 'CESS','GST_RATE']).agg({'QTY_EXPECTED':'sum','TOTAL_AMNT':'sum','UNIT_COST':'sum','CESS_AMNT':'sum','ADVLRM_AMOUNT':'sum'}).reset_index()

        final_df['AssessibleValue'] = final_df['TOTAL_AMNT']
        final_df = final_df.assign(UNIT_PRICE = lambda x: (x['TOTAL_AMNT']/x['QTY_EXPECTED']))
        final_df = final_df.assign(TOTAL_ITEM_VALUE = lambda x: ((x['TOTAL_AMNT'])+(((x['GST_RATE'])/100)*x['TOTAL_AMNT'])+x['ADVLRM_AMOUNT']+x['CESS_AMNT']))
        final_df['FINAL_INVOICE_VALUE'] =  final_df['TOTAL_ITEM_VALUE'].sum()
        final_df['TOTAL_ASSESSABLE_VALUE'] =  final_df['TOTAL_AMNT'].sum()
        final_df['TOTAL_CESS_VALUE'] =  final_df['CESS_AMNT'].sum()
        final_df['SlNo'] = range(1,len(final_df)+1)
        final_df['StateCesAmt'] = 0
        final_df['TOTAL_ADVLRM_AMOUNT'] =  final_df['ADVLRM_AMOUNT'].sum()
        final_df = final_df.assign(CgstAmt = lambda x: (x['TOTAL_AMNT']*x['CGST']/100))
        final_df = final_df.assign(SgstAmt = lambda x: (x['TOTAL_AMNT']*x['SGST']/100))
        final_df = final_df.assign(IgstAmt = lambda x: (x['TOTAL_AMNT']*x['IGST']/100))

        final_item_df= final_df[['SlNo', 'IS_SERVICE','HSN_CODE', 'PRDDESC','QTY_EXPECTED','UOM','UNIT_PRICE','TOTAL_AMNT','AssessibleValue', 'CGST', 'SGST','IGST','CgstAmt','SgstAmt','IgstAmt','GST_RATE','CESS','CESS_AMNT','ADVLRM_AMOUNT','StateCesAmt','TOTAL_ITEM_VALUE']]


        final_item_df = final_item_df.assign(
        CesNonAdvlAmt=0,              
        OthChrg=0,                   
        StateCesAmt=0,                
        StateCesNonAdvlAmt=0,
        StateCesRt=0.0,
        disc_val=0
        )

        final_item_df.rename(columns = {'SlNo':'SlNo', 'IS_SERVICE':'IsServc','HSN_CODE':'HsnCd','QTY_EXPECTED':'Qty',
        'UOM':'Unit','UNIT_PRICE':'UnitPrice','TOTAL_AMNT':'TotAmt','AssessibleValue':'AssAmt','CGST' : 'CgstAmt', 'SGST' : 'SgstAmt', 'IGST' : 'IgstAmt','GST_RATE':'GstRt','CESS':'CesRt','CESS_AMNT':'CesAmt',
        'PRDDESC' : 'PrdDesc', 'disc_val' : 'Discount','ADVLRM_AMOUNT':'CesNonAdvlAmt','TOTAL_ITEM_VALUE':'TotItemVal'}, inplace = True)

        final_item_df=final_item_df.round(2)
 
        ItemList = final_item_df.to_dict('records')

        ValDtls = {"AssVal": round(final_df['TOTAL_ASSESSABLE_VALUE'][0], 2), "TotInvVal": round(final_df['FINAL_INVOICE_VALUE'][0], 2),
                        "CesVal": round((final_df["TOTAL_CESS_VALUE"][0]+final_df['TOTAL_ADVLRM_AMOUNT'][0]),2), "StCesVal": 0}

        invoice_payload = {
        "action": "generate_tax_invoice",
        "user_id": token_data.get('domain_id') if token_data else 'system',
        "module_name": SUPERTAX_URL_ENV,
        "doc_type": "INV",
        "pdf_data": pdf_data,
        "stax_payload": {
            "invoices": [{
                "CustDocNo": bol_no,
                "TranDtls": {
                    "SupTyp": "B2B",
                    "TaxSch": "GST"
                },
                "DocDtls": DocDtls,
                "SellerDtls": SellerDtls,
                "BuyerDtls": BuyerDtls,
                "ItemList": ItemList,
                "ValDtls": ValDtls
            }]
        }
        }

        # Sanitize the entire payload
        invoice_payload = sanitize_for_json(invoice_payload)
        
        # --- LOG REQUEST BEFORE API CALL ---
        user_id = token_data.get('domain_id') if token_data else 'system'
        service = 'generate_tax'
        source = 'supertax'
        log_id = log_supertax_request(service, source, user_id, invoice_payload, postgres_c)

        print("before supertax api call")
        start_time = datetime.now()
        res = requests.post(SUPERTAX_URL, json=invoice_payload, headers={"x-api-key": SUPERTAX_API_KEY})
        logger.info(f"invocation of Supertax initiated for tax_invoice generation for BOL {bol_no}")
        print("response****")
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
        logger.exception("Error generating tax invoice")
        return error_response("Failed to generate tax invoice", 500, str(e))

def generate_single_tax_invoice_wrapper(event, bol_no, token_data):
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
        # IMPORTANT: generate_tax_invoice must be able to handle the 'claims' argument
        result = generate_tax_invoice(mock_event, token_data, auth)
        
        # Check result status
        status = 'PENDING' if result.get('status') == 'Success' else 'Failed'
        
        return {
            'bolNo': bol_no,
            'status': status,
            'url': None
            #'details': result
        }
        #return result
    except Exception as e:
        logger.error(f"Thread error for BOL {bol_no}: {str(e)}")
        return {
            'bolNo': bol_no,
            'status': 'Failed',
            'error': str(e)
        }

def generate_bulk_tax_invoices(event, token_data=None):
    """
    Generates Tax Invoices for all shipments in a trip concurrently.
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
            AND sl.gstin <> bl.gstin
        """)
        
        with postgres_c.begin() as connection:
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
                executor.submit(generate_single_tax_invoice_wrapper, event, bol, token_data): bol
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