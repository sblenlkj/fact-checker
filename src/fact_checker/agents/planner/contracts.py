"""LLM Planner output and deterministic assignment guards."""

from pydantic import BaseModel, Field, model_validator

from fact_checker.agents.simple_fact_checker.graph.contracts import CompanyTask


class VerificationPlan(BaseModel):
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
