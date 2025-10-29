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

def update_table(response_payload, bol_no):
    """
    UPSERTs (Update or Insert) the delivery challan path into the trip_documents table.
    It handles both creation of a new record and updating an existing one.
    """
    file_location = response_payload.get('file_location')
    
    upsert_query = text("""
        INSERT INTO hyperdrive_dev.trip_documents (
            bol_no,
            delivery_challan_path
        ) VALUES (
            :bol_no,
            :file_location
        )
        ON CONFLICT (bol_no) DO UPDATE
        SET 
            delivery_challan_path = EXCLUDED.delivery_challan_path
    """)

    with postgres_c.begin() as connection:
        try:
            connection.execute(
                upsert_query,
                {"file_location": file_location, "bol_no": bol_no}
            )
            logger.info(f"UPSERT complete for BOL No: {bol_no}. Path: {file_location}")
        except Exception as e:
            logger.error(f"Failed to execute UPSERT for BOL No {bol_no}: {str(e)}", exc_info=True)
            return _error_response("Database UPSERT failed.", 500, detail=str(e))
        
    return {'statusCode': 200,
        'msg': 'success',
        'result': response_payload
    }

def generate_challan(event, claims=None):
    
    query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
    bol_no = query_params.get('bolNo', '2001800127')
    
    try:
        with postgres_c.begin() as connection:
            # 1. SECURE QUERY: Item and Shipment Details
            rms_sql = text("""
                SELECT 
                    s.item, i.item_desc, i.hsn, i.uom, ROUND(s.unit_cost,2) AS rate, 
                    ROUND(s.unit_cost * s.expected_qty,2) AS taxable_val, 
                    ROUND(COALESCE(gst.igst, 0),2) AS igst_pr, 
                    ROUND(COALESCE(gst.igst, 0) * s.unit_cost * s.expected_qty / 100,2) AS igst_amt,
                    ROUND(s.unit_cost * s.expected_qty + COALESCE(gst.igst, 0) * s.unit_cost * s.expected_qty / 100,2) AS total_val,
                    s.from_loc, s.to_loc, COALESCE(s.invoice_date, CURRENT_DATE)::DATE AS invoice_date, s.order_no
                FROM tran.shipment s
                LEFT JOIN master.item i ON s.item = i.item 
                LEFT JOIN master.gst gst ON i.tax_cat = gst.tax_cat 
                    AND i.hsn = gst.hsn AND gst.from_taxpayer_type = 'R' AND gst.to_taxpayer_type = 'R'
                WHERE s.bol_no = :bol_no_param AND s.expected_qty <> '0'
            """)
            
            items_df = pd.read_sql(rms_sql, con=connection, params={'bol_no_param': bol_no})
            
            if items_df.empty:
                return _error_response(f"Data not available for BOL No. {bol_no}", 404)
            
            # Prepare location parameters
            from_loc_code = int(items_df["from_loc"].iloc[0])
            to_loc_code = int(items_df["to_loc"].iloc[0])
            
            # 2. SECURE QUERY: From Location Details
            from_loc_details_sql = text("""
                SELECT bill_state AS floc_state, loc AS floc_code, loc_name AS floc_name, bill_contact_name AS fcontact_name,
                bill_addr AS f_addr1, concat(bill_city,',',bill_state,',',bill_country,'-',bill_pincode) AS f_addr2,
                bill_city AS f_bill_city, bill_state AS f_bill_state, bill_pincode AS f_bill_pincode,
                gstin AS f_gstin
                FROM master.loc WHERE loc = :floc_code
            """)
            from_loc_df = pd.read_sql(from_loc_details_sql, con=connection, params={'floc_code': from_loc_code})

            # 3. SECURE QUERY: To Location Details
            to_loc_details_sql = text("""
                SELECT loc AS tloc_code, loc_name AS tloc_name, ship_contact_name AS tcontact_name,
                ship_addr AS to_addr1, concat(ship_city,',',ship_state,',',ship_country,'-',ship_pincode) AS to_addr2,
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
        dc_payload = {
            "action": "generate_challan",
            "user_id": int(419287),
            "module_name": "hyperdrive_uat",
            "pdf_data": {
                "items": ItemList,
                "total_invoice_val": total_invoice_val,
                "invoice_date": invoice_date,
                "tax_invoice_no": bol_no,
                "to_no": to_no,
                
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
        }
        
        # Invoke the Supertax Lambda
        response = lambda_client.invoke(
            FunctionName='supertax',
            InvocationType='RequestResponse', 
            Payload=json.dumps(dc_payload, indent=4, default=str)
        )
        
        response_payload = json.loads(response['Payload'].read().decode('utf-8'))

        print(json.dumps(response_payload, indent=2))
        
        if response_payload.get('status') == 'success':
            return update_table(response_payload, bol_no)
        else:
            return _error_response("Failed to generate delivery challan", response_payload.get('statusCode', 500), response_payload.get('result'))

    except Exception as e:
        logger.error(f"Error in generate_challan: {str(e)}", exc_info=True)
        return _error_response("Failed to generate delivery challan", 500, detail=str(e))