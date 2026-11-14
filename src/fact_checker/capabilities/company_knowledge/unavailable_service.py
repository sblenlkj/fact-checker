"""Controlled failure implementation for the agent error-handling demonstration."""

from .exceptions import CompanyKnowledgeUnavailable
from .models import CompanyInfo, CompanyTopic
from .service import CompanyKnowledgeService


class UnavailableCompanyKnowledgeService(CompanyKnowledgeService):
    """Expose the same API, but simulate an unavailable internal source."""

    def get_info(self, topic: CompanyTopic) -> CompanyInfo:
        raise CompanyKnowledgeUnavailable(
            "Сервис сведений о компании временно недоступен. "
            "Невозможно подтвердить утверждение по этому источнику."
        )
