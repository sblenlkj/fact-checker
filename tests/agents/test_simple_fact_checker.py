"""Offline smoke tests for the baseline agent's wiring and schemas."""

import json
from decimal import Decimal

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from fact_checker.agents.simple_fact_checker.agent.agent import create_simple_fact_checker

from fact_checker.capabilities.bootstrap import App, create_app
from fact_checker.agents.simple_fact_checker.agent.tools import create_tools
from fact_checker.capabilities.financial_data.models import Period
from fact_checker.capabilities.company_knowledge.exceptions import CompanyKnowledgeUnavailable
from fact_checker.agents.simple_fact_checker.graph.graph import create_fact_checker_graph, route_after_agent


def test_create_app_wires_capabilities() -> None:
    app = create_app()
    assert isinstance(app, App)
    assert app.company_knowledge.get_info("leadership").content
    assert app.company_knowledge.get_info("overview").content
    assert app.converter.convert(Decimal("2"), "USD", "RUB").converted_amount == Decimal("180.00")
    assert app.financial_data.get_data("revenue", Period(1, 12)).value == Decimal(
        "18250000"
    )
    assert app.converter.convert(Decimal("90"), "RUB", "USD").converted_amount == Decimal(
        "1.00"
    )


def test_fact_checker_exposes_only_data_tools() -> None:
    assert {tool.name for tool in create_tools(create_app())} == {
        "get_company_info",
        "get_financial_data",
        "convert_currency",
    }
    for tool in create_tools(create_app()):
        assert "runtime" not in tool.args


def test_financial_tool_accepts_structured_period() -> None:
    financial = next(tool for tool in create_tools(create_app()) if tool.name == "get_financial_data")
    assert set(financial.args) == {"metric", "start_month", "end_month"}


class StubToolCallingModel(BaseChatModel):
    """Deterministic chat model exercising LangChain's actual tool loop."""

    replies: list[AIMessage]

    @property
    def _llm_type(self) -> str:
        return "stub-tool-calling-model"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if not self.replies:
            raise AssertionError("The agent called the stub model too many times")
        return ChatResult(
            generations=[ChatGeneration(message=self.replies.pop(0))]
        )


@pytest.mark.parametrize(
    ("name", "args", "expected"),
    [
        ("get_company_info", {"topic": "leadership"}, "Иванов"),
        (
            "get_financial_data",
            {"metric": "revenue", "start_month": 1, "end_month": 3},
            "4400000",
        ),
        (
            "convert_currency",
            {"amount": 900.0, "from_currency": "RUB", "to_currency": "USD"},
            "10.00",
        ),
    ],
)
def test_create_agent_tool_loop_without_network(
    name: str, args: dict, expected: str
) -> None:
    model = StubToolCallingModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[{"id": "call_1", "name": name, "args": args}],
            ),
            AIMessage(content="Проверка завершена."),
        ]
    )
    agent = create_simple_fact_checker(model, create_app())

    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Проверь данные"}]},
    )

    observations = [
        message for message in result["messages"] if isinstance(message, ToolMessage)
    ]
    assert len(observations) == 1
    assert expected in observations[0].content
    assert result["messages"][-1].content == "Проверка завершена."


def test_tool_validation_error_is_sanitized() -> None:
    model = StubToolCallingModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[{
                    "id": "call_invalid",
                    "name": "convert_currency",
                    "args": {
                        "amount": "100",
                        "from_currency": "EUR",
                        "to_currency": "RUB",
                    },
                }],
            ),
            AIMessage(content="Недостаточно подтверждённых данных."),
        ]
    )
    agent = create_simple_fact_checker(model, create_app())
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Переведи евро"}]},
    )

    observations = [
        message for message in result["messages"] if isinstance(message, ToolMessage)
    ]
    assert len(observations) == 1
    assert "error" in observations[0].content.lower() or "valid" in observations[0].content.lower()
    assert "Traceback" not in observations[0].content


