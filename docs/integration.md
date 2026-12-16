# Adding a second simulated billing feed

Treat a new feed as a second adapter for the existing simulated billing authority. Convert it to [Billing](../backend/domain.py) before calling the existing local ingestion endpoint. The [reconciliation rule](../backend/domain.py) and [transaction](../backend/db.py) stay unchanged.

| Example feed field | SeatSync field | Mapping |
| --- | --- | --- |
| org | account_id | Resolve a known synthetic account ID. Reject unmapped organizations. |
| product | feature_key | Map only the known Advanced Reports SKU to advanced_reports. |
| access | entitled | Map explicit granted and revoked values to strict booleans. Reject unknown values. |
| sequence | revision | Preserve a positive, increasing billing revision. |
| read_time | observed_at | Require an offset and normalize to UTC. Preserve the original observation time on retries. |
| delivery_id | event_id | Give the ID a stable feed prefix such as mock2-. Keep the full identifier within 80 characters. |
| adapter identity | source | Always billing. |

Use a separate fixture account for the second feed or a shared authoritative billing sequence. A prefix avoids event ID collisions but cannot make two independent revision counters comparable. If replacing a feed for the same account, define an explicit monotonic handover first. Never compare a billing sequence with a provisioning revision.

For example, normalize a granted observation to the following payload using the actual synthetic observation time.

```json
{"source":"billing","event_id":"mock2-101","account_id":"maple-labs","feature_key":"advanced_reports","entitled":true,"revision":101,"observed_at":"2026-01-01T11:58:00Z"}
```

Submit it only to a local sandbox via `POST /api/demo/events`. This historical example is stale on a live clock. Missing data must remain missing. Validate a duplicate retry, changed payload under the same ID, delayed revision, explicit revocation, missing provisioning, and timestamps at and beyond 15 minutes. Use [the existing integration tests](../backend/tests/test_flow.py) as examples. The release image rejects ingestion.
