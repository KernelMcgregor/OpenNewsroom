"""Humanize: a line edit that takes AI tells out of a draft, in the beat's voice, before the
verifier checks it (docs/beat-settings.md; ADR 0049).

Adapts the procedure of blader/humanizer (MIT, Copyright (c) 2025 Siqi Chen; see NOTICE): mark
the tells, rewrite, check the rewrite against the draft's claims, return the final version.

It runs only on a draft the tells detector (ADR 0048) flags beyond a light pass, so a clean
draft costs nothing. What it returns is held to the draft in code before anything uses it:
- every quoted span and blockquote line of the draft is still there, exactly, and there is no
  quoted span the draft didn't have (the verifier's own quote module finds them);
- its claims cite only ids the draft's claims cited (the schema);
- it adds no number, and no capitalised name, title or place mid-sentence, that the draft lacks
  (so a quote can't quietly be credited to someone else);
- its length stays close to the draft's.
If any of that fails, the rewrite is thrown away and the draft goes on to the verifier
unchanged. Either way the verifier checks whatever comes out.
"""

import re
from dataclasses import dataclass

from newsroom_agents.models import Model, ModelError, ModelTask, ModelUnavailable, Untrusted
from newsroom_agents.prompts import Prompt
from newsroom_agents.quotes import decode, quote_spans
from newsroom_agents.tells import Tells
from newsroom_agents.writer import Brief, Draft, draft_schema, parse_draft, render_draft, with_style

MAX_GROWTH, MAX_SHRINK, SLACK = 0.3, 0.3, 15  # length change allowed, as a share, plus words


@dataclass(frozen=True)
class Humanized:
    draft: Draft  # the rewrite if it held, else the draft as it was
    used: bool
    reason: str | None  # why the rewrite was thrown away


class Humanizer:
    def __init__(self, model: Model, prompt: Prompt) -> None:
        self._model = model
        self._prompt = prompt

    def humanize(self, brief: Brief, draft: Draft, tells: Tells) -> Humanized:
        cited = list(dict.fromkeys(v for c in draft.claims for v in c.via))
        task = ModelTask(
            name="humanize",
            system=with_style(self._prompt.system, brief.style),
            request=self._prompt.fill(
                beat=brief.beat, story_type=brief.story_type, pass_name=tells.pass_
            ),
            # The draft is model output from scraped material, and the tells are its words.
            data=(
                Untrusted("draft", render_draft(draft)),
                Untrusted("tells", "\n".join(h.text for h in tells.hits)),
            ),
            schema=draft_schema(brief, citable=cited),
        )
        try:
            rewrite = parse_draft(self._model.complete(task).output)
        except ModelUnavailable:  # an outage or a spent budget: the run decides
            raise
        except ModelError as exc:
            return Humanized(draft, False, f"unusable answer: {exc}"[:300])
        problem = guard(draft, rewrite)
        if problem:
            return Humanized(draft, False, problem)
        return Humanized(rewrite, True, None)


def guard(draft: Draft, rewrite: Draft) -> str | None:
    """Why a rewrite can't replace the draft, or None if it holds (module docstring)."""
    before, after = _quoted(draft), _quoted(rewrite)
    whole = decode(draft_copy(rewrite))
    lost = [q for q in before if q not in whole]
    if lost:
        return f"changed or dropped a quote: {lost[0][:80]!r}"
    added = sorted(set(after) - set(before))
    if added:
        return f"added a quote the draft didn't have: {added[0][:80]!r}"
    new = sorted(_names_and_numbers(rewrite) - _names_and_numbers(draft))
    if new:  # a re-attributed quote, a new figure: what the verifier would have to catch
        return f"added a name or number the draft didn't have: {new[0]!r}"
    # The body's length; the schema already caps the headline and dek.
    was, now = len(draft.body.split()), len(rewrite.body.split())
    if now > was * (1 + MAX_GROWTH) + SLACK or now < was * (1 - MAX_SHRINK) - SLACK:
        return f"length moved from {was} to {now} words"
    return None


def draft_copy(draft: Draft) -> str:
    """The draft's words as the detector and the guard read them."""
    return f"{draft.headline}\n{draft.dek}\n{draft.body}"


def _quoted(draft: Draft) -> list[str]:
    """Every quoted span (marks included) and blockquote line in the draft, as written."""
    text = decode(draft_copy(draft))
    return [text[a:b].strip() for a, b in quote_spans(text)]


_NUMBER = re.compile(r"\d[\d,.:/%-]*\d|\d")
_WORD = re.compile(r"[^\W\d_][\w'\u2019-]*")
_SENTENCE_START = re.compile(r"(?:^|[.!?:]\s+|\n\s*[>*-]?\s*)$")


def _names_and_numbers(draft: Draft) -> set[str]:
    """The numbers in a draft, and its capitalised words that don't open a sentence: names,
    titles, places. A rewrite may drop some, never add one (module docstring)."""
    text = decode(draft_copy(draft))
    found = {m.group(0) for m in _NUMBER.finditer(text)}
    for m in _WORD.finditer(text):
        word = m.group(0)
        if word[:1].isupper() and not _SENTENCE_START.search(text[: m.start()]):
            found.add(word)
    return found
