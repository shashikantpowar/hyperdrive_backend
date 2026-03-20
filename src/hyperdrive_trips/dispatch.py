import json
import pandas as pd
import boto3
import logging
from config import *
from sqlalchemy import text
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from utils.funcs import *
from utils.constants import TRIP_VIEW, TRIP_WRITE, SUCCESS
from auth import require_scope, require_scope_for_any_location, is_user_authorized_for_trip, require_scope_or_location

IST = timezone(timedelta(hours=5, minutes=30))
from utils.http_response import *
import io
import requests

# Setup logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)


@require_scope_or_location([TRIP_WRITE])
def unloaded_lpn_store(event, token_data=None, _is_global=False, _allowed_locations=None):

    trip_id = event.get('queryStringParameters', {}).get('trip_id')
    loc = event.get('queryStringParameters', {}).get('loc')
    store = event.get('queryStringParameters', {}).get('store')

    loc_type_query = f"SELECT DISTINCT loc_type FROM master.loc WHERE loc = '{loc}'"
    loc_type_result = pd.read_sql(text(loc_type_query), con=postgres_c)
    is_transit_wh = not loc_type_result.empty and loc_type_result.iloc[0]['loc_type'] == 'TRANSIT_WH'

    shipment_join = ""
    extra_condition = ""
    if is_transit_wh:
        shipment_join = f"""
            INNER JOIN {TRAN_SCHEMA}.shipment sh 
                ON sh.carton = sl.lpn 
                AND sl.item = sh.item 
                AND sh.status in ('R','C') 
                AND sl.loc = sh.to_loc
        """
        extra_condition = "OR (sh.received_date >= CURRENT_DATE - 5)"
    
    #Get LPN details from stock_ledger table
    sql=f"""SELECT sl.lpn,
                   sl.loc,
                   sl.store,
                   sl.stock_on_hand AS qty,
                   sl.item,
                   CASE WHEN sl.lpn_type='Al' THEN 'TUB' ELSE 'CASE' END AS type,
                   i.net_weight::float AS net_weight
            FROM {WMS_SCHEMA}.stock_ledger sl 
                 LEFT JOIN {WMS_SCHEMA}.dispatch d ON sl.yellow_lpn=d.yellow_lpn AND sl.order_no=d.order_no AND sl.item=d.item AND sl.store=d.store AND sl.lpn=d.lpn
                 INNER JOIN master.item i ON sl.item=i.item 
                 INNER JOIN master.loc l ON l.loc=sl.store 
                 {shipment_join}
            WHERE sl.loc={loc} AND sl.wh_loc='Store_Bay_Area' AND 
                  sl.store={store} 
                  AND (sl.create_date>=CURRENT_DATE-5 {extra_condition} OR ( l.open_date>CURRENT_DATE-10 AND sl.lpn IN (
                      SELECT
    					sl.lpn FROM {WMS_SCHEMA}.stock_ledger sl
            				LEFT JOIN {WMS_SCHEMA}.dispatch d ON sl.yellow_lpn = d.yellow_lpn
            					AND sl.order_no = d.order_no
            					AND sl.item = d.item
            					AND sl.store = d.store
            					AND sl.lpn = d.lpn
            			WHERE
            				sl.loc = {loc}
            				AND sl.wh_loc = 'Store_Bay_Area'
            				AND sl.store = {store} 
            				AND d.dispatch_flag IS NULL
            			ORDER BY
            				sl.create_date ASC
            			LIMIT 4000 ))
			     )
                  AND d.dispatch_flag IS NULL"""
    print("unloading_lpn_store query",sql)
    lpn_store_df=pd.read_sql(sql,postgres_c)
    
    if len(lpn_store_df) == 0:
        return {'status': 'error','error_message': 'LPN Store details not available'}

    # Calculate item quantity weight
    lpn_store_df['item_qty_weight'] = lpn_store_df.apply(
        lambda x: (x['qty'] * x['net_weight'] if pd.notnull(x['qty']) and pd.notnull(x['net_weight']) else 0), axis=1
    )
    calculated_weight = lpn_store_df['item_qty_weight'].sum()

    res_df=lpn_store_df[['lpn','type','qty']].groupby(['lpn','type'])['qty'].sum().reset_index()
    res_df['qty']=res_df.apply(lambda x: (1 if x['type']=='TUB' or x['type']=='CASE' else x['qty']), axis=1)
    print('res_df', res_df)

    sql=f"""SELECT ROUND(SUM(COALESCE(d.lpn_qty, 0) * COALESCE(i.net_weight, 0)::numeric) OVER (), 2) AS total_weight
            FROM {WMS_SCHEMA}.dispatch d 
            INNER JOIN master.item i ON d.item=i.item
            WHERE d.trip_id='{trip_id}'"""
    net_weight_df=pd.read_sql(sql,postgres_c)
    total_weight=0
    print('net_weight_df', net_weight_df)
    if len(net_weight_df)>0:
        total_weight=net_weight_df['total_weight'][0]

    return {
            'status': 'success',
            'body': res_df.to_dict("records"),
            "store":store,
            "trip_id":trip_id,
            "total_weight": 1 if total_weight == 0 else total_weight,
            "lpn_count":len(res_df.loc[pd.isnull(res_df['lpn'])==False])
        }