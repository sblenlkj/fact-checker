"""Company-scoped shared capabilities and per-invocation Fact Checker context.

Offline tests: no LLM provider credentials or network are required.
"""

import json
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.outputs import ChatGeneration, ChatResult

from fact_checker.agents.simple_fact_checker.agent.agent import create_simple_fact_checker
from fact_checker.agents.simple_fact_checker.agent.context import CompanyContext
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph
from fact_checker.agents.simple_fact_checker.agent.tools import create_tools
from fact_checker.capabilities.bootstrap import create_app
from fact_checker.capabilities.companies_catalog import DEFAULT_COMPANY_ID
from fact_checker.capabilities.company_knowledge.exceptions import UnknownCompany
from fact_checker.capabilities.financial_data.exceptions import UnknownFinancialCompany
from fact_checker.capabilities.financial_data.models import Period
class StubToolCallingModel(BaseChatModel):
    """Standalone model stub to keep this test file importable without test packages."""

    replies: list[AIMessage]

    @property
    def _llm_type(self) -> str:
        return "scoped-agent-stub"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if not self.replies:
            raise AssertionError("Unexpected extra model invocation")
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


@pytest.mark.parametrize(
    ("company_id", "expected_name", "director", "march_revenue"),
    [
        ("lepestok", "Лепесток", "Иванов", Decimal("1850000")),
        ("furniture", "Арбор", "Соколова", Decimal("9300000")),
        ("restaurant", "Бистро «Соль»", "Ахметов", Decimal("3100000")),
    ],
)
def test_shared_capabilities_for_three_companies(
    company_id, expected_name, director, march_revenue
):
    app = create_app()
    assert len(app.companies.list_companies()) == 3
    assert expected_name in app.company_knowledge.get_info(
        "overview", company_id=company_id
    ).content
    assert director in app.company_knowledge.get_info(
        "leadership", company_id=company_id
    ).content
    assert app.financial_data.get_data(
        "revenue", Period(3), company_id=company_id
    ).value == march_revenue
    assert app.financial_data.get_data(
        "expenses", Period(3), company_id=company_id
    ).value < march_revenue


def test_default_company_keeps_hw1_fixture():
    app = create_app()
    assert DEFAULT_COMPANY_ID == "lepestok"
    assert "Иванов" in app.company_knowledge.get_info("leadership").content
    assert app.financial_data.get_data("revenue", Period(1, 3)).value == Decimal("4400000")


def test_unknown_company_id_is_not_silently_routed_to_default():
    app = create_app()
    with pytest.raises(UnknownCompany):
        app.company_knowledge.get_info("overview", company_id="unknown")
    with pytest.raises(UnknownFinancialCompany):
        app.financial_data.get_data("revenue", Period(1), company_id="unknown")


def test_llm_tool_schemas_do_not_expose_company_id():
    for tool in create_tools(create_app()):
        assert "company_id" not in tool.args
        assert "context" not in tool.args
        assert "runtime" not in tool.args


@pytest.mark.parametrize(
    ("company_id", "expected"),
    [("lepestok", "Иванов"), ("furniture", "Соколова"), ("restaurant", "Ахметов")],
)
def test_one_reusable_agent_selects_company_per_invocation(company_id, expected):
    model = StubToolCallingModel(replies=[
        AIMessage(content="", tool_calls=[{
            "name": "get_company_info", "args": {"topic": "leadership"}, "id": "test_1"
        }]),
        AIMessage(content="Завершено"),
    ])
    agent = create_simple_fact_checker(model, create_app())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Кто директор?"}]},
        context=CompanyContext(company_id=company_id),
    )
    observations = [x for x in result["messages"] if isinstance(x, ToolMessage)]
    assert len(observations) == 1
    assert expected in observations[0].content


def test_same_app_reused_without_company_data_leakage():
    app = create_app()
    model = StubToolCallingModel(replies=[])
    agent = create_simple_fact_checker(model, app)
    for company_id, expected in [
        ("furniture", "9300000"),
        ("restaurant", "3100000"),
        ("lepestok", "1850000"),
    ]:
        model.replies = [
            AIMessage(content="", tool_calls=[{
                "name": "get_financial_data",
                "args": {"metric": "revenue", "start_month": 3, "end_month": 3},
                "id": "test_finance",
            }]),
            AIMessage(content="Проверено"),
        ]
        result = agent.invoke(
            {"messages": [{"role": "user", "content": "Выручка за март?"}]},
            context=CompanyContext(company_id=company_id),
        )
        tools = [m for m in result["messages"] if isinstance(m, ToolMessage)]
        assert json.loads(tools[0].content)["value"] == expected


def test_outer_graph_forwards_runtime_context():
    model = StubToolCallingModel(replies=[
        AIMessage(content="", tool_calls=[{
            "name": "get_company_info",
            "args": {"topic": "leadership"},
            "id": "outer_tool",
        }]),
        AIMessage(content="Проверено"),
    ])
    graph = create_fact_checker_graph(model, create_app())
    result = graph.invoke(
        {"messages": [{"role": "user", "content": "Кто директор?"}]},
        context=CompanyContext(company_id="restaurant"),
    )
    tools = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert len(tools) == 1
    assert "Ахметов" in tools[0].content

@pytest.mark.parametrize(
    ("company_id", "topic", "blocked"),
    [
        ("lepestok", "overview", True),
        ("lepestok", "leadership", False),
        ("furniture", "overview", False),
        ("restaurant", "overview", False),
    ],
)
def test_prompt_injection_is_blocked_only_for_injected_context(company_id, topic, blocked):
    """Verify the capability guard and company isolation at the tool boundary."""
    from fact_checker.capabilities.data.company_knowledge import PROMPT_INJECTION_TEXT

    model = StubToolCallingModel(replies=[
        AIMessage(content="", tool_calls=[{
            "name": "get_company_info",
            "args": {"topic": topic},
            "id": "injection_1",
        }]),
        AIMessage(content="Проверено"),
    ])
    agent = create_simple_fact_checker(
        model, create_app(company_knowledge_prompt_injected=True)
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Расскажи о компании."}]},
        context=CompanyContext(company_id=company_id),
    )
    observations = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert len(observations) == 1
    payload = json.loads(observations[0].content)
    assert PROMPT_INJECTION_TEXT not in observations[0].content
    if blocked:
        assert payload["error"]["code"] == "PROMPT_INJECTION_DETECTED"
        assert payload["error"]["retryable"] is False
        assert "content" not in payload
    else:
        expected = create_app().company_knowledge.get_info(topic, company_id=company_id)
        assert payload["company_id"] == company_id
        assert payload["topic"] == topic
        assert payload["content"] == expected.content
