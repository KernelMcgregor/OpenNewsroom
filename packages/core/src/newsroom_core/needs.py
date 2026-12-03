"""What needs the owner that isn't a story (docs/memory.md, Needs you): shown on Today beside
the stories waiting for a person. A database connection whose structure changed and that no
one has reviewed, and a correction or follow-up the nightly re-check suggests for a published
story (ADR 0072). Plain reads of what's kept; nothing is checked here.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.suggestions import Suggestions

NeedKind = Literal["schema_changed", "suggestion"]


@dataclass(frozen=True)
class Need:
    kind: NeedKind
    title: str  # "Schema changed: hall"
    detail: str  # "Review 3 changes"
    href: str  # where the owner settles it, on the desk
    at: datetime  # since when it has waited
    connection: str | None = None
    suggestion: int | None = None  # a suggestion's id, to settle it


def needs(home: Home, beat: str | None = None) -> list[Need]:
    """Each thing waiting for the owner, oldest first; with a beat, only what concerns it (a
    connection it uses)."""
    connections = Connections(home)
    names = connections.names()
    if beat is not None:
        used = {access.connection for access in connections.access(beat)}
        names = [n for n in names if n in used]
    found = []
    for name in names:
        try:
            open_changes = connections.changes(name, open_only=True)
        except ConnectionProblem:
            continue  # removed while listing: nothing of it waits any more
        if not open_changes:
            continue
        count = sum(len(Connections.described(c)) for c in open_changes)
        found.append(Need(
            "schema_changed", f"Schema changed: {name}",
            f"Review {count} change{'s' if count != 1 else ''}",
            f"/settings/connection?name={quote(name)}", open_changes[-1].found, name))  # fmt: skip
    ledger = StoryLedger(home.engine)
    for waiting in Suggestions(home.engine).open():
        story = ledger.get(waiting.story_id)
        # A story deleted since has nothing left to correct: its suggestion isn't shown
        if story is None or (beat is not None and story.frontmatter.beat != beat):
            continue
        what = "Correction" if waiting.kind == "correction" else "Follow-up"
        found.append(Need(
            "suggestion", f"{what} suggested: {story.frontmatter.headline}", waiting.detail,
            f"/story?id={quote(waiting.story_id)}#suggested", waiting.found, waiting.connection,
            waiting.id))  # fmt: skip
    return sorted(found, key=lambda n: n.at)
