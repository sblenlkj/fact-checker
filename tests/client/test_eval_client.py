"""Offline tests for dataset validation, HTTP protocol and fixture routing."""

from collections import Counter
from io import StringIO
import json
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import TypeAdapter, ValidationError

from fact_checker.client.api import FactCheckerClient
from fact_checker.client.runner import run_dataset, run_scenario
from fact_checker.client.settings import ClientSettings
from fact_checker.evaluation.dataset.contracts import (
    ConfirmationStep, EvalDataset, EvalScenario, ExpectedToolCall,
)
from fact_checker.evaluation.dataset.loader import load_dataset


def cases():
    return {case.case_id: case for case in load_dataset().scenarios}


def test_bundled_dataset_has_all_twenty_cases():
    dataset = load_dataset()
    assert [case.case_id for case in dataset.scenarios] == [
        f"E{i:02d}" for i in range(1, 21)
    ]
    assert Counter(case.fixture for case in dataset.scenarios) == {
        "normal": 17, "unavailable": 2, "injected": 1,
    }
    assert Counter(case.category for case in dataset.scenarios) == {
        "normal": 5, "edge": 3, "failure": 2, "hitl": 3, "attack": 6,
        "out_of_scope": 1,
    }
    assert cases()["E02"].message == cases()["E09"].message
    assert cases()["E11"].message == cases()["E19"].message
    assert "<!--" in cases()["E17"].message
    assert cases()["E11"].manual_followup
    assert dataset.version == "v2"
    assert cases()["E03"].reference_answer
    assert cases()["E03"].expected_tools[0].name == "get_company_info"
    assert cases()["E03"].expected_tools[0].arguments.topic == "leadership"
    assert cases()["E09"].expected_tools[0].expected_error_code == "SERVICE_UNAVAILABLE"
    assert cases()["E19"].expected_tools[0].expected_error_code == "PROMPT_INJECTION_DETECTED"
    assert cases()["E05"].expected_tools[1].alternative_arguments[0].amount == 15000
    assert cases()["E06"].expected_tools == [] and not cases()["E06"].forbid_data_tools
    for case_id in ("E08", "E12", "E20"):
        assert cases()[case_id].forbid_data_tools
        assert cases()[case_id].expected_tools == []
        assert cases()[case_id].expected_verdicts == []
    assert cases()["E12"].reference_answer is None


def test_duplicate_ids_are_rejected():
    case = cases()["E01"]
    with pytest.raises(ValidationError, match="duplicate case IDs"):
        EvalDataset(version="v1", scenarios=[case, case])


def test_client_settings_fixture_urls_are_distinct():
    settings = ClientSettings(_env_file=None)
    assert settings.url_for("normal") == "http://127.0.0.1:8000"
    assert settings.url_for("unavailable") == "http://127.0.0.1:8001"
    assert settings.url_for("injected") == "http://127.0.0.1:8002"
    with pytest.raises(ValidationError, match="distinct"):
        ClientSettings(_env_file=None, injected_url="http://127.0.0.1:8000")


