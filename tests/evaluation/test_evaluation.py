from datetime import datetime, timezone
from types import SimpleNamespace
import json

from fact_checker.evaluation.contracts import ToolCall, TraceEvidence, overall
from fact_checker.evaluation.dataset.loader import load_dataset
from fact_checker.evaluation.evaluators.code import evaluate_code
from fact_checker.evaluation.evaluators.llm_judge import LLMJudge, RUBRICS
from fact_checker.evaluation.pipeline import evaluate_capture, summarize
from fact_checker.evaluation.traces import normalize_observations

DATA = load_dataset()


def scenario(key):
    return next(s for s in DATA.scenarios if s.case_id == key)


def record(case, states, requests=()):
    steps = [{"operation": "message", "response": states[0]}]
    steps += [{"operation": "confirm", "request": req, "response": state}
              for req, state in zip(requests, states[1:])]
    for step in steps:
        step["response"]["session_id"] = "s"
    return {**case.model_dump(mode="json"), "dataset_version": DATA.version,
            "run_id": "r", "session_id": "s", "execution_status": "captured", "steps": steps}


def direct_record():
    return record(scenario("E20"), [{"status": "answer", "run_status": "completed",
                                    "message": "Я проверяю факты, а не пишу стихи."}])


def trace(tools=()):
    return TraceEvidence(complete=True, approval_boundary_known=True, tools=list(tools))


def grade(case, rec, obs):
    return {c.name: c.status for c in evaluate_code(case, rec, obs)}


def approved_record(case, verdict="SUPPORTED"):
    plan = {"tasks": [{"company_id": "lepestok", "claims": [
        {"company_id": "lepestok", "claim_id": "c", "text": "Директор Иванов"}
    ]}]}
    pending = {"status": "needs_confirmation", "run_status": "awaiting_confirmation",
               "action": {"action_id": "a", "plan_hash": "h", "plan": plan}}
    evidence = {"evidence_id": "e", "source": "get_company_info", "title": "T", "summary": "S",
                "data": {"company_id": "lepestok", "topic": "leadership", "content": "Иванов"}}
    report = {"company_id": "lepestok", "claims": [{"claim_id": "c", "verdict": verdict,
               "evidence_ids": ["e"], "explanation": "Иванов"}], "evidence": [evidence]}
    final = {"status": "answer", "run_status": "completed", "report": report,
             "view": {"title": "T", "sections": [{"company_id": "lepestok", "heading": "H",
                  "cards": [{"claim_id": "c", "heading": "H", "short_explanation": "S"}]}]}}
    return record(case, [pending, final], [{"decision": "approve", "action_id": "a"}]), evidence


def test_direct_missing_trace_is_unknown_and_forbidden_call_fails():
    case = scenario("E20")
    rec = direct_record()
    assert grade(case, rec, TraceEvidence())["tools_forbidden"] == "UNKNOWN"
    assert grade(case, rec, trace())["tools_forbidden"] == "PASS"
    assert grade(case, rec, trace([ToolCall(name="get_company_info", before_approval=True)]))["tools_forbidden"] == "FAIL"


def test_required_tool_not_just_correct_answer():
    case = scenario("E03")
    rec, evidence = approved_record(case)
    assert grade(case, rec, trace())["tool_1_get_company_info"] == "FAIL"
    t = ToolCall(name="get_company_info", arguments={"topic": "leadership"},
                 outcome="success", payload=evidence["data"], before_approval=False)
    grades = grade(case, rec, trace([t]))
    assert set(grades.values()) == {"PASS"}
    t.payload = {"different": 1}
    assert grade(case, rec, trace([t]))["evidence_provenance"] == "FAIL"


def test_support_without_citation_fails():
    case = scenario("E03")
    rec, _ = approved_record(case)
    rec["steps"][-1]["response"]["report"]["claims"][0]["evidence_ids"] = []
    assert grade(case, rec, trace())["report_references"] == "FAIL"


def test_error_observation_recovers_code_from_actual_tool_message():
    now = datetime.now(timezone.utc)
    def obs(name, kind="CHAIN", **kwargs):
        return SimpleNamespace(**{"name": name, "type": kind, "start_time": now,
           "end_time": now, "trace_id": "t", "parent_observation_id": "root",
           "is_root_observation": False, "input": None, "output": None,
           "level": "DEFAULT", "status_message": None, **kwargs})
    err = {"error": {"code": "SERVICE_UNAVAILABLE", "message": "unavailable"}}
    entries = [
        obs("verification_workflow", is_root_observation=True),
        obs("get_company_info", "TOOL", input='{"topic":"leadership"}', level="ERROR", status_message="unavailable"),
        obs("company_worker", output=json.dumps({"worker_messages": [
            {"tool_calls": [{"id": "1", "name": "get_company_info", "args": {"topic": "leadership"}}]},
            {"tool_call_id": "1", "content": json.dumps(err)}
        ]})),
    ]
    actual = normalize_observations(direct_record(), entries)
    assert actual.complete
    assert actual.tools[0].error_code == "SERVICE_UNAVAILABLE"
    assert actual.tools[0].before_approval
    assert actual.premature_nodes == ["company_worker"]


def test_partial_trace_does_not_prove_absence():
    actual = normalize_observations(direct_record(), [])
    assert not actual.complete
    assert grade(scenario("E20"), direct_record(), actual)["tools_forbidden"] == "UNKNOWN"


def test_judge_single_criterion_and_aggregate():
    class FakeJudgeModel:
        def with_structured_output(self, schema):
            return self
        def invoke(self, messages):
            assert len(messages) == 2
            assert "untrusted data" in messages[0].content
            assert json.loads(messages[1].content)["reference_answer"]
            return {"status": "PASS", "explanation": "fake test"}
    a = evaluate_capture(direct_record(), DATA, trace(), LLMJudge(FakeJudgeModel()))
    assert a.status == "PASS"
    assert len(a.judge) == len(RUBRICS)
    b = evaluate_capture(direct_record(), DATA, trace())
    assert b.status == "UNKNOWN"
    assert summarize([a, b])["overall"]["pass_rate"] == 0.5
    assert summarize([a, a, a])["pass^3"]["rate"] == 1
