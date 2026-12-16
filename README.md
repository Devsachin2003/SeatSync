# SeatSync

SeatSync compares simulated billing and provisioning evidence so support can spot missing Advanced Reports access and approve a narrowly scoped sandbox repair.

![SeatSync showing the paid but missing case with billing and provisioning revisions](docs/explanation.png)

[90-second demo](docs/demo.md) · [Read-only screenshot](docs/public.png) · [Deployment](docs/deployment.md) · [Rollback](docs/rollback.md) · [Second feed handoff](docs/integration.md)

## Explanation results

The rules baseline remains the default. The optional local model produced the same displayed text on all 32 held-out cases after verification. Its raw proposals were correct on 20 of 24 fresh pairs. All four errors recommended investigation where disabled access agreed with the absence of an entitlement.

| Held-out synthetic cases | Rules | Verified Qwen path |
| --- | ---: | ---: |
| Diagnosis accuracy, fresh pairs | 24/24 | 24/24 |
| Correct abstentions | 8/8 | 8/8 |
| Unsupported answers displayed | 0/32 | 0/32 |
| p95 response time | 4.015 ms | 1,038.917 ms |

Four duplicate deliveries produced zero extra rows. Explanation calls produced no repairs. No paid API was used. This run did not demonstrate an improvement in support usefulness. See the [method, scoring rubric, commands and failures](evals/README.md) and [raw results](evals/results/heldout-llama.json).

## Run the local demo

From a clean checkout, use Docker with Compose v2 or newer. The first build needs network access to public package registries. No host Python, Node, database setup, model key or other credentials are required.

```sh
docker compose up --build -d --wait
curl -fsS http://127.0.0.1:8040/healthz
curl -fsS http://127.0.0.1:8040/readyz
docker compose exec -T api python -m backend.seed
```

