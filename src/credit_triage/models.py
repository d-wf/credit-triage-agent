from typing import Literal

from pydantic import BaseModel, Field

from credit_triage.telemetry import CaseTelemetry

TriageDecision = Literal["approve_for_committee", "manual_review", "reject"]

REQUIRED_DOCS = ("financial_statements", "tax_return", "collateral_schedule")


class DossierInput(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)
    borrower_name: str = Field(min_length=1, max_length=150)
    tax_id: str = Field(min_length=11, max_length=20)
    requested_amount: float = Field(gt=0)
    leverage_ratio: float = Field(ge=0)
    dscr: float = Field(ge=0)
    days_past_due: int = Field(default=0, ge=0)
    submitted_docs: list[str] = Field(default_factory=list)


class TriageResult(BaseModel):
    case_id: str
    decision: TriageDecision
    missing_docs: list[str]
    covenant_breaches: list[str]
    policy_notes: list[str]
    trace_steps: list[str]
    telemetry: CaseTelemetry | None = None
