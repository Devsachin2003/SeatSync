#!/bin/sh
set -eu
# Keep developer and release data outside this disposable Compose project.
project="seatsync-tests-$$"
results=$(mktemp)
cleanup() {
  docker compose -p "$project" down --volumes
  rm -f "$results"
}
trap cleanup EXIT
python3 scripts/check-docs.py
python3 -m evals.check
docker compose -p "$project" run --build --rm -T tests
docker compose -p "$project" run --rm -T tests python -m evals.run --split heldout --provider fake > "$results"
python3 - "$results" <<'PY'
import json, sys
summary = json.load(open(sys.argv[1]))["summary"]
for name in ("baseline", "agent"):
    if summary[name]["overall"] != [32, 32] or summary[name]["unsupported"] != [0, 32]:
        raise SystemExit(f"{name} failed the held-out checks")
if summary["agent"]["outcomes"] != {"agent": 24, "insufficient_evidence": 8}:
    raise SystemExit("Unexpected fake-provider fallback")
print("Fake provider and rules passed all held-out checks")
PY
