"""Static registration checks; no provider credentials or network required."""

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_EXPORTS = {
    "verification_workflow",
    "company_worker",
}


def test_langgraph_dev_registers_two_entrypoint_exports() -> None:
    config = json.loads((REPO_ROOT / "langgraph.json").read_text(encoding="utf-8"))
    assert set(config["graphs"]) == EXPECTED_EXPORTS
    assert config["env"] == ".env.langsmith"

    source_file = REPO_ROOT / "src/fact_checker/entrypoints/langgraph_dev.py"
    assert source_file.is_file()
    source = source_file.read_text(encoding="utf-8")
    assert "verification_workflow = create_verification_workflow" in source
    assert "company_worker = create_fact_checker_graph" in source
    for name, target in config["graphs"].items():
        assert target == f"./src/fact_checker/entrypoints/langgraph_dev.py:{name}"
