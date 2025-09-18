import json
import boto3
import os
from sqlalchemy import create_engine, NullPool
from urllib.parse import quote_plus

application_name = os.environ.get("application_name")
hyperdrive_schema = os.environ.get("SCHEMA", "hyperdrive_dev")
hyperdrive_secret = os.environ.get("SECRET_NAME", "hyperdrive_uat")
s3_folder = os.environ.get("S3_FOLDER", "hyperdrive_uat")
s3_bucket = os.environ.get("S3_BUCKET")

hyperdrive_secret_json = json.loads(boto3.client("secretsmanager", region_name='ap-south-1').get_secret_value(SecretId=hyperdrive_secret)['SecretString'])

username=hyperdrive_secret_json["DB_USER"]
password=hyperdrive_secret_json["DB_PASS"]
dbname=hyperdrive_secret_json["DB_NAME"]
host=hyperdrive_secret_json["DB_HOST"]
port=hyperdrive_secret_json["DB_PORT"]

JWT_SECRET_KEY = hyperdrive_secret_json["JWT_SECRET_KEY"]

encoded_password = quote_plus(password)
postgres_c = create_engine(f"postgresql://{username}:{encoded_password}@{host}:{port}/{dbname}", echo=False,connect_args={"application_name": f"{application_name}"}, poolclass=NullPool)