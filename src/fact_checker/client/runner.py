"""Capture one baseline run of each selected case; no graders or LLM judge."""

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, TextIO

import httpx
from pydantic import ValidationError

from fact_checker.api.schemas.session import ConfirmRequest
from fact_checker.evaluation.dataset.contracts import EvalScenario, FixtureMode

from .api import FactCheckerClient


def error_description(exc: Exception) -> str:
    # Do not dump credentials, raw response bodies or validation inputs.
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} ({exc.request.method} {exc.request.url.path})"
    if isinstance(exc, httpx.RequestError):
        return type(exc).__name__
    if isinstance(exc, ValidationError):
        return "Invalid response DTO"
    return type(exc).__name__


def run_scenario(client: FactCheckerClient, scenario: EvalScenario) -> dict[str, Any]:
    result: dict[str, Any] = {
        **scenario.model_dump(mode="json"),
        "server_url": str(client.http.base_url).rstrip("/"),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "session_id": None,
        "steps": [],
        "execution_status": "captured",
    }
    started = perf_counter()

    try:
        session_id = client.create_session().session_id
        result["session_id"] = session_id
        step_started = datetime.now(timezone.utc).isoformat()
        state = client.send_message(session_id, scenario.message)
        result["steps"].append({
            "operation": "message",
            "started_at": step_started,
            "response": state.model_dump(mode="json"),
        })

        for step in scenario.confirmations:
            # Never infer permission from the input text or invent an action ID.
            action_id = (state.action or {}).get("action_id")
            if state.status != "needs_confirmation" or not isinstance(action_id, str) or not action_id:
                result["execution_status"] = "blocked"
                result["note"] = f"No pending action for {step.decision}"
                break
            plan = (state.action or {}).get("plan")
            if not isinstance(plan, dict):
                result["execution_status"] = "blocked"
                result["note"] = "Pending action has no valid plan"
                break
            if step.decision == "approve" and plan.get("clarification_question"):
                result["execution_status"] = "blocked"
                result["note"] = "API plan requires clarification before approval"
                break

            confirmation = ConfirmRequest(
                action_id=action_id, decision=step.decision, comment=step.comment
            )
            step_started = datetime.now(timezone.utc).isoformat()
            state = client.confirm(session_id, confirmation)
            result["steps"].append({
                "operation": "confirm",
                "started_at": step_started,
                "request": confirmation.model_dump(mode="json", exclude_none=True),
                "response": state.model_dump(mode="json"),
            })

        if state.status == "error":
            result["execution_status"] = "error"
            result["note"] = "API reported an error state"
        elif not scenario.confirmations and state.status == "needs_confirmation":
            # For direct-response cases, capture unexpected pending but do not approve it.
            result["note"] = "Unexpected pending action; no confirmation requested by dataset"
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        result["execution_status"] = "error"
        result["error"] = error_description(exc)
    finally:
        result["duration_seconds"] = round(perf_counter() - started, 3)

    return result


def run_dataset(
    scenarios: Sequence[EvalScenario],
    clients: Mapping[FixtureMode, FactCheckerClient],
    output: TextIO,
    *,
    run_id: str,
    dataset_version: str,
    connection_errors: Mapping[FixtureMode, str] | None = None,
) -> int:
    """Dispatch sequentially; flush every result so interrupted runs are inspectable."""
    incomplete = 0
    for scenario in scenarios:
        client = clients.get(scenario.fixture)
        if client is None:
            result = {
                **scenario.model_dump(mode="json"),
                "execution_status": "error",
                "error": (connection_errors or {}).get(scenario.fixture, "Server unavailable"),
                "session_id": None,
                "steps": [],
            }
        else:
            result = run_scenario(client, scenario)

        result.update(run_id=run_id, dataset_version=dataset_version)
        output.write(json.dumps(result, ensure_ascii=False) + "\n")
        output.flush()

        last = result["steps"][-1]["response"] if result["steps"] else {}
        claims = (last.get("report") or {}).get("claims")
        verdicts = [
            claim.get("verdict") for claim in claims if isinstance(claim, dict)
        ] if isinstance(claims, list) else []
        print(
            f"[{scenario.case_id}] {scenario.fixture}: {result['execution_status']} "
            f"status={last.get('run_status') or last.get('status') or '-'} "
            f"verdicts={verdicts} session={result['session_id'] or '-'}",
            flush=True,
        )
        if result["execution_status"] != "captured":
            incomplete += 1
    return incomplete
