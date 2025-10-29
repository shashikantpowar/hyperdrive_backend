import json
import pandas as pd
import boto3
import logging
import boto3
import json 
import pandas as pd
import logging
from config import *
from sqlalchemy import text
from datetime import datetime

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

# --- Step 1: Initialize Lambda client ---
lambda_client = boto3.client('lambda', region_name='ap-south-1')

def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'msg': message,
        'result': detail
    }


def rt_function(s,c,i,ce,ad):
    txtrt = str(s)+"+"+str(c)+"+"+str(i)+"+"+str(ce)+"+"+str(ad)
    # print(txtrt)
    return txtrt


def update_table(response_payload, bol_no):
    """
    UPSERTs (Update or Insert) the e-way bill path into the trip_documents table.
    It handles both creation of a new record and updating an existing one.
    """
    eway_bill_no = response_payload.get('ewb_no')
    eway_bill_path = response_payload.get('file_location')
    ewb_date = response_payload.get('ewbDate')
    
    upsert_query = text("""
        INSERT INTO hyperdrive_dev.trip_documents (
            bol_no,
            eway_bill_no,
            eway_bill_path,
            ewb_date
        ) VALUES (
            :bol_no,
            :eway_bill_no,
            :eway_bill_path,
            :ewb_date
        )
        ON CONFLICT (bol_no) DO UPDATE
        SET 
            eway_bill_no = EXCLUDED.eway_bill_no,
            eway_bill_path = EXCLUDED.eway_bill_path,
            ewb_date = EXCLUDED.ewb_date
    """)

    with postgres_c.begin() as connection:
        try:
            connection.execute(
                upsert_query,
                {"eway_bill_path": eway_bill_path, "bol_no": bol_no, "ewb_date": ewb_date, "eway_bill_no": eway_bill_no}
            )
            logger.info(f"UPSERT complete for BOL No: {bol_no}. Path: {eway_bill_path}")
        except Exception as e:
            logger.error(f"Failed to execute UPSERT for BOL No {bol_no}: {str(e)}", exc_info=True)
            return _error_response("Database UPSERT failed.", 500, detail=str(e))
        
    return {'statusCode': 200,
        'msg': 'success',
        'result': response_payload
    }


def generate_ewaybill(event, claims=None):
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo')
    
    try:
        vendor_query = f"""select sh.bol_no, sh.trip_id, s.supplier, s.sup_name, f.vehicle_num
        from tran.shipment sh
        left join {HYPERDRIVE_SCHEMA}.trip t ON sh.trip_id = t.trip_id::TEXT
        LEft join {HYPERDRIVE_SCHEMA}.fleet_mast f ON t.vehicle_id = f.fleet_id
        left join master.supplier s ON f.vendor_id = s.supplier
        where sh.bol_no = '{bol_no}'"""


        with postgres_c.begin() as connection:
            vendor_df = pd.read_sql_query(vendor_query, con=connection)
            
        # tName = vendor_df['sup_name'][0]
        # tvNum = vendor_df['vehicle_num'][0]
        # irn = response_payload['irn']

        tName = 'M.NARAYANA REDDY'
        tvNum = 'TS12UD1249'
        #irn = 'UP14RT1291'
        irn = ''

        finalJson = []

        with postgres_c.begin() as connection:
            rms_query = f"""select s.shipment,s.bol_no,s.ship_date,s.to_loc,s.from_loc, s.item,s.unit_cost,s.expected_qty,i.item_desc as product_name
                from tran.shipment s
                left join master.item i ON s.item = i.item 
                where bol_no = '{bol_no}' and expected_qty <> '0'"""
            df = pd.read_sql_query(rms_query, connection)
            df.columns = df.columns.str.upper()
        df.rename(columns = {'EXPECTED_QTY':'QTY_EXPECTED'}, inplace = True)

        seller_loc = df['FROM_LOC'][0]
        buyer_loc = df['TO_LOC'][0]

        df['FROM_LOC'] = seller_loc
        df['TO_LOC'] = buyer_loc

        with postgres_c.begin() as connection:
            seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,bill_addr as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,gst_region_desc,ship_state,taxpayer_type from master.loc where loc = '{seller_loc}' """
            buyer_details = f"""select gstin,gst_region,bill_addr,bill_city,bill_pincode, loc as TO_LOC,gst_region_desc,ship_state,taxpayer_type from master.loc where loc = '{buyer_loc}' """
            seller_df = pd.read_sql_query(seller_details,con=connection)
            buyer_df = pd.read_sql_query(buyer_details,con=connection)

        seller_state = seller_df['gst_region_desc'][0].upper()
        buyer_state = buyer_df['gst_region_desc'][0].upper()

        if seller_state == buyer_state:
            subtype = "Others"
            doc_type = "e-way bill"
            sub_supply_reason = "For Own Used"
        else:
            subtype = "Supply"
            doc_type = "Invoice"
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


        with postgres_c.begin() as connection:
            item_query = f"""select hsn as HSN , tax_cat as TAX_CAT ,uom as UOM ,item as ITEM from master.item where item in {item_str}"""
            item_df = pd.read_sql_query(item_query,con=connection)
            item_cat_str=str(tuple(str(i) for i in item_df.tax_cat.unique())).replace(',)',')')
            item_hsn_str=str(tuple(str(i) for i in item_df.hsn.unique())).replace(',)',')')

            tax_item_query = f"""select igst AS IGST,
                                            cgst AS CGST,
                                            sgst  AS SGST ,cess as CESS ,vat as VAT ,ad_valorem as ADVLRM_AMOUNT,hsn as HSN,tax_cat as TAX_CAT 
                                            from master.gst 
                                            where tax_cat in {item_cat_str} and hsn in {item_hsn_str} and from_taxpayer_type = '{seller_df['taxpayer_type'][0]}'  and to_taxpayer_type= '{buyer_df['taxpayer_type'][0]}'"""


            tax_df = pd.read_sql_query(tax_item_query,con=connection)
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
        final_item_df = final_item_df.assign(tdate=datetime.now().strftime("%d/%m/%Y"))
        final_item_df = final_item_df.assign(tvnum=tvNum)
        final_item_df = final_item_df.assign(tvtype='R')
        final_item_df = final_item_df.assign(product_name='product')
        final_item_df = final_item_df.assign(desc='desc')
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
        payload["user_id"] = int(419287)
        payload["action"] = "generate_ewb"
        payload["module_name"] = "hyperdrive_uat"
        payload["to_no"] = bol_no

        response = lambda_client.invoke(
            FunctionName='supertax',          # Replace with your Lambda function name
            InvocationType='RequestResponse', # Wait for result
            Payload=json.dumps(payload)
        )

        # --- Step 4: Parse response ---
        response_payload = json.loads(response['Payload'].read().decode('utf-8'))

        print(json.dumps(response_payload, indent=2))

        if response_payload.get('status') == 'success':
            return update_table(response_payload, bol_no)
        else:
            return _error_response("Failed to generate e-way bill", response_payload.get('statusCode', 500), response_payload.get('result'))

    except Exception as e:
        logger.error(f"Error in generate_eway_bill: {str(e)}", exc_info=True)
        return _error_response("Failed to generate e-way bill", 500, detail=str(e))