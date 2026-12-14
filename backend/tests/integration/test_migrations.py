import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from tests.conftest import TEST_DATABASE_URL
from tests.integration.conftest import alembic_config, temporary_database

pytestmark = pytest.mark.integration


def test_migrations_run_in_both_directions_and_match_the_models() -> None:
    url = TEST_DATABASE_URL.set(database=f"{TEST_DATABASE_URL.database}_migrations")
    config = alembic_config(url)

    with temporary_database(url):
        engine = create_engine(url)
        command.upgrade(config, "head")
        command.downgrade(config, "base")
        assert inspect(engine).get_table_names() == ["alembic_version"]

        command.upgrade(config, "head")
        command.check(config)  # fails if a model changed without a migration
        engine.dispose()