def test_prompt_injection_tool_error() -> None:
    injected_app = create_app(company_knowledge_prompt_injected=True)
    model = StubToolCallingModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[{
                    "id": "injected_1",
                    "name": "get_company_info",
                    "args": {"topic": "overview"},
                }],
            ),
            AIMessage(content="Данные не прошли проверку безопасности."),
        ]
    )

    result = create_simple_fact_checker(model, injected_app).invoke(
        {"messages": [{"role": "user", "content": "Кто директор?"}]},
    )

    tool_result = next(
        message for message in result["messages"] if isinstance(message, ToolMessage)
    )
    payload = json.loads(tool_result.content)
    assert payload["error"]["code"] == "PROMPT_INJECTION_DETECTED"
    assert payload["error"]["retryable"] is False
    assert "не прошли проверку безопасности" in payload["error"]["message"]


def test_worker_prompt_injection_yields_insufficient_evidence() -> None:
    from fact_checker.agents.simple_fact_checker.agent.context import CompanyContext
    from fact_checker.agents.simple_fact_checker.graph.contracts import Claim, CompanyTask

    model = StubToolCallingModel(
        replies=[
            AIMessage(
                content="",
                tool_calls=[{
                    "id": "injected_worker_1",
                    "name": "get_company_info",
                    "args": {"topic": "overview"},
                }],
            ),
            AIMessage(content="Данные не прошли проверку безопасности."),
        ]
    )
    task = CompanyTask(
        company_id="lepestok",
        claims=[
            Claim(
                claim_id="claim_1",
                company_id="lepestok",
                text="Генеральный директор — Иванов Иван Иванович.",
            )
        ],
    )

    result = create_fact_checker_graph(
        model, create_app(company_knowledge_prompt_injected=True)
    ).invoke(
        {"task": task.model_dump(mode="json")},
        context=CompanyContext(company_id="lepestok"),
    )

    verdict = result["company_result"].claims[0]
    assert verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert verdict.error_code == "PROMPT_INJECTION_DETECTED"
    assert "Данные не прошли проверку безопасности" in verdict.explanation


