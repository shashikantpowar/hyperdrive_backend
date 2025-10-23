import ast
import requests
import json
import pandas as pd
import boto3
import logging
import os
from datetime import datetime
from sqlalchemy import text
from util import snack_to_camel_case
import math
import numpy as np
from config import *

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

lambda_client = boto3.client('lambda', region_name='ap-south-1')

def _error_response(message, status_code, detail=None):
    """Standardized error response format."""
    return {
        'statusCode': status_code,
        'body': json.dumps({
            'msg': 'error',
            'result': detail or message
        })
    }

def generate_irn(event, claims=None):
    """
    Generates the e-invoice (IRN) payload by fetching shipment, item, and tax details,
    performing financial calculations, and invoking the 'supertax' Lambda function.
    """
    logger.info("Starting IRN generation process.")
    
    try:
        # 1. Parameter Extraction and Validation
        query_params = event.get('queryStringParameters', {}) or event.get('params', {}).get('querystring', {})
        bolno = query_params.get('bolno') or '2001800127' # Fallback for demo/testing
        user_id = int(419287) # Hardcoded User ID for the target system

        # 2. SECURE DB Queries and Initial Data Fetch
        with postgres_c.begin() as connection:
            # Query 1: Get BOL details
            rms_sql = text("""
                SELECT shipment, bol_no, ship_date, to_loc, from_loc, item, unit_cost, expected_qty 
                FROM tran.shipment 
                WHERE bol_no = :bol_no AND expected_qty <> '0'
            """)
            df_shipment = pd.read_sql(rms_sql, con=connection, params={'bol_no': bolno})

            if df_shipment.empty:
                return _error_response(f"Shipment data not available for BOL No. {bolno}", 404)
            
            # Prepare data for next query
            seller_loc = df_shipment['from_loc'].iloc[0]
            buyer_loc = df_shipment['to_loc'].iloc[0]
            item_list = df_shipment.item.unique().tolist()
            
            # Query 2 & 3: Fetch Location Details (Seller & Buyer)
            loc_details_sql = text("""
                SELECT 
                    gstin, gst_region, bill_addr, bill_city, bill_pincode, 
                    loc, taxpayer_type, bill_state AS State, 
                    '8108138000' AS Ph, 'contactus@moreretail.in' AS Em, 
                    loc_name AS TrdNm
                FROM master.loc 
                WHERE loc IN (:seller_loc, :buyer_loc)
            """)
            df_loc_details = pd.read_sql(loc_details_sql, con=connection, params={'seller_loc': seller_loc, 'buyer_loc': buyer_loc})
            
            # Query 4: Fetch Item Details (for HSN, Tax Category, UOM)
            item_sql = text("""
                SELECT item_desc AS PrdDesc, hsn AS HSN, tax_cat AS TAX_CAT, uom AS UOM, item AS ITEM 
                FROM master.item 
                WHERE item = ANY(:item_list)
            """)
            item_df = pd.read_sql(item_sql, con=connection, params={'item_list': item_list})

        # Separate location data
        seller_df = df_loc_details[df_loc_details['loc'] == seller_loc].reset_index(drop=True)
        buyer_df = df_loc_details[df_loc_details['loc'] == buyer_loc].reset_index(drop=True)
        
        # 3. Fetch Tax Details (Requires separate transaction if using a different DB/Schema)
        tax_item_sql = text("""
            SELECT 
                igst AS IGST, cgst AS CGST, sgst AS SGST, cess AS CESS, 
                vat AS VAT, ad_valorem AS ADVLRM_AMOUNT, hsn AS HSN, tax_cat AS TAX_CAT 
            FROM master.gst 
            WHERE tax_cat = ANY(:tax_cat_list) 
            AND hsn = ANY(:hsn_list)
            AND from_taxpayer_type = :seller_tax_type
            AND to_taxpayer_type = :buyer_tax_type
        """)
        
        tax_params = {
            'tax_cat_list': item_df['TAX_CAT'].unique().tolist(),
            'hsn_list': item_df['HSN'].unique().tolist(),
            'seller_tax_type': seller_df['taxpayer_type'].iloc[0],
            'buyer_tax_type': buyer_df['taxpayer_type'].iloc[0]
        }
        
        with postgres_c.begin() as connection:
            tax_df = pd.read_sql(tax_item_sql, con=connection, params=tax_params)

        # 4. Pandas Merging and Calculation
        tax_df = tax_df.fillna(0).apply(lambda x: x.astype(str).str.upper() if x.dtype == 'object' else x)
        item_df.columns = item_df.columns.str.upper()
        
        item_tax_df = pd.merge(item_df, tax_df, how="left", on=["HSN","TAX_CAT"])
        
        # Initial merge to get all details together
        df_shipment['FROM_LOC'] = df_shipment['FROM_LOC'].astype(str)
        df_shipment['TO_LOC'] = df_shipment['TO_LOC'].astype(str)
        
        final_df = pd.merge(df_shipment, item_tax_df, how="left", on='ITEM')
        final_df = final_df.fillna(0)
        
        # --- Tax Adjustment (IGST/CGST/SGST based on region) ---
        seller_region = seller_df['gst_region'].iloc[0]
        buyer_region = buyer_df['gst_region'].iloc[0]
        
        if seller_region == buyer_region:
            final_df['IGST'] = 0
        else:
            final_df['CGST'] = 0
            final_df['SGST'] = 0
            
        # 5. Calculation and Grouping
        final_df['GST_RATE'] = final_df[['SGST', 'CGST', 'IGST']].sum(axis=1)
        final_df['TOTAL_AMNT'] = final_df['UNIT_COST'] * final_df['QTY_EXPECTED']
        final_df['CESS_AMNT'] = (final_df['CESS'] / 100) * final_df['TOTAL_AMNT']
        final_df['ADVLRM_AMOUNT'] = final_df['ADVLRM_AMOUNT'] * final_df['QTY_EXPECTED']

        final_df['HSN_CODE'] = final_df['HSN'].apply(lambda x: str(x).zfill(8))
        final_df['TAX_RATE'] = final_df['GST_RATE'] + final_df['CESS']
        final_df['IS_SERVICE'] = np.where(final_df['HSN'].astype(str).str.len() <= 6, "Y", "N")
        final_df.loc[final_df['UOM'].isin(["Kg", "KG"]), "UOM"] = "KGS"
        final_df.loc[final_df['UOM'] == "EA", "UOM"] = "NOS"
        
        # Grouping (Aggregation is required for final payload)
        group_cols = ['HSN_CODE', 'BOL_NO', 'SHIP_DATE', 'SELLER_GSTIN', 'SELLER_BILL_ADDR', 'SELLER_BILL_CITY', 'SELLER_BILL_PINCODE', 'BUYER_LGLNM', 'GSTIN', 'BILL_ADDR', 'BILL_CITY', 'BILL_PINCODE', 'TYP', 'SUPTYP', 'BUYER_POS', 'UOM', 'TAX_RATE', 'IS_SERVICE', 'CGST', 'SGST', 'IGST', 'PRDDESC', 'CESS', 'GST_RATE']
        
        final_df_grouped = final_df.groupby(group_cols).agg({
            'QTY_EXPECTED': 'sum', 'TOTAL_AMNT': 'sum', 'UNIT_COST': 'sum', 
            'CESS_AMNT': 'sum', 'ADVLRM_AMOUNT': 'sum'
        }).reset_index()

        # Final Calculations on Grouped Data
        final_df_grouped['AssessibleValue'] = final_df_grouped['TOTAL_AMNT']
        final_df_grouped['UNIT_PRICE'] = final_df_grouped['TOTAL_AMNT'] / final_df_grouped['QTY_EXPECTED']
        final_df_grouped['TOTAL_ITEM_VALUE'] = final_df_grouped['TOTAL_AMNT'] + \
            (final_df_grouped['GST_RATE'] / 100 * final_df_grouped['TOTAL_AMNT']) + \
            final_df_grouped['ADVLRM_AMOUNT'] + final_df_grouped['CESS_AMNT']
        
        # Summary Values
        total_inv_val = final_df_grouped['TOTAL_ITEM_VALUE'].sum()
        total_assessable_val = final_df_grouped['TOTAL_AMNT'].sum()
        total_cess_val = final_df_grouped['CESS_AMNT'].sum()
        total_advlrm_amount = final_df_grouped['ADVLRM_AMOUNT'].sum()
        
        final_df_grouped['SlNo'] = range(1, len(final_df_grouped) + 1)
        
        # 6. Build Payload Dictionaries
        DocDtls = {"Typ": "INV", "No": bolno, "Dt": final_df_grouped['SHIP_DATE'].iloc[0].strftime('%d/%m/%Y')}
        
        SellerDtls = {
            "Gstin": seller_df['gstin'].iloc[0], "LglNm": "More Retail Private Limited",
            "Addr1": seller_df['bill_addr'].iloc[0][:99], "Addr2": "",
            "Loc": seller_df['bill_city'].iloc[0], "Pin": seller_df['bill_pincode'].iloc[0],
            "Em": seller_df['Em'].iloc[0], "Ph": seller_df['Ph'].iloc[0], "State": seller_df['State'].iloc[0], "TrdNm": seller_df['TrdNm'].iloc[0]
        }
        
        BuyerDtls = {
            "Gstin": buyer_df['gstin'].iloc[0], "LglNm": "More Retail Private Limited",
            "Addr1": buyer_df['bill_addr'].iloc[0][:99], "Addr2": "",
            "Loc": buyer_df['bill_city'].iloc[0], "Pin": buyer_df['bill_pincode'].iloc[0], 
            "Pos": buyer_df['gstin'].iloc[0][:2], "Em": buyer_df['Em'].iloc[0], 
            "Ph": buyer_df['Ph'].iloc[0], "State": buyer_df['State'].iloc[0], "TrdNm": buyer_df['TrdNm'].iloc[0]
        }

        # Format ItemList
        final_item_df = final_df_grouped.assign(
            CesNonAdvlAmt=0, OthChrg=0, StateCesAmt=0, StateCesNonAdvlAmt=0, StateCesRt=0.0, disc_val=0
        )
        final_item_df.rename(columns = {
            'SlNo':'SlNo', 'IS_SERVICE':'IsServc','HSN_CODE':'HsnCd','QTY_EXPECTED':'Qty',
            'UOM':'Unit','UNIT_PRICE':'UnitPrice','TOTAL_AMNT':'TotAmt','AssessibleValue':'AssAmt',
            'CGST':'CgstAmt', 'SGST':'SgstAmt', 'IGST':'IgstAmt','GST_RATE':'GstRt','CESS':'CesRt',
            'CESS_AMNT':'CesAmt','PRDDESC':'PrdDesc', 'disc_val':'Discount','ADVLRM_AMOUNT':'CesNonAdvlAmt',
            'TOTAL_ITEM_VALUE':'TotItemVal'
        }, inplace = True)

        final_item_df = final_item_df[['SlNo', 'IsServc', 'HsnCd', 'PrdDesc', 'Qty', 'Unit', 'UnitPrice', 'TotAmt', 
                                       'AssAmt', 'CgstAmt', 'SgstAmt', 'IgstAmt', 'GstRt', 'CesRt', 'CesAmt', 
                                       'CesNonAdvlAmt', 'StateCesAmt', 'StateCesNonAdvlAmt', 'TotItemVal']].round(2)
        
        ItemList = final_item_df.to_dict('records')

        ValDtls = {
            "AssVal": round(total_assessable_val, 2),
            "CesVal": round(total_cess_val + total_advlrm_amount, 2),
            "CgstVal": round(final_df_grouped['CGST'].iloc[0] * total_assessable_val / 100, 2), # Simplified CGST calculation
            "IgstVal": round(final_df_grouped['IGST'].iloc[0] * total_assessable_val / 100, 2), # Simplified IGST calculation
            "OthChrg": 0, "RndOffAmt": 0,
            "SgstVal": round(final_df_grouped['SGST'].iloc[0] * total_assessable_val / 100, 2), # Simplified SGST calculation
            "StCesVal": 0,
            "TotInvVal": round(total_inv_val, 2)
        }
        
        EwbDtls = {
            "TransId": str(bolno), "TransName": "", "TransMode": "ROAD",
            "Distance": "0", "TransDocNo": "", "TransDocDt": "", "VehNo": "",
            "VehType": "", "IsEWayBillIntegrated": "false"
        }
        
        # 7. Final Payload Construction and Invocation
        payload_for_supertax = {
            "user_id": user_id,
            "body": {
                "invoices": [
                    {
                        "CustDocNo": bolno,
                        "ApplicationName": f"{APP_NAME}",
                        "TranDtls": {"SupTyp": "B2B", "TaxSch": "GST"},
                        "DocDtls": DocDtls, 
                        "SellerDtls": SellerDtls, 
                        "BuyerDtls": BuyerDtls,
                        "ItemList": ItemList,
                        "PayDtls": {},
                        "EwbDtls": EwbDtls, 
                        "ValDtls": ValDtls
                    }
                ]
            }
        }
        
        # Invoke the Supertax Lambda
        response = lambda_client.invoke(
            FunctionName='supertax',
            InvocationType='RequestResponse',
            Payload=json.dumps(payload_for_supertax)
        )

        # Parse response
        response_payload = json.loads(response['Payload'].read().decode('utf-8'))
        logger.info(f"Supertax Lambda response received: {response_payload}")

        return response_payload

    except Exception as e:
        logger.error(f"Error in generate_irn: {str(e)}", exc_info=True)
        return _error_response("Failed to generate IRN", 500, str(e))