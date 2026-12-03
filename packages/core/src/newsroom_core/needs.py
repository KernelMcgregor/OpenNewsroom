"""What needs the owner that isn't a story (docs/memory.md, Needs you): shown on Today beside
the stories waiting for a person. Today: a database connection whose structure changed and
that no one has reviewed (ADR 0072). Plain reads of what's kept; nothing is checked here.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home

NeedKind = Literal["schema_changed"]


@dataclass(frozen=True)
class Need:
    kind: NeedKind
    title: str  # "Schema changed: hall"
    detail: str  # "Review 3 changes"
    href: str  # where the owner settles it, on the desk
    at: datetime  # since when it has waited
    connection: str | None = None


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
    return sorted(found, key=lambda n: n.at)