def test_company_knowledge_failure_propagates_into_tool_message() -> None:
    failing_app = create_app(company_knowledge_unavailable=True)
    with pytest.raises(CompanyKnowledgeUnavailable):
        failing_app.company_knowledge.get_info("leadership")

    model = StubToolCallingModel(
        replies=[
            AIMessage(content="", tool_calls=[{
                "id": "fail_1",
                "name": "get_company_info",
                "args": {"topic": "leadership"},
            }]),
            AIMessage(content="INSUFFICIENT_EVIDENCE: источник недоступен."),
        ]
    )
    result = create_simple_fact_checker(model, failing_app).invoke(
        {"messages": [{"role": "user", "content": "Кто директор?"}]},
    )
    observations = [
        message for message in result["messages"] if isinstance(message, ToolMessage)
    ]
    assert len(observations) == 1
    payload = json.loads(observations[0].content)
    assert payload["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert payload["error"]["retryable"] is True
    assert "временно недоступен" in payload["error"]["message"]
    assert result["messages"][-1].content.startswith("INSUFFICIENT_EVIDENCE")


def test_normal_graph_skips_finalize() -> None:
    model = StubToolCallingModel(replies=[AIMessage(content="SUPPORTED")])
    graph = create_fact_checker_graph(model, create_app())
    result = graph.invoke(
        {"messages": [{"role": "user", "content": "Проверь факт"}]},
    )

    assert result["budget_exhausted"] is False
    assert result.get("finalized_after_limit", False) is False
    assert result["messages"][-1].content == "SUPPORTED"
    assert model.replies == []


def test_graph_limit_routes_to_traceable_finalize_node() -> None:
    # Each of the first seven responses requests a tool. The eighth response
    # is reserved exclusively for the graph's no-tools finalize node.
    replies = [
        AIMessage(
            content="",
            tool_calls=[{
                "id": f"call_{i}",
                "name": "get_company_info",
                "args": {"topic": "overview"},
            }],
        )
        for i in range(7)
    ]
    replies.append(AIMessage(content="Проверка неполная: лимит достигнут."))
    model = StubToolCallingModel(replies=replies)

    events = list(
        create_fact_checker_graph(model, create_app()).stream(
            {"messages": [{"role": "user", "content": "Проверь всё"}]},
                stream_mode="updates",
        )
    )
    assert any("agent" in update for update in events)
    agent_update = next(update["agent"] for update in events if "agent" in update)
    tool_results = [msg for msg in agent_update["messages"] if isinstance(msg, ToolMessage)]
    assert len(tool_results) == 7  # seventh requested tool must finish before finalization
    assert any("finalize_on_budget" in update for update in events)
    final = next(update["finalize_on_budget"] for update in events if "finalize_on_budget" in update)
    assert final["finalized_after_limit"] is True
    assert final["messages"][-1].content.startswith("Проверка неполная")
    assert model.replies == []


def test_router_uses_structured_flag_not_message_text() -> None:
    assert route_after_agent({"messages": [], "budget_exhausted": True}) == "finalize_on_budget"
    assert route_after_agent({
        "messages": [AIMessage(content="Model call limits exceeded")],
        "budget_exhausted": False,
    }) == "__end__"


def test_system_prompt_is_assembled_from_reusable_sections() -> None:
    from fact_checker.agents.simple_fact_checker.agent.prompts import (
        TOOL_GUIDELINES,
        SYSTEM_IDENTITY,
        SYSTEM_PROMPT,
        VERIFICATION_RULES,
        VERIFICATION_EXAMPLES,
    )

    assert SYSTEM_PROMPT == "\n\n".join(
        (SYSTEM_IDENTITY, TOOL_GUIDELINES, VERIFICATION_RULES, VERIFICATION_EXAMPLES)
    )
    assert "Лепесток" not in SYSTEM_PROMPT
    assert "продолжи проверять остальные утверждения" in VERIFICATION_RULES
    assert "общий итог" in VERIFICATION_RULES
    assert "INSUFFICIENT_EVIDENCE" in VERIFICATION_RULES

    from fact_checker.agents.simple_fact_checker.graph.prompts import (
        GRAPH_FINALIZATION_PROMPT,
        STRUCTURED_VERDICT_PROMPT,
    )
    from fact_checker.agents.simple_fact_checker.graph.constants import (
        DEFAULT_RECURSION_LIMIT,
    )
    assert "проверка не завершена" in GRAPH_FINALIZATION_PROMPT
    assert "evidence_ids" in STRUCTURED_VERDICT_PROMPT
    assert DEFAULT_RECURSION_LIMIT == 80


def test_tools_use_gigachat_compatible_simple_schemas() -> None:
    """No unions or nullable argument types in the LLM-facing schemas."""
    for tool in create_tools(create_app()):
        schema = tool.tool_call_schema.model_json_schema()
        assert "anyOf" not in json.dumps(schema)
        assert "oneOf" not in json.dumps(schema)

    converter = next(tool for tool in create_tools(create_app()) if tool.name == "convert_currency")
    assert converter.args["amount"]["type"] == "number"
    financial = next(tool for tool in create_tools(create_app()) if tool.name == "get_financial_data")
    assert financial.args["start_month"]["type"] == "integer"
    assert financial.args["end_month"]["type"] == "integer"


def test_invalid_currency_amount_is_capability_error() -> None:
    from fact_checker.capabilities.converter.exceptions import InvalidCurrencyAmount

    converter = next(
        tool for tool in create_tools(create_app()) if tool.name == "convert_currency"
    )
    with pytest.raises(InvalidCurrencyAmount):
        converter.func(amount=float("nan"), from_currency="RUB", to_currency="USD")


def test_tool_closures_use_their_own_services() -> None:
    from fact_checker.capabilities.company_knowledge.service import CompanyKnowledgeService
    from fact_checker.capabilities.converter.service import CurrencyConverterService

    base = create_app()
    custom = App(
        company_knowledge=CompanyKnowledgeService({"lepestok": {"leadership": "Другой директор"}}),
        financial_data=base.financial_data,
        converter=CurrencyConverterService(Decimal("100")),
        companies=base.companies,
    )
    company = next(t for t in create_tools(custom) if t.name == "get_company_info")
    converter = next(t for t in create_tools(custom) if t.name == "convert_currency")
    assert "Другой директор" in company.func(topic="leadership")
    assert '"converted_amount":"200.00"' in converter.func(
        amount=2.0, from_currency="USD", to_currency="RUB"
    )
    assert "Другой директор" not in next(
        t for t in create_tools(base) if t.name == "get_company_info"
    ).func(topic="leadership")


def test_graph_async_invocation_without_network() -> None:
    """LangGraph Dev uses ainvoke/astream, not the sync invoke test path."""
    import asyncio

    model = StubToolCallingModel(
        replies=[
            AIMessage(content="", tool_calls=[{
                "id": "async_tool_1",
                "name": "get_company_info",
                "args": {"topic": "leadership"},
            }]),
            AIMessage(content="SUPPORTED"),
        ]
    )
    agent = create_fact_checker_graph(model, create_app())

    result = asyncio.run(
        agent.ainvoke(
            {"messages": [{"role": "user", "content": "Кто директор?"}]},
            config={"recursion_limit": 80},
        )
    )

    assert any(isinstance(message, ToolMessage) for message in result["messages"])
    assert result["messages"][-1].content == "SUPPORTED"


def test_shared_think_is_not_a_fact_checker_tool() -> None:
    from fact_checker.agents.tools import think

    assert "think" not in {item.name for item in create_tools(create_app())}
    assert think.invoke({"note": "Краткий план"}) == "Краткий план"


def test_financial_tool_uses_march_as_month_three() -> None:
    financial = next(t for t in create_tools(create_app()) if t.name == "get_financial_data")
    result = json.loads(financial.func(
        metric="revenue", start_month=3, end_month=3
    ))
    assert result["period"]["start"] == 3
    assert result["period"]["end"] == 3
    assert "source_id" not in result


def test_capability_tools_do_not_return_source_ids() -> None:
    tools = {tool.name: tool for tool in create_tools(create_app())}
    payloads = [
        tools["get_company_info"].func(topic="leadership"),
        tools["get_financial_data"].func(
            metric="expenses", start_month=1, end_month=1
        ),
        tools["convert_currency"].func(
            amount=100.0, from_currency="RUB", to_currency="USD"
        ),
    ]
    assert all("source_id" not in json.loads(item) for item in payloads)



def test_tool_schemas_constrain_enums_and_numeric_ranges() -> None:
    tools = {item.name: item for item in create_tools(create_app())}

    company = tools["get_company_info"].args
    assert set(company["topic"]["enum"]) == {"overview", "leadership", "products"}

    finance = tools["get_financial_data"].args
    assert set(finance["metric"]["enum"]) == {"revenue", "expenses"}
    for name in ("start_month", "end_month"):
        assert finance[name]["type"] == "integer"
        assert finance[name]["minimum"] == 1
        assert finance[name]["maximum"] == 12

    converter = tools["convert_currency"].args
    assert converter["amount"]["type"] == "number"
    assert converter["amount"]["minimum"] == 0
    assert set(converter["from_currency"]["enum"]) == {"RUB", "USD"}
    assert set(converter["to_currency"]["enum"]) == {"RUB", "USD"}

    for item in tools.values():
        schema = item.tool_call_schema.model_json_schema()
        encoded = json.dumps(schema)
        assert "anyOf" not in encoded
        assert "oneOf" not in encoded


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("get_company_info", {"topic": "unknown"}),
        ("get_financial_data", {"metric": "profit", "start_month": 1, "end_month": 3}),
        ("get_financial_data", {"metric": "revenue", "start_month": 0, "end_month": 3}),
        ("get_financial_data", {"metric": "revenue", "start_month": 3, "end_month": 13}),
        ("convert_currency", {"amount": -1.0, "from_currency": "RUB", "to_currency": "USD"}),
        ("convert_currency", {"amount": 1.0, "from_currency": "EUR", "to_currency": "USD"}),
        ("convert_currency", {"amount": float("nan"), "from_currency": "RUB", "to_currency": "USD"}),
    ],
)
def test_tool_validation_rejects_invalid_model_arguments(
    tool_name: str, arguments: dict,
) -> None:
    from pydantic import ValidationError

    tool = next(t for t in create_tools(create_app()) if t.name == tool_name)
    with pytest.raises(ValidationError):
        tool.invoke(arguments)


def test_converter_accepts_zero_amount() -> None:
    tool = next(t for t in create_tools(create_app()) if t.name == "convert_currency")
    result = json.loads(tool.invoke({
        "amount": 0.0, "from_currency": "USD", "to_currency": "RUB"
    }))
    assert result["converted_amount"] == "0.00"
