"""Phase 11: expand two-letter Indian state codes ("KA") stored for India jobs to full names ("Karnataka").

Done here so the next scrape doesn't record it as a location change.
"""

from sqlalchemy import Connection, inspect, text

from engine.india_locations import STATE_CODES

VERSION = 6
DESCRIPTION = "expand Indian state codes"


def upgrade(connection: Connection) -> None:
    inspector = inspect(connection)
    if not inspector.has_table("jobs") or not {"state", "country"} <= {c["name"] for c in inspector.get_columns("jobs")}:
        return
    for code, name in STATE_CODES.items():
        connection.execute(text("UPDATE jobs SET state = :name WHERE country = 'India' AND UPPER(TRIM(state)) = :code"),
                           {"name": name, "code": code})
