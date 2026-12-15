from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from backend import db
from backend.main import create_app
from backend.seed import batch

NOW = datetime(2026, 1, 1, tzinfo=UTC)
BILL, PROV, *_ = batch([], NOW)
POST = "/api/demo/events"
AUTH = {"Authorization": "Bearer test-only"}
APPROVE = {"approved": True, "billing_revision": 42, "provisioning_revision": 17}


def load(client, *events):
    for event in events or (BILL, PROV):
        response = client.post(POST, json=event)
        assert response.status_code == 200
    return "/api/cases/" + str(response.json()["case_id"])


def submit(client, path, key="one", body=APPROVE):
    return client.post(path + "/repairs", headers={**AUTH, "Idempotency-Key": key}, json=body)


def test_auth_and_explicit_approval_required(client):
    path = load(client)
    assert client.get(path).headers["X-SeatSync-Mode"] == "local"
    for auth in ({}, {"Authorization": "Bearer wrong"}):
        r = client.post(path + "/repairs", json=APPROVE, headers={**auth, "Idempotency-Key": "k"})
        assert r.status_code == 401
    assert client.post(path + "/repairs", json=APPROVE, headers=AUTH).status_code == 422
    for body in ({**APPROVE, "approved": False}, {**APPROVE, "approved": "true"},
                 {**APPROVE, "approved": 1}, {**APPROVE, "enabled": False},
                 {**APPROVE, "account_id": "unrelated"}, {"approved": True}):
        assert submit(client, path, body=body).status_code == 422
    assert submit(client, "/api/cases/9999").status_code == 404
    case = client.get(path).json()
    assert case["history"] == [] and case["status"] == "paid_but_missing"


def test_public_blocks_both_writes_even_with_token(client, store):
    path = load(client)
    before = client.get(path).json()
    with TestClient(create_app(store, lambda: NOW)) as public:
        assert public.get(path).headers["X-SeatSync-Mode"] == "public"
        assert public.post(POST, json=BILL, headers=AUTH).status_code == 403
        assert submit(public, path).status_code == 403
        assert public.get(path).json() == before


@pytest.mark.parametrize("source", ["billing", "provisioning"])
def test_stale_approval_then_fresh_repair_and_old_event_replay(client, source):
    path = load(client)
    previous = BILL if source == "billing" else PROV
    changed = {**previous, "revision": previous["revision"] + 1, "event_id": "newer"}
    load(client, changed)
    rejected = submit(client, path)
    assert rejected.status_code == 409 and "Refresh" in rejected.json()["detail"]
    assert submit(client, path).json() == rejected.json()
    current = client.get(path).json()
    assert current["status"] == "paid_but_missing"
    assert len(current["history"]) == 1
    assert current["history"][0]["reason"] == "revision_changed"

    fresh = {**APPROVE, source + "_revision": changed["revision"]}
    assert submit(client, path, body=fresh).status_code == 409
    result = submit(client, path, "new", fresh)
    assert result.status_code == 200
    for event in (BILL, PROV, changed):
        assert client.post(POST, json=event).json()["result"] == "duplicate"
    assert client.post(POST, json={**PROV, "event_id": "late"}).json()["result"] == "ignored"
    [after] = client.get("/api/cases").json()
    assert after["status"] == "matched" and after["provisioning"]["enabled"] is True
    assert after["billing"] == current["billing"]
    assert after["provisioning"]["revision"] == fresh["provisioning_revision"] + 1
    assert after["provisioning"]["event_id"] == result.json()["event_id"]
    assert after["history"] == [result.json(), current["history"][0]]
    assert result.json()["evidence"] == current["evidence"]
    assert result.json()["reviewer"] == "local-reviewer"


def test_expiry_without_revision_change(store):
    now = NOW
    with TestClient(create_app(store, lambda: now, reviewer_token="test-only")) as client:
        path = load(client)
        now += timedelta(minutes=11, microseconds=1)  # Provisioning started four minutes old.
        assert submit(client, path).status_code == 409
        row = client.get(path).json()
        assert row["reasons"] == ["provisioning_stale"]
        assert row["history"][0]["reason"] == "ineligible"
        assert row["provisioning"]["enabled"] is False


