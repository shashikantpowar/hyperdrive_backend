

import schemas
from utils.constants import SUCCESS, STATUS_CODE, BODY, RESULT, MSG
from aws_lambda_powertools.utilities.validation import validate
import json
import boto3
import requests
from app_config.secrets import secrets

def camel_to_snake_case(text: str):
    """
    Function created to convert camel case into snake case.
    """
    return "".join(
        [
            f"_{char.lower()}" if (char.isupper() and idx != 0) else char.lower()
            for idx, char in enumerate(text)
        ]
    ).replace("/", "")

def snake_to_camel_case(text: str):
    """
    Function created to convert snake case to camel case.
    """
    return "".join([w.title() if i > 0 else w for i, w in enumerate(text.split("_"))])

# def success_response(
#     msg: str = SUCCESS,
#     status_code: int = 200,
#     result=None,
# ):
#     """
#     Function created to provide success response
#     """
#     return {STATUS_CODE: status_code, MSG: msg, RESULT: result or []}

# def error_response(error: str, status_code: int = 400):
#     """
#     Function created to provide error response.
#     """
#     return {STATUS_CODE: status_code, MSG: error, RESULT: {}}

def validate_schema(body: dict, input_schema):
    """
    Function crated to validate the input payload
    """
    try:
        req_payload = getattr(schemas, input_schema.upper())
        validate(event=body, schema=req_payload)
        return {
            camel_to_snake_case(k): v
            for k, v in body.items()
            if k in req_payload["properties"].keys()
        }
    except AttributeError:
        pass




STATUS_PREFIX = {
    400: "BadRequest",
    404: "NotFound",
    409: "Conflict",
    500: "InternalError",
}
class ApiError(Exception):
    def __init__(self, code: int, message: str):
        self.code = int(code)
        self.message = str(message)
        # errorMessage that API GW sees will be exactly "401:Invalid ..."
        super().__init__(f"{self.code}:{self.message}")
    def __str__(self):
        return f"{self.code}:{self.message}"

def raise_error_response(msg: str, *, status_code: int = 400, result: dict | None = None):
    body = {"msg": msg, "result": (result or {})}
    raise ApiError(status_code, body)




def push_file_from_a_to_b(source_bucket: str, source_key: str, dest_post_data: dict) -> dict:
    """
    Streams an object from Bucket A and uploads it to Bucket B using a presigned POST.
    Raises an Exception if the upload fails.
    """
    s3 = boto3.client("s3", region_name="ap-south-1")

    # 1️⃣ Stream the file from source bucket
    try:
        src_obj = s3.get_object(Bucket=source_bucket, Key=source_key)
        file_stream = src_obj["Body"]
    except Exception as e:
        raise Exception(f"❌ Failed to read source file {source_bucket}/{source_key}: {e}")

    # 2️⃣ Upload to destination via presigned POST
    try:
        files = {"file": (source_key, file_stream)}
        res = requests.post(
            dest_post_data["url"],
            data=dest_post_data["fields"],
            files=files,
            timeout=120
        )

        # 3️⃣ Verify upload result
        if res.status_code not in (200, 204):
            raise Exception(
                f"❌ Upload to Bucket B failed — HTTP {res.status_code}: {res.text[:500]}"
            )

        print("✅ File moved successfully from Bucket A → Bucket B via presigned POST")
        return {
            "status": "success",
            "dest_key": dest_post_data["fields"]["key"],
            "dest_bucket_url": dest_post_data["url"]
        }

    except requests.exceptions.RequestException as e:
        raise Exception(f"❌ Network error during upload: {e}")

    except Exception as e:
        raise Exception(f"❌ Unexpected error during upload: {e}")


def pre_signed_post(**kwargs):
    payload = kwargs.get("payload")
    key = payload.get("key")
    content_type = payload.get("content_type")
    lambda_ = boto3.client("lambda")
    fn_arn = "docuverse_uat_v2" 

    payload = kwargs["payload"]
    s3_key = key
    fields={ "Content-Type": payload.get("content_type")}
    Conditions=[
        {"Content-Type": payload.get("content_type")},
    ]
    s3_client = boto3.client("s3", region_name="ap-south-1")
    s3_key = f"""temp/{s3_key}"""


    payload = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/getPreSignedPostUrl",
        "headers": {"content-type": "application/json"},
        "requestContext": {"http": {"method": "POST"}},
        "body": json.dumps({"key": key, "contentType": content_type}),
        "isBase64Encoded": False,
    }

    response = lambda_.invoke(
        FunctionName=fn_arn,
        InvocationType="RequestResponse", 
        Payload=json.dumps(payload).encode("utf-8"),
    )

    payload_bytes = response["Payload"].read()
    payload_str = payload_bytes.decode("utf-8")

    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        payload = payload_str    
    
    print("🐍 File: contract/handler.py | Line: 216 | pre_signed_post ~ payload",payload)
    if payload.get("statusCode") == 200:
        url = payload.get("body").get("result")
    else:
        url = None
    return url
    # return success_response(
    #     status_code=200,
    #     result=url
    # )    

def get_content_type_from_s3(bucket: str, key: str) -> str:
    """Fetch the ContentType of an S3 object without downloading it."""
    s3 = boto3.client("s3", region_name="ap-south-1")
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        return head.get("ContentType", "application/octet-stream")
    except Exception as e:
        print(f"⚠️ Could not fetch content type for {bucket}/{key}: {e}")
        return "application/octet-stream"
    

def invoke_docuverse_api(s3_file_name):

    lambda_ = boto3.client("lambda")
    fn_arn = "docuverse_uat_v2" 

    doc_payload = {
        "ownerId": 381260,
        "orbitTag": "Legal and Compliance",
        "subOrbitTag": "Agreement",
        "visibility": "private",
        # "tags": [],
        "source": "hyperdrive",
        "uploadedFileName": s3_file_name,
        "docName": s3_file_name.rsplit('.', 1)[0],
        # "expiryDate": "2025-10-16",
        "docFormat":  s3_file_name.split('.')[-1]

    }
    print(doc_payload, "Payload")

    payload = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/uploadDocument",
        "headers": {"content-type": "application/json"},
        "requestContext": {"http": {"method": "POST"}},
        "body": json.dumps(doc_payload),
        "isBase64Encoded": False,
    }

    response = lambda_.invoke(
        FunctionName=fn_arn,
        InvocationType="RequestResponse", 
        Payload=json.dumps(payload).encode("utf-8"),
    )
    payload_bytes = response["Payload"].read()
    payload_str = payload_bytes.decode("utf-8")

    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        payload = payload_str    
    
    return payload


def generate_diff(current_data, new_data):
    """Compare dicts and return changed fields."""
    diff = {}
    for k, new_val in new_data.items():
        old_val = current_data.get(k)
        if old_val != new_val:
            diff[k] = {"old": old_val, "new": new_val}
    return diff

def compute_diff_dict(existing_row: dict, payload: dict) -> dict:
    """
    Compare payload vs existing DB row and return a diff_dict structure
    { field_name: {"old": old_value, "new": new_value}, ... }
    """
    diff = {}
    for key, new_val in payload.items():
        old_val = existing_row.get(key)
        if str(old_val).strip() != str(new_val).strip():
            diff[key] = {"old": old_val, "new": new_val}
    return diff