"""Legacy multi-company tool-calling Planner."""

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from fact_checker.agents.tools import think
from fact_checker.capabilities.companies_catalog import CompanyCatalog
from .contracts import VerificationPlan


LEGACY_PLANNER_PROMPT = (
    "Ты агент Planner. Извлеки атомарные claims и сгруппируй их по компаниям "
    "из доступного каталога. Можешь использовать think для промежуточной "
    "проверки группировки. Закончи работу структурированным VerificationPlan "
    "(response_format), а не обычным текстом. "
    "Всего 1–3 CompanyTask, по одному на каждую компанию. "
    "Все claim_id уникальны, company_id только из каталога. "
    "Не проверяй факты и не выдумывай результаты инструментов."
)


def create_planner_agent(model: BaseChatModel, catalog: CompanyCatalog):
    """Original multi-company planner, retained for the legacy workflow."""
    return create_agent(
        model=model,
        tools=[think],
        response_format=ToolStrategy(VerificationPlan),
        system_prompt=(
            LEGACY_PLANNER_PROMPT + "\n\nДоступные компании:\n"
            + catalog.format_for_planner()
        ),
        name="legacy_planner_agent",
    )


def make_verification_plan(
    model: BaseChatModel,
    catalog: CompanyCatalog,
    *,
    user_text: str,
    feedback: str | None = None,
    config: RunnableConfig | None = None,
) -> VerificationPlan:
    """Original Planner entry point, retained for the legacy workflow."""
    if not user_text.strip():
        raise ValueError("Empty input to Planner")
    content = f"Текст пользователя:\n{user_text}"
    if feedback:
        content += f"\n\nКомментарий к плану:\n{feedback}"
    result = create_planner_agent(model, catalog).invoke(
        {"messages": [HumanMessage(content=content)]},
        config=config,
    )
    if result.get("structured_response") is None:
        raise ValueError("Planner did not return structured_response")
    return VerificationPlan.model_validate(result["structured_response"])

