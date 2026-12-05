"""Per-invocation company scope; never part of LLM-facing tool arguments."""

from dataclasses import dataclass

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID


@dataclass(frozen=True)
class CompanyContext:
    company_id: CompanyId = DEFAULT_COMPANY_ID
