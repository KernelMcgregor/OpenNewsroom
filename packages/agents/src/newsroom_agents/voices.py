"""Voice presets: ready-made `style.md` sections a beat starts from (docs/beat-settings.md;
ADR 0051). They live in prompts/voices/<slug>/style.md, so they're versioned like prompts: a
hash of the file, and a change needs a voice eval run."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from newsroom_agents.prompts import DEFAULT_ROOT
from newsroom_agents.style import VoiceFields, style_section, voice_fields


@dataclass(frozen=True)
class Voice:
    slug: str
    name: str
    summary: str  # one line: what it sounds like
    style: str  # the whole style.md, as a beat's house style would hold it
    fields: VoiceFields
    example: str  # its first example paragraph, to show on focus
    version: str


def voices_root(root: Path | None = None) -> Path:
    return (root or Path(os.environ.get("NEWSROOM_PROMPTS", DEFAULT_ROOT))) / "voices"


def list_voices(root: Path | None = None) -> list[Voice]:
    """Every preset, in a fixed order: the plainest first."""
    folder = voices_root(root)
    order = ["wire", "analyst", "columnist", "casual-blog", "fan"]
    found = sorted((p.parent.name for p in folder.glob("*/style.md")),
                   key=lambda s: (order.index(s) if s in order else len(order), s))  # fmt: skip
    return [load_voice(slug, root) for slug in found]


def load_voice(slug: str, root: Path | None = None) -> Voice:
    if not slug or "/" in slug or "\\" in slug or slug.startswith("."):
        raise FileNotFoundError(f"no voice {slug!r}")
    path = voices_root(root) / slug / "style.md"
    if not path.is_file():
        raise FileNotFoundError(f"no voice {slug!r}")
    text = path.read_text("utf-8")
    lines = [line.strip() for line in text.splitlines()]
    title = next((n for n, line in enumerate(lines) if line.startswith("# ")), None)
    name = lines[title].lstrip("# ").strip() if title is not None else slug
    after_title = lines[title + 1 :] if title is not None else lines
    summary = next((line for line in after_title if line and not line.startswith("#")), "")
    examples = [
        p.strip() for p in style_section(text, "Example articles").split("\n\n") if p.strip()
    ]
    return Voice(slug, name, summary, text.strip(), voice_fields(text),
                 examples[0] if examples else "",
                 hashlib.sha256(text.encode()).hexdigest()[:12])  # fmt: skip
