from collections.abc import Callable
from datetime import datetime
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by, insert
from sqlalchemy.engine import Connection

from backend.domain import (
    Approval, Billing, Case, Event, Provisioning, Receipt, RepairOutcome, decide,
)

metadata = sa.MetaData()
cases = sa.Table(
    "cases", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("account_id", sa.Text, nullable=False),
    sa.Column("feature_key", sa.Text, nullable=False),
    sa.Column("last_decision", JSONB, nullable=False),
    sa.UniqueConstraint("account_id", "feature_key"),
)
events = sa.Table(
    "source_events", metadata,
    sa.Column("source", sa.Text, primary_key=True),
    sa.Column("event_id", sa.Text, primary_key=True),
    sa.Column("case_id", sa.Integer, sa.ForeignKey("cases.id"), nullable=False),
    sa.Column("payload", JSONB, nullable=False),
    sa.Column("outcome", JSONB, nullable=False),
    sa.UniqueConstraint("case_id", "source", "event_id"),
)
snapshots = sa.Table(
    "snapshots", metadata,
    sa.Column("case_id", sa.Integer, primary_key=True),
    sa.Column("source", sa.Text, primary_key=True),
    sa.Column("event_id", sa.Text, nullable=False),
    sa.ForeignKeyConstraint(
        ["case_id", "source", "event_id"],
        ["source_events.case_id", "source_events.source", "source_events.event_id"],
    ),
)


audit = sa.Table(
    "repair_audit", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("idempotency_key", sa.Text, unique=True, nullable=False),
    sa.Column("case_id", sa.Integer, sa.ForeignKey("cases.id"), nullable=False),
    sa.Column("approval", JSONB, nullable=False),
    sa.Column("outcome", JSONB, nullable=False),
    sa.Index("ix_repair_case", "case_id", "id"),
)


class KeyConflict(Exception):
    pass


class EventConflict(Exception):
    pass


def read_cases(conn: Connection, now: datetime, case_id: int | None = None) -> list[Case]:
    # One statement gives queue and detail the same consistent view of both sources.
    # A short, newest-first timeline is enough for this synthetic queue.
    timeline = (
        sa.select(sa.func.jsonb_agg(aggregate_order_by(audit.c.outcome, audit.c.id.desc())))
        .where(audit.c.case_id == cases.c.id).correlate(cases).scalar_subquery()
    )
    query = (
        sa.select(cases.c.id, cases.c.account_id, cases.c.feature_key, timeline.label("history"),
                  snapshots.c.source, events.c.payload)
        .select_from(cases.outerjoin(snapshots, cases.c.id == snapshots.c.case_id)
                     .outerjoin(events, sa.and_(
                         snapshots.c.source == events.c.source,
                         snapshots.c.event_id == events.c.event_id,
                     )))
        .order_by(cases.c.id)
    )
    if case_id is not None:
        query = query.where(cases.c.id == case_id)
    grouped = {}
    for row in conn.execute(query):
        item = grouped.setdefault(row.id, dict(id=row.id, account_id=row.account_id,
                                  feature_key=row.feature_key, billing=None, provisioning=None,
                                  history=row.history or []))
        if row.source:
            model = Billing if row.source == "billing" else Provisioning
            item[row.source] = model.model_validate(row.payload)

    # Time alone can make a persisted decision stale. Reads never write.
    return [Case(**item, **decide(item["billing"], item["provisioning"], now).model_dump())
            for item in grouped.values()]


def ingest(conn: Connection, event: Event, now: datetime) -> Receipt:
    """Called within one transaction. Serialize writers on the account/feature row."""
    key = dict(account_id=event.account_id, feature_key=event.feature_key)
    conn.execute(insert(cases).values(**key, last_decision={}).on_conflict_do_nothing())
    case_id = conn.scalar(sa.select(cases.c.id).filter_by(**key).with_for_update())

    identity = dict(source=event.source, event_id=event.event_id)
    payload = event.model_dump(mode="json")
    inserted = conn.scalar(
        insert(events).values(**identity, case_id=case_id, payload=payload, outcome={})
        .on_conflict_do_nothing().returning(events.c.event_id)
    )
    if inserted is None:
        if conn.scalar(sa.select(events.c.payload).filter_by(**identity)) != payload:
            raise EventConflict
        return Receipt(case_id=case_id, result="duplicate")

    case = read_cases(conn, now, case_id)[0]
    current = getattr(case, event.source)
    applied = current is None or event.revision > current.revision
    if applied:
        conn.execute(
            insert(snapshots).values(case_id=case_id, **identity)
            .on_conflict_do_update(index_elements=["case_id", "source"],
                                   set_={"event_id": event.event_id})
        )
        setattr(case, event.source, event)
    elif event.revision == current.revision:
        # Two distinct events must never silently disagree about the same revision.
        if current.model_dump(exclude={"event_id"}) != event.model_dump(exclude={"event_id"}):
            raise EventConflict

    decision = decide(case.billing, case.provisioning, now).model_dump(mode="json")
    result = "applied" if applied else "ignored"
    if applied:
        conn.execute(cases.update().filter_by(id=case_id).values(last_decision=decision))
    conn.execute(events.update().filter_by(**identity).values(outcome=dict(result=result, **decision)))
    return Receipt(case_id=case_id, result=result)


def repair(conn: Connection, case_id: int, approval: Approval, key: str,
           clock: Callable[[], datetime]) -> RepairOutcome | None:
    """One transaction. All ingestion and repair writers lock the same case row."""
    # Serialize even cross-case reuse. Hash collisions only cause a wait; compare full keys.
    conn.execute(sa.select(sa.func.pg_advisory_xact_lock(sa.func.hashtextextended(key, 0))))
    prior = conn.execute(sa.select(audit).filter_by(idempotency_key=key)).first()
    if prior:
        if prior.case_id != case_id or prior.approval != approval.model_dump():
            raise KeyConflict
        return RepairOutcome.model_validate(prior.outcome)

    locked = conn.scalar(sa.select(cases.c.id).filter_by(id=case_id).with_for_update())
    if locked is None:
        return None

    # Waits can take an approval past the cutoff. Sample time only after locking.
    now = clock()
    case = read_cases(conn, now, case_id)[0]
    observed = {s.source: s.revision for s in (case.billing, case.provisioning) if s}
    expected = {"billing": approval.billing_revision, "provisioning": approval.provisioning_revision}
    event = None
    if observed != expected:
        reason = "revision_changed"
    elif case.status != "paid_but_missing":
        reason = "ineligible"
    elif approval.provisioning_revision == 2**53 - 1:
        reason = "revision_limit"
    else:
        reason = "approved"
        event = Provisioning(
            source="provisioning", event_id="repair-" + uuid4().hex,
            account_id=case.account_id, feature_key=case.feature_key, enabled=True,
            revision=approval.provisioning_revision + 1, observed_at=now,
        )
        # Use the same event ledger, snapshot pointer and reconciliation rules as ingestion.
        receipt = ingest(conn, event, now)
        if receipt.result != "applied" or receipt.case_id != case_id:
            raise RuntimeError("Repair event was not applied")

    outcome = RepairOutcome(
        case_id=case_id, reviewer="local-reviewer", reviewed_at=now, expected=approval,
        result="enabled" if event else "rejected", reason=reason,
        observed=observed, evidence=case.evidence,
        new_revision=event.revision if event else None, event_id=event.event_id if event else None,
    )
    conn.execute(audit.insert().values(
        case_id=case_id, idempotency_key=key, approval=approval.model_dump(),
        outcome=outcome.model_dump(mode="json"),
    ))
    return outcome
