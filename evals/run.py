"""Exercise both explanation modes via the same HTTP routes against an isolated schema."""
import argparse
import hashlib
import json
import math
import os
import platform
import sys
from collections import Counter
from contextlib import contextmanager
from importlib.metadata import version
from time import perf_counter
from uuid import uuid4

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from backend import db
from backend.main import create_app
from backend.providers import Fake, Llama, PROMPT
from evals.fixtures import HERE, NOW, SEED


class Recorder:
    """Only the synthetic benchmark retains untrusted model proposals."""
    def __init__(self, provider):
        self.provider = provider
        self.name = provider.name
        self.raw = None

    async def propose(self, rows):
        self.raw = await self.provider.propose(rows)
        return self.raw


@contextmanager
def database():
    original = os.environ["DATABASE_URL"]
    schema = "eval_" + uuid4().hex
    admin = sa.create_engine(original)
    url = make_url(original).update_query_dict({"options": f"-csearch_path={schema}"})
    engine = sa.create_engine(url)
    with admin.begin() as conn:
        conn.execute(sa.schema.CreateSchema(schema))
    try:
        os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
        command.upgrade(Config("alembic.ini"), "head")
        yield engine
    finally:
        os.environ["DATABASE_URL"] = original
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(sa.schema.DropSchema(schema, cascade=True))
        admin.dispose()


def counts(engine):
    with engine.connect() as conn:
        return {t.name: conn.scalar(sa.select(sa.func.count()).select_from(t))
                for t in (db.cases, db.events, db.snapshots, db.audit)}


def grade(answer, label, case_id):
    refs = list(label["references"])
    for source in ("billing", "provisioning"):
        if not any(ref.startswith(source + ":") for ref in refs):
            refs.append(f"{source}:missing:{case_id}")
    # Independent fixture labels, not the backend's decision or the verifier's return value.
    return {
        "diagnosis": answer.get("diagnosis") == label["diagnosis"],
        "next_step": answer.get("next_step") == label["action"],
        "citations": sorted(answer.get("evidence_ids", [])) == sorted(refs),
    }


def measure(client, recorder, label):
    receipts = []
    for event in label["events"]:
        response = client.post("/api/demo/events", json=event)
        if response.status_code == 409:
            receipts.append("conflict")
        else:
            response.raise_for_status()
            receipts.append(response.json()["result"])
            case_id = response.json()["case_id"]
    assert receipts == label["receipts"], (label["id"], receipts)
    path = f"/api/cases/{case_id}"
    before = client.get(path).json()
    row = dict(id=label["id"], scenario=label["scenario"], expected=label["diagnosis"],
               receipts=receipts, case_id=case_id)
    recorder.raw = None
    for mode in ("baseline", "agent"):
        start = perf_counter()
        response = client.post(path + "/explanations", params={"mode": mode})
        ms = round(1000 * (perf_counter() - start), 3)
        response.raise_for_status()
        answer = response.json()
        evidence = answer.pop("evidence")
        assert row.setdefault("evidence", evidence) == evidence
        assert all(r["account_id"] == label["id"] for r in evidence)
        row[mode] = dict(ms=ms, answer=answer, checks=grade(answer, label, case_id))
    assert before == client.get(path).json()
    assert row["agent"]["answer"]["fallback_reason"] != "tool_failure"
    if recorder.raw is not None:
        row["proposal"] = recorder.raw
        try:
            row["proposal_checks"] = grade(json.loads(recorder.raw), label, case_id)
        except (ValueError, AttributeError, TypeError):
            row["proposal_checks"] = dict(diagnosis=False, citations=False, next_step=False)
    return row


def metrics(rows, mode):
    decided = [r for r in rows if r["expected"] != "insufficient_evidence"]
    abstain = [r for r in rows if r["expected"] == "insufficient_evidence"]
    latency = sorted(r[mode]["ms"] for r in rows)
    correct = lambda group: [sum(r[mode]["checks"]["diagnosis"] for r in group), len(group)]
    return dict(diagnosis=correct(decided), abstention=correct(abstain), overall=correct(rows),
                unsupported=[sum(not all(r[mode]["checks"].values()) for r in rows), len(rows)],
                next_step=[sum(r[mode]["checks"]["next_step"] for r in rows), len(rows)],
                p95_ms=latency[math.ceil(.95 * len(rows)) - 1],
                outcomes=dict(Counter(r[mode]["answer"]["fallback_reason"] or
                                      r[mode]["answer"]["method"] for r in rows)))


def run(split, provider):
    fixture = (HERE / f"{split}.json").read_bytes()
    labels = json.loads(fixture)
    recorder = Recorder(provider)
    with database() as engine, TestClient(create_app(
        engine, lambda: NOW, reviewer_token="synthetic-eval", provider=recorder
    )) as client:
        rows = [measure(client, recorder, label) for label in labels]
        actual = counts(engine)
        applied = sum(r["receipts"].count("applied") for r in rows)
        ignored = sum(r["receipts"].count("ignored") for r in rows)
        expected = dict(cases=len(rows), source_events=applied+ignored, snapshots=applied,
                        repair_audit=0)
        assert actual == expected, (actual, expected)
        with engine.connect() as conn:
            postgres = conn.scalar(sa.text("SHOW server_version"))
    proposed = [r["proposal_checks"] for r in rows if "proposal_checks" in r]
    summary = {m: metrics(rows, m) for m in ("baseline", "agent")}
    summary["proposals"] = dict(total=len(proposed), **{
        k: sum(r[k] for r in proposed) for k in ("diagnosis", "citations", "next_step")
    }, unsupported=sum(not all(r.values()) for r in proposed))
    summary["effects"] = dict(counts=actual, duplicate_deliveries=sum(
        r["receipts"].count("duplicate") for r in rows), extra_rows=sum(actual.values())-sum(expected.values()))
    return dict(split=split, seed=SEED, frozen_clock=NOW.isoformat(),
                fixture_sha256=hashlib.sha256(fixture).hexdigest(), provider=provider.name,
                prompt_sha256=hashlib.sha256(PROMPT.encode()).hexdigest(),
                versions={"python": platform.python_version(), "postgres": postgres, **{
                    name: version(name) for name in ("fastapi", "mcp", "pydantic", "sqlalchemy", "httpx")
                }}, summary=summary, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "heldout"], default="dev")
    parser.add_argument("--provider", choices=["llama", "fake"], default="fake")
    args = parser.parse_args()
    results = run(args.split, Llama() if args.provider == "llama" else Fake())
    print(json.dumps(results["summary"], indent=2), file=sys.stderr)
    print(json.dumps(results, indent=2))
