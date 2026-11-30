"""A voice fingerprint: writing samples measured in code, with no model (ADR 0054).

Adapts the voice fingerprint of adelaidasofia/humanizer's voice-indexer.py and its
fingerprint-diff mode (Copyright (c) 2025 Siqi Chen, MIT; see NOTICE).

A custom voice is built from two to five samples of writing the owner likes. The fingerprint
keeps how they're written, not what they say: sentence and paragraph lengths, punctuation
habits, the connectors they lean on, the function words their paragraphs start with, and how
varied the vocabulary is. Humanize anchors a rewrite to it, and the evals score copy against it.

What's adapted: the features and the 0 to 100 diff score's weighting (sentence length,
connectors, punctuation). What isn't: the Spanish-ratio feature (a newsroom beat writes in one
language) and the top content words (they carry the samples' subjects, and their words). The
score's formula is ours: the fork names the weights, not the arithmetic.

Quoted words are a source's, never the writer's: anything inside quotation marks, and
blockquote lines, are left out before anything is measured, in the samples and in scored copy.
"""

import re
import statistics
from collections import Counter
from dataclasses import dataclass

from newsroom_agents.quotes import without_quotes
from newsroom_schema.voice_fingerprint import Punctuation, VoiceFingerprint

MIN_WORDS = 60  # less than this, across the samples, says too little about a voice
MIN_SENTENCES = 3

# Connectors whose rates mark a voice: an adaptation of the fork's English list.
CONNECTORS = (
    "but", "and", "so", "because", "when", "while", "though", "although", "however", "still",
    "yet", "also", "even", "just", "maybe", "anyway", "sometimes", "always", "never", "often",
    "usually", "actually", "honestly", "really", "apparently", "clearly", "obviously",
    "basically", "essentially", "ultimately", "finally", "suddenly", "eventually", "instead",
    "otherwise", "meanwhile", "then", "now", "here", "there", "again", "already", "enough",
    "only", "both", "either", "neither", "whether", "until", "unless", "since", "once", "if",
    "like",
)  # fmt: skip
# Words a paragraph may open with that say how it's written, not what about: a closed list, so a
# name or a subject ("Mayor", "Budget") never reaches the fingerprint.
OPENERS = frozenset((*CONNECTORS, "the", "a", "an", "this", "that", "these", "those", "it",
    "its", "i", "we", "you", "he", "she", "they", "there", "here", "in", "on", "at", "for",
    "with", "after", "before", "as", "what", "who", "why", "how", "one", "some", "most", "many",
    "few", "no", "not", "nobody", "everyone", "nothing", "everything", "first", "last", "next",
    "of", "to", "by", "from", "my", "our", "your", "his", "her", "their"))  # fmt: skip
_TOP = 20  # connectors and openers kept
_SCORED_CONNECTORS = 10  # the fingerprint's most used connectors a score compares
# The diff score's weights: the fork's 30:30:20 for these three, with its Spanish-ratio share
# dropped and the rest rescaled.
_WEIGHTS = {"sentence_length": 3, "connectors": 3, "punctuation": 2}

_WORD = re.compile(r"\b[\w']+\b")
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")
_PARAGRAPH = re.compile(r"\n\s*\n")
# An em dash, two hyphens standing in for one (not a rule), or a spaced en dash used as one.
_DASH = re.compile(r"\u2014|(?<!-)--(?!-)| \u2013 ")


class FingerprintError(ValueError):
    """Samples that say too little about a voice to measure it."""


@dataclass(frozen=True)
class VoiceScore:
    """How close some copy sits to a fingerprint: 0 to 100, and each part from 0 to 1."""

    total: int
    sentence_length: float
    connectors: float
    punctuation: float


@dataclass(frozen=True)
class _Measured:
    sentences: list[int]  # words per sentence
    paragraphs: list[int]  # words per paragraph
    words: list[str]  # casefolded
    openers: list[str]  # each paragraph's first word, casefolded
    text: str  # the prose measured


