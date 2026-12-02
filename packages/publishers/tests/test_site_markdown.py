"""site_markdown: renders an approved story to a static-site markdown file; never touches the
story file, never renders anything that isn't approved."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from newsroom_publishers.site_markdown import PublishError, SiteMarkdown
from newsroom_schema import Story

EXAMPLE = Path(__file__).parents[2] / "schema" / "examples" / "transit-budget-vote-delayed.md"


def story(**changes: Any) -> tuple[Story, str]:
    _, front, body = EXAMPLE.read_text().split("---\n", 2)
    data = yaml.safe_load(front) | {
        "review": {"outcome": "pass", "problems": [], "needs_human": ["v1"]}
    }
    return Story.model_validate(data | changes), body


def test_render_is_deterministic_and_public(tmp_path: Path) -> None:
    approved, body = story(status="approved")
    page = SiteMarkdown(tmp_path).render(approved, body)
    assert page == SiteMarkdown(tmp_path).render(approved, body)
    assert page.path == "2026/11/24/council-delays-transit-budget-vote-to-march-12.md"
    front, rest = page.text.removeprefix("---\n").split("---\n", 1)
    meta = yaml.safe_load(front)
    assert list(meta) == ["id", "title", "dek", "date", "type", "thread", "entities", "related",
                          "sources", "claims"]  # fmt: skip
    assert meta["title"] == approved.headline and meta["date"] == "2026-11-24T14:05:00Z"
    assert "review" not in meta and "status" not in meta and "channels" not in meta
    assert rest == body


@pytest.mark.parametrize("status", ["draft", "queued", "rejected"])
def test_only_approved_stories_render(tmp_path: Path, status: str) -> None:
    unapproved, body = story(status=status)
    with pytest.raises(PublishError, match="approved"):
        SiteMarkdown(tmp_path).render(unapproved, body)


def test_publish_writes_the_page_and_reports_where(tmp_path: Path) -> None:
    approved, body = story(status="approved")
    publisher = SiteMarkdown(tmp_path / "site", base_url="https://news.example.com/")
    page = publisher.render(approved, body)
    result = publisher.publish(page)
    written = tmp_path / "site" / page.path
    assert written.read_text() == page.text
    assert result.remote_id == page.path
    assert result.url == (
        "https://news.example.com/2026/11/24/council-delays-transit-budget-vote-to-march-12/"
    )
    assert SiteMarkdown(tmp_path / "s2").publish(page).url is None  # no base URL: no link
    assert written.stat().st_mode & 0o777 == 0o644


def test_publish_refuses_paths_outside_the_site(tmp_path: Path) -> None:
    from newsroom_publishers.site_markdown import SitePage

    with pytest.raises(PublishError, match="outside"):
        SiteMarkdown(tmp_path / "site").publish(SitePage("../../evil.md", "x"))


def test_a_different_story_with_the_same_slug_is_not_overwritten(tmp_path: Path) -> None:
    first, body = story(status="approved")
    second, _ = story(status="approved", id="st_01JE0000000000000000000000")
    publisher = SiteMarkdown(tmp_path / "site")
    a = publisher.publish(publisher.render(first, body))
    b = publisher.publish(publisher.render(second, body))
    assert a.remote_id != b.remote_id and b.remote_id.endswith("-2.md")
    assert first.id in (tmp_path / "site" / a.remote_id).read_text()
    again = publisher.publish(publisher.render(first, body))  # the same story: updated in place
    assert again.remote_id == a.remote_id


def test_the_page_folder_is_the_utc_date(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone

    approved, body = story(status="approved")
    late = approved.model_copy(
        update={"created": datetime(2026, 11, 24, 23, 30, tzinfo=timezone(timedelta(hours=-5)))}
    )
    assert SiteMarkdown(tmp_path).render(late, body).path.startswith("2026/11/25/")


def test_a_storys_database_queries_are_never_published(tmp_path: Path) -> None:
    """What ran (its SQL, its parameters) stays in the owner's own record (ADR 0071)."""
    query = {"id": "q_0123456789abcdef", "connection": "hall", "params": ["dev@private.example"],
             "sql": "SELECT name FROM members WHERE email = ?", "rows_hash": "h",
             "structure": "f", "ran": "2026-11-24T14:00:00Z",
             "reads": ["members.email"]}  # fmt: skip
    approved, body = story(status="approved", queries=[query])
    page = SiteMarkdown(tmp_path).render(approved, body)
    assert "queries" not in yaml.safe_load(page.text.removeprefix("---\n").split("---\n", 1)[0])
    assert "SELECT" not in page.text and "private.example" not in page.text
