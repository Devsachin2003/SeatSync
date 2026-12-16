"""Smoke-test an authorized synthetic SeatSync release using stdlib HTTP only."""
import json
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(base):
    def call(path, body=None, expected=200):
        request = Request(base + path, data=None if body is None else json.dumps(body).encode(),
                          headers={"Content-Type": "application/json",
                                   "Idempotency-Key": "public-check"})
        try:
            response = urlopen(request, timeout=90)
        except HTTPError as error:
            response = error
        with response:
            require(response.status == expected, f"{path} returned {response.status}, expected {expected}")
            require(response.url == base + path, "Use the final URL without redirects")
            require(response.headers.get("X-SeatSync-Mode") == "public", "Public mode required")
            require(response.headers.get("X-SeatSync-Provider") == "baseline", "Rules required")
            require(response.headers.get("X-SeatSync-Snapshot") == "2026-01-01T12:00:00+00:00",
                    "Unexpected snapshot")
            require(response.headers.get("X-Request-ID"), "Request ID missing")
            data = response.read()
            print(request.get_method(), path, response.status)
            return json.loads(data) if response.headers.get_content_type() == "application/json" else data

    require(call("/healthz")["status"] == "ok", "Not healthy")
    require(call("/readyz")["status"] == "ready", "Not ready")
    page = call("/").decode()
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page)
    require({"js", "css"} <= {a.split(".")[-1] for a in assets}, "Bundle references missing")
    for asset in assets:
        require(len(call(asset)) > 1000, "Missing bundle")
    rows = call("/api/cases")
    expected = {
        "northstar-labs": "paid_but_missing", "cedar-studio": "insufficient_evidence",
        "orbit-works": "matched", "fieldstone": "review_only", "lumen-health": "insufficient_evidence",
    }
    require(len(rows) == 5 and {r["account_id"]: r["status"] for r in rows} == expected,
            "Unexpected demo queue")
    require(not any(r["history"] for r in rows), "Unexpected reviewer history")
    case = next(r for r in rows if r["account_id"] == "northstar-labs")
    path = f"/api/cases/{case['id']}"
    require(call(path) == case, "Detail differs from queue")
    for mode in ("baseline", "agent"):
        result = call(path + "/explanations?mode=" + mode, {})
        require(result["method"] == "baseline" and result["provider"] is None
                and result["diagnosis"] == case["status"], "Unexpected explanation")
    # Replay existing evidence so even an accidental write-enabled target gets a duplicate.
    call("/api/demo/events", case["billing"], 403)
    call(path + "/repairs", {"approved": True, "billing_revision": case["billing"]["revision"],
                             "provisioning_revision": case["provisioning"]["revision"]}, 403)
    require(call("/api/cases") == rows, "State changed")
    print("PASS: five fixed cases, rules only, writes forbidden, queue unchanged")


if __name__ == "__main__":
    verify(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:18040")
