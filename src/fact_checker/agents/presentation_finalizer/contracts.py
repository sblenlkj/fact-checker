"""Only presentation metadata; the domain verdict and evidence remain immutable."""

from pydantic import BaseModel, Field


class ClaimCard(BaseModel):
    """Presentation card for an existing verified claim."""
    claim_id: str
    heading: str
    short_explanation: str


class CompanySection(BaseModel):
    """Presentation section grouping existing claims by company."""
    company_id: str
    heading: str
    cards: list[ClaimCard] = Field(default_factory=list)


class ReportView(BaseModel):
    """Structured presentation of fact-checking results without changing verdicts."""
    title: str
    sections: list[CompanySection] = Field(default_factory=list)
