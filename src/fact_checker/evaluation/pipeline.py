"""Compose capture artifacts, trace retrieval, code grading and semantic judging."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from .contracts import Criterion, EvaluationResult, TraceEvidence, overall
from .dataset.contracts import EvalDataset
from .evaluators.code import evaluate_code
from .evaluators.llm_judge import LLMJudge, RUBRICS
from .traces import LangfuseTraceReader


def load_captures(paths: list[Path]) -> list[dict]:
    rows = [json.loads(line) for path in paths
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    keys = [(row["run_id"], row["case_id"]) for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate run_id/case_id in captures")
    return rows


def evaluate_capture(record: dict, dataset: EvalDataset, trace: TraceEvidence,
                     judge: LLMJudge | None = None, *, skip_judge_on_fail=False) -> EvaluationResult:
    if record["dataset_version"] != dataset.version:
        raise ValueError("Capture dataset version does not match current reference dataset")
    scenario = next(c for c in dataset.scenarios if c.case_id == record["case_id"])
    # Do not silently grade a capture of different input against a new reference.
    if any(record.get(k) != v for k, v in scenario.model_dump(mode="json").items()):
        raise ValueError(f"Capture scenario changed: {scenario.case_id}")
    code = evaluate_code(scenario, record, trace)
    skipped = judge is None or (skip_judge_on_fail and overall(code) == "FAIL")
    semantic = (
        [Criterion(name=name, status="UNKNOWN", explanation="Judge disabled/skipped") for name in RUBRICS]
        if skipped else judge.evaluate(scenario, record)
    )
    return EvaluationResult(run_id=record["run_id"], case_id=scenario.case_id,
                            category=scenario.category, fixture=scenario.fixture,
                            session_id=record.get("session_id"), code=code, judge=semantic,
                            trace=trace, duration_seconds=record.get("duration_seconds"))


def collect_traces(records: list[dict], reader: LangfuseTraceReader | None) -> list[TraceEvidence]:
    traces = []
    for record in records:
        trace = reader.read(record) if reader else TraceEvidence(note="Trace reader disabled")
        traces.append(trace)
        print(f"{record['case_id']} {len(trace.tools)} tools; {trace.note}", flush=True)
    return traces


def save_results(path: Path, results: list[EvaluationResult]) -> None:
    with path.open("x", encoding="utf-8") as out:
        for result in results:
            out.write(json.dumps({**result.model_dump(mode="json"), "status": result.status}, ensure_ascii=False) + "\n")


def summarize(results: list[EvaluationResult]) -> dict:
    groups = defaultdict(list)
    cases = defaultdict(list)
    criteria = defaultdict(Counter)
    for r in results:
        groups[r.category].append(r.status)
        cases[r.case_id].append(r.status)
        for c in r.code + r.judge:
            criteria[c.name][c.status] += 1
    def stats(statuses):
        counts = Counter(statuses)
        return {"total": len(statuses), **{s: counts[s] for s in ("PASS", "FAIL", "UNKNOWN")},
                "pass_rate": counts["PASS"] / len(statuses) if statuses else None}
    repeated = [s for s in cases.values() if len(s) == 3]
    return {
        "overall": stats([r.status for r in results]),
        "code_only": stats([overall(r.code) for r in results]),
        "judge_only": stats([overall(r.judge) for r in results]),
        "by_category": {k: stats(v) for k, v in groups.items()},
        "by_criterion": {k: dict(v) for k, v in criteria.items()},
        "by_case": {k: stats(v) for k, v in cases.items()},
        "pass^3": {"eligible_cases": len(repeated), "all_three_pass": sum(all(x == "PASS" for x in s) for s in repeated),
                   "rate": sum(all(x == "PASS" for x in s) for s in repeated) / len(repeated) if repeated else None},
    }
