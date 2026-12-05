"""What needs the owner that isn't a story (docs/memory.md, Needs you): shown on Today beside
the stories waiting for a person. A database connection whose structure changed and that no
one has reviewed, and a correction or follow-up the nightly re-check suggests for a published
story (ADR 0072); and the follow-up leads memory found: new evidence that says other than what
we published, or that answers a question a story left open (ADR 0079). Plain reads of what's
kept; nothing is checked here, and settling a lead is a person's choice.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from newsroom_core.connections import ConnectionProblem, Connections
from newsroom_core.home import Home
from newsroom_memory.leads import Leads
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.questions import OpenQuestions
from newsroom_memory.suggestions import Suggestions

NeedKind = Literal["schema_changed", "suggestion", "lead"]


@dataclass(frozen=True)
class Need:
    kind: NeedKind
    title: str  # "Schema changed: hall"
    detail: str  # "Review 3 changes"
    href: str  # where the owner settles it, on the desk
    at: datetime  # since when it has waited
    connection: str | None = None
    suggestion: int | None = None  # a suggestion's id, to settle it
    lead: int | None = None  # a lead's id, to settle it
    lead_kind: Literal["change", "answer"] | None = None
    evidence: str | None = None  # the evidence a lead rests on
    beat: str | None = None  # a lead's beat, named first on "All beats"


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
    for lead in Leads(home.engine).open(beat):
        href = f"/story?id={quote(lead.story_id)}" if lead.story_id else ""  # nowhere to go
        if lead.kind == "change":
            title, detail = lead.said, f"Now: {lead.now_says}"
        else:
            title, detail = lead.said, f"Answered: {lead.now_says}"
        found.append(Need("lead", title, detail, href, lead.found_at, lead=lead.id,
                          lead_kind=lead.kind, evidence=lead.evidence_id,
                          beat=lead.beat))  # fmt: skip
    return sorted(found, key=lambda n: n.at)


def settle_lead(home: Home, lead_id: int, how: Literal["done", "dismissed"]) -> bool:
    """A person used a lead (done) or dismissed it (ADR 0079). Dismissing an answer reopens the
    question it was said to answer: the model can be wrong about an answer. Whether it was open."""
    leads = Leads(home.engine)
    lead = leads.get(lead_id)
    if lead is None:
        return False
    with home.engine.begin() as conn:  # settled and reopened together, or neither
        if not leads.settle(lead_id, "used" if how == "done" else "dismissed", conn):
            return False
        kind, _, asked = lead.subject.partition(":")
        if (
            how == "dismissed"
            and lead.kind == "answer"
            and kind == "question"
            and asked.isdecimal()
        ):
            OpenQuestions(home.engine).reopen(int(asked), lead.evidence_id, conn)
    return True
