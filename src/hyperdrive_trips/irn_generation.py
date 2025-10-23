import ast
import requests
import json
import pandas as pd
import boto3
import logging
import numpy as np
import boto3
import json 
from datetime import datetime
import pandas as pd
import logging
from config import *
import math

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

def generate_irn(event, claims=None):
    # Function implementation goes here
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bolno = query_params.get('bolno', '2001800127')
    finalJson = []
    rms_query = f"""select shipment,bol_no, ship_date::date,to_loc,from_loc, item,unit_cost,expected_qty from tran.shipment where bol_no = '{bolno}' and expected_qty <> '0'"""

    with postgres_c.begin() as connection:
        df = pd.read_sql(rms_query, con=connection)
        if len(df) == 0:
            return _error_response(f"Data not available for bol_no {bolno}", 404)
        df.columns = df.columns.str.upper()
        df.rename(columns = {'EXPECTED_QTY':'QTY_EXPECTED'}, inplace = True)

    seller_loc = int(df['FROM_LOC'][0])
    buyer_loc = int(df['TO_LOC'][0])

    seller_details = f"""select gstin as seller_gstin,gst_region as seller_gst_region,bill_addr as seller_bill_addr ,bill_city as seller_bill_city ,bill_pincode as seller_bill_pincode,loc as FROM_LOC,taxpayer_type,bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{seller_loc}' """
    buyer_details = f"""select gstin,gst_region,bill_addr,bill_city,bill_pincode, loc as TO_LOC,taxpayer_type, bill_state as State,'8108138000' as Ph, 'contactus@moreretail.in' as Em, loc_name as TrdNm from master.loc where loc = '{buyer_loc}' """
    
    with postgres_c.begin() as connection:
        seller_df = pd.read_sql_query(seller_details,con=connection)
        buyer_df = pd.read_sql_query(buyer_details,con=connection)

    seller_df.rename(columns = {'from_loc':'FROM_LOC'}, inplace = True)
    buyer_df.rename(columns = {'to_loc':'TO_LOC'}, inplace = True)

    df2 = pd.merge(df,seller_df, how='left',on='FROM_LOC')
    df3 = pd.merge(df2,buyer_df, how='left',on='TO_LOC')


    TranDtls = {"SupTyp": "B2B", "TaxSch": "GST"}
    datetime_object = df['SHIP_DATE'][0]

    DocDtls = {"Typ": "INV", "No": bolno,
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
        tax_df = pd.read_sql_query(tax_item_query,con=connection) # tax_df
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
    
    final_item_df= final_df[['SlNo', 'IS_SERVICE','HSN_CODE', 'PRDDESC','QTY_EXPECTED','UOM','UNIT_PRICE','TOTAL_AMNT','AssessibleValue', 'CGST', 'SGST','IGST', 'GST_RATE','CESS','CESS_AMNT','ADVLRM_AMOUNT','StateCesAmt','TOTAL_ITEM_VALUE']]
    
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

    ValDtls =  {
            "AssVal": round(final_df['TOTAL_ASSESSABLE_VALUE'][0], 2),
            "CesVal": round((final_df["TOTAL_CESS_VALUE"][0]+final_df['TOTAL_ADVLRM_AMOUNT'][0]),2),
            "CgstVal": 0,  
            "IgstVal": 0,
            "OthChrg": 0,
            "RndOffAmt": 0,
            "SgstVal": 0,
            "StCesVal": 0,
            "TotInvVal": round(final_df['FINAL_INVOICE_VALUE'][0], 2)
        }
    
    PayDtls = {}
    
    EwbDtls = {
    "TransId": str(bolno),
    "TransName": "",
    "TransMode": "ROAD",
    "Distance": "0",
    "TransDocNo": "",
    "TransDocDt": "",
    "VehNo": "",
    "VehType": "",
    "IsEWayBillIntegrated": "false"
}
    
    payload = {
    "user_id": int(419287),
    "body": {
        "invoices": [
        {
            "CustDocNo": bolno,
            "ApplicationName": "POSTMAN",
            "TranDtls": TranDtls,
            "DocDtls": DocDtls,
            "SellerDtls": SellerDtls ,
            "BuyerDtls": BuyerDtls,
            "ItemList": ItemList,
            "PayDtls": PayDtls,
            "EwbDtls": EwbDtls,
            "ValDtls": ValDtls
        }
        ]
    }
}
    
    payload = {"rawPath": "/", "body" : json.dumps(payload)}
    
    response = lambda_client.invoke(
    FunctionName='supertax',          # Replace with your Lambda function name
    InvocationType='RequestResponse', # Wait for result
    Payload=json.dumps(payload)
)

    # --- Step 4: Parse response ---
    response_payload = json.loads(response['Payload'].read().decode('utf-8'))

    print(response_payload)
    return response_payload