import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from backend import db
from backend.domain import Case, Event, Receipt

logger = logging.getLogger("seatsync.requests")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.StreamHandler())


def utcnow() -> datetime:
    return datetime.now(UTC)


def create_app(engine: sa.Engine, clock: Callable[[], datetime] = utcnow) -> FastAPI:
    api = FastAPI(title="SeatSync", version="0.1.0")

    @api.middleware("http")
    async def request_log(request: Request, call_next):
        request.state.request_id = uuid4().hex
        start = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request.state.request_id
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
        except sa.exc.SQLAlchemyError:
            raise HTTPException(503, "Database or schema unavailable")
        return {"status": "ready"}

    @api.post("/api/demo/events")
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

    api.mount("/", StaticFiles(directory="frontend/dist", html=True, check_dir=False))
    return api


app = create_app(sa.create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True))
