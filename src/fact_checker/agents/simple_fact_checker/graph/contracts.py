"""Typed input/output contracts for one company-scoped verification worker."""

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from fact_checker.capabilities.companies_catalog import CompanyId

Verdict = Literal["SUPPORTED", "REFUTED", "INSUFFICIENT_EVIDENCE"]


class Claim(BaseModel):
    claim_id: str = Field(min_length=1)
    company_id: CompanyId
    text: str = Field(min_length=1)
    verification_question: str | None = Field(
        default=None,
        description="Neutral question that guides retrieval for this claim.",
    )


class CompanyTask(BaseModel):
    company_id: CompanyId
    claims: list[Claim] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_claims(self) -> "CompanyTask":
        ids = [claim.claim_id for claim in self.claims]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate claim_id in company task")
        if any(claim.company_id != self.company_id for claim in self.claims):
            raise ValueError("Claim company_id differs from task company_id")
        return self


class EvidenceBlock(BaseModel):
    evidence_id: str
    source: str
    title: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class ClaimVerdict(BaseModel):
    claim_id: str
    verdict: Verdict
    explanation: str
    evidence_ids: list[str] = Field(default_factory=list)
    error_code: str | None = None


class CompanyResult(BaseModel):
    company_id: CompanyId
    claims: list[ClaimVerdict]
    evidence: list[EvidenceBlock]


class VerificationDraft(BaseModel):
    """Model proposal; never trusted before deterministic evidence/ID validation."""

    claims: list[ClaimVerdict]
