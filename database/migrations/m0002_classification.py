"""Phase 5: classification columns on jobs."""

from sqlalchemy import Connection

from database.migrations._helpers import add_column_if_missing

VERSION = 2
DESCRIPTION = "job_categories, experience_source, india_reason"


def upgrade(connection: Connection) -> None:
    add_column_if_missing(connection, "jobs", "job_categories", "JSON")
    add_column_if_missing(connection, "jobs", "experience_source", "VARCHAR(16)")
    add_column_if_missing(connection, "jobs", "india_reason", "VARCHAR(200)")
