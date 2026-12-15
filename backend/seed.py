"""Load synthetic observations over HTTP. Running again replays the current batch."""
import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen


def batch(existing: list[dict], now: datetime, refresh: bool = False):
    fixtures = json.loads(Path("fixtures/demo.json").read_text())
    by_account = {case["account_id"]: case for case in existing}
    for row in fixtures:
        account = row["account_id"]
        for source, flag in (("billing", "entitled"), ("provisioning", "enabled")):
            if source not in row:
                continue
            previous = by_account.get(account, {}).get(source)
            if previous and not refresh:
                yield previous
                continue
            value, revision, age_minutes = row[source]
            if previous:
                revision = previous["revision"] + 1
            yield {
                "account_id": account, "feature_key": "advanced_reports", "source": source,
                "event_id": f"{account}-{source[0]}-{revision}", "revision": revision,
                "observed_at": (now - timedelta(minutes=age_minutes)).isoformat(), flag: value,
            }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Issue new demo revisions")
    args = parser.parse_args()
    url = "http://127.0.0.1:8000"

    def cases():
        with urlopen(url + "/api/cases", timeout=5) as response:
            return json.load(response)

    for event in batch(cases(), datetime.now(UTC), args.refresh):
        request = Request(url + "/api/demo/events", data=json.dumps(event).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            print(event["event_id"], json.load(response)["result"])
    for case in cases():
        print(case["id"], case["account_id"], case["status"])


if __name__ == "__main__":
    main()
