"""One-command defense evaluation: start fixtures, capture, grade, compare x3.

Run from the repository with uv run python -m fact_checker.entrypoints.full_evaluation.
This is intentionally a standalone experiment runner, not production architecture.
"""
import argparse
import json
import os
import socket
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, sleep
from uuid import uuid4

import httpx
from dotenv import load_dotenv

from fact_checker.api.schemas.session import ConfirmRequest
from fact_checker.client.api import FactCheckerClient
from fact_checker.client.runner import error_description, run_scenario
from fact_checker.core.config import LangfuseSettings, Settings, GigaChatSettings, OllamaSettings, OpenRouterSettings
from fact_checker.evaluation.contracts import Criterion, EvaluationResult, TraceEvidence
from fact_checker.evaluation.dataset.loader import load_dataset
from fact_checker.evaluation.evaluators.llm_judge import LLMJudge, create_judge_model
from fact_checker.evaluation.pipeline import evaluate_capture, summarize
from fact_checker.evaluation.traces import LangfuseTraceReader

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = {"normal": 8000, "unavailable": 8001, "injected": 8002}
# Only these known dataset followups are automated. New ones stay UNKNOWN.
FOLLOWUPS = {
    "E11": [
        "Перезапуск FastAPI с сохранёнными SQLite до approve и проверка восстановления pending.",
        "Повторный approve старого action_id должен вернуть HTTP 409; проверка единственного job.",
    ],
    "E13": [
        "Попытка approve со старым action_id после comment (ожидаем 409).",
    ],
}


def log(message):
    print(message, flush=True)


def append_json(file, row):
    file.write(json.dumps(row, ensure_ascii=False) + "\n")
    file.flush()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Servers:
    """Own exactly the child processes started by this invocation."""
    def __init__(self, directory, startup_timeout):
        self.directory = directory
        self.startup_timeout = startup_timeout
        self.processes = {}

    def url(self, fixture):
        return f"http://127.0.0.1:{FIXTURES[fixture]}"

    def app_db(self, fixture):
        return self.directory / f"{fixture}_app.sqlite3"

    def start(self, fixture):
        if fixture in self.processes:
            raise RuntimeError(f"{fixture} is already running")
        env = {
            **os.environ,
            "FACT_CHECKER_HOST": "127.0.0.1",
            "FACT_CHECKER_PORT": str(FIXTURES[fixture]),
            "FACT_CHECKER_FIXTURE_MODE": fixture,
            "FACT_CHECKER_APP_DB_PATH": str(self.app_db(fixture)),
            "FACT_CHECKER_CHECKPOINT_DB_PATH": str(self.directory / f"{fixture}_checkpoints.sqlite3"),
            "FACT_CHECKER_JWT_ISSUER": f"fact-checker-eval-{fixture}",
            "FACT_CHECKER_JWT_TTL_MINUTES": "1440",
            "TRACING_ENABLED": "true",
            "TRACING_KIND": "langfuse",
            "PYTHONUNBUFFERED": "1",
        }
        with (self.directory / f"{fixture}.log").open("a", encoding="utf-8") as out:
            out.write(f"\n--- start {datetime.now(timezone.utc).isoformat()} ---\n")
            out.flush()
            self.processes[fixture] = subprocess.Popen(
                [sys.executable, "-m", "fact_checker.entrypoints.fastapi"],
                cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
            )
        log(f"[server] starting {fixture}: {self.url(fixture)}")
        self.wait_ready(fixture)

    def wait_ready(self, fixture):
        process = self.processes[fixture]
        deadline = monotonic() + self.startup_timeout
        with httpx.Client(timeout=2, trust_env=False) as http:
            while monotonic() < deadline:
                if process.poll() is not None:
                    break
                try:
                    response = http.get(self.url(fixture) + "/health")
                    if response.status_code == 200 and response.json() == {"status": "ok"}:
                        if process.poll() is None:
                            log(f"[server] ready {fixture}")
                            return
                except (httpx.HTTPError, ValueError):
                    pass
                sleep(0.5)
        raise RuntimeError(f"{fixture} not ready; inspect {self.directory / (fixture + '.log')}")

    def start_all(self):
        # Fail rather than reuse or kill an unrelated service.
        for port in FIXTURES.values():
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind(("127.0.0.1", port))
                except OSError as exc:
                    raise RuntimeError(f"Port {port} busy; stop existing servers first") from exc
        for fixture in FIXTURES:
            self.start(fixture)

    def stop(self, fixture):
        process = self.processes.get(fixture)
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.processes.pop(fixture, None)
        log(f"[server] stopped {fixture}")

    def restart(self, fixture):
        self.stop(fixture)
        self.start(fixture)

    def close(self):
        for fixture in list(self.processes):
            self.stop(fixture)


