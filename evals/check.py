"""Audit saved paired results without starting a server or loading a model."""
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from evals.fixtures import HERE, NOW, SEED, generate


def check(path: Path):
    run = json.loads(path.read_text())
    source = HERE / (run["split"] + ".json")
    labels = json.loads(source.read_text())
    assert labels == generate()[run["split"]]
    assert run["fixture_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert run["seed"] == SEED and run["frozen_clock"] == NOW.isoformat()
    rows = run["rows"]
    assert len(rows) == len(labels)
    identical = 0
    for row, label in zip(rows, labels):
        assert (row["id"], row["expected"], row["receipts"]) == (
            label["id"], label["diagnosis"], label["receipts"])
        active = {e["source"]: e for e, receipt in zip(label["events"], label["receipts"])
                  if receipt == "applied"}
        assert [r["source"] for r in row["evidence"]] == ["billing", "provisioning"]
        for observation in row["evidence"]:
            name = observation["source"]
            event = active.get(name)
            assert observation["account_id"] == row["id"]
            assert observation["case_id"] == row["case_id"]
            assert observation["missing"] == (event is None)
            if event is None:
                assert observation["value"] is None and observation["revision"] is None
                assert observation["id"] == f"{name}:missing:{row['case_id']}"
                continue
            assert observation["id"] == name + ":" + event["event_id"]
            assert observation["revision"] == event["revision"]
            assert observation["value"] == event.get("enabled", event.get("entitled"))
            when = datetime.fromisoformat(event["observed_at"])
            assert datetime.fromisoformat(observation["observed_at"]) == when
            assert observation["stale"] == ((NOW - when).total_seconds() > 900)
        for mode in ("baseline", "agent"):
            answer = row[mode]["answer"]
            assert answer["diagnosis"] == label["diagnosis"]
            assert answer["next_step"] == label["action"]
            assert sorted(answer["evidence_ids"]) == sorted(r["id"] for r in row["evidence"])
        if row["expected"] == "insufficient_evidence":
            assert "proposal" not in row
        else:
            proposal = json.loads(row["proposal"])
            checks = {
                "diagnosis": proposal["diagnosis"] == label["diagnosis"],
                "citations": sorted(proposal["evidence_ids"]) == sorted(label["references"]),
                "next_step": proposal["next_step"] == label["action"],
            }
            assert checks == row["proposal_checks"]
            assert (row["agent"]["answer"]["method"] == "agent") == all(checks.values())
        identical += all(row["baseline"]["answer"][k] == row["agent"]["answer"][k]
                         for k in ("summary", "action"))
    for mode in ("baseline", "agent"):
        times = sorted(r[mode]["ms"] for r in rows)
        assert run["summary"][mode]["p95_ms"] == times[math.ceil(len(times) * .95) - 1]
    print(f"{path.name}: {len(rows)} evidence pairs verified, {identical} identical summaries and actions")


if __name__ == "__main__":
    for result in sorted((HERE / "results").glob("*.json")):
        check(result)
