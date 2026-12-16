"""Public image entrypoint. Only the offline init command may write."""
import argparse
import os
from datetime import UTC, datetime

import sqlalchemy as sa
import uvicorn
from alembic import command
from alembic.config import Config
from pydantic import TypeAdapter

from backend import db
from backend.domain import Event
from backend.seed import batch

SNAPSHOT = datetime(2026, 1, 1, 12, tzinfo=UTC)


def expected_events():
    adapter = TypeAdapter(Event)
    return [adapter.validate_python(row) for row in batch([], SNAPSHOT)]


def verify(conn: sa.Connection):
    """Never serve a partially seeded database or a sandbox containing reviewer history."""
    cases = db.read_cases(conn, SNAPSHOT)
    observations = [s for case in cases for s in (case.billing, case.provisioning) if s]
    expected = expected_events()
    if (len(cases) != 5 or observations != expected or any(case.history for case in cases)
            or conn.scalar(sa.select(sa.func.count()).select_from(db.events)) != len(expected)):
        raise RuntimeError("Expected the dedicated public snapshot database")


def verify_reader(conn: sa.Connection):
    """Reject accidental use of migration credentials, even in a read-only transaction."""
    writable = conn.scalar(sa.text("""
        SELECT EXISTS (
            SELECT FROM unnest(ARRAY['cases', 'source_events', 'snapshots',
                                     'repair_audit', 'alembic_version']) AS tables(rel)
            WHERE has_table_privilege(rel, 'DELETE,TRUNCATE')
               OR has_any_column_privilege(rel, 'INSERT,UPDATE')
        )
    """))
    if writable:
        raise RuntimeError("Public service requires a read-only database role")


def seed(conn: sa.Connection):
    conn.execute(sa.text("LOCK TABLE cases IN SHARE ROW EXCLUSIVE MODE"))
    if conn.scalar(sa.select(sa.exists().select_from(db.cases))):
        verify(conn)
        return "already seeded"
    for event in expected_events():
        db.ingest(conn, event, SNAPSHOT)
    verify(conn)
    return "seeded"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init", "serve"])
    args = parser.parse_args()
    url = sa.engine.make_url(os.environ["DATABASE_URL"])
    if url.drivername not in ("postgres", "postgresql", "postgresql+psycopg"):
        parser.error("Expected a PostgreSQL DATABASE_URL")
    url = url.set(drivername="postgresql+psycopg")
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    if args.command == "init":
        command.upgrade(Config("alembic.ini"), "head")
        with sa.create_engine(url).begin() as conn:
            result = seed(conn)
        print(f"Public snapshot {result} (5 cases, 9 observations)")
        return

    # Release mode is fixed even if a sandbox environment file is accidentally supplied.
    os.environ.update(SEATSYNC_MODE="public", SEATSYNC_PROVIDER="baseline")
    from backend.main import create_app

    engine = sa.create_engine(url, pool_pre_ping=True, connect_args={
        "options": "-c default_transaction_read_only=on",
    })
    with engine.connect() as conn:
        verify_reader(conn)
        verify(conn)
    api = create_app(engine, clock=lambda: SNAPSHOT, snapshot_at=SNAPSHOT)
    uvicorn.run(api, host="0.0.0.0", port=int(os.getenv("PORT", "8000")), access_log=False)


if __name__ == "__main__":
    main()
