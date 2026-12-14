from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.documents import get_dispatch
from app.config import get_settings
from app.core.security import create_access_token
from app.db.models import Base, Document, User, Workspace, WorkspaceMember
from app.db.session import get_db, get_engine, get_session_factory
from app.storage import get_storage
from app.storage.filesystem import FilesystemStorage
from tests.conftest import TEST_DATABASE_URL

BACKEND_DIR = Path(__file__).parents[2]


@contextmanager
def temporary_database(url: URL) -> Iterator[None]:
    """An empty database that is dropped afterwards."""
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    drop = text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
    try:
        with admin.connect() as connection:
            connection.execute(drop)
            connection.execute(text(f'CREATE DATABASE "{url.database}"'))
        yield
        with admin.connect() as connection:
            connection.execute(drop)
    finally:
        admin.dispose()


def alembic_config(url: URL) -> Config:
    config = Config(BACKEND_DIR / "alembic.ini")
    config.attributes["url"] = url
    return config


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Build the schema with the real migrations, not with metadata.create_all."""
    with temporary_database(TEST_DATABASE_URL):
        command.upgrade(alembic_config(TEST_DATABASE_URL), "head")
        yield
        get_engine().dispose()


@pytest.fixture
def db(app: FastAPI) -> Iterator[Session]:
    """A session shared by the test and the API. Everything is rolled back, even commits."""
    with get_engine().connect() as connection:
        transaction = connection.begin()
        session = Session(
            connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        app.dependency_overrides[get_db] = lambda: session
        yield session
        session.close()
        transaction.rollback()


@pytest.fixture
def make_user(db: Session) -> Callable[[], User]:
    def _make_user() -> User:
        user = User(email=f"{uuid4()}@example.com")
        db.add(user)
        db.flush()
        return user

    return _make_user


@pytest.fixture
def make_workspace(db: Session) -> Callable[[User], Workspace]:
    def _make_workspace(owner: User) -> Workspace:
        workspace = Workspace(name="Test")
        db.add(workspace)
        db.flush()
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=owner.id, role="owner"))
        db.flush()
        return workspace

    return _make_workspace


def build_document(workspace: Workspace, *, checksum: str = "a" * 64) -> Document:
    return Document(
        workspace_id=workspace.id,
        filename="report.pdf",
        storage_key=str(uuid4()),
        mime_type="application/pdf",
        file_size=100,
        checksum=checksum,
    )


def auth_header(user: User) -> dict[str, str]:
    token = create_access_token(
        user.id,
        secret=get_settings().jwt_secret.get_secret_value(),
        ttl=timedelta(minutes=5),
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sessions() -> Iterator[sessionmaker[Session]]:
    """Independent sessions with real commits, for code that opens its own transactions."""
    factory = get_session_factory()
    yield factory
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with factory.begin() as session:
        session.execute(text(f"TRUNCATE {tables}"))


@pytest.fixture
def dispatched(app: FastAPI) -> list[UUID]:
    """Job ids the API wanted to send to the queue."""
    sent: list[UUID] = []
    app.dependency_overrides[get_dispatch] = lambda: sent.append
    return sent


@pytest.fixture
def storage(app: FastAPI, tmp_path: Path) -> FilesystemStorage:
    storage = FilesystemStorage(tmp_path)
    app.dependency_overrides[get_storage] = lambda: storage
    return storage