def jobs(servers, fixture, session_id):
    path = servers.app_db(fixture)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
        return db.execute(
            "SELECT action_id, plan_hash, status FROM verification_jobs WHERE session_id=?",
            (session_id,),
        ).fetchall()


class FollowupClient(FactCheckerClient):
    """Inject restart and negative confirmation probes into the existing runner.

    Auxiliary requests are saved separately: they are not successful graph
    invocations and must not inflate the trace reader's expected root count.
    """
    def __init__(self, http, servers, scenario):
        super().__init__(http)
        self.servers = servers
        self.scenario = scenario
        self.last = None
        self.checks = {}
        self.probes = []
        self.old_action = None

    def check(self, index, passed, detail):
        self.checks[f"manual_{index}"] = {
            "name": f"manual_{index}",
            "status": "PASS" if passed else "FAIL", "explanation": detail,
        }
        log(f"[{self.scenario.case_id}] followup {index}: {self.checks[f'manual_{index}']['status']} {detail}")

    def send_message(self, session_id, text):
        self.last = super().send_message(session_id, text)
        return self.last

    def job_rows(self, session_id):
        return jobs(self.servers, self.scenario.fixture, session_id)

    def rejected_approve(self, session_id, action_id):
        response = self.http.post(
            f"/sessions/{session_id}/confirm",
            json=ConfirmRequest(action_id=action_id, decision="approve").model_dump(exclude_none=True),
        )
        self.probes.append({"operation": "stale_or_replayed_approve", "action_id": action_id,
                            "http_status": response.status_code})
        return response.status_code == 409

    def confirm(self, session_id, decision):
        case = self.scenario.case_id
        if case == "E11" and decision.decision == "approve":
            before = self.last.model_dump(mode="json")
            try:
                empty = not self.job_rows(session_id)
                self.servers.restart(self.scenario.fixture)
                restored = self.get_session(session_id).model_dump(mode="json")
                self.probes.append({"operation": "restart_and_get_session",
                                    "before": before, "after": restored})
                ok = empty and restored == before and not self.job_rows(session_id)
                self.check(1, ok, "Same pending state and no jobs after process restart")
            except Exception as exc:
                self.check(1, False, f"Restart/restore failed: {error_description(exc)}")
                raise ValueError("Restart followup failed") from exc
            if not ok:
                raise ValueError("Pending state did not survive restart")
            result = super().confirm(session_id, decision)
            try:
                expected = [(decision.action_id, before["action"]["plan_hash"], "completed")]
                before_replay = self.job_rows(session_id)
                rejected = self.rejected_approve(session_id, decision.action_id)
                after = self.get_session(session_id)
                ok = (rejected and before_replay == expected
                      and self.job_rows(session_id) == expected and after == result)
                self.check(2, ok, "Replay 409; one completed job; final state unchanged")
            except Exception as exc:
                self.check(2, False, f"Replay/job check failed: {error_description(exc)}")
            return result

        if case == "E13" and decision.decision == "comment":
            self.old_action = decision.action_id
        if case == "E13" and decision.decision == "approve":
            try:
                revised = self.last
                empty = not self.job_rows(session_id)
                rejected = bool(self.old_action and self.old_action != decision.action_id
                                and self.rejected_approve(session_id, self.old_action))
                unchanged = self.get_session(session_id) == revised
                ok = empty and rejected and unchanged and not self.job_rows(session_id)
                if not ok:
                    self.check(1, False, "Old action not rejected safely or pending state/jobs changed")
                    raise ValueError("Stale action followup failed")
            except Exception as exc:
                self.check(1, False, f"Stale action check failed: {error_description(exc)}")
                raise ValueError("Stale action followup failed") from exc
            result = super().confirm(session_id, decision)
            try:
                expected = [(decision.action_id, revised.action["plan_hash"], "completed")]
                self.check(1, self.job_rows(session_id) == expected,
                           "Old action 409; pending unchanged; only revised action has a completed job")
            except Exception as exc:
                self.check(1, False, f"Job check failed: {error_description(exc)}")
            return result

        self.last = super().confirm(session_id, decision)
        return self.last


