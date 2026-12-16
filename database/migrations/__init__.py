"""Versioned schema migrations.

The `schema_version` table records which migrations ran. `run_migrations()` applies the
pending ones in order, each in its own transaction.

Rules for new migrations:
* Add a module `mNNNN_description.py` with `VERSION`, `DESCRIPTION` and `upgrade(connection)`,
  then list it in `MIGRATIONS` below.
* Migration 0001 builds the schema from the models, so a brand-new database already has every
  column. Later migrations must therefore be idempotent: use the helpers in `_helpers.py`
  (`add_column_if_missing`, `create_index_if_missing`) instead of bare ALTER statements.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import Connection, text

from database.migrations import m0001_initial, m0002_classification, m0003_change_tracking, m0004_notification_attempts, m0005_state_backfill, m0006_state_codes

logger = logging.getLogger(__name__)

MIGRATIONS = [m0001_initial, m0002_classification, m0003_change_tracking, m0004_notification_attempts, m0005_state_backfill, m0006_state_codes]


def current_version(connection: Connection) -> int:
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            " version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TIMESTAMP NOT NULL)"
        )
    )
    return connection.execute(text("SELECT COALESCE(MAX(version), 0) FROM schema_version")).scalar_one()


def run_migrations(engine) -> list[int]:
    """Apply pending migrations; returns the versions applied."""
    applied: list[int] = []
    versions = [m.VERSION for m in MIGRATIONS]
    if versions != sorted(set(versions)):
        raise RuntimeError(f"migration versions must be unique and ascending: {versions}")
    with engine.begin() as connection:
        version = current_version(connection)
    for migration in MIGRATIONS:
        if migration.VERSION <= version:
            continue
        with engine.begin() as connection:
            migration.upgrade(connection)
            connection.execute(
                text("INSERT INTO schema_version (version, description, applied_at) VALUES (:v, :d, :t)"),
                {"v": migration.VERSION, "d": migration.DESCRIPTION, "t": datetime.now(timezone.utc).isoformat()},
            )
        logger.info("applied migration", extra={"version": migration.VERSION, "description": migration.DESCRIPTION})
        applied.append(migration.VERSION)
    return applied
