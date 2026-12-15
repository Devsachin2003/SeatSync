import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend import db
from backend.domain import WINDOW
from backend.main import create_app
from backend.seed import batch

NOW = datetime(2026, 1, 1, tzinfo=UTC)
BILL, PROV, *_ = batch([], NOW)
POST = "/api/demo/events"


@pytest.fixture
def store(monkeypatch):
    schema = "test_" + uuid4().hex
    url = make_url(os.environ["DATABASE_URL"])
    admin = sa.create_engine(url)
    with admin.begin() as conn:
        conn.execute(sa.schema.CreateSchema(schema))
    scoped = url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setenv("DATABASE_URL", scoped.render_as_string(hide_password=False))
    engine = sa.create_engine(scoped)
    try:
        command.upgrade(Config("alembic.ini"), "head")
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(sa.schema.DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def client(store):
    with TestClient(create_app(store, lambda: NOW)) as test:
        yield test


def test_flow(client, store):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200
    assert client.get("/api/cases").json() == []
    assert client.get("/api/cases/111").status_code == 404
    response = client.post(POST, json=BILL)
    assert response.headers["x-request-id"]
    path = f"/api/cases/{response.json()['case_id']}"
    partial = client.get(path).json()
    assert partial["reasons"] == ["provisioning_missing"]
    assert partial["provisioning"] is None
    assert partial["status"] == "insufficient_evidence"

    assert client.post(POST, json=PROV).json()["result"] == "applied"
    detail = client.get(path).json()
    assert detail["status"] == "paid_but_missing"
    assert detail["evidence"] == {"billing": BILL["event_id"], "provisioning": PROV["event_id"]}
    assert client.post(POST, json=BILL).json()["result"] == "duplicate"
    assert client.get("/api/cases").json() == [detail]
    with store.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(db.events)) == 2
        assert conn.scalar(sa.select(db.cases.c.last_decision))["status"] == detail["status"]
        assert conn.scalar(sa.select(db.events.c.outcome).filter_by(source="billing"))[
            "status"] == "insufficient_evidence"


def test_demo(client):
    for event in batch([], NOW):
        assert client.post(POST, json=event).status_code == 200
    rows = client.get("/api/cases").json()
    assert [c["status"] for c in rows] == [
        "paid_but_missing", "insufficient_evidence", "matched", "review_only",
        "insufficient_evidence",
    ]
    assert rows[-1]["reasons"] == ["billing_stale"]
    for event in batch(rows, NOW + timedelta(minutes=5)):
        assert client.post(POST, json=event).json()["result"] == "duplicate"
    assert client.get("/api/cases").json() == rows


def test_cutoff_expires_without_new_events(store):
    now = NOW
    with TestClient(create_app(store, lambda: now)) as client:
        for e in (BILL, PROV):
            client.post(POST, json={**e, "observed_at": NOW.isoformat()})
        now += WINDOW
        assert client.get("/api/cases").json()[0]["status"] == "paid_but_missing"
        now += timedelta(microseconds=1)
        row = client.get("/api/cases").json()[0]
        assert row["status"] == "insufficient_evidence"
        assert row["reasons"] == ["billing_stale", "provisioning_stale"]


def test_conflict_rolls_back_and_revisions_are_source_local(client):
    client.post(POST, json=BILL)
    assert client.post(POST, json={**BILL, "entitled": False}).status_code == 409
    assert client.post(POST, json={**BILL, "account_id": "other"}).status_code == 409
    older = {**BILL, "event_id": "older", "revision": 1, "entitled": False}
    assert client.post(POST, json=older).json()["result"] == "ignored"
    assert client.post(POST, json={**PROV, "event_id": BILL["event_id"]}).json()["result"] == "applied"
    rows = client.get("/api/cases").json()
    assert len(rows) == 1 and rows[0]["status"] == "paid_but_missing"


def test_parallel_redelivery(client):
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda e: client.post(POST, json=e).json()["result"],
                                [BILL, PROV] * 4))
    assert results.count("applied") == 2
    assert results.count("duplicate") == 6
    assert [r["status"] for r in client.get("/api/cases").json()] == ["paid_but_missing"]


def test_input_validation(client):
    for change in ({"observed_at": "2026-01-01T00:00:00"},
                   {"observed_at": "2027-01-01T00:00:00Z"},
                   {"feature_key": "another"}, {"entitled": "false"}, {"revision": 0}):
        assert client.post(POST, json={**BILL, **change}).status_code == 422
    assert client.get("/api/cases").json() == []


def test_new_revision_closes_mismatch_and_old_replay_cannot_reopen(client):
    first = client.post(POST, json=BILL).json()
    client.post(POST, json=PROV)
    changed = {**PROV, "event_id": "next", "revision": 18, "enabled": True}
    assert client.post(POST, json=changed).json() == first
    assert client.post(POST, json=PROV).json()["result"] == "duplicate"
    assert client.post(POST, json={**changed, "event_id": "conflict", "enabled": False}).status_code == 409
    [row] = client.get("/api/cases").json()
    assert row["id"] == first["case_id"]
    assert row["status"] == "matched"
    assert row["provisioning"]["event_id"] == "next"


def test_conflict_log_contains_request_id_without_payload(client):
    import json
    from unittest.mock import patch
    from backend.main import logger

    client.post(POST, json=BILL)
    with patch.object(logger, "info") as log:
        response = client.post(POST, json={**BILL, "entitled": False})
    line = log.call_args.args[0]
    assert json.loads(line)["request_id"] == response.headers["x-request-id"]
    assert json.loads(line)["event"] == "event_conflict"
    assert BILL["account_id"] not in line
