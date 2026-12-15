from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator,
)

WINDOW = timedelta(minutes=15)
Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
Source = Literal["billing", "provisioning"]
Status = Literal["matched", "paid_but_missing", "review_only", "insufficient_evidence"]


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: Identifier
    account_id: Identifier
    feature_key: Literal["advanced_reports"]
    revision: Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]
    observed_at: AwareDatetime

    @field_validator("observed_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class Billing(Snapshot):
    source: Literal["billing"]
    entitled: StrictBool


class Provisioning(Snapshot):
    source: Literal["provisioning"]
    enabled: StrictBool


Event = Annotated[Billing | Provisioning, Field(discriminator="source")]


class Decision(BaseModel):
    status: Status
    reasons: list[str]
    evaluated_at: AwareDatetime
    evidence: dict[Source, str]


class Case(Decision):
    id: int
    account_id: str
    feature_key: Literal["advanced_reports"]
    billing: Billing | None
    provisioning: Provisioning | None
    freshness_seconds: int = int(WINDOW.total_seconds())


class Receipt(BaseModel):
    case_id: int
    result: Literal["applied", "duplicate", "ignored"]


def decide(billing: Billing | None, provisioning: Provisioning | None, now: datetime) -> Decision:
    reasons = []
    evidence = {}
    for source, snapshot in (("billing", billing), ("provisioning", provisioning)):
        if snapshot is None:
            reasons.append(f"{source}_missing")
        else:
            evidence[source] = snapshot.event_id
            if now - snapshot.observed_at > WINDOW:
                reasons.append(f"{source}_stale")
    if reasons:
        status = "insufficient_evidence"
    elif billing.entitled == provisioning.enabled:
        status = "matched"
        reasons.append("access_agrees")
    elif billing.entitled:
        status = "paid_but_missing"
        reasons.append("entitled_but_disabled")
    else:
        status = "review_only"
        reasons.append("enabled_without_entitlement")
    return Decision(status=status, reasons=reasons, evidence=evidence, evaluated_at=now)
