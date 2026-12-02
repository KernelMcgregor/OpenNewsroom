"""Regenerate the Pydantic models from the JSON Schemas.

Run from anywhere: uv run python packages/schema/scripts/generate.py [out_dir]
A test fails if the committed models drift from this output.
"""

import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "newsroom_schema"
RUFF_CONFIG = Path(__file__).resolve().parents[3] / "pyproject.toml"
SCHEMAS = {
    "story.schema.json": "story.py",
    "beat.schema.json": "beat.py",
    "sources.schema.json": "sources.py",
    "entities.schema.json": "entities.py",
    "x_posts.schema.json": "x_posts.py",
    "desk_api.schema.json": "desk_api.py",
    "beat_profile.schema.json": "beat_profile.py",
    "voice_fingerprint.schema.json": "voice_fingerprint.py",
    "connection.schema.json": "connection.py",
    "database_schema.schema.json": "database_schema.py",
    "database_samples.schema.json": "database_samples.py",
    "dictionary.schema.json": "dictionary.py",
}


def generate(schema: Path, output: Path) -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "datamodel_code_generator",
            "--input",
            str(schema),
            "--input-file-type",
            "jsonschema",
            "--output",
            str(output),
            "--output-model-type",
            "pydantic_v2.BaseModel",
            "--target-python-version",
            "3.12",
            "--use-annotated",
            "--collapse-root-models",
            "--collapse-constrained-root-models-as-annotated",
            "--field-constraints",
            "--use-standard-collections",
            "--use-union-operator",
            "--use-double-quotes",
            "--use-schema-description",
            "--use-field-description",
            "--enum-field-as-literal",
            "all",
            "--output-datetime-class",
            "AwareDatetime",
            "--disable-timestamp",
            "--no-formatters",
            "--custom-file-header",
            "# Generated from schemas/ by scripts/generate.py. Do not edit.\n# ruff: noqa",
        ],
        check=True,
    )
    # Format with the repo's ruff config so output doesn't depend on where it's written.
    ruff = [sys.executable, "-m", "ruff"]
    subprocess.run(
        [*ruff, "check", "--fix", "--quiet", "--config", str(RUFF_CONFIG), str(output)], check=True
    )
    subprocess.run(
        [*ruff, "format", "--quiet", "--config", str(RUFF_CONFIG), str(output)], check=True
    )


def main(out_dir: Path = PACKAGE) -> None:
    for schema, module in SCHEMAS.items():
        generate(PACKAGE / "schemas" / schema, out_dir / module)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else PACKAGE)
