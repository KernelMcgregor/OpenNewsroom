"""site_markdown: writes an approved story as a markdown page for a static site (Astro, Next,
Hugo). The story's row stays the source of truth (ADR 0033); this renders from it and never
changes it.

render is pure and deterministic and refuses anything not approved; publish writes the page
atomically inside the site folder and reports where it went. Internal fields (status, the
verifier's review, channel state) stay out of the public page.
"""

import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any

import yaml

from newsroom_schema import Story


class PublishError(ValueError):
    pass


@dataclass(frozen=True)
class SitePage:
    path: str  # relative to the site folder: YYYY/MM/DD/<slug>.md
    text: str
    story_id: str = ""


@dataclass(frozen=True)
class Published:
    remote_id: str
    url: str | None  # absolute, when the site's base URL is known


def public_fields(story: Story) -> dict[str, Any]:
    """What a reader may see of a story: never its status, review or channel state."""
    data = story.model_dump(mode="json", exclude_none=True)
    public = {
        "id": data["id"],
        "title": data["headline"],
        "dek": data.get("dek"),
        "date": data["created"],
        "type": data["type"],
        "thread": data.get("thread"),
        "entities": data["entities"],
        "related": data.get("related"),
        "sources": data["sources"],
        "claims": data["claims"],  # for a "How we verified this" box
        "ai_disclosure": data["ai_disclosure"],
    }
    return {k: v for k, v in public.items() if v is not None}


class SiteMarkdown:
    name = "site_markdown"

    def __init__(self, site_dir: Path, base_url: str | None = None) -> None:
        if base_url is not None and not base_url.startswith(("https://", "http://")):
            raise PublishError("the site's base URL must start with http:// or https://")
        self._site = site_dir
        self._base = base_url.rstrip("/") if base_url else None

    def render(self, story: Story, body: str) -> SitePage:
        if story.status != "approved":
            raise PublishError(f"{story.id} is {story.status}; only approved stories publish")
        public = public_fields(story)
        front = yaml.safe_dump(public, sort_keys=False, allow_unicode=True, width=1_000_000)
        day = story.created.astimezone(UTC).strftime("%Y/%m/%d")  # the UTC date, like the stories
        path = f"{day}/{_slug(story.headline)}.md"
        return SitePage(path, f"---\n{front}---\n{body}", story.id)

    def publish(self, page: SitePage) -> Published:
        """Write a page from `render` (which is where the approved-only gate lives). Another
        story's page at the same path is never overwritten: the new one gets a -2, -3... suffix;
        the same story's page is updated in place."""
        target = (self._site / page.path).resolve()
        if not target.is_relative_to(self._site.resolve()):
            raise PublishError(f"{page.path} is outside the site folder")
        stem, n = target.with_suffix(""), 2
        while target.exists() and _page_id(target) != page.story_id:
            target, n = stem.with_name(f"{stem.name}-{n}.md"), n + 1
        page = SitePage(
            target.relative_to(self._site.resolve()).as_posix(), page.text, page.story_id
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".page.", suffix=".tmp")
        try:
            os.chmod(tmp, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(page.text)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        url = f"{self._base}/{page.path.removesuffix('.md')}/" if self._base else None
        return Published(remote_id=page.path, url=url)


def _page_id(path: Path) -> str | None:
    """The story id in a published page's frontmatter, if it has one."""
    try:
        head = path.read_text(encoding="utf-8").split("---\n", 2)[1]
        found = yaml.safe_load(head)
    except (OSError, IndexError, yaml.YAMLError):
        return None
    return found.get("id") if isinstance(found, dict) else None


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_text.lower().replace("'", ""))
    return "-".join(words)[:80].rstrip("-") or "story"
