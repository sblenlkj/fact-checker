"""Planner output contracts for legacy and single-company workflows."""

from pydantic import BaseModel, Field, model_validator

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