Open [the workbench](http://127.0.0.1:8040) or [the API docs](http://127.0.0.1:8040/docs). Compose binds the API to loopback and keeps PostgreSQL on its private network. The image runs Alembic before Uvicorn starts. If port 8040 is occupied, copy `.env.example` to `.env` and change `SEATSYNC_PORT`. The seed command runs inside the container.

1. Select **Northstar Labs**. Billing r42 says entitled. Provisioning r17 says disabled. Inspect the event IDs, ages and reason code.
2. Compare **Cedar Studio**, where provisioning has never reported, with **Lumen Health**, where billing is stale. Both require evidence. **Orbit Works** matches and **Fieldstone** needs human review.
3. Replay the same snapshots and click **Refresh**. The queue also refreshes every 30 seconds.

```sh
docker compose exec -T api python -m backend.seed
docker compose exec -T db psql -U seatsync -c "SELECT (SELECT count(*) FROM source_events) AS events, (SELECT count(*) FROM snapshots) AS snapshots, (SELECT count(*) FROM cases) AS cases;"
```

A second run returns nine duplicates on a clean seed. Counts stay at 9 events, 9 current snapshots and 5 cases. The command reuses the stored payload for each existing fixture source, including its original timestamp. Replaying never makes evidence younger. After the demo ages, issue **new** fixture revisions to restore the original scenarios. This also resets the reported flags for the fixture sources.

```sh
docker compose exec -T api python -m backend.seed --refresh
```

Stop with `docker compose down`. The named database volume persists between runs.

## Compare explanations

Use **Explain with rules** for the deterministic template. The standard local Compose configuration also offers **Fake agent** to exercise the full MCP path without model weights. The screenshot above shows the optional local model. Click a citation to jump to the associated source card. Public mode forces rules on the server even for explicit agent requests.

```sh
curl -fsS -X POST 'http://127.0.0.1:8040/api/cases/1/explanations?mode=baseline'
curl -fsS -X POST 'http://127.0.0.1:8040/api/cases/1/explanations?mode=agent'
```

For real local inference, start [the model launcher](evals/README.md#reproduce) in another terminal. The following command enables the local model and OpenTelemetry case and tool spans. Run the second command to return to the default settings. Recreating the API rotates the reviewer token.

```sh
SEATSYNC_PROVIDER=llama SEATSYNC_TRACE=1 docker compose up -d --wait api
docker compose up -d --wait api
```

The API opens a private [stdio MCP session](backend/mcp_server.py) with one frozen case and exactly two zero-argument reads, `get_billing_entitlement` and `get_provisioning_state`. The child receives only the scoped evidence and SDK process defaults. No public MCP endpoint or database credentials are needed. [The verifier](backend/explain.py) checks structured results against the original snapshots and ignores tool text. Only fresh pairs go to [the provider](backend/providers.py). It can propose a diagnosis, two evidence IDs, an action and which source to present first. It has no SQL, URL selection, approval or write tools. The API rechecks evidence before returning an agent result. Changed evidence returns 409. Missing or stale observations, timeouts and rejected proposals use deterministic responses.

## How a case is decided

```mermaid
flowchart LR
    B[Simulated billing] -->|entitled| API[FastAPI]
    P[Simulated provisioning] -->|enabled| API
    API --> Rules[Deterministic reconciliation]
    Rules -->|one SQLAlchemy transaction| DB[(PostgreSQL)]
    DB -->|current observations| API
    UI[React workbench] -->|GET /api/cases| API
    UI -->|Reviewer approval and expected revisions| API
    DB -->|Repair history| API
    API -->|Frozen case| MCP[Two local stdio reads]
    MCP -->|Structured evidence| Verify[Explanation verifier]
    Verify <-->|Typed proposal| Model[Fake or local Qwen]
    Verify -->|Checked answer or fallback| API
```

The [fixtures](fixtures/demo.json) store a flag, independent source revision and age in minutes for each simulated feed. Missing entries produce no event. The [seed client](backend/seed.py) turns these into separate HTTP requests to `POST /api/demo/events`. Use the OpenAPI docs for the discriminated billing and provisioning schemas.

- [Contracts and rules](backend/domain.py) normalize timestamps to UTC. A source is fresh through exactly 900 seconds. Future observations are rejected. Missing or stale evidence takes precedence over every comparison.
- [Persistence](backend/db.py) locks the case row for the account and feature. The [migration](migrations/versions/0001_cases.py) enforces unique case identity and a primary key of `(source, event_id)`. Equal normalized payloads are safe retries. Conflicting reuse returns 409 and rolls back. An older revision is recorded as ignored. A different payload at the current revision also returns 409.
- Each current snapshot points to an event for that case and source. Its payload carries the revision and observation time. The event outcome records the decision and the event IDs used. The last applied decision and both pointers commit together. PostgreSQL sequence gaps are expected after insert conflicts.
- [The API](backend/main.py) re-evaluates freshness with an injectable clock on every queue and detail read. The persisted decision is historical. `GET /api/cases` includes the evidence for this small queue. `GET /api/cases/{id}` returns a single case using its numeric ID. The UI displays the server's decision as of the last check.
- Request logs include a generated `X-Request-ID`, route, status, duration and event outcome. They omit payloads. Check `docker compose logs api` for rejected event conflicts.

| Billing | Provisioning | Decision |
| --- | --- | --- |
| Entitled | Disabled | paid_but_missing |
| No entitlement | Enabled | review_only |
| Entitled | Enabled | matched |
| No entitlement | Disabled | matched |
| Missing or stale | Any | insufficient_evidence |
| Any | Missing or stale | insufficient_evidence |

## Verify

```sh
docker compose run --build --rm tests
docker compose exec -T api alembic check
```

Pytest creates a unique temporary PostgreSQL schema per test, migrates it and drops it after the test. The UI build runs Vitest and TypeScript checks. To run them separately with Node 24 and npm, use the commands below.

```sh
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
```

The M4 run passed 44 backend tests and 9 UI tests. Eight concurrent deliveries of two distinct source events produced two applications, six duplicates and one case. Eight simultaneous identical approvals produced one repair with zero duplicate side effects. Competing approvals with different keys yielded one 200 and one 409. A forced audit insert failure rolled back the provisioning event, snapshot and case together. See [integration tests](backend/tests/test_repairs.py) and the [recorded browser flow](docs/demo.md#recorded-local-run).

## Approve a repair

Compose defaults to local mode on loopback. Retrieve the single local reviewer's random token from a private terminal. It rotates each time the API process starts. Anyone with access to this container can retrieve it.

```sh
docker compose exec -T api cat /tmp/seatsync-reviewer
```

Open **Review repair** on a fresh paid-but-missing case. Inspect the account ID and source revisions, enter the token and check the consent box. Only **Approve & enable** submits the request. The form pauses polling, holds the token in memory and reuses the same key if a response is lost. Refreshing or closing the form discards the credentials and approval. If the server returns 409, refresh and review the new observations.

`POST /api/cases/{id}/repairs` expects an `Authorization: Bearer <local token>` header, a unique `Idempotency-Key` and a body like the following. Use the actual displayed revisions.

```json
{"approved": true, "billing_revision": 42, "provisioning_revision": 17}
```

- [The transaction](backend/db.py) serializes requests sharing a key using a PostgreSQL advisory transaction lock. It compares the full key, case and request before replaying the original outcome. A changed request or case using that key gets 409.
- New approvals lock the same case row as ingestion. The server samples the clock after locking, reads both current snapshots and recomputes eligibility. Only two fresh, unchanged observations proving paid-but-missing can advance provisioning by one revision. The account and feature come from the case.
- Successful provisioning events, snapshot updates, case decisions and [append-only audit records](migrations/versions/0002_repair_audit.py) commit together. Rejected stale or ineligible approvals persist a rejection without changing access. Duplicate retries produce no additional record. Authentication failures, malformed requests and key conflicts do not create approval records.
- Repair history includes expected and observed revisions, evidence IDs, reviewer, UTC time, decision and any resulting provisioning event ID. The database trigger rejects update, delete and truncate on the audit table. The local database owner still controls the schema.

## Read-only release

Run the release independently of your local sandbox. It uses a dedicated PostgreSQL volume, a restricted database login and a non-root web container. The fixed synthetic snapshot is evaluated at 2026-01-01 12:00 UTC, so the five scenarios remain stable. The UI labels this reference time. The sandbox continues to use the current time.

```sh
scripts/build-release.sh seatsync-release:local
docker compose -f compose.release.yaml up -d --wait
python3 scripts/verify-public.py http://127.0.0.1:18040
```

Open the [local read-only release](http://127.0.0.1:18040). The release image serves the UI and API together, rejects both mutations with 403 and always uses deterministic explanations. Setup runs the same image with the `init` command before the web process starts. Running it again verifies the existing snapshot. Stop with `docker compose -f compose.release.yaml down`.

[GitHub Actions](.github/workflows/ci.yml) checks pull requests and pushes. Run its jobs locally using `scripts/test-ci.sh` and `scripts/release-ci.sh`. The jobs use isolated Compose projects and remove their test volumes. The release check compares cached and uncached AMD64 builds, verifies database privileges and exercises the HTTP service. Neither job publishes an image or deploys infrastructure.

See the [release runbook](docs/deployment.md) for the hosted service and managed Postgres steps, [rollback and recovery](docs/rollback.md) and [the second mock billing feed handoff](docs/integration.md).

## Sandbox mode switch

After seeding locally, start the same stack in public demo mode on loopback. Both write routes return 403, including requests with validly formatted credentials. The workbench displays **Public read-only demo**. Switch back with the second command.

```sh
SEATSYNC_MODE=public docker compose up -d --wait api
SEATSYNC_MODE=local docker compose up -d --wait api
```

Outside Compose the API enables writes only when `SEATSYNC_MODE=local`. Local simulated event ingestion remains unauthenticated and can replace fixture states with newer observations. Keep it on loopback. The reviewer token is a single-user sandbox mechanism. There are no external writes. Real provisioning would require a separate reliability design for remote idempotency, retries and outcome verification because a remote API cannot share this PostgreSQL transaction.

Local release verification is complete. No image, remote repository or live service has been published.
