from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from backend.domain import Case, Identifier, Revision, Source

TOOLS: dict[str, Source] = {
    "get_billing_entitlement": "billing",
    "get_provisioning_state": "provisioning",
}


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: Source
    id: str
    case_id: int
    account_id: Identifier
    feature_key: Literal["advanced_reports"]
    event_id: Identifier | None
    revision: Revision | None
    observed_at: AwareDatetime | None
    value: bool | None
    missing: bool
    stale: bool


def evidence(case: Case) -> list[Evidence]:
    rows = []
    for source in TOOLS.values():
        snapshot = getattr(case, source)
        event_id = snapshot.event_id if snapshot else None
        ref = event_id or f"missing:{case.id}"
        rows.append(Evidence(
            source=source, id=f"{source}:{ref}", case_id=case.id, account_id=case.account_id,
            feature_key=case.feature_key, event_id=event_id,
            revision=snapshot.revision if snapshot else None,
            observed_at=snapshot.observed_at if snapshot else None,
            value=(case.billing.entitled if source == "billing" else case.provisioning.enabled)
            if snapshot else None,
            missing=snapshot is None, stale=f"{source}_stale" in case.reasons,
        ))
    return rows
