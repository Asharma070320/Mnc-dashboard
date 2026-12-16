"""Idempotent building blocks for migrations after 0001."""

from sqlalchemy import Connection, inspect, text


def add_column_if_missing(connection: Connection, table: str, column: str, ddl_type: str) -> None:
    columns = {c["name"] for c in inspect(connection).get_columns(table)}
    if column not in columns:
        connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {ddl_type}'))


def create_index_if_missing(connection: Connection, name: str, table: str, columns: list[str]) -> None:
    cols = ", ".join(f'"{c}"' for c in columns)
    connection.execute(text(f'CREATE INDEX IF NOT EXISTS "{name}" ON "{table}" ({cols})'))
