"""Only presentation metadata; the domain verdict and evidence remain immutable."""

from pydantic import BaseModel, Field


class ClaimCard(BaseModel):
    claim_id: str
    heading: str
    short_explanation: str


class CompanySection(BaseModel):
    company_id: str
    heading: str
    cards: list[ClaimCard] = Field(default_factory=list)


class ReportView(BaseModel):
    title: str
    sections: list[CompanySection] = Field(default_factory=list)