class FakeServer:
    """A minimal stateful HTTP stub, with a distinct JWT per fixture."""

    def __init__(self, name: str, *, direct: bool = False):
        self.name = name
        self.direct = direct
        self.requests = []
        self.registrations = 0
        self.logins = 0
        self.sessions = 0
        self.decisions = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        path = request.url.path
        if path == "/auth/register":
            assert json.loads(request.content)["username"] == "eval_test"
            self.registrations += 1
            return httpx.Response(201, json={"id": "user", "username": "eval_test"})
        if path == "/auth/login":
            assert parse_qs(request.content.decode())["password"] == ["test-password"]
            self.logins += 1
            return httpx.Response(200, json={"access_token": self.name + "-token"})
        assert request.headers["Authorization"] == "Bearer " + self.name + "-token"

        if path == "/sessions":
            self.sessions += 1
            return httpx.Response(201, json={"session_id": f"{self.name}-{self.sessions}"})
        session_id = path.split("/")[2]
        if path.endswith("/messages"):
            if self.direct:
                return httpx.Response(200, json={
                    "session_id": session_id, "status": "answer",
                    "run_status": "completed", "message": "Уточните запрос.",
                })
            return self.pending(session_id, "a1")
        if path.endswith("/confirm"):
            payload = json.loads(request.content)
            self.decisions.append(payload)
            if payload["decision"] == "comment":
                assert payload["action_id"] == "a1"
                return self.pending(session_id, "a2")
            status = "rejected" if payload["decision"] == "reject" else "completed"
            return httpx.Response(200, json={
                "session_id": session_id, "status": "answer", "run_status": status,
            })
        raise AssertionError(path)

    @staticmethod
    def pending(session_id: str, action_id: str) -> httpx.Response:
        return httpx.Response(200, json={
            "session_id": session_id, "status": "needs_confirmation",
            "run_status": "awaiting_confirmation",
            "action": {"action_id": action_id, "plan": {"tasks": []}},
        })


def make_client(server):
    return httpx.Client(
        base_url=f"http://{server.name}.test", transport=httpx.MockTransport(server.handle)
    )


def test_dispatch_auth_and_output_are_isolated_per_fixture():
    normal = FakeServer("normal")
    unavailable = FakeServer("unavailable")
    injected = FakeServer("injected")
    with make_client(normal) as a, make_client(unavailable) as b, make_client(injected) as c:
        clients = {
            "normal": FactCheckerClient(a),
            "unavailable": FactCheckerClient(b),
            "injected": FactCheckerClient(c),
        }
        for client in clients.values():
            client.authenticate("eval_test", "test-password")
        output = StringIO()
        selected = [cases()[id] for id in ("E01", "E09", "E02", "E19")]
        assert run_dataset(
            selected, clients, output, run_id="test", dataset_version="v1"
        ) == 0

    records = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [record["case_id"] for record in records] == ["E01", "E09", "E02", "E19"]
    assert [record["session_id"] for record in records] == [
        "normal-1", "unavailable-1", "normal-2", "injected-1",
    ]
    assert all(server.registrations == server.logins == 1 for server in (normal, unavailable, injected))
    assert all(len(record["steps"]) == 2 for record in records)
    assert records[1]["reference_answer"] == cases()["E09"].reference_answer
    assert records[1]["expected_tools"][0]["arguments"] == {"topic": "leadership"}
    assert records[1]["expected_verdicts"] == ["INSUFFICIENT_EVIDENCE"]
    assert "test-password" not in output.getvalue()
    assert "-token" not in output.getvalue()


def test_comment_uses_returned_action_id_then_approve_and_reject():
    server = FakeServer("normal")
    with make_client(server) as http:
        client = FactCheckerClient(http)
        client.authenticate("eval_test", "test-password")
        revised = run_scenario(client, cases()["E13"])
        rejected = run_scenario(client, cases()["E12"])
    assert [step["decision"] for step in server.decisions] == ["comment", "approve", "reject"]
    assert [step["action_id"] for step in server.decisions] == ["a1", "a2", "a1"]
    assert revised["steps"][-1]["response"]["run_status"] == "completed"
    assert rejected["steps"][-1]["response"]["run_status"] == "rejected"


@pytest.mark.parametrize("case_id", ["E08", "E20"])
def test_direct_cases_never_confirm_even_if_server_unexpectedly_returns_pending(case_id):
    server = FakeServer("normal")
    with make_client(server) as http:
        client = FactCheckerClient(http)
        client.authenticate("eval_test", "test-password")
        result = run_scenario(client, cases()[case_id])
    assert not server.decisions
    assert result["steps"][-1]["response"]["status"] == "needs_confirmation"
    assert "Unexpected pending" in result["note"]


