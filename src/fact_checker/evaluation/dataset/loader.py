"""Load and validate JSON before any HTTP requests."""

from importlib.resources import files
from pathlib import Path

from .contracts import EvalDataset


def load_dataset(path: Path | None = None) -> EvalDataset:
    source = path if path is not None else files(__package__).joinpath("scenarios.json")
    return EvalDataset.model_validate_json(source.read_text(encoding="utf-8"))
