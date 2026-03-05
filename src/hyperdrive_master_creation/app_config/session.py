
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from urllib.parse import quote_plus
from app_config.secrets import secrets
from contextlib import contextmanager


# DB connection
db_engine = create_engine(
    f"postgresql://{secrets.DB_USER}:{quote_plus(secrets.DB_PASS)}@{secrets.DB_HOST}:{secrets.DB_PORT}/{secrets.DB_NAME}",
    echo=False,
    pool_size=1,
    max_overflow=2,
    pool_pre_ping=True,  # helps with stale connections on Lambda warm starts
    pool_recycle=300, # recycle idle conns    
    connect_args={"application_name": secrets.APPLICATION_NAME},
)
print(f"postgresql://{secrets.DB_USER}:{quote_plus(secrets.DB_PASS)}@{secrets.DB_HOST}:{secrets.DB_PORT}/{secrets.DB_NAME}")
DBSession = sessionmaker(bind=db_engine)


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