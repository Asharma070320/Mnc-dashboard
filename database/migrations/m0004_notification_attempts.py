"""Phase 10: count delivery attempts so failed alerts can be retried a limited number of times."""

from sqlalchemy import Connection, inspect

from database.migrations._helpers import add_column_if_missing

VERSION = 4
DESCRIPTION = "notification_logs.attempts"


def upgrade(connection: Connection) -> None:
    if not inspect(connection).has_table("notification_logs"):
        return  # created later with the column already in place
    add_column_if_missing(connection, "notification_logs", "attempts", "INTEGER NOT NULL DEFAULT 1")
