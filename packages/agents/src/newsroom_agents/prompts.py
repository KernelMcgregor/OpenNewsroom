"""Prompts live in prompts/<name>/ as system.md (instructions) and request.md (a template filled
with our own values: never scraped text, which goes in untrusted data blocks). A prompt's
version is a hash of both files, so eval results and stories can name exactly which one ran.
Change a prompt only with an eval run attached (the edit-prompt skill)."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from string import Template

# This file is packages/agents/src/newsroom_agents/prompts.py; prompts/ is at the repo root.
DEFAULT_ROOT = Path(__file__).resolve().parents[4] / "prompts"


@dataclass(frozen=True)
class Prompt:
    name: str
    system: str
    request: Template
    version: str

    def fill(self, **values: str) -> str:
        """The request with its $placeholders filled. A missing value raises KeyError."""
        return self.request.substitute(values).strip()


def load_prompt(name: str, root: Path | None = None) -> Prompt:
    folder = (root or Path(os.environ.get("NEWSROOM_PROMPTS", DEFAULT_ROOT))) / name
    system_file, request_file = folder / "system.md", folder / "request.md"
    if not system_file.is_file() or not request_file.is_file():
        raise FileNotFoundError(f"no prompt {name!r} (expected {folder}/system.md and request.md)")
    system, request = system_file.read_text("utf-8"), request_file.read_text("utf-8")
    version = hashlib.sha256(f"{system}\0{request}".encode()).hexdigest()[:12]
    return Prompt(name, system.strip(), Template(request), version)
