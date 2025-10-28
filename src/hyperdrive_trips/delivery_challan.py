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
from sqlalchemy import text, insert, MetaData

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
    file_location = response_payload.get('file_location')
    with postgres_c.begin() as connection:
        update_query = f"""
            UPDATE {HYPERDRIVE_SCHEMA}.trip_documents
            SET delivery_challan_path = :file_location
            WHERE bol_no = :bol_no
        """
        connection.execute(
            text(update_query),
            {"file_location": file_location, "bol_no": bol_no}
        )
        logger.info(f"Updated delivery challan path for BOL No: {bol_no}")
        
    return {'statusCode': 200,
        'msg': 'success',
        'result': response_payload
    }

def generate_challan(event, claims=None):
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo', '2001800127')


    with postgres_c.begin() as connection:
        rms_query = f"""select s.item, i.item_desc, i.hsn, i.uom, ROUND(s.unit_cost,2) as rate, ROUND(s.unit_cost*s.expected_qty,2)
        as taxable_val, ROUND(COALESCE(gst.igst, 0),2) as igst_pr, ROUND(gst.igst*s.unit_cost*s.expected_qty/100,2) as igst_amt,
        ROUND(s.unit_cost*s.expected_qty + s.unit_cost*s.expected_qty + gst.igst*s.unit_cost*s.expected_qty/100,2) as total_val,
        s.from_loc, s.to_loc, COALESCE(s.invoice_date, CURRENT_DATE)::DATE AS invoice_date, s.order_no
                from tran.shipment s
                left join master.item i ON s.item = i.item 
                left join master.gst gst ON i.tax_cat = gst.tax_cat 
                    AND i.hsn = gst.hsn AND gst.from_taxpayer_type = 'R' and gst.to_taxpayer_type = 'R'
                left join master.loc fl ON s.from_loc = fl.loc 
                left join master.loc tl ON s.to_loc = tl.loc 
                where bol_no = '{bol_no}' and expected_qty <> '0'"""
        items_df = pd.read_sql_query(rms_query, connection)
        
        from_loc_details = f"""select bill_state as floc_state,loc as floc_code, loc_name as floc_name, bill_contact_name as fcontact_name,
        bill_addr as f_addr1, concat(bill_city,',',bill_state,',',bill_country,'-',bill_pincode) as f_addr2,
        bill_city as f_bill_city, bill_state as f_bill_state, bill_pincode as f_bill_pincode,
        gstin as f_gstin
        from master.loc where loc={items_df["from_loc"][0]}"""
        from_loc_df = pd.read_sql_query(from_loc_details, connection)

        to_loc_details = f"""select loc as tloc_code,loc_name as tloc_name, ship_contact_name as tcontact_name,
        ship_addr as to_addr1, concat(ship_city,',',ship_state,',',ship_country,'-',ship_pincode) as to_addr2,
        ship_city as t_ship_city, ship_state as t_ship_state, ship_pincode as t_ship_pincode,
        gstin as t_gstin
        from master.loc where loc={items_df["to_loc"][0]}"""
        to_loc_df = pd.read_sql_query(to_loc_details, connection)
        
        
    total_invoice_val =  items_df['total_val'].sum()
    invoice_date = str(items_df["invoice_date"][0])
    to_no = items_df["order_no"][0]
    
    items_df.drop(['from_loc', 'to_loc', 'invoice_date', 'order_no'], axis=1, inplace=True)
    ItemList = items_df.to_dict('records')
    
    dc_payload = {
        "action": "generate_challan",
        "user_id": int(419287), # update with actual user id post authentication integration
        "module_name": "hyperdrive_uat",
        "pdf_data": {
        "items": ItemList,
        "total_invoice_val": total_invoice_val,
        "invoice_date": invoice_date,
        "tax_invoice_no": bol_no,
        "to_no": to_no,
            
        "floc_state": from_loc_df["floc_state"][0],
        "floc_code": from_loc_df["floc_code"][0],
        "floc_name": from_loc_df["floc_name"][0],
        "fcontact_name": from_loc_df["fcontact_name"][0],
        "f_addr1": from_loc_df["f_addr1"][0],
        "f_addr2": from_loc_df["f_addr2"][0],
        "f_bill_city": from_loc_df["f_bill_city"][0],
        "f_bill_state": from_loc_df["f_bill_state"][0],
        "f_bill_pincode": from_loc_df["f_bill_pincode"][0],
        "f_gstin": from_loc_df["f_gstin"][0],

        "shift_to_loc": to_loc_df["tloc_code"][0],
        "tloc_code": to_loc_df["tloc_code"][0],
        "tcontact_name": to_loc_df["tcontact_name"][0],
        "to_addr1": to_loc_df["to_addr1"][0],
        "to_addr2": to_loc_df["to_addr2"][0],
        "t_ship_city": to_loc_df["t_ship_city"][0],
        "t_ship_state": to_loc_df["t_ship_state"][0],
        "t_ship_pincode": to_loc_df["t_ship_pincode"][0],
        "t_gstin": to_loc_df["t_gstin"][0],
    }
    }
    
    response = lambda_client.invoke(
    FunctionName='supertax',
    InvocationType='RequestResponse', 
    Payload=json.dumps(dc_payload, indent=4, default=str)
    )
    
    response_payload = json.loads(response['Payload'].read().decode('utf-8'))

    print(json.dumps(response_payload, indent=2))
    
    if response_payload.get('status') == 'success':
        update_table(response_payload)
    else:
        return _error_response("Failed to generate delivery challan", response_payload.get('statusCode'), response_payload.get('result'))