@pytest.mark.parametrize("events", [
    (BILL,), (PROV,), (BILL, {**PROV, "enabled": True}),
    ({**BILL, "entitled": False}, {**PROV, "enabled": True}),
    ({**BILL, "entitled": False}, PROV),
])
def test_ineligible_cases(client, events):
    path = load(client, *events)
    before = client.get(path).json()
    assert submit(client, path).status_code == 409
    after = client.get(path).json()
    assert after["billing"] == before["billing"]
    assert after["provisioning"] == before["provisioning"]
    assert after["history"][0]["result"] == "rejected"


def test_simultaneous_identical_retries_commit_once(client, store):
    path = load(client)
    gate = Barrier(8, timeout=10)

    def send(_):
        gate.wait()
        return submit(client, path)

    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(send, range(8)))
    assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies)
    assert submit(client, path).json() == replies[0].json()
    assert submit(client, path, body={**APPROVE, "billing_revision": 99}).status_code == 409
    row = client.get(path).json()
    assert row["history"] == [replies[0].json()]
    assert row["provisioning"]["revision"] == 18
    with store.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(db.events)) == 3
        assert conn.scalar(sa.select(db.cases.c.last_decision))["status"] == "matched"


def test_two_distinct_approvals_cannot_both_win(client):
    path = load(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda k: submit(client, path, k), ["a", "b"]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert [a["result"] for a in client.get(path).json()["history"]] == ["rejected", "enabled"]


def test_key_cannot_cross_cases(client):
    a = load(client)
    b = load(client, *[{**e, "account_id": "second", "event_id": "second"} for e in (BILL, PROV)])
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda path: submit(client, path), [a, b]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert sorted(c["status"] for c in client.get("/api/cases").json()) == ["matched", "paid_but_missing"]


def test_failure_during_audit_rolls_back_whole_repair(client, store):
    path = load(client)
    before = client.get(path).json()
    with store.begin() as conn:
        conn.execute(sa.text("ALTER TABLE repair_audit ADD CONSTRAINT fail_insert CHECK (false)"))
    with pytest.raises(sa.exc.IntegrityError):
        submit(client, path)
    assert client.get(path).json() == before
    with store.begin() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(db.events)) == 2
        assert conn.scalar(sa.select(db.cases.c.last_decision))["status"] == "paid_but_missing"
        conn.execute(sa.text("ALTER TABLE repair_audit DROP CONSTRAINT fail_insert"))
    assert submit(client, path).status_code == 200


def test_audit_is_append_only(client, store):
    path = load(client)
    result = submit(client, path)
    assert result.status_code == 200
    for sql in ("DELETE FROM repair_audit", "UPDATE repair_audit SET outcome = '{}'",
                "TRUNCATE repair_audit"):
        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            with store.begin() as conn:
                conn.execute(sa.text(sql))
    assert client.get(path).json()["history"] == [result.json()]


def test_clock_is_read_after_waiting_for_case_lock(store):
    now = NOW
    locking = Event()
    with TestClient(create_app(store, lambda: now, reviewer_token="test-only")) as client:
        path = load(client)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with store.begin() as holder:
                holder.execute(sa.select(db.cases.c.id).with_for_update()).all()

                @sa.event.listens_for(store, "before_cursor_execute")
                def observe_lock(conn, cursor, statement, parameters, context, executemany):
                    if "FOR UPDATE" in statement:
                        locking.set()

                pending = pool.submit(submit, client, path)
                assert locking.wait(timeout=5)
                now += timedelta(minutes=12)
            assert pending.result(timeout=5).status_code == 409
        case = client.get(path).json()
        assert case["provisioning"]["enabled"] is False
        assert case["history"][0]["reason"] == "ineligible"


def test_successful_retry_after_new_disagreement_is_side_effect_free(client):
    path = load(client)
    original = submit(client, path)
    load(client, {**PROV, "event_id": "later", "revision": 19})
    before = client.get(path).json()
    assert before["status"] == "paid_but_missing"
    repeated = submit(client, path)
    assert original.status_code == repeated.status_code == 200
    assert original.json() == repeated.json()
    assert client.get(path).json() == before
