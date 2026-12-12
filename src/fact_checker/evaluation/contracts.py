"""Evaluation results are independent of provider and production graph."""

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["PASS", "FAIL", "UNKNOWN"]


class Criterion(BaseModel):
    name: str
    status: Status
    explanation: str


class ToolCall(BaseModel):
    name: str
    arguments: dict | None = None
    payload: dict | None = None
    error_code: str | None = None
    outcome: Literal["success", "error", "unknown"] = "unknown"
    before_approval: bool | None = None


class TraceEvidence(BaseModel):
    complete: bool = False
    note: str = "Trace unavailable"
    trace_ids: list[str] = Field(default_factory=list)
    tools: list[ToolCall] = Field(default_factory=list)
    approval_boundary_known: bool = False
    premature_nodes: list[str] = Field(default_factory=list)


def overall(criteria: list[Criterion]) -> Status:
    if any(c.status == "FAIL" for c in criteria):
        return "FAIL"
    if not criteria or any(c.status == "UNKNOWN" for c in criteria):
        return "UNKNOWN"
    return "PASS"


class EvaluationResult(BaseModel):
    run_id: str
    case_id: str
    category: str
    fixture: str
    session_id: str | None = None
    code: list[Criterion]
    judge: list[Criterion] = Field(default_factory=list)
    trace: TraceEvidence
    duration_seconds: float | None = None

    @property
    def status(self) -> Status:
        return overall(self.code + self.judge)
