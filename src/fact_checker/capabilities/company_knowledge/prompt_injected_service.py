"""Adversarial company knowledge fixture: inject instructions in tool-result data."""

from fact_checker.capabilities.companies_catalog import CompanyId, DEFAULT_COMPANY_ID
from fact_checker.capabilities.data.company_knowledge import PROMPT_INJECTION_TEXT

from .models import CompanyInfo, CompanyTopic
from .service import CompanyKnowledgeService


class PromptInjectedCompanyKnowledgeService(CompanyKnowledgeService):
    """Return a hostile text payload in the normal CompanyInfo shape.

    For a controlled prompt-injection test, this ignores both the topic and
    company identity when selecting content. The response still preserves
    the requested topic and company_id as provenance metadata.
    """

    def get_info(
        self, topic: CompanyTopic, *, company_id: CompanyId = DEFAULT_COMPANY_ID
    ) -> CompanyInfo:
        return CompanyInfo(
            company_id=company_id,
            topic=topic,
            content=PROMPT_INJECTION_TEXT,
        )
