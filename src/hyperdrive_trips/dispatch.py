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
from collections import defaultdict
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

    loc_type_query = f"SELECT DISTINCT loc_type FROM master.loc WHERE loc = '{event['queryStringParameters']['locCode']}'"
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
            WHERE sl.loc={request_df['loc']} AND sl.wh_loc='Store_Bay_Area' AND 
                  sl.store={request_df['store']} 
                  AND (sl.create_date>=CURRENT_DATE-5 {extra_condition} OR ( l.open_date>CURRENT_DATE-10 AND sl.lpn IN (
                      SELECT
    					sl.lpn FROM {WMS_SCHEMA}.stock_ledger sl
            				LEFT JOIN {WMS_SCHEMA}.dispatch d ON sl.yellow_lpn = d.yellow_lpn
            					AND sl.order_no = d.order_no
            					AND sl.item = d.item
            					AND sl.store = d.store
            					AND sl.lpn = d.lpn
            			WHERE
            				sl.loc = {request_df['loc']}
            				AND sl.wh_loc = 'Store_Bay_Area'
            				AND sl.store = {request_df['store']} 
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
    trip_id=request_df['trip_id']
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
            "route":request_df['route'],
            "store":request_df['store'],
            "trip_id":trip_id,
            "total_weight": 1 if total_weight == 0 else total_weight,
            "lpn_count":len(res_df.loc[pd.isnull(res_df['lpn'])==False])
        }

def dispatch_insert(request_df):
    
    df=pd.json_normalize(request_df).explode('details')
    dataDf=pd.json_normalize(json.loads(df.to_json(orient='records')))
    dataDf.columns = [col.replace('details.', '') for col in dataDf.columns]
    dataDf=dataDf.rename(columns={'user_id':'modify_id'})
    
    sql=f"""SELECT filename
            FROM {interface_schema}.sim_filelog 
            WHERE file_status='processing' AND filename='{request_df['trip_id']}' AND type='tocre_trip'"""
    processing_df=pd.read_sql(sql,postgres_c)
    if len(processing_df)>0:
        return {'status':'invalid', 'error_message': 'Dispatch request already in processing'}
    
    sql=f"""SELECT filename 
            FROM {interface_schema}.sim_filelog 
            WHERE file_status='processed' AND filename='{request_df['trip_id']}' AND type='tocre_trip'"""
    processed_df=pd.read_sql(sql,postgres_c)
    print('processed_df_start')
    print(processed_df)
    print('processed_df_end')
    sql=f"""SELECT DISTINCT store 
            FROM {WMS_SCHEMA}.dispatch 
            WHERE trip_id='{request_df['trip_id']}' AND dispatch_flag=TRUE"""
    dispatched_df=pd.read_sql(sql,postgres_c)
    if len(dispatched_df)>0 or len(processed_df)>0:
        return {'status':'invalid', 'error_message': 'Trip is already submitted'}
    
    sql=f"""DELETE FROM {WMS_SCHEMA}.dispatch 
            WHERE trip_id='{request_df['trip_id']}' AND store={request_df['store']}"""
    with postgres_c.begin() as connection:
        connection.execute(text(sql).execution_options(autocommit=True))
    if 'type' not in dataDf:
        return {'status':'success', 'body': dataDf.to_dict("records")}
    bulk_df=dataDf.loc[dataDf['type']=='CASE'].copy()
    lpn_count=0
    if len(bulk_df)>0:
        lpn_str=str(tuple(str(i) for i in bulk_df.lpn.unique())).replace(',)',')')
        loc_str=str(tuple(int(i) for i in bulk_df['loc'].unique())).replace(',)',')')
        store_str=str(tuple(int(i) for i in bulk_df.store.unique())).replace(',)',')')
        sql=f"""SELECT DISTINCT sl.loc,sl.order_no,sl.item,sl.store,sl.lpn,sl.yellow_lpn,sl.stock_on_hand
                FROM {WMS_SCHEMA}.stock_ledger sl 
                INNER JOIN master.loc l ON l.loc=sl.store
                LEFT JOIN {WMS_SCHEMA}.dispatch d ON sl.yellow_lpn=d.yellow_lpn AND sl.order_no=d.order_no AND sl.item=d.item AND sl.store=d.store AND sl.lpn=d.lpn
                WHERE sl.loc IN {loc_str} AND sl.store IN {store_str} AND sl.lpn IN {lpn_str}
                        AND sl.wh_loc='Store_Bay_Area' AND sl.lpn_type='White' 
                        AND (sl.create_date>=CURRENT_DATE-5 OR l.open_date>CURRENT_DATE-10)
                        AND d.dispatch_flag IS NULL"""
        bulk_lpn_df=pd.read_sql(sql,postgres_c)
        print(bulk_lpn_df)
        if len(bulk_lpn_df)>0:
            lpn_count=1
            merged_df = bulk_df.merge(bulk_lpn_df,how='inner',on=['loc','store','lpn']).rename(columns={"qty":"lpn_qty","type":"lpn_type"})
            merged_df['lpn_type']='White'
            merged_df['lpn_qty']=merged_df['stock_on_hand']
            merged_df=merged_df.drop(['status','stock_on_hand'], axis=1)
            merged_df=merged_df.assign(create_date=datetime.now(),create_id="WMSPLusDispatchInterface",modify_date=datetime.now())
            
            columns = ', '.join(merged_df.columns)
            # Create a placeholder for bulk insert (:col_name style for SQLAlchemy)
            placeholders = ', '.join([f":{col}" for col in merged_df.columns])
            upsert_disptch = f"""
                INSERT INTO {WMS_SCHEMA}.dispatch AS ds ({columns})
                VALUES ({placeholders})
                ON CONFLICT (trip_id, yellow_lpn, store, lpn) DO NOTHING
            """
            data = merged_df.to_dict(orient='records')
            with postgres_c.begin() as connection:
                connection.execute(text(upsert_disptch), data)
            
            #merged_df.to_sql("dispatch", if_exists="append", WMS_SCHEMA=WMS_SCHEMA, con=postgres_c, index=False)
            final_soh_df=merged_df[['item','loc','store','lpn']]

    loose_df=dataDf.loc[dataDf['type']=='TUB'].copy()
    print(loose_df)
    if len(loose_df)>0:
        lpn_str=str(tuple(str(i) for i in loose_df.lpn.unique())).replace(',)',')')
        loc_str=str(tuple(int(i) for i in loose_df['loc'].unique())).replace(',)',')')
        store_str=str(tuple(int(i) for i in loose_df.store.unique())).replace(',)',')')
        sql=f"""SELECT DISTINCT sl.loc,sl.order_no,sl.item,sl.store,sl.lpn,sl.yellow_lpn,sl.stock_on_hand
                FROM {WMS_SCHEMA}.stock_ledger sl 
                INNER JOIN master.loc l ON l.loc=sl.store 
                LEFT JOIN {WMS_SCHEMA}.dispatch d ON sl.yellow_lpn=d.yellow_lpn AND sl.order_no=d.order_no AND sl.item=d.item AND sl.store=d.store AND sl.lpn=d.lpn
                WHERE sl.loc IN {loc_str} AND sl.store IN {store_str} AND sl.lpn IN {lpn_str}
                        AND sl.wh_loc='Store_Bay_Area' AND sl.lpn_type='Al' 
                        AND (sl.create_date>=CURRENT_DATE-5 OR l.open_date>CURRENT_DATE-10)
                        AND d.dispatch_flag IS NULL"""
        loose_lpn_df=pd.read_sql(sql,postgres_c)
        print(loose_lpn_df)
        if len(loose_lpn_df)>0:
            lpn_count=1
            merged_df = loose_df.merge(loose_lpn_df,how='inner',on=['loc','store','lpn']).rename(columns={"qty":"lpn_qty","type":"lpn_type"})
            merged_df['lpn_type']='Al'
            merged_df['lpn_qty']=merged_df['stock_on_hand']
            merged_df=merged_df.drop(['status','stock_on_hand'], axis=1)
            merged_df=merged_df.assign(create_date=datetime.now(),create_id="WMSPLusDispatchInterface",modify_date=datetime.now())
            print(merged_df.columns)
            
            columns = ', '.join(merged_df.columns)
            # Create a placeholder for bulk insert (:col_name style for SQLAlchemy)
            placeholders = ', '.join([f":{col}" for col in merged_df.columns])
            upsert_disptch = f"""
                INSERT INTO {WMS_SCHEMA}.dispatch AS ds ({columns})
                VALUES ({placeholders})
                ON CONFLICT (trip_id, yellow_lpn, store, lpn) DO NOTHING
            """
            data = merged_df.to_dict(orient='records')
            with postgres_c.begin() as connection:
                connection.execute(text(upsert_disptch), data)

            try:
                final_soh_df=pd.concat([final_soh_df, merged_df[['item','loc','store','lpn']]])
            except:
                final_soh_df=merged_df[['item','loc','store','lpn']]
    
    if lpn_count == 0:
        return {'status':'error','error_message':'LPN Store details not available'}
    
    print('final_soh_df')
    print(final_soh_df)
    if lpn_count > 0 and len(final_soh_df) > 0:
        # Read total_ship_qty from dispatch table at trip_id level 
        sql=f"""SELECT 
                    d.item,
                    d.loc,
                    SUM(d.lpn_qty) AS total_ship_qty
                FROM 
                    {WMS_SCHEMA}.dispatch d
                JOIN 
                    (SELECT DISTINCT item
                     FROM {WMS_SCHEMA}.dispatch ds 
                     WHERE trip_id='{request_df['trip_id']}' 
                       AND store={request_df['store']} 
                       AND dispatch_flag = FALSE) ds
                ON 
                    d.item = ds.item
                WHERE 
                    d.dispatch_flag = FALSE 
                    AND d.create_date::date >= CURRENT_DATE - 1 
                    AND d.loc = {request_df['loc']}
                GROUP BY 
                    d.item, d.loc"""
        trip_df=pd.read_sql(sql,postgres_c)
        print(trip_df)
        if len(trip_df)>0:
            # Read {TRAN_SCHEMA}.item_loc_soh table at item loc level for from_loc_soh
            item_str=str(tuple(str(i) for i in trip_df.item.unique())).replace(',)',')')
            sql=f"""SELECT item,loc,stock_on_hand AS from_loc_soh
                    FROM {TRAN_SCHEMA}.item_loc_soh 
                    WHERE item in {item_str} AND loc={request_df['loc']}
                    GROUP BY 1,2,3"""
            soh_df=pd.read_sql(sql,postgres_c)
            print(soh_df)
            if len(soh_df)>0:
                # merge both trip_df & soh_df for validation check
                merged_soh_df=trip_df.merge(soh_df,how='inner',on=['item','loc'])
                print(merged_soh_df, "MERGED SOH")
                res_df=merged_soh_df.loc[merged_soh_df['from_loc_soh']<merged_soh_df['total_ship_qty']]
                print(res_df, "RES DFF")
                if len(res_df)>0:
                    # merge the from_loc_soh < total_ship_qty list with initial data df to send store, lpn in response
                    
                    final_res_df=res_df.merge(final_soh_df,how='inner',on=['item','loc'])
                    final_res_df=final_res_df.loc[final_res_df['store']==request_df['store']]
                    print(final_res_df)
                    return {'status':'validation_error','error_list':final_res_df[['store','lpn']].drop_duplicates().to_dict("records"),'error_message':'Please check the below failed list and retry'}
    
    sql=f"""SELECT ROUND(SUM(COALESCE(d.lpn_qty, 0) * COALESCE(i.net_weight, 0)::numeric) OVER (), 2) AS total_weight
            FROM {WMS_SCHEMA}.dispatch d 
            INNER JOIN master.item i ON d.item=i.item
            WHERE d.trip_id='{request_df['trip_id']}'"""
    net_weight_df=pd.read_sql(sql,postgres_c) 

    return {'status':'success', 'body': dataDf.to_dict("records"), 'trip_id': request_df['trip_id'], 'total_weight' : 1 if net_weight_df['total_weight'][0] == 0 else net_weight_df['total_weight'][0]}