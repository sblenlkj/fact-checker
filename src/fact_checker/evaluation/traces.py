"""Read actual tool observations via Langfuse; never infer calls from an answer."""

import ast
import json
from datetime import datetime
from time import sleep

from langfuse import Langfuse

from fact_checker.core.config import LangfuseSettings

from .contracts import ToolCall, TraceEvidence

DATA_TOOLS = {"get_company_info", "get_financial_data", "convert_currency"}


def _decode(value):
    # Langfuse can encode JSON strings in JSON once more; older callbacks may
    # store Python repr for the tool input. Never execute code.
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                break
    return value


def _dict(value):
    decoded = _decode(value)
    return decoded if isinstance(decoded, dict) else None


def _message(value):
    item = _dict(value) or {}
    if isinstance(item.get("kwargs"), dict):
        return item["kwargs"]
    return item


def _payload(value):
    item = _dict(value)
    if item and "content" in item and (
        "tool_call_id" in item or item.get("type") == "tool"
    ):
        return _dict(item["content"])
    return item


def _worker_results(observations):
    """Recover middleware's structured ToolMessage errors from observed worker output."""
    results = []
    for obs in observations:
        if obs.name != "company_worker":
            continue
        output = _dict(obs.output) or {}
        messages = output.get("worker_messages", [])
        if not isinstance(messages, list):
            continue
        calls = {}
        for raw in messages:
            msg = _message(raw)
            for call in msg.get("tool_calls") or []:
                if isinstance(call, dict) and call.get("id"):
                    calls[call["id"]] = (call.get("name"), _dict(call.get("args")))
            call_id = msg.get("tool_call_id")
            if call_id in calls:
                name, args = calls[call_id]
                results.append((name, args, _dict(msg.get("content"))))
    return results


def _approval_time(record):
    for step in record.get("steps", []):
        if step.get("request", {}).get("decision") == "approve":
            stamp = step.get("started_at")
            return datetime.fromisoformat(stamp) if stamp else None
    return None


def normalize_observations(record, observations) -> TraceEvidence:
    steps = record.get("steps", [])
    approval = _approval_time(record)
    no_approval = not any(s.get("request", {}).get("decision") == "approve" for s in steps)
    roots = [o for o in observations if o.name == "verification_workflow"
             and (o.is_root_observation or not o.parent_observation_id)]
    # Require a completed root for every HTTP graph invocation, including resume.
    # This is an ingestion completeness heuristic, not a guarantee of no span loss.
    complete = bool(steps) and len(roots) == len(steps) and all(
        o.end_time is not None for o in observations
    )
    worker_results = _worker_results(observations)
    tools = []
    premature_nodes = []
    for obs in observations:
        before = True if no_approval else (
            obs.start_time < approval if approval else None
        )
        if before and obs.name in {"company_worker", "presentation_finalizer"}:
            premature_nodes.append(obs.name)
        if obs.name not in DATA_TOOLS or obs.type.upper() != "TOOL":
            continue
        args = _dict(obs.input)
        payload = _payload(_message(obs.output))
        # An exception may leave the TOOL span with no output; only recover an
        # error code from an actual correlated ToolMessage, not the final report.
        if not payload and obs.level == "ERROR":
            matches = [p for name, a, p in worker_results
                       if name == obs.name and a == args and p
                       and isinstance(p.get("error"), dict)
                       and p["error"].get("message") == obs.status_message]
            if matches and all(p == matches[0] for p in matches):
                payload = matches[0]
        err = (payload or {}).get("error")
        code = err.get("code") if isinstance(err, dict) else None
        outcome = "error" if code or obs.level == "ERROR" else (
            "success" if payload and obs.end_time else "unknown"
        )
        tools.append(ToolCall(name=obs.name, arguments=args, payload=payload,
                              error_code=code, outcome=outcome, before_approval=before))
    return TraceEvidence(
        complete=complete,
        approval_boundary_known=no_approval or approval is not None,
        note=f"{len(roots)}/{len(steps)} completed graph observations (best-effort)",
        trace_ids=sorted({o.trace_id for o in observations if o.trace_id}),
        tools=tools, premature_nodes=premature_nodes,
    )


class LangfuseTraceReader:
    def __init__(self, settings: LangfuseSettings):
        self.client = Langfuse(
            public_key=settings.public_key.get_secret_value(),
            secret_key=settings.secret_key.get_secret_value(),
            base_url=settings.base_url,
        )

    def read(self, record, *, attempts=4, delay_seconds=5) -> TraceEvidence:
        session_id = record.get("session_id")
        if not session_id:
            return TraceEvidence(note="No HTTP session")
        result = TraceEvidence()
        for attempt in range(attempts):
            try:
                observations = []
                cursor = None
                while True:
                    page = self.client.api.observations.get_many(
                        session_id=session_id, fields="core,basic,io",
                        limit=100, cursor=cursor,
                    )
                    observations.extend(page.data)
                    cursor = page.meta.cursor
                    if not cursor:
                        break
                result = normalize_observations(record, observations)
                if result.complete:
                    return result
            except Exception as exc:
                return TraceEvidence(note=f"Langfuse read failed: {type(exc).__name__}")
            if attempt + 1 < attempts:
                sleep(delay_seconds)
        return result
