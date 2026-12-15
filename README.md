# SeatSync

SeatSync helps support staff see why an account entitled to Advanced Reports still lacks access by comparing simulated billing and provisioning evidence.

![SeatSync showing the paid but missing case with billing and provisioning revisions](docs/workbench.png)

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

## How a case is decided

```mermaid
flowchart LR
    B[Simulated billing] -->|entitled| API[FastAPI]
    P[Simulated provisioning] -->|enabled| API
    API --> Rules[Deterministic reconciliation]
    Rules -->|one SQLAlchemy transaction| DB[(PostgreSQL)]
    DB -->|current observations| API
    UI[React workbench] -->|GET /api/cases| API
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

The M1 run passed 8 API/database tests and 3 UI tests. Eight concurrent deliveries of two distinct events produced two applications, six duplicates and one case. Chromium verified all five cases and the empty queue. These are integration checks. No agent benchmark has run.

## Scope

M1 is local and synthetic. Ingestion is unauthenticated. Keep it on loopback. There is no repair endpoint, public deployment, MCP server or provider. M2 will add reviewer approval, locked revision checks and an audit trail for sandbox-only repair. Real external writes would require a separate reliability design. M3 will evaluate explanation quality against a deterministic baseline. M4 covers release automation and read-only hosting.
