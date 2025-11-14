import json
import boto3
import os
from sqlalchemy import create_engine, NullPool
from urllib.parse import quote_plus

APP_NAME = os.environ.get("APP_NAME")
HYPERDRIVE_SCHEMA = os.environ.get("HYPERDRIVE_SCHEMA")
WMS_SCHEMA = os.environ.get("WMS_SCHEMA")
SECRET_NAME = os.environ.get("SECRET_NAME")
S3_FOLDER = os.environ.get("S3_FOLDER")
S3_BUCKET = os.environ.get("S3_BUCKET")
SUPERTAX_LAMBDA = os.environ.get("SUPERTAX_LAMBDA")
MORE_SSO_PUBLIC_KEY_URI = os.environ.get("MORE_SSO_PUBLIC_KEY_URI")
MORE_SSO_AUDIENCE = os.environ.get("MORE_SSO_AUDIENCE")

hyperdrive_secret_json = json.loads(boto3.client("secretsmanager", region_name='ap-south-1').get_secret_value(SecretId=SECRET_NAME)['SecretString'])

DB_USER=hyperdrive_secret_json["DB_USER"]
DB_PASS=hyperdrive_secret_json["DB_PASS"]
DB_NAME=hyperdrive_secret_json["DB_NAME"]
DB_HOST=hyperdrive_secret_json["DB_HOST"]
DB_PORT=hyperdrive_secret_json["DB_PORT"]
MORE_SSO_PUBLIC_KEY_URI = hyperdrive_secret_json["SSO_PUBLIC_KEY_URI"]


# JWT_SECRET_KEY = hyperdrive_secret_json["JWT_SECRET_KEY"]

encoded_password = quote_plus(DB_PASS)
postgres_c = create_engine(f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}", echo=False,connect_args={"application_name": f"{APP_NAME}"}, poolclass=NullPool)

s3_client = boto3.client("s3", region_name="ap-south-1")

WMS_PATHS = {
    '/v1/trips/wms_trips'
}