"""Entity resolution from a beat pack's entities.yaml (spec: Newsroom memory, step 1).

"the mayor", "Mayor Alvarez" and "@MayorAlvarez" all resolve to person/maria-alvarez, so
dedupe and memory key on one id. Names, aliases and X handles are all ways to name an entity.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from newsroom_schema.entities import Entity

_EDGE_PUNCTUATION = " \t\n.,;:!?\"'()[]{}"


def normalize(name: str) -> str:
    """Fold a name for lookup: NFKC, case, whitespace, edge punctuation, a leading 'the'."""
    text = unicodedata.normalize("NFKC", name).replace("\u2019", "'").casefold()
    text = " ".join(text.split()).strip(_EDGE_PUNCTUATION)
    return text.removeprefix("the ").strip()


def _surface_forms(entity: Entity) -> list[str]:
    return [entity.name, *(entity.aliases or []), *(entity.x_handles or [])]


def _case_sensitive(form: str) -> bool:
    """Short or all-caps forms ("US", "Heat") match exactly, or they'd hit ordinary words."""
    return len(form) <= 4 or not any(c.islower() for c in form)


def collisions(entities: Iterable[Entity]) -> list[str]:
    """Names that point at more than one entity, or at nothing usable; one message each."""
    owners: dict[str, set[str]] = defaultdict(set)
    blank: list[str] = []
    for entity in entities:
        for form in _surface_forms(entity):
            key = normalize(form)
            if any(c.isalnum() for c in key):
                owners[key].add(entity.id)
            else:
                blank.append(f"{form!r} on {entity.id} has no letters or digits to match on")
    return blank + [
        f"'{key}' names both {' and '.join(sorted(ids))}"
        for key, ids in sorted(owners.items())
        if len(ids) > 1
    ]


@dataclass(frozen=True)
class Mention:
    entity_id: str
    start: int
    end: int
    text: str


class EntityIndex:
    def __init__(self, entities: Iterable[Entity]) -> None:
        entities = list(entities)
        if problems := collisions(entities):
            raise ValueError("; ".join(problems))
        self._ids: dict[str, str] = {}
        self._forms: dict[str, list[str]] = {}
        owner: dict[str, str] = {}
        for entity in entities:
            self._forms[entity.id] = _surface_forms(entity)
            for form in _surface_forms(entity):
                self._ids[normalize(form)] = entity.id
                owner[form] = entity.id
        # One named group per form, longest first so "City Council" beats "council" at the
        # same position. A match maps back through its group, never by re-normalizing the
        # matched text (regex case-folding and casefold() disagree on letters like U+0130).
        forms = sorted(owner, key=lambda f: (-len(f), f))
        self._group_ids = {f"f{i}": owner[form] for i, form in enumerate(forms)}
        groups = []
        for i, form in enumerate(forms):
            phrase = r"\s+".join(map(re.escape, form.split()))
            if _case_sensitive(form):
                phrase = f"(?-i:{phrase})"
            groups.append(f"(?P<f{i}>{phrase})")
        self._pattern = (
            re.compile(rf"(?<![\w@])(?:{'|'.join(groups)})(?!\w)", re.IGNORECASE)
            if groups
            else None
        )

    def forms(self, entity_id: str) -> list[str]:
        """Every name an entity goes by: its name, aliases and handles ([] if unknown)."""
        return list(self._forms.get(entity_id, []))

    def resolve(self, name: str) -> str | None:
        """The entity id a name refers to, or None."""
        return self._ids.get(normalize(name)) if name.strip() else None

    def find_mentions(self, text: str) -> list[Mention]:
        """Every entity named in a passage, left to right, without overlaps."""
        if self._pattern is None:
            return []
        return [
            Mention(self._group_ids[str(m.lastgroup)], m.start(), m.end(), m.group())
            for m in self._pattern.finditer(text)
        ]
