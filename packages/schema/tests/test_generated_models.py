"""The committed models match what the generator produces from the schemas."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "generate.py"
PACKAGE = Path(__file__).parents[1] / "src" / "newsroom_schema"


def test_models_are_up_to_date(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("generate", SCRIPT)
    assert spec and spec.loader
    generate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generate)
    generate.main(tmp_path)
    for schema in generate.SCHEMAS.values():
        assert (tmp_path / schema).read_text() == (PACKAGE / schema).read_text(), (
            f"{schema} is stale: run uv run python packages/schema/scripts/generate.py"
        )
