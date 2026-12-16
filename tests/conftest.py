"""Shared pytest fixtures."""

import pytest

from companies.registry import all_scrapers
from database.db import Database
from database.repository import JobRepository


@pytest.fixture
def db(tmp_path):
    """A fresh, migrated SQLite database with all 25 companies registered."""
    database = Database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    database.migrate()
    with database.session() as session:
        JobRepository(session).sync_companies(all_scrapers())
    return database