def build_fingerprint(samples: list[str]) -> VoiceFingerprint:
    """Measure the samples. Raises FingerprintError when they're too short to say much."""
    if not samples:
        raise FingerprintError("a voice needs at least one sample")
    measured = [_measure(s) for s in samples]
    sentences = [n for m in measured for n in m.sentences]
    paragraphs = [n for m in measured for n in m.paragraphs]
    words = [w for m in measured for w in m.words]
    if len(words) < MIN_WORDS or len(sentences) < MIN_SENTENCES:
        raise FingerprintError(
            f"the samples have {len(words)} words in {len(sentences)} sentences, outside quotes;"
            f" a voice needs at least {MIN_WORDS} words in {MIN_SENTENCES} sentences"
        )
    ordered = sorted(sentences)
    rates = _connector_rates(words)
    top = sorted((c for c in CONNECTORS if rates[c] > 0), key=lambda c: (-rates[c], c))[:_TOP]
    openers = Counter(o for m in measured for o in m.openers).most_common(_TOP)
    ttrs = [len(set(m.words[:200])) / len(m.words[:200]) for m in measured if len(m.words) >= 50]
    text = "\n\n".join(m.text for m in measured)
    # Validated as data: its word keys must be on the schema's closed lists (CONNECTORS, OPENERS).
    return VoiceFingerprint.model_validate(
        {
            "version": 1,
            "samples": len(samples),
            "words": len(words),
            "sentence_length": {
                "mean": round(statistics.mean(sentences), 2),
                "std": round(statistics.pstdev(sentences), 2),
                "p25": _percentile(ordered, 25),
                "p50": _percentile(ordered, 50),
                "p75": _percentile(ordered, 75),
            },
            "paragraph_length": {
                "mean": round(statistics.mean(paragraphs), 2),
                "std": round(statistics.pstdev(paragraphs), 2),
            },
            "punctuation": _punctuation(text, len(sentences), len(words)),
            "connectors_per_1000_words": {c: round(rates[c], 2) for c in top},
            "openers": dict(openers),
            "ttr": round(statistics.mean(ttrs), 3) if ttrs else None,
        }
    )


def score(copy: str, fingerprint: VoiceFingerprint) -> VoiceScore:
    """How close the copy sits to the fingerprint, outside its quotes. Copy with no sentences
    scores zero."""
    m = _measure(copy)
    if not m.sentences or not m.words:
        return VoiceScore(0, 0.0, 0.0, 0.0)
    fp = fingerprint
    # Sentence length: the copy's mean against the samples', in their spread; two off is none.
    spread = max(fp.sentence_length.std, 2.0)
    off = abs(statistics.mean(m.sentences) - fp.sentence_length.mean) / spread
    sentence = max(0.0, 1 - off / 2)
    # Connectors: the samples' most used ones, each rate against theirs. One use's worth in
    # this copy added to both sides keeps a short story from scoring low for a connector it had
    # no room for, and still counts it against a long one.
    rates = _connector_rates(m.words)
    one_use = 1000 / len(m.words)
    by_rate = sorted(fp.connectors_per_1000_words.items(), key=lambda kv: (-kv[1], kv[0]))
    scored = by_rate[:_SCORED_CONNECTORS]  # by rate, whatever order a voice.json lists them in
    connectors = (
        statistics.mean(
            (min(rates[c], r) + one_use) / (max(rates[c], r) + one_use) for c, r in scored
        )
        if scored
        else 1.0
    )
    # Punctuation: commas per sentence and dashes per 100 words, each against the samples'.
    p = _punctuation(m.text, len(m.sentences), len(m.words))
    punctuation = statistics.mean(
        (
            _near(p.commas_per_sentence, fp.punctuation.commas_per_sentence, floor=1.0),
            _near(p.dashes_per_100_words, fp.punctuation.dashes_per_100_words, floor=0.5),
        )
    )
    parts = {"sentence_length": sentence, "connectors": connectors, "punctuation": punctuation}
    total = sum(_WEIGHTS[k] * v for k, v in parts.items()) / sum(_WEIGHTS.values())
    return VoiceScore(round(100 * total), round(sentence, 3), round(connectors, 3),
                      round(punctuation, 3))  # fmt: skip


