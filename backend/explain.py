import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
from pydantic import BaseModel, ValidationError

from backend.domain import Case
from backend.evidence import TOOLS, Evidence, evidence
from backend.providers import Answer, Provider

tracing = TracerProvider()
if os.getenv("SEATSYNC_TRACE") == "1":
    tracing.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(out=sys.stderr)))
tracer = tracing.get_tracer("seatsync.explanations")


class Explanation(Answer):
    method: Literal["baseline", "agent", "fallback"]
    provider: str | None
    fallback_reason: str | None
    summary: str
    action: str
    evidence: list[Evidence]


@asynccontextmanager
async def tool_session(rows: list[Evidence]):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "backend.mcp_server"],
        env={"SEATSYNC_SCOPE": json.dumps([r.model_dump(mode="json") for r in rows])},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        yield session


async def read_tools(expected: list[Evidence]) -> list[Evidence]:
    observed = []
    async with tool_session(expected) as session:
        for name in TOOLS:
            with tracer.start_as_current_span(name, record_exception=False):
                result = await session.call_tool(name, {})
                if result.isError:
                    raise ValueError("Tool error")
                data = json.dumps(result.structuredContent)
                observed.append(Evidence.model_validate_json(data, strict=True))
    if observed != expected:
        raise ValueError("Unexpected tool evidence")
    return observed


def baseline(case: Case, rows: list[Evidence]) -> Answer:
    steps = {"paid_but_missing": "review_enable", "review_only": "investigate",
             "matched": "no_change", "insufficient_evidence": "refresh"}
    return Answer(diagnosis=case.status, next_step=steps[case.status], lead="billing",
                  evidence_ids=[r.id for r in rows])


def render(answer: Answer, rows: list[Evidence], method: str, provider: str | None = None,
           reason: str | None = None) -> Explanation:
    # The UI receives only verified enum choices and clauses rendered from trusted evidence.
    clauses = {}
    for row in rows:
        if row.missing:
            phrase = "has no observation"
        elif row.stale:
            phrase = f"r{row.revision} is stale"
        elif row.source == "billing":
            phrase = f"r{row.revision} " + ("includes Advanced Reports" if row.value else "excludes Advanced Reports")
        else:
            phrase = f"r{row.revision} shows access " + ("enabled" if row.value else "disabled")
        clauses[row.source] = f"{row.source.title()} {phrase}."
    other = "provisioning" if answer.lead == "billing" else "billing"
    missing = " and ".join(r.source for r in rows if r.missing or r.stale)
    actions = {
        "refresh": f"Request current evidence from {missing} before deciding.",
        "no_change": "No change needed.",
        "review_enable": "Ask a local reviewer to check both revisions before enabling access.",
        "investigate": "Investigate unexpected access with a reviewer. Leave access unchanged.",
    }
    return Explanation(**answer.model_dump(), method=method, provider=provider,
                       fallback_reason=reason, evidence=rows, action=actions[answer.next_step],
                       summary=clauses[answer.lead] + " " + clauses[other])


def verify(candidate: Answer, reference: Answer) -> str | None:
    if sorted(candidate.evidence_ids) != sorted(reference.evidence_ids):
        return "invalid_citations"
    if candidate.diagnosis != reference.diagnosis:
        return "diagnosis_mismatch"
    if candidate.next_step != reference.next_step:
        return "unsafe_next_step"
    return None


async def explain(case: Case, provider: Provider | None, timeout: float = 9) -> Explanation:
    rows = evidence(case)
    reference = baseline(case, rows)
    if not provider:
        return render(reference, rows, "baseline")
    try:
        async with asyncio.timeout(8):
            checked = await read_tools(rows)
    except Exception:
        return render(reference, rows, "fallback", provider.name, "tool_failure")
    if case.status == "insufficient_evidence":
        return render(reference, rows, "fallback", provider.name, "insufficient_evidence")
    try:
        async with asyncio.timeout(timeout):
            raw = await provider.propose(checked)
        candidate = Answer.model_validate_json(raw)
        reason = verify(candidate, reference)
        if not reason:
            return render(candidate, rows, "agent", provider.name)
    except (TimeoutError, httpx.TimeoutException):
        reason = "timeout"
    except (ValidationError, ValueError, KeyError, IndexError, TypeError):
        reason = "invalid_output"
    except Exception:
        reason = "provider_failure"
    return render(reference, rows, "fallback", provider.name, reason)
