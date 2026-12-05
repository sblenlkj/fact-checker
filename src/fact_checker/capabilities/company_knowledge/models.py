"""Typed results for the synthetic company knowledge service."""

from typing import Literal

from pydantic import BaseModel

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID

CompanyTopic = Literal["overview", "leadership", "products"]


class CompanyInfo(BaseModel):
    company_id: CompanyId = DEFAULT_COMPANY_ID
    topic: CompanyTopic
    content: str
