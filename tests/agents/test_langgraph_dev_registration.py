"""Static registration checks; no provider credentials or network required."""

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_EXPORTS = {
    "main_graph",
    "verification_workflow",
    "verification_workflow_prompt_injected",
    "legacy_graph",
    "graph",
    "graph_unavailable",
    "graph_prompt_injected",
}


def test_langgraph_dev_registers_seven_entrypoint_exports() -> None:
    config = json.loads((REPO_ROOT / "langgraph.json").read_text(encoding="utf-8"))
    assert set(config["graphs"]) == EXPECTED_EXPORTS
    assert config["env"] == ".env.langsmith"

    source_file = REPO_ROOT / "src/fact_checker/entrypoints/langgraph_dev.py"
    assert source_file.is_file()
    source = source_file.read_text(encoding="utf-8")
    assert "main_graph = verification_workflow" in source
    assert "verification_workflow = create_verification_workflow" in source
    assert (
        "verification_workflow_prompt_injected = create_verification_workflow"
        in source
    )
    assert "legacy_graph = create_legacy_workflow" in source
    for name, target in config["graphs"].items():
        assert target == f"./src/fact_checker/entrypoints/langgraph_dev.py:{name}"
