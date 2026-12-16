import asyncio
import hmac
import json
import logging
import os
import secrets
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal
from uuid import uuid4

import sqlalchemy as sa
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from backend import db
from backend.explain import Explanation, explain, tracer
from backend.evidence import evidence
from backend.providers import Fake, Llama, Provider
from backend.domain import Approval, Case, Event, Receipt, RepairOutcome

logger = logging.getLogger("seatsync.requests")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.StreamHandler())


def utcnow() -> datetime:
    return datetime.now(UTC)


def create_app(engine: sa.Engine, clock: Callable[[], datetime] = utcnow, *,
               reviewer_token: str | None = None, provider: Provider | None = None,
               snapshot_at: datetime | None = None) -> FastAPI:
    api = FastAPI(title="SeatSync", version="0.4.0")

    def local_only():
        if not reviewer_token:
            raise HTTPException(403, "Public demo is read-only")

    def require_reviewer(credentials: HTTPAuthorizationCredentials | None = Depends(
        HTTPBearer(auto_error=False)
    )):
        local_only()
        if not credentials or not hmac.compare_digest(
            credentials.credentials.encode(), reviewer_token.encode()
        ):
            raise HTTPException(401, "Enter the current local reviewer token",
                                headers={"WWW-Authenticate": "Bearer"})

    @api.middleware("http")
    async def request_log(request: Request, call_next):
        request.state.request_id = uuid4().hex
        start = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            if snapshot_at is not None:
                response.headers["X-SeatSync-Snapshot"] = snapshot_at.isoformat()
            response.headers["X-Request-ID"] = request.state.request_id
            response.headers["X-SeatSync-Provider"] = provider.name if reviewer_token and provider else "baseline"
            response.headers["X-SeatSync-Mode"] = "local" if reviewer_token else "public"
            return response
        finally:
            logger.info(json.dumps({
                "request_id": request.state.request_id, "method": request.method,
                "route": getattr(request.scope.get("route"), "path", "static"),
                "status": status, "duration_ms": round((perf_counter() - start) * 1000, 2),
                "event": getattr(request.state, "result", "request"),
            }))

    @api.get("/healthz")
    def health():
        return {"status": "ok"}

    @api.get("/readyz")
    def ready():
        try:
            with engine.connect() as conn:
                conn.execute(sa.select(db.cases.join(db.events).join(db.snapshots)).limit(0))
                conn.execute(sa.select(db.audit).limit(0))
        except sa.exc.SQLAlchemyError:
            raise HTTPException(503, "Database or schema unavailable")
        return {"status": "ready"}

    @api.post("/api/demo/events", dependencies=[Depends(local_only)])
    def ingest(event: Event, request: Request) -> Receipt:
        now = clock()
        if event.observed_at > now:
            raise HTTPException(422, "Future observations are not accepted")
        try:
            with engine.begin() as conn:
                receipt = db.ingest(conn, event, now)
        except db.EventConflict:
            request.state.result = "event_conflict"
            raise HTTPException(409, "Event ID or revision conflicts with stored evidence")
        request.state.result = receipt.result
        return receipt

    @api.post("/api/cases/{case_id}/repairs", dependencies=[Depends(require_reviewer)])
    def repair(case_id: int, approval: Approval, request: Request,
               idempotency_key: str = Header(pattern=r"^[a-zA-Z0-9_-]{1,100}$")) -> RepairOutcome:
        try:
            with engine.begin() as conn:
                outcome = db.repair(conn, case_id, approval, idempotency_key, clock)
        except db.KeyConflict:
            request.state.result = "key_conflict"
            raise HTTPException(409, "Key already used for another approval. Refresh the case.")
        if outcome is None:
            raise HTTPException(404, "Case not found")
        # Commit a rejection before responding so an identical retry gets the same 409.
        request.state.result = outcome.reason
        if outcome.result == "rejected":
            raise HTTPException(409, "Approval is stale or ineligible. Refresh the case and review both sources.")
        return outcome

    @api.get("/api/cases")
    def queue() -> list[Case]:
        with engine.connect() as conn:
            return db.read_cases(conn, clock())

    @api.get("/api/cases/{case_id}")
    def detail(case_id: int) -> Case:
        with engine.connect() as conn:
            rows = db.read_cases(conn, clock(), case_id)
        if not rows:
            raise HTTPException(404, "Case not found")
        return rows[0]

    @api.post("/api/cases/{case_id}/explanations")
    async def explanation(case_id: int, request: Request,
                          mode: Literal["baseline", "agent"] = "baseline") -> Explanation:
        # Public requests always take the deterministic path, even with mode=agent.
        selected = provider if reviewer_token and mode == "agent" else None
        with tracer.start_as_current_span("case.explanation", record_exception=False) as span:
            span.set_attribute("case.id", case_id)
            span.set_attribute("request.id", request.state.request_id)
            case = await asyncio.to_thread(detail, case_id)
            answer = await explain(case, selected)
            if selected:
                current = await asyncio.to_thread(detail, case_id)
                if evidence(current) != answer.evidence:
                    raise HTTPException(409, "Evidence changed. Refresh the case.")
            request.state.result = answer.fallback_reason or answer.method
            span.set_attribute("explanation.result", request.state.result)
            return answer

    api.mount("/", StaticFiles(directory="frontend/dist", html=True, check_dir=False))
    return api


def startup_token() -> str | None:
    # Single-process local demo. Unknown or missing modes cannot enable writes.
    if os.getenv("SEATSYNC_MODE") != "local":
        return None
    token = secrets.token_urlsafe(32)
    with tempfile.NamedTemporaryFile(mode="w", dir="/tmp", delete=False) as file:
        file.write(token + "\n")
    os.replace(file.name, "/tmp/seatsync-reviewer")
    return token


def configured_provider() -> Provider | None:
    setting = os.getenv("SEATSYNC_PROVIDER")
    if setting == "llama":
        return Llama()
    if setting == "fake":
        return Fake()
    return None


app = create_app(sa.create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True),
                 reviewer_token=startup_token(), provider=configured_provider())