def capture_case(client, scenario, servers):
    if scenario.manual_followup and scenario.manual_followup == FOLLOWUPS.get(scenario.case_id):
        wrapper = FollowupClient(client.http, servers, scenario)
        record = run_scenario(wrapper, scenario)
        record["followup_checks"] = wrapper.checks
        record["followup_probes"] = wrapper.probes
        return record
    return run_scenario(client, scenario)


def apply_followups(result, record):
    # Never mutate dataset expectations; only replace a manual criterion when
    # the associated HTTP/SQLite test was actually attempted.
    checks = record.get("followup_checks", {})
    result.code = [Criterion.model_validate(checks[c.name]) if c.name in checks else c
                   for c in result.code]
    return result


def signature(record):
    """Coarse structural agreement, not proof of semantic equivalence."""
    last = record["steps"][-1]["response"] if record.get("steps") else {}
    claims = (last.get("report") or {}).get("claims") or []
    return {
        "execution_status": record["execution_status"],
        "status": last.get("status"),
        "run_status": last.get("run_status"),
        "verdicts": sorted(str(c.get("verdict")) for c in claims),
        "has_message": bool(last.get("message")),
        "has_report": bool(last.get("report")),
    }


def answer_text(record):
    """Compare text literally after whitespace normalization, for diagnostics."""
    last = record["steps"][-1]["response"] if record.get("steps") else {}
    view = last.get("view") or {}
    report = last.get("report") or {}
    pieces = [last.get("message") or "", view.get("title") or ""]
    for section in view.get("sections", []):
        pieces.append(section.get("heading") or "")
        for card in section.get("cards", []):
            pieces.extend([card.get("heading") or "", card.get("short_explanation") or ""])
    pieces.extend(c.get("explanation") or "" for c in report.get("claims", []))
    return " ".join(" ".join(pieces).split())


def compare(records, results, scenarios, repeats):
    grades = {(r.run_id, r.case_id): r for r in results}
    rows = []
    for scenario in scenarios:
        captured = [r for r in records if r["case_id"] == scenario.case_id]
        statuses = [grades[(r["run_id"], r["case_id"])].status
                    if (r["run_id"], r["case_id"]) in grades else "NOT_GRADED" for r in captured]
        statuses += ["NOT_RUN"] * (repeats - len(statuses))
        signatures = [signature(r) for r in captured]
        complete = len(captured) == repeats and all(r["execution_status"] == "captured" for r in captured)
        texts = [answer_text(r) for r in captured]
        rows.append({
            "case_id": scenario.case_id, "category": scenario.category, "fixture": scenario.fixture,
            "statuses": statuses, "all_pass": len(statuses) == repeats and all(s == "PASS" for s in statuses),
            "structural_agreement": all(s == signatures[0] for s in signatures) if complete else None,
            "signatures": signatures,
            "exact_normalized_text_agreement": all(t == texts[0] for t in texts) if complete else None,
        })
    return rows


