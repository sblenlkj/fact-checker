"""Read static internal documentation for a fictional flower retailer."""

from collections.abc import Mapping
from .exceptions import UnknownCompanyTopic
from .models import CompanyInfo, CompanyTopic


class CompanyKnowledgeService:
    """Read a bounded document fragment by an explicit topic."""

    def __init__(self, data: Mapping[CompanyTopic, str]) -> None:
        self._data = data

    def get_info(self, topic: CompanyTopic) -> CompanyInfo:
        if topic not in self._data:
            raise UnknownCompanyTopic(f"Неизвестная тема сведений: {topic!r}")

        return CompanyInfo(
            topic=topic,
            content=self._data[topic],
        )
