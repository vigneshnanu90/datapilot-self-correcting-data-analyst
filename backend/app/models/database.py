"""Engine and session factory."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def connect(url):
    engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, connect_args={"connect_timeout": 5},
                           hide_parameters=True)
    return engine, sessionmaker(engine, expire_on_commit=False)
