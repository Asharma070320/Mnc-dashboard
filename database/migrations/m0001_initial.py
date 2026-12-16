"""Initial schema: companies, jobs, job_history, scrape_logs, user_preferences, notification_logs."""

from sqlalchemy import Connection

VERSION = 1
DESCRIPTION = "initial schema"


def upgrade(connection: Connection) -> None:
    from database.models import Base

    Base.metadata.create_all(connection)
