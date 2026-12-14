from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        str(get_settings().database_url),
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 3,
            # If a worker's machine disappears in the middle of a transaction, PostgreSQL does
            # not notice for hours and keeps the job row locked. This ends such transactions.
            "options": "-c idle_in_transaction_session_timeout=60s",
        },
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One session per request. Code that writes must commit; anything else is rolled back."""
    with get_session_factory()() as session:
        yield session