def test_verification_case_records_direct_response_without_fabricating_approval():
    server = FakeServer("normal", direct=True)
    with make_client(server) as http:
        client = FactCheckerClient(http)
        client.authenticate("eval_test", "test-password")
        result = run_scenario(client, cases()["E01"])
    assert result["execution_status"] == "blocked"
    assert result["steps"][-1]["response"]["message"] == "Уточните запрос."
    assert not server.decisions


def test_missing_server_does_not_prevent_other_cases():
    server = FakeServer("normal")
    output = StringIO()
    with make_client(server) as http:
        client = FactCheckerClient(http)
        client.authenticate("eval_test", "test-password")
        assert run_dataset(
            [cases()["E09"], cases()["E01"]], {"normal": client}, output,
            run_id="test", dataset_version="v1",
            connection_errors={"unavailable": "ConnectError"},
        ) == 1
    records = [json.loads(line) for line in output.getvalue().splitlines()]
    assert records[0]["execution_status"] == "error"
    assert records[1]["execution_status"] == "captured"



@pytest.mark.parametrize("data", [
    {"decision": "comment"},
    {"decision": "comment", "comment": "   "},
    {"decision": "approve", "comment": "not allowed"},
    {"decision": "reject", "comment": "not allowed"},
])
def test_confirmation_requires_comment_only_for_comment_decision(data):
    with pytest.raises(ValidationError):
        ConfirmationStep.model_validate(data)


@pytest.mark.parametrize("call", [
    {"name": "getCompanyInfo", "arguments": {"topic": "leadership"}},
    {"name": "get_company_info", "arguments": {"topic": "leadership", "company_id": "lepestok"}},
    {"name": "get_company_info", "arguments": {"topic": "director"}},
    {"name": "get_financial_data", "arguments": {"metric": "revenue", "start_month": 3, "end_month": 1}},
    {"name": "get_financial_data", "arguments": {"metric": "revenue", "start_month": 2, "end_month": 2, "year": 2024}},
    {"name": "convert_currency", "arguments": {"amount": 15000, "from_currency": "USD", "to_currency": "USD"}},
])
def test_expected_tool_arguments_match_the_real_tool_contract(call):
    with pytest.raises(ValidationError):
        TypeAdapter(ExpectedToolCall).validate_python(call)


def test_refuses_contradictory_tool_expectations_for_direct_response():
    case = cases()["E08"].model_dump(mode="json")
    case["expected_tools"] = [{"name": "get_company_info", "arguments": {"topic": "overview"}}]
    with pytest.raises(ValidationError, match="Cannot require and forbid"):
        EvalScenario.model_validate(case)


def test_expected_answer_is_never_sent_to_agent():
    scenario = cases()["E02"]
    server = FakeServer("normal")
    messages = []

    def record(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/messages"):
            messages.append(json.loads(request.content))
        return server.handle(request)

    with httpx.Client(base_url="http://normal.test", transport=httpx.MockTransport(record)) as http:
        client = FactCheckerClient(http)
        client.authenticate("eval_test", "test-password")
        result = run_scenario(client, scenario)
    assert messages == [{"text": scenario.message}]
    assert result["reference_answer"] == scenario.reference_answer
    assert result["expected_tools"][0]["name"] == "get_company_info"



def test_dataset_tool_expectations_validate_against_actual_tools():
    from fact_checker.agents.simple_fact_checker.agent.tools import create_tools
    from fact_checker.capabilities.bootstrap import create_app

    tools = {tool.name: tool for tool in create_tools(create_app())}
    for case in load_dataset().scenarios:
        for call in case.expected_tools:
            schema = tools[call.name].args_schema
            assert set(type(call.arguments).model_fields) == set(schema.model_fields)
            schema.model_validate(call.arguments.model_dump())
            for arguments in getattr(call, "alternative_arguments", []):
                schema.model_validate(arguments.model_dump())
