# SeatSync

[![SeatSync checks](https://github.com/Devsachin2003/SeatSync/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Devsachin2003/SeatSync/actions/workflows/ci.yml)

**A customer paid for Advanced Reports. Why is the feature still locked?** SeatSync compares billing with actual access, shows the evidence behind each mismatch, and lets a support reviewer approve a repair in a local sandbox.

**[Open the live read-only demo ↗](https://seatsync-d8yr.onrender.com/)** · Select **Northstar Labs** and click **Explain with rules** to inspect both sources. The first visit after inactivity can take about a minute.

[Quickstart](#quickstart) · [90-second walkthrough](docs/demo.md) · [Architecture](#how-it-works) · [Benchmark](#did-the-model-help) · [Render + Neon setup](docs/deployment.md#free-render-and-neon-demo)

![Northstar Labs has an active billing entitlement at revision 42 and disabled provisioning at revision 17. The workbench shows both observations and the review action.](docs/before.png)

## Follow one case

1. **Find the mismatch.** Northstar Labs is entitled to Advanced Reports, but provisioning shows access disabled. Both observations are under 15 minutes old.
2. **Check the evidence.** Each source has its own revision and event ID. If either revision changes during review, SeatSync [rejects the stale approval](docs/stale.png) with HTTP 409.
3. **Approve once.** After the reviewer refreshes and approves, provisioning advances one revision. Billing stays unchanged. The [case becomes matched](docs/after.png) and the audit timeline records the decision.

All accounts and feeds are synthetic. Only the local sandbox supports repairs. No live billing integration, customer data or external provisioning is involved.

## Quickstart

With Docker and Compose running, clone the repository and load five example cases.

```sh
git clone https://github.com/Devsachin2003/SeatSync.git
cd SeatSync
docker compose up --build -d --wait
docker compose exec -T api python -m backend.seed
```

Open the [local workbench](http://127.0.0.1:8040) or [interactive API docs](http://127.0.0.1:8040/docs). No model key is needed. The [demo script](docs/demo.md) covers reviewer access, stale approvals and retries.

| Example account | What the evidence shows | Support action |
| --- | --- | --- |
| Northstar Labs | Paid feature disabled | Review a sandbox repair |
| Cedar Studio | Provisioning observation missing | Request provisioning evidence |
| Orbit Works | Entitled and enabled | No change |
| Fieldstone | Enabled without entitlement | Investigate without revoking access |
| Lumen Health | Billing observation stale | Request fresh billing evidence |

Run the seed command again to test deduplication. To restore the original scenarios after 15 minutes, use `docker compose exec -T api python -m backend.seed --refresh`. This creates new revisions and resets fixture flags. Stop with `docker compose down`.

## How it works

```mermaid
flowchart TD
    B[Simulated billing] -->|Entitlements| A[FastAPI]
    P[Simulated provisioning] -->|Access| A
    UI[React workbench] <-->|Cases and approvals| A
    A --> R[Reconciliation rules]
    R <-->|Events, snapshots and audit| DB[(PostgreSQL)]
    A -->|Optional explanation| M[Two read-only MCP tools]
    M --> V[Verified explanation or fallback]
    V --> UI
```

**The backend decides whether a repair is safe.** It locks the case, checks both revisions and re-evaluates freshness. The provisioning event, case update and audit record commit in one PostgreSQL transaction. Eight concurrent retries with the same key produced one repair in the [integration tests](backend/tests/test_repairs.py).

## Did the model help?

**The rules template remains the default.** On 32 held-out synthetic cases, the local Qwen model made four incorrect recommendations. The verifier caught all four. The displayed summaries and actions were identical to the baseline in every case.

| Held-out metric | Rules | Qwen with verification and fallback |
| --- | ---: | ---: |
| Correct diagnoses on fresh evidence | 24/24 | 24/24 |
| Correct abstentions on missing or stale evidence | 8/8 | 8/8 |
| Unsupported answers shown | 0/32 | 0/32 |
| p95 latency | 4.015 ms | 1,038.917 ms |

The model got 20 of 24 diagnoses right before verification. The backend skipped inference on the other eight cases. The model could choose the order of verified facts, with no free-form claims or write tools. The experiment found no improvement in this format. It did not measure human preferences.

[Evaluation method and failures](evals/README.md) · [Raw results](evals/results/heldout-llama.json) · [Reproduce the benchmark](evals/README.md#reproduce)

## Explore the implementation

| Area | Start here |
| --- | --- |
| Python, FastAPI and Pydantic | [Routes](backend/main.py) · [Typed snapshots and decision rules](backend/domain.py) |
| SQLAlchemy, PostgreSQL and Alembic | [Transactions](backend/db.py) · [Schema and constraints](migrations/versions) |
| React, TypeScript and Vite | [Case queue](frontend/src/App.tsx) · [Reviewer workflow](frontend/src/Review.tsx) |
| MCP and OpenTelemetry | [Scoped tools](backend/mcp_server.py) · [Verification and tracing](backend/explain.py) |
| Testing and release | [GitHub Actions](.github/workflows/ci.yml) · [Read-only demo](docs/public.png) · [Rollback](docs/rollback.md) |

Run `scripts/test-ci.sh` for the PostgreSQL, MCP and fake-provider checks. Run `scripts/release-ci.sh` for frontend tests, reproducible image builds and read-only HTTP checks. Both scripts require Docker and Python 3.11+ and use disposable databases.

[Engineering guide](docs/engineering.md) · [Add a second billing feed](docs/integration.md) · [Release runbook](docs/deployment.md)
