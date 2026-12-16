"""Phase 6: closed-listing tracking, baseline (initial import) flags, probable-duplicate links."""

from sqlalchemy import Connection, inspect, text

from database.migrations._helpers import add_column_if_missing, create_index_if_missing

VERSION = 3
DESCRIPTION = "missed_runs, baseline, duplicate_of_id, initial_import_done"


def upgrade(connection: Connection) -> None:
    add_column_if_missing(connection, "jobs", "missed_runs", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(connection, "jobs", "baseline", "BOOLEAN NOT NULL DEFAULT 0")
    add_column_if_missing(connection, "jobs", "duplicate_of_id", "INTEGER REFERENCES jobs(id) ON DELETE SET NULL")
    add_column_if_missing(connection, "companies", "initial_import_done", "BOOLEAN NOT NULL DEFAULT 0")
    create_index_if_missing(connection, "ix_jobs_baseline", "jobs", ["baseline"])

    if "scrape_logs" not in inspect(connection).get_table_names():
        return
    # Companies that already completed a full listing have finished their initial import.
    connection.execute(text(
        "UPDATE companies SET initial_import_done = 1 WHERE id IN "
        "(SELECT company_id FROM scrape_logs WHERE outcome = 'success' AND listing_complete = 1)"
    ))
    # Jobs stored before new-job tracking existed came from initial imports.
    connection.execute(text("UPDATE jobs SET baseline = 1"))
