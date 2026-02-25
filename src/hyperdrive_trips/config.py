import json
import boto3
import os
from sqlalchemy import create_engine, NullPool
from urllib.parse import quote_plus
from sqlalchemy.orm import sessionmaker
from contextlib import contextmanager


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



APP_NAME = os.environ.get("APP_NAME")
HYPERDRIVE_SCHEMA = os.environ.get("HYPERDRIVE_SCHEMA", "hyperdrive_dev")
WMS_SCHEMA = os.environ.get("WMS_SCHEMA", "wms_dev")
TRAN_SCHEMA = os.environ.get("TRAN_SCHEMA", "tran_dev")
SSP_SCHEMA = os.environ.get("SSP_SCHEMA","ssp_dev")
SECRET_NAME = os.environ.get("SECRET_NAME","hyperdrive_uat")
S3_FOLDER = os.environ.get("S3_FOLDER","hyperdrive_uat")
S3_BUCKET = os.environ.get("S3_BUCKET","more-hyperdrive")
SUPERTAX_LAMBDA = os.environ.get("SUPERTAX_LAMBDA")
MORE_SSO_AUDIENCE = os.environ.get("MORE_SSO_AUDIENCE","fleet_uat")
ENV = os.environ.get("MORE_SSO_AUDIENCE","local")
SUPERTAX_URL = os.environ.get("SUPERTAX_URL","https://dto63rh5ue.execute-api.ap-south-1.amazonaws.com/ssp_dev/ssp_supertax_uat")
SUPERTAX_URL_ENV = os.environ.get("SUPERTAX_CALL_ENV","hyperdrive_uat")

# Secret variables.
if ENV != "local":
    session = boto3.session.Session()
else:
    session = create_sso_session()

hyperdrive_secret_json = json.loads(session.client("secretsmanager", region_name='ap-south-1').get_secret_value(SecretId=SECRET_NAME)['SecretString'])


DB_USER=hyperdrive_secret_json["DB_USER"]
DB_PASS=hyperdrive_secret_json["DB_PASS"]
DB_NAME=hyperdrive_secret_json["DB_NAME"]
DB_HOST=hyperdrive_secret_json["DB_HOST"]
DB_PORT=hyperdrive_secret_json["DB_PORT"]
MORE_SSO_PUBLIC_KEY_URI = hyperdrive_secret_json["SSO_PUBLIC_KEY_URI"]

MORE_SSO_PUBLIC_KEY_URI = hyperdrive_secret_json["SSO_PUBLIC_KEY_URI"]
GEMINI_API_KEY = hyperdrive_secret_json.get("GOOGLE_API_KEY")

SUPERTAX_API_KEY = hyperdrive_secret_json.get("SUPERTAX_API_KEY")

encoded_password = quote_plus(DB_PASS)
#postgres_c = create_engine(f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}", pool_size=10, max_overflow=10, echo=False, connect_args={"application_name": f"{APP_NAME}"})
# postgres_c = create_engine(f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}", poolclass=NullPool, pool_pre_ping=True , pool_recycle=300, echo=False, connect_args={"application_name": f"{APP_NAME}"})
postgres_c = create_engine(
    f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
    pool_size=1,
    max_overflow=2,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_timeout=10,
    echo=False,
    connect_args={"application_name": APP_NAME,"connect_timeout": 5}
)

postgres_c_docs = create_engine(
    f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
    pool_size=1,
    max_overflow=2,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_timeout=10,
    echo=False,
    connect_args={"application_name": "hyperdrive_trips_doc_gen","connect_timeout": 5}
)

postgres_c_update = create_engine(
    f"postgresql://{DB_USER}:{encoded_password}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
    pool_size=1,
    max_overflow=2,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_timeout=10,
    echo=False,
    connect_args={"application_name": "hyperdrive_trips_update","connect_timeout": 5}
)

DBSession = sessionmaker(bind=postgres_c)

@contextmanager
def session_scope():
    s = DBSession()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()

s3_client = boto3.client("s3", region_name="ap-south-1")

WMS_PATHS = {
    '/v1/trips/wms_trips',
    '/v1/trips/webhook/status',
    '/v1/trips/locInTripValidation',
    '/v1/trips/webhook/docGenStatus',
    '/v1/trips/wms_trip_validate'
}