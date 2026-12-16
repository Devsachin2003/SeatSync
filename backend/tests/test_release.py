from datetime import UTC, datetime

import pytest
import sqlalchemy as sa

from backend import db
from backend.release import SNAPSHOT, expected_events, seed, verify, verify_reader


def test_public_service_rejects_owner_even_in_read_only_transaction(store):
    with store.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        with pytest.raises(RuntimeError, match="read-only database role"):
            verify_reader(conn)


def test_repeatable_public_seed(store):
    with store.begin() as conn:
        assert seed(conn) == "seeded"
        before = db.read_cases(conn, SNAPSHOT)
        assert seed(conn) == "already seeded"
        assert db.read_cases(conn, SNAPSHOT) == before
        assert len(before) == 5
        assert before[0].status == "paid_but_missing"
        assert before[-1].reasons == ["billing_stale"]
        assert conn.scalar(sa.select(sa.func.count()).select_from(db.events)) == 9


def test_public_snapshot_refuses_partial_or_unrelated_database(store):
    with store.begin() as conn:
        db.ingest(conn, expected_events()[0], datetime(2026, 1, 1, 12, tzinfo=UTC))
        for check in (verify, seed):
            with pytest.raises(RuntimeError, match="dedicated"):
                check(conn)
        assert conn.scalar(sa.select(sa.func.count()).select_from(db.events)) == 1
