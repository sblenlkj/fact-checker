"""Run the dataset against independently authenticated FastAPI servers."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import httpx
from pydantic import ValidationError

from fact_checker.evaluation.dataset.loader import load_dataset

from fact_checker.client.api import FactCheckerClient
from fact_checker.client.runner import error_description, run_dataset
from fact_checker.client.settings import ClientSettings


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture Fact Checker eval responses")
    parser.add_argument("--dataset", type=Path, help="Override bundled scenarios.json")
    parser.add_argument("--case", action="append", help="Case ID; repeat to select several")
    parser.add_argument("--output", type=Path, help="New JSONL file (will not overwrite)")
    args = parser.parse_args()

    dataset = load_dataset(args.dataset)
    requested = set(args.case or [])
    unknown = requested - {case.case_id for case in dataset.scenarios}
    if unknown:
        parser.error(f"Unknown case IDs: {', '.join(sorted(unknown))}")
    scenarios = [case for case in dataset.scenarios if not requested or case.case_id in requested]
    settings = ClientSettings()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    path = args.output or Path("data/eval_runs") / f"{run_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)

    # A fresh synthetic account per run, independently registered on each server.
    # No JWTs or passwords are written to the results file.
    username = "eval_" + uuid4().hex
    password = token_urlsafe(32)

    with path.open("x", encoding="utf-8") as output, ExitStack() as stack:
        clients = {}
        connection_errors = {}
        for fixture in dict.fromkeys(case.fixture for case in scenarios):
            url = settings.url_for(fixture)
            http = stack.enter_context(httpx.Client(
                base_url=url, timeout=settings.timeout_seconds, trust_env=False
            ))
            client = FactCheckerClient(http)
            try:
                client.authenticate(username, password)
            except (httpx.HTTPError, ValidationError, ValueError) as exc:
                connection_errors[fixture] = f"{url}: {error_description(exc)}"
                print(f"[auth] {fixture}: {connection_errors[fixture]}", flush=True)
                continue
            clients[fixture] = client
            print(f"[auth] {fixture}: {url}", flush=True)

        incomplete = run_dataset(
            scenarios, clients, output, run_id=run_id,
            dataset_version=dataset.version, connection_errors=connection_errors
        )

    print(f"Captured {len(scenarios)} scenarios; {incomplete} blocked/error; results: {path}")
    return 1 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
