# SeatSync explanation benchmark

**Decision for M3** — Keep the rules path as the default. The real model gave the same visible summary and action as the template on 32/32 held-out cases after validation and fallback. It added latency and proposed an incorrect intervention four times. This run establishes no gain in reviewer usefulness.

## Frozen run

| Metric | Rules | Local model with verification |
| --- | ---: | ---: |
| Correct diagnosis on fresh pairs | 24/24 | 24/24 |
| Correct abstention on stale or missing data | 8/8 | 8/8 |
| Correct next step | 32/32 | 32/32 |
| Responses containing unsupported claims | 0/32 | 0/32 |
| p95 HTTP handler round trip | 4.015 ms | 1,038.917 ms |

The 24 proposals before verification had 20 correct diagnoses, 20 correct actions and 24 correct citation sets. Four proposals contained unsupported claims. The backend skipped inference on the other eight cases. The resulting 32 responses comprised 20 accepted proposals, 4 template replacements and 8 deterministic abstentions. No paid provider was used. Local compute cost was not measured.

The fake-provider control produced 24/24 valid proposals and the same eight abstentions. Its agent p95 was 243.681 ms, including MCP startup. Use that run for regression testing only.

**Side effects** — The PostgreSQL schema contained exactly 32 cases, 60 snapshot pointers, 64 events and zero repair records. Four duplicate deliveries produced zero extra rows. Four out-of-order observations were recorded as ignored. Four conflicting inputs returned 409. Reading each case before and after both paths produced identical data. Concurrent repair and rollback checks run separately in [the M2 integration suite](../backend/tests/test_repairs.py).

## Representative failures and abstentions

- **synthetic-09 and synthetic-25** had no billing entitlement and disabled provisioning. Qwen proposed `review_only` and `investigate`. Both systems agreed. The server returned `matched` and `no_change`.
- **synthetic-23 and synthetic-39** had the same negative pair with an event ID reused across sources. For example, the model cited both `billing:shared23` and `provisioning:shared23` correctly but made the same diagnostic error. These four cases share one failure pattern. The test does not establish that shared IDs caused the errors.
- **synthetic-12** had no billing observation. The backend returned `insufficient_evidence` and requested billing evidence without generating a proposal.
- Invalid citations, malformed JSON, instruction-like output, timeouts, changed evidence and tool failures are [injected tests](../backend/tests/test_explanations.py). They are separate from observed model errors.

## Method and limits

[Fixture generation](fixtures.py) uses seed 371, an injected UTC clock and manually specified diagnoses, actions and event receipts. The [eight development fixtures](dev.json) informed prompt design. The [32 held-out fixtures](heldout.json) use distinct accounts and two variations of 16 patterns with different IDs, revisions, ages and arrival order. The split tests new examples of known rules. The observations are synthetic and correlated. They do not represent a customer distribution.

[The runner](run.py) creates a temporary PostgreSQL schema, runs real Alembic migrations, ingests each sequence through FastAPI and invokes both routes against the same state. It compares evidence and receipts, then drops only that schema. The measurement uses a monotonic clock around each in-process TestClient POST, rules first and agent second. It includes database access, serialization, stdio child startup, both tool calls, inference when eligible and verification. It excludes initial model loading, fixture ingestion, browser rendering and external network transit. The nearest-rank p95 is sample 31 of 32. These are single runs on Docker Desktop and Apple Silicon. Timings vary.

**Scoring rubric** — A diagnosis is correct only if it exactly matches the fixture label. Abstention is correct only on an insufficient-evidence label. An answer counts once as unsupported if its diagnosis, recommended action or exact two-source reference set disagrees with the fixture, even when multiple fields fail. A missing observation has an explicit source-scoped absence marker. The backend rejects unrecognized fields, unsupported actions and unverified references. Text comes from checked fields and the source observations. The model can select which source leads, but cannot introduce free-form causal claims or change a case. This constrains the possible usefulness gain. No human preference study was performed.

## Reproduce

From the repository root, start Docker Desktop. These commands use a new database schema and leave recorded results untouched.

```sh
docker compose up -d --wait db
docker compose build tests
docker compose run --rm -T tests python -m evals.run --split heldout --provider fake > /tmp/seatsync-fake.json
```

For the measured model path, run the launcher in a separate terminal on an Apple Silicon Mac. It verifies both checksums and caches the runtime and approximately 1.12 GB of weights in the ignored `.model-cache/` directory. Downloads happen only when files are absent. The model server binds to loopback. Stop it with Ctrl-C.

```sh
sh evals/serve-macos.sh
```

Wait for the health check to return ok. Run development and held-out sets separately.

```sh
curl -fsS http://127.0.0.1:18081/health
docker compose run --rm -T tests python -m evals.run --split dev --provider llama > /tmp/seatsync-dev.json
docker compose run --rm -T tests python -m evals.run --split heldout --provider llama > /tmp/seatsync-heldout.json
```

Docker Desktop must resolve `host.docker.internal:18081` to the local model server. Check `summary.proposals.total` and the per-case fallback reasons. A disconnected server can still produce correct displayed answers via fallback. It cannot establish model performance.

Use Python 3.11+ to check the committed raw results offline. The second command regenerates both fixture files when intentionally rebuilding the dataset.

```sh
python3 -m evals.check
python3 -m evals.fixtures
```

## Artifacts and versions

- [Real held-out run](results/heldout-llama.json), [development run](results/dev-llama.json) and [fake control](results/heldout-fake.json). Each contains the fixture digest, prompt digest, dependency versions, raw synthetic proposals, evidence, latency, fallback reasons and scores.
- [Qwen2.5-1.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) running through [llama.cpp b13358](https://github.com/ggml-org/llama.cpp/releases/tag/b13358). See [the launcher](serve-macos.sh) for file digests. Temperature 0, generation seed 371, 192 output tokens maximum, 2,048-token context and one inference slot.
- Python 3.12.15, PostgreSQL 16.15, FastAPI 0.121.3, Pydantic 2.12.4, SQLAlchemy 2.0.44 and [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 1.26.0.