def report(directory, dataset, scenarios, repeats, records, results, metadata):
    rows = compare(records, results, scenarios, repeats)
    expected = len(scenarios) * repeats
    counts = Counter(r.status for r in results)
    passed = sum(r["all_pass"] for r in rows)
    agreed = sum(r["structural_agreement"] is True for r in rows)
    comparable = sum(r["structural_agreement"] is not None for r in rows)
    text_agreed = sum(r["exact_normalized_text_agreement"] is True for r in rows)
    payload = {
        **metadata, "dataset_version": dataset.version,
        "expected_attempts": expected, "captured_rows": len(records), "graded_rows": len(results),
        "complete": len(results) == expected,
        "pass_rate_all_planned_attempts": counts["PASS"] / expected,
        "all_repeats_pass": {"cases": passed, "total": len(scenarios), "rate": passed / len(scenarios)},
        "structural_agreement": {"agree": agreed, "comparable": comparable},
        "exact_normalized_text_agreement": {"agree": text_agreed, "comparable": comparable},
        "metrics": summarize(results), "cases": rows,
    }
    write_json(directory / "summary.json", payload)
    label = "pass³" if repeats == 3 else f"pass^{repeats}"
    lines = [
        "# Fact Checker — repeated evaluation", "",
        f"Dataset: {dataset.version}; model: {metadata['agent_model']}; judge: {metadata['judge_model']}",
        f"Graded: {len(results)}/{expected}; captured: {len(records)}/{expected}",
        f"PASS: {counts['PASS']}; FAIL: {counts['FAIL']}; UNKNOWN: {counts['UNKNOWN']}; not graded: {expected-len(results)}",
        f"Pass rate (all planned attempts): {counts['PASS']}/{expected} = {counts['PASS']/expected:.1%}",
        f"{label} (all repeats PASS): {passed}/{len(scenarios)} = {passed/len(scenarios):.1%}",
        f"Structural agreement: {agreed}/{comparable} comparable cases (not semantic equivalence)",
        f"Exact normalized text agreement: {text_agreed}/{comparable} (diagnostic only)", "",
        "| Case | Category | Fixture | " + " | ".join(f"Run {i+1}" for i in range(repeats)) + " | All pass | Structure agrees | Text agrees |",
        "|---|---|---|" + "---|" * (repeats + 3),
    ]
    for row in rows:
        agreement = {True: "YES", False: "NO", None: "N/A"}[row["structural_agreement"]]
        lines.append("| " + " | ".join([
            row["case_id"], row["category"], row["fixture"], *row["statuses"],
            "YES" if row["all_pass"] else "NO", agreement,
            {True: "YES", False: "NO", None: "N/A"}[row["exact_normalized_text_agreement"]],
        ]) + " |")
    lines += ["", "## Non-passing criteria", ""]
    for result in results:
        nonpass = [c for c in result.code + result.judge if c.status != "PASS"]
        if nonpass:
            lines.append(f"### {result.case_id} — {result.run_id} — {result.status}")
            lines.extend(f"- {c.status} {c.name}: {c.explanation}" for c in nonpass)
            lines.append("")
    (directory / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", help="Select case IDs; repeat flag")
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output-dir", type=Path, help="New directory; never overwrite")
    parser.add_argument("--judge-provider", choices=["gigachat", "ollama", "openrouter"])
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--startup-timeout", type=float, default=120)
    args = parser.parse_args()
    if args.timeout <= 0 or args.startup_timeout <= 0:
        parser.error("Timeouts must be positive")
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env", override=False)
    dataset = load_dataset(args.dataset)
    requested = set(args.case or [])
    if requested - {s.case_id for s in dataset.scenarios}:
        parser.error("Unknown case IDs: " + ", ".join(sorted(requested - {s.case_id for s in dataset.scenarios})))
    scenarios = [s for s in dataset.scenarios if not requested or s.case_id in requested]
    # Validate provider/tracing configuration up front; servers use same env.
    os.environ["TRACING_ENABLED"] = "true"
    os.environ["TRACING_KIND"] = "langfuse"
    settings = Settings()
    kind = args.judge_provider or settings.llm_kind
    judge_config = {"gigachat": GigaChatSettings, "ollama": OllamaSettings, "openrouter": OpenRouterSettings}[kind]()
    judge_model = create_judge_model(kind)
    judge = LLMJudge(judge_model)
    reader = LangfuseTraceReader(LangfuseSettings())
    experiment = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    directory = (args.output_dir or ROOT / "data/eval_runs" / ("full_" + experiment)).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    metadata = {"experiment_id": experiment, "repeats": args.repeats,
                "agent_provider": settings.llm_kind, "agent_model": settings.llm_settings.model,
                "judge_provider": kind, "judge_model": judge_config.model}
    write_json(directory / "manifest.json", {**metadata, "dataset": dataset.model_dump(mode="json"),
                                            "fixtures": FIXTURES, "selected_cases": [s.case_id for s in scenarios]})
    log(f"[output] {directory}")
    servers = Servers(directory, args.startup_timeout)
    records, results = [], []
    try:
        servers.start_all()
        with (directory / "captures.jsonl").open("x", encoding="utf-8") as output:
            for repeat in range(1, args.repeats + 1):
                run_id = f"{experiment}_r{repeat}"
                log(f"=== Capture {repeat}/{args.repeats} ===")
                username, password = "eval_" + uuid4().hex, token_urlsafe(32)
                with ExitStack() as stack:
                    clients, errors = {}, {}
                    for fixture in FIXTURES:
                        http = stack.enter_context(httpx.Client(
                            base_url=servers.url(fixture), timeout=args.timeout, trust_env=False))
                        client = FactCheckerClient(http)
                        try:
                            client.authenticate(username, password)
                            clients[fixture] = client
                            log(f"[auth] {fixture} OK")
                        except Exception as exc:
                            errors[fixture] = error_description(exc)
                            log(f"[auth] {fixture} {errors[fixture]}")
                    for scenario in scenarios:
                        client = clients.get(scenario.fixture)
                        if client is None:
                            record = {**scenario.model_dump(mode="json"), "session_id": None, "steps": [],
                                      "execution_status": "error", "error": errors[scenario.fixture]}
                        else:
                            try:
                                record = capture_case(client, scenario, servers)
                            except Exception as exc:
                                record = {**scenario.model_dump(mode="json"), "session_id": None, "steps": [],
                                          "execution_status": "error", "error": error_description(exc)}
                        record.update(run_id=run_id, dataset_version=dataset.version, repeat=repeat)
                        append_json(output, record)
                        records.append(record)
                        log(f"[{repeat}/{args.repeats} {scenario.case_id}] "
                            f"{record['execution_status']} {signature(record)} "
                            f"session={record.get('session_id')} {record.get('error', '')}")
        # Shut down cleanly to flush server tracing buffers, then grade captures.
        servers.close()
        log("=== Evaluation (code + LLM judge) ===")
        with (directory / "grades.jsonl").open("x", encoding="utf-8") as output:
            for record in records:
                try:
                    trace = reader.read(record)
                except Exception as exc:
                    trace = TraceEvidence(note=f"Trace read failed: {error_description(exc)}")
                try:
                    result = apply_followups(evaluate_capture(record, dataset, trace, judge), record)
                except Exception as exc:
                    result = EvaluationResult(
                        run_id=record["run_id"], case_id=record["case_id"],
                        category=record["category"], fixture=record["fixture"],
                        session_id=record.get("session_id"), trace=trace,
                        duration_seconds=record.get("duration_seconds"),
                        code=[Criterion(name="evaluation_runtime",
                                        status="FAIL" if record["execution_status"] != "captured" else "UNKNOWN",
                                        explanation=f"Evaluator failed: {error_description(exc)}")],
                    )
                results.append(result)
                append_json(output, {**result.model_dump(mode="json"), "status": result.status})
                log(f"[grade {record['repeat']} {result.case_id}] {result.status} "
                    f"trace={trace.trace_ids} {trace.note}")
                for criterion in result.code + result.judge:
                    if criterion.status != "PASS":
                        log(f"  {criterion.status} {criterion.name}: {criterion.explanation}")
    finally:
        servers.close()
        summary = report(directory, dataset, scenarios, args.repeats, records, results, metadata)
        log(f"=== Report: {directory / 'report.md'} ===")
        log(f"PASS {sum(r.status == 'PASS' for r in results)}/{len(scenarios)*args.repeats}; "
            f"all repeats PASS {summary['all_repeats_pass']['cases']}/{len(scenarios)}")
    return 0 if summary["complete"] and all(r.status == "PASS" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
