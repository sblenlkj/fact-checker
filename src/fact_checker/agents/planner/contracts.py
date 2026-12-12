"""Planner output contracts for legacy and single-company workflows."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from fact_checker.capabilities.companies_catalog import DEFAULT_COMPANY_ID
from fact_checker.agents.simple_fact_checker.graph.contracts import CompanyTask


class VerificationPlan(BaseModel):
    """Legacy multi-company plan retained for the original workflow."""

    tasks: list[CompanyTask] = Field(min_length=1, max_length=3)
    clarification_question: str | None = None

    @model_validator(mode="after")
    def validate_partition(self) -> "VerificationPlan":
        companies = [task.company_id for task in self.tasks]
        if len(set(companies)) != len(companies):
            raise ValueError("Each company must occur in exactly one task")
        claim_ids = [claim.claim_id for task in self.tasks for claim in task.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("claim_id must be globally unique within a plan")
        return self


class QueryPlan(BaseModel):
    """New HW2 plan: exactly one task for the company Lepestok."""

    tasks: list[CompanyTask] = Field(min_length=1, max_length=1)
    clarification_question: str | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> "QueryPlan":
        task = self.tasks[0]
        if task.company_id != DEFAULT_COMPANY_ID:
            raise ValueError(
                f"HW2 verification workflow supports only {DEFAULT_COMPANY_ID!r}"
            )
        claim_ids = [claim.claim_id for claim in task.claims]
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("claim_id must be unique within a plan")
        return self



class RouterResult(BaseModel):
    """Exactly one route, using a provider-friendly flat output schema."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["verification", "direct_response"]
    plan: QueryPlan | None = None
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ] | None = None

    @model_validator(mode="after")
    def validate_action(self) -> "RouterResult":
        if self.type == "verification":
            if self.plan is None or self.message is not None:
                raise ValueError("verification requires plan and no message")
        elif self.message is None or self.plan is not None:
            raise ValueError("direct_response requires message and no plan")
        return self
