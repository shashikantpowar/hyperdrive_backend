import base64
import boto3
import json
import logging
import os
from botocore.exceptions import ClientError
from pathlib import Path

def create_sso_session():
    boto3.setup_default_session(profile_name='Tech_L1@SSOAccess-174241535978')
    sts = boto3.client('sts')
    try:
        assumed_role = sts.assume_role(
            RoleArn='arn:aws:iam::174241535978:role/OMNI_UAT_V2',
            RoleSessionName='omni-access'
        )
        new_session = boto3.Session(aws_access_key_id=assumed_role['Credentials']['AccessKeyId'],
                      aws_secret_access_key=assumed_role['Credentials']['SecretAccessKey'],
                      aws_session_token=assumed_role['Credentials']['SessionToken'])        
    except ClientError as e:
        print("\nError assuming role:")
        print(json.dumps(e.response['Error'], indent=2))
        new_session = None
    return new_session


class Settings():
    # Environment variables
    SECRET_NAME = os.environ.get("SECRET_NAME", "hyperdrive_uat")
    SCHEMA = os.environ.get("SCHEMA", "hyperdrive_dev")
    FMS_SCHEMA = os.environ.get("FMS_SCHEMA", "fms_prod")
    AWS_REGION = os.environ.get("REGION", "ap-south-1")
    LOG_LEVEL = int(os.environ.get("LOG_LEVEL", "20"))
    ENV = os.environ.get("ENV", "local")
    BASE_URL = os.environ.get("BASE_URL", "https://fleet.dev.more.in/")

    logger = logging.getLogger(__name__)
    logger.setLevel(LOG_LEVEL)

    # Secret variables.
    if ENV != "local":
        session = boto3.session.Session()
    else:
        session = create_sso_session()
    
    secret_client = session.client(
        service_name="secretsmanager", region_name=AWS_REGION
    )
    secret = secret_client.get_secret_value(SecretId=SECRET_NAME)
    if "SecretString" in secret:
        credentials_str = secret["SecretString"]
    else:
        credentials_str = base64.b64decode(secret["SecretBinary"])
    credentials = json.loads(credentials_str)

    DB_USER = credentials["DB_USER"]
    DB_PASS = credentials["DB_PASS"]
    DB_HOST = credentials["DB_HOST"]
    DB_PORT = credentials["DB_PORT"]
    DB_NAME = credentials["DB_NAME"]
    MASTER_SCHEMA = "master"
    OPEN_AI_KEY = credentials["OPENAI_API_KEY"]
    GOOGLE_MAPS_API_KEY = credentials["GOOGLE_MAPS_API_KEY"]
    GOOGLE_API_KEY = credentials["GOOGLE_API_KEY"]
    SURE_PASS_API_KEY = f"""Bearer {credentials["SURE_PASS_API_KEY"]}"""
    SURE_PASS_API = credentials["SURE_PASS_API"]
    HYPERDRIVE_BUCKET =  os.environ.get("HYPERDRIVE_BUCKET","more-hyperdrive")
    HYPERDRIVE_FOLDER =  os.environ.get("HYPERDRIVE_FOLDER","hyperdrive_uat")
    VERIFY_GPS_DEVICE_STATUS = os.environ.get("VERIFY_GPS_DEVICE_STATUS","FALSE")
    # DOCUVERSE_API_URL = "https://gcathln3d4.execute-api.ap-south-1.amazonaws.com/uat/"
    DOCUVERSE_API_URL = os.environ.get("DOCUVERSE_API_URL") 
    
    DOCUVERSE_DASHBOARD_URL = "https://docuverse.more.in/documents/?filterUniversal=true" if ENV == "PROD" else "https://docuverse.dev.more.in/documents/?filterUniversal=true" 
    DOCUVERSE_API_KEY = credentials["DOCUVERSE_API_KEY"]
    # DOCUVERSE_API_KEY ="qs-RrWH5tJsmOw_X3a69I2nRTqQaBDceMR2YjiV8SVrm1md7d9MZUX7Bnenm0iMgRNgQRojp4X5FMa3XVTkNWzL-5Zw9Lgzyruq70W_UDIKY96k"
    SSO_PUBLIC_KEY_URI = credentials["SSO_PUBLIC_KEY_URI"]
    APP_SERVICE_ACCOUNT = credentials["APP_SERVICE_ACCOUNT"]
    ADMIN_EMAIL = "ganesh.raut@moreretail.in"
    CHAT_SCOPE = ["https://www.googleapis.com/auth/chat.bot"]
    DIR_SCOPE  = ["https://www.googleapis.com/auth/admin.directory.user.readonly"]
    IDIFY_API_ENDPOINT = credentials["IDIFY_API_ENDPOINT"]
    IDFY_API_KEY = credentials["IDFY_API_KEY"] 
    IDFY_ACCOUNT_ID = credentials["IDFY_ACCOUNT_ID"]
    FIREBASE_SERVICE_ACCOUNT = credentials.get("FIREBASE_SERVICE_ACCOUNT")
    
    SSO_AUDIENCE = os.environ.get("SSO_AUDIENCE","fleet_uat")
    APPLICATION_NAME = "hyperdrive_prod" if ENV == "PROD" else "hyperdrive_uat"

secrets = Settings()