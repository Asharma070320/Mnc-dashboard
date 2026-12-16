"""Phase 11: fill `jobs.state` from the location text for jobs stored before states were parsed.

Only a state written in the job's own location text is used, and only when exactly one is named.
Doing it here (rather than on the next scrape) avoids one "filled" history row per job.
"""

from sqlalchemy import Connection, inspect, text

from engine.india_locations import state_from_location

VERSION = 5
DESCRIPTION = "backfill jobs.state from location text"


def upgrade(connection: Connection) -> None:
    inspector = inspect(connection)
    if not inspector.has_table("jobs"):
        return
    if not {"state", "location_raw"} <= {c["name"] for c in inspector.get_columns("jobs")}:
        return  # an older layout without these columns: nothing to backfill
    rows = connection.execute(text("SELECT id, location_raw FROM jobs WHERE state IS NULL AND location_raw IS NOT NULL"))
    updates = [{"id": row.id, "state": state} for row in rows if (state := state_from_location(row.location_raw))]
    if updates:
        connection.execute(text("UPDATE jobs SET state = :state WHERE id = :id"), updates)
