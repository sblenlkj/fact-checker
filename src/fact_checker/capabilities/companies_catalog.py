"""Typed company catalog used by the Planner and UI.

Company IDs are stable routing keys; display names and industries are metadata.
The catalog does not query financial data or depend on LangGraph.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

CompanyId = Literal["lepestok", "furniture", "restaurant"]
DEFAULT_COMPANY_ID: CompanyId = "lepestok"


class Company(BaseModel):
    model_config = ConfigDict(frozen=True)

    company_id: CompanyId
    name: str
    industry: str
    description: str


class CompanyCatalog:
    """Immutable collection with lookup and concise Planner-facing description."""

    def __init__(self, companies: list[Company]) -> None:
        if len({company.company_id for company in companies}) != len(companies):
            raise ValueError("Duplicate company_id in catalog")
        self._companies = {company.company_id: company for company in companies}

    def get(self, company_id: CompanyId) -> Company:
        return self._companies[company_id]

    def list_companies(self) -> list[Company]:
        return list(self._companies.values())

    def format_for_planner(self) -> str:
        """Human-readable selection context; IDs, not list indices, are returned."""
        return "\n".join(
            f"- company_id: {company.company_id}; "
            f"name: {company.name}; industry: {company.industry}; "
            f"description: {company.description}"
            for company in self._companies.values()
        )


# Concrete company fixtures and construction belong to capabilities.data and bootstrap.
