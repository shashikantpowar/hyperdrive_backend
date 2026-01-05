from app_config.session import session_scope
from datetime import datetime
from utils.http_response import error_response, success_response
from sqlalchemy import text
from app_config.secrets import secrets
import json
import boto3
from utils.constants import (
 TRIP_WRITE
)
from modules.auth.authentication import require_scope_or_location
from utils.helper import invoke_docuverse_api
from modules.trip.service import TripDetails


# def fetch_documents(s3_file_name):
#     source_bucket = secrets.HYPERDRIVE_BUCKET
#     source_key = f"{secrets.HYPERDRIVE_FOLDER}/master/{s3_file_name}"
#     content_type = get_content_type_from_s3(source_bucket, source_key)
#     print("🧾 Content type detected:", content_type)
#     dest_post_data = pre_signed_post(payload={"key": s3_file_name, "content_type": content_type})
#     try:
#         upload_result = push_file_from_a_to_b(source_bucket, source_key, dest_post_data)
#         print("🐍 File: external/handler.py | Line: 35 | fetch_documents ~ upload_result",upload_result)
#     except Exception as e:
#         print(f"🚨 File push failed: {e}")
#         raise Exception("Upload to destination bucket failed; aborting uploading of document.")        


@require_scope_or_location([TRIP_WRITE])
def upload_documents(**kwargs):
    user_id = kwargs.get("token_data").get("employee_id")
    payload = kwargs.get("payload")
    s3_file_name = payload.get("s3_file_name")
    entity = payload.get("entity")
    allowed_locations = kwargs.get("_allowed_locations")

    if entity == "trip_docs":
        bol_no = payload.get("bol_no")
        trip_id = payload.get("trip_id")
        if not all([trip_id, bol_no]):
            raise Exception("Need trip and bol no to proceed uploading documents")

        with session_scope() as s:
            trip_inst = TripDetails(s, user_id, allowed_locations)
            trip_d = trip_inst._get_trip(trip_id)
            if not trip_d:
                raise Exception("Trip does not exist.")

            if allowed_locations:
                if trip_d.get("routes") and str(trip_d.get("routes")[0]) not in allowed_locations:
                    raise Exception("You do not have enough permissions to upload the documents for this trip.")
    else:
        return error_response(f"Need doc upload entity")
    try:
        payload_res = invoke_docuverse_api(
            s3_file_name,
            "Supply Chain",
            "Hyperdrive",
            ["Trip E-Way Bill", bol_no],
            owner_id=int(user_id),
        )

        if not payload_res or payload_res.get("statusCode") != 200:
            return error_response(error=f"Upload documents failed.")

        try:
            doc_id = payload_res.get("body").get("result").get("doc_id")[0]
        except Exception as error:
            doc_id = None
            return error_response(error=f"Invalid Docuverse response structure: {str(error)}")

        if doc_id:    
            upsert_q = text(f"""
                INSERT INTO {secrets.SCHEMA}.trip_documents (bol_no,eway_bill_path,updated_at)
                VALUES (:bol_no,:eway_bill_path,timezone('Asia/Kolkata', NOW())
                )
                ON CONFLICT (bol_no)
                DO UPDATE SET
                    eway_bill_path = EXCLUDED.eway_bill_path,
                    updated_at = timezone('Asia/Kolkata', NOW());
            """)
        # upd_q = text(f"""
        #     UPDATE {secrets.SCHEMA}.trip_documents
        #     SET eway_bill_path = :d,
        #         updated_at = NOW()
        #     WHERE bol_no = :b and trip_id = :t
        # """)

        try:
            with session_scope() as s:
                s.execute(upsert_q,{"bol_no": bol_no,"eway_bill_path": doc_id})
                s.commit()
                # result = s.execute(upd_q, {"b": bol_no, "d": doc_id, "t": trip_id})
                # if result.rowcount == 0:
                #     return error_response(error=f"No trip_documents record found for bol_no {bol_no}")
        except Exception as error:
            return error_response(error=f"DB update failed: {str(error)}")
        
        result = {"bolNo": bol_no,"documentLink": f"{secrets.DOCUVERSE_DASHBOARD_URL}&docId={doc_id}", "status": "success"}

        return success_response(msg="Document uploaded successfully",result=result)
        # return success_response("Documents uploaded in docuverse")

    except Exception as error:
        return error_response(error=f"Upload documents failed: {str(error)}")
    


