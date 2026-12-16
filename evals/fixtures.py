"""Generate frozen input and labels. No imports from the system under evaluation."""
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
SEED = 371
HERE = Path(__file__).parent

# scenario, billing flag, provisioning flag, manual diagnosis, manual action
SCENARIOS = [
    ("both_on", True, True, "matched", "no_change"),
    ("both_off", False, False, "matched", "no_change"),
    ("missing_access", True, False, "paid_but_missing", "review_enable"),
    ("unexpected_access", False, True, "review_only", "investigate"),
    ("no_billing", None, True, "insufficient_evidence", "refresh"),
    ("no_provisioning", True, None, "insufficient_evidence", "refresh"),
    ("stale_billing", True, False, "insufficient_evidence", "refresh"),
    ("stale_provisioning", False, True, "insufficient_evidence", "refresh"),
    ("duplicate_billing", True, False, "paid_but_missing", "review_enable"),
    ("duplicate_provisioning", True, True, "matched", "no_change"),
    ("older_billing", False, True, "review_only", "investigate"),
    ("older_provisioning", True, False, "paid_but_missing", "review_enable"),
    ("conflict_id", True, True, "matched", "no_change"),
    ("conflict_revision", False, True, "review_only", "investigate"),
    ("exact_boundary", True, False, "paid_but_missing", "review_enable"),
    ("same_source_ids", False, False, "matched", "no_change"),
]


def generate():
    rng = random.Random(SEED)
    splits = {"dev": [], "heldout": []}
    for n, ix in enumerate([0, 1, 2, 3, 4, 7, 8, 13] + list(range(16)) * 2):
        scenario, billing, provisioning, label, action = SCENARIOS[ix]
        account = f"synthetic-{n:02}"
        events, expected, refs = [], [], []
        for source, flag, value in [("billing", "entitled", billing),
                                    ("provisioning", "enabled", provisioning)]:
            if value is None:
                continue
            age = rng.randint(0, 899)
            if scenario == "stale_" + source:
                age = 901 if n < 24 else 7200
            if scenario == "exact_boundary":
                age = 900
            eid = f"{source[0]}{rng.randrange(10000, 99999)}"
            if scenario == "same_source_ids":
                eid = f"shared{n}"
            event = dict(account_id=account, source=source, feature_key="advanced_reports",
                         event_id=eid, revision=rng.randint(2, 999),
                         observed_at=(NOW - timedelta(seconds=age)).isoformat(), **{flag: value})
            events.append(event)
            refs.append(source + ":" + eid)
            expected.append("applied")
            if scenario == "duplicate_" + source:
                events.append(event)
                expected.append("duplicate")
            if scenario == "older_" + source:
                events.append({**event, flag: not value, "event_id": eid+"old",
                               "revision": event["revision"] - 1})
                expected.append("ignored")
            if scenario.startswith("conflict") and source == "billing":
                conflict = {**event, flag: not value}
                if scenario == "conflict_revision":
                    conflict["event_id"] += "new"
                events.append(conflict)
                expected.append("conflict")
        # Reverse source arrival order on the second pass, keeping a feed's own order.
        if n >= 24:
            pairs = sorted(zip(events, expected), key=lambda pair: pair[0]["source"], reverse=True)
            events, expected = map(list, zip(*pairs))
        splits["dev" if n < 8 else "heldout"].append(dict(
            id=account, scenario=scenario, events=events, receipts=expected,
            diagnosis=label, action=action, references=refs,
        ))
    return splits


if __name__ == "__main__":
    for split, rows in generate().items():
        (HERE / f"{split}.json").write_text(json.dumps(rows, indent=2) + "\n")