def _measure(copy: str) -> _Measured:
    text = _plain(without_quotes(copy, keep_ends=True))
    sentences: list[int] = []
    paragraphs: list[int] = []
    openers: list[str] = []
    for paragraph in _PARAGRAPH.split(text):
        words = _WORD.findall(paragraph)
        if not words:
            continue
        paragraphs.append(len(words))
        if words[0].casefold() in OPENERS:
            openers.append(words[0].casefold())
        for sentence in _SENTENCE_END.split(paragraph.strip()):
            count = len(_WORD.findall(sentence))
            if count:
                sentences.append(count)
    return _Measured(sentences, paragraphs, [w.casefold() for w in _WORD.findall(text)],
                     openers, text)  # fmt: skip


def _plain(text: str) -> str:
    """Markdown's marks taken out, so only the prose is measured."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # links keep their words
    text = re.sub(r"^\s{0,3}#{1,6}\s.*$", "", text, flags=re.MULTILINE)  # headings, dropped
    text = re.sub(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$", "", text, flags=re.MULTILINE)  # rules
    text = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", text, flags=re.MULTILINE)  # list marks
    return re.sub(r"(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1", r"\2", text)  # bold, italics


def _connector_rates(words: list[str]) -> Counter[str]:
    counts = Counter(w for w in words if w in CONNECTORS)
    return Counter({c: counts[c] / len(words) * 1000 for c in CONNECTORS}) if words else Counter()


def _punctuation(text: str, sentences: int, words: int) -> Punctuation:
    per_100 = 100 / max(words, 1)
    return Punctuation(
        commas_per_sentence=round(text.count(",") / max(sentences, 1), 3),
        colons_per_100_words=round(text.count(":") * per_100, 3),
        semicolons_per_100_words=round(text.count(";") * per_100, 3),
        parentheticals_per_100_words=round(text.count("(") * per_100, 3),
        dashes_per_100_words=round(len(_DASH.findall(text)) * per_100, 3),
        questions_per_100_words=round(text.count("?") * per_100, 3),
    )


def _near(value: float, target: float, floor: float) -> float:
    """1 when equal, falling to 0 as the gap reaches the target (or `floor`, if larger)."""
    return max(0.0, 1 - abs(value - target) / max(target, floor))


def _percentile(ordered: list[int], pct: int) -> int:
    return ordered[min(len(ordered) * pct // 100, len(ordered) - 1)]


def profile(fingerprint: VoiceFingerprint) -> str:
    """The fingerprint as a short profile a rewrite can follow (the fork's voice profile block,
    ADR 0058): rhythm, punctuation habits and the connectors and openers the samples lean on.
    Numbers and function words only, never the samples' text."""
    fp, p = fingerprint, fingerprint.punctuation
    s = fp.sentence_length
    dashes = (f"{p.dashes_per_100_words} per 100 words" if p.dashes_per_100_words
              else "none: add no dashes")  # fmt: skip
    # By use, whatever order a voice.json lists them in (as `score` reads them).
    by_rate = sorted(fp.connectors_per_1000_words.items(), key=lambda kv: (-kv[1], kv[0]))
    by_count = sorted(fp.openers.items(), key=lambda kv: (-kv[1], kv[0]))
    connectors = ", ".join(c for c, _ in by_rate[:8]) or "none in particular"
    openers = ", ".join(o for o, _ in by_count[:5]) or "none in particular"
    return "\n".join((
        f"Measured from {fp.samples} samples, {fp.words} words.",
        f"- Sentence length: about {s.mean:g} words on average (spread {s.std:g}; half at or "
        f"under {s.p50}; three in four at or under {s.p75}). Keep sentences under about "
        f"{round(s.p75 * 1.5)} words.",
        f"- Paragraph length: about {fp.paragraph_length.mean:g} words.",
        f"- Commas: about {p.commas_per_sentence:g} per sentence.",
        f"- Dashes: {dashes}.",
        f"- Semicolons {p.semicolons_per_100_words:g}, colons {p.colons_per_100_words:g}, "
        f"questions {p.questions_per_100_words:g}, per 100 words.",
        f"- Connectors it leans on: {connectors}.",
        f"- Paragraphs often open with: {openers}.",
    ))  # fmt: skip
