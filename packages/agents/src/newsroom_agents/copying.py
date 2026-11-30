"""The copy guard (docs/beat-settings.md, ADR 0055): no run of COPIED_WORDS words from a voice's
example articles reaches a story.

A voice's examples teach how a beat sounds (made-up paragraphs for a preset, the owner's own
samples for a custom voice); they're style guidance, never a source, and pasted samples may be
someone else's writing. The writer reads them as instructions, so the check is in code, after
the writing: words in a row are compared, casefolded, with punctuation and markup ignored, so
a disguised copy is still a copy. A run the story's cited evidence also has is the evidence's,
and allowed: the story may report what a source said, in the source's words.
"""

import re
import unicodedata

from newsroom_agents.quotes import decode

COPIED_WORDS = 6  # as the beat probe's guard on example stories (ADR 0036)

_APOSTROPHES = "'\u2018\u2019\u02bc\u2032"  # straight, curly and look-alike apostrophes
_INVISIBLE = "\u00ad\u200b\u200c\u200d\u2060\ufeff"  # soft hyphen and zero-width marks
_COMBINING = "\u0300-\u036f"  # accents written as a separate mark
# A word: letters and digits (not "_", which is markdown's emphasis), with any apostrophe,
# invisible or combining mark inside it kept as part of it, then normalised.
_WORD = re.compile(rf"(?:[^\W_]|[{_APOSTROPHES}{_INVISIBLE}{_COMBINING}])+")
# Markdown: an image is blanked whole (its alt text is checked on its own); a link's brackets
# and target are, so its text reads in line with the words around it. A target may hold a
# title and one level of parentheses: [text](https://x.org/a_(b) "title").
_TARGET = r"\((?:[^()]|\([^()]*\))*\)"
_IMAGE = re.compile(rf"!\[([^\]]*)\]{_TARGET}")
_LINK = re.compile(rf"{_IMAGE.pattern}|\[|\]{_TARGET}")
_FOLD = str.maketrans({**{c: "'" for c in _APOSTROPHES}, **{c: None for c in _INVISIBLE}})


def copied(copy: str, examples: str, evidence: list[str] | None = None) -> list[str]:
    """Each stretch of the copy made of runs of COPIED_WORDS words from the examples, as it
    reads (decoded, without link targets or images), in order. Runs any of the `evidence`
    texts also has are left out: each text is read alone, so no run spans two of them."""
    if not examples.strip():
        return []
    plain = _plain(copy)
    words = [(w, m.start(), m.end()) for m in _WORD.finditer(plain) if (w := _norm(m.group()))]
    taken = _runs(examples) - set().union(*(_runs(e) for e in evidence or []))
    marked = [False] * len(words)
    for i in range(len(words) - COPIED_WORDS + 1):
        if tuple(w for w, _, _ in words[i : i + COPIED_WORDS]) in taken:
            marked[i : i + COPIED_WORDS] = [True] * COPIED_WORDS
    stretches: list[str] = []
    i = 0
    while i < len(words):
        if not marked[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(words) and marked[j + 1]:
            j += 1
        stretch = " ".join(plain[words[i][1] : words[j][2]].split())
        stretches.append(re.sub(r" (?=[,.;:!?])", "", stretch))  # where a link's ] was
        i = j + 1
    for alt in _IMAGE.finditer(decode(copy)):  # alt text reaches the page too
        stretches += copied(alt.group(1), examples, evidence)
    return stretches


def _norm(word: str) -> str:
    """One spelling per word: apostrophes made straight, invisible marks dropped, compatibility
    forms (full-width letters) folded, accents dropped, casefolded, and quote marks at its ends
    trimmed."""
    decomposed = unicodedata.normalize("NFKD", word.translate(_FOLD))
    bare = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return bare.casefold().strip("'")


def _plain(text: str) -> str:
    """The decoded text with markdown links' brackets and targets, and images, blanked."""
    return _LINK.sub(lambda m: " " * len(m.group()), decode(text))


def _runs(text: str) -> set[tuple[str, ...]]:
    words = [w for m in _WORD.finditer(_plain(text)) if (w := _norm(m.group()))]
    return {tuple(words[i : i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}
