# Generated from schemas/ by scripts/generate.py. Do not edit.
# ruff: noqa

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import TypeAliasType


class SentenceLength(BaseModel):
    """
    Words per sentence
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    mean: Annotated[float, Field(ge=0.0)]
    std: Annotated[float, Field(ge=0.0)]
    p25: Annotated[int, Field(ge=0)]
    p50: Annotated[int, Field(ge=0)]
    p75: Annotated[int, Field(ge=0)]


class ParagraphLength(BaseModel):
    """
    Words per paragraph
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    mean: Annotated[float, Field(ge=0.0)]
    std: Annotated[float, Field(ge=0.0)]


class Punctuation(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
    )
    commas_per_sentence: Annotated[float, Field(ge=0.0)]
    colons_per_100_words: Annotated[float, Field(ge=0.0)]
    semicolons_per_100_words: Annotated[float, Field(ge=0.0)]
    parentheticals_per_100_words: Annotated[float, Field(ge=0.0)]
    dashes_per_100_words: Annotated[float, Field(ge=0.0)]
    """
    Em dashes, a double hyphen standing in for one, and spaced en dashes
    """
    questions_per_100_words: Annotated[float, Field(ge=0.0)]


ConnectorsPer1000WordsAdditionalProperty = TypeAliasType(
    "ConnectorsPer1000WordsAdditionalProperty", Annotated[float, Field(ge=0.0)]
)


OpenersAdditionalProperty = TypeAliasType("OpenersAdditionalProperty", Annotated[int, Field(ge=1)])


class VoiceFingerprint(BaseModel):
    """
    A beat's voice fingerprint (docs/beat-settings.md, ADR 0054): statistics of the writing samples its custom voice was built from, measured in code. A pack's voice.json; the beat's row keeps it. It holds no sample text: rates and counts only, plus the samples' most common connectors and paragraph-opening words.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    version: Literal[1]
    samples: Annotated[int, Field(ge=1)]
    """
    How many samples it was built from
    """
    words: Annotated[int, Field(ge=1)]
    """
    Words in the samples, quotes left out
    """
    sentence_length: SentenceLength
    """
    Words per sentence
    """
    paragraph_length: ParagraphLength
    """
    Words per paragraph
    """
    punctuation: Punctuation
    connectors_per_1000_words: Annotated[
        dict[
            Literal[
                "but",
                "and",
                "so",
                "because",
                "when",
                "while",
                "though",
                "although",
                "however",
                "still",
                "yet",
                "also",
                "even",
                "just",
                "maybe",
                "anyway",
                "sometimes",
                "always",
                "never",
                "often",
                "usually",
                "actually",
                "honestly",
                "really",
                "apparently",
                "clearly",
                "obviously",
                "basically",
                "essentially",
                "ultimately",
                "finally",
                "suddenly",
                "eventually",
                "instead",
                "otherwise",
                "meanwhile",
                "then",
                "now",
                "here",
                "there",
                "again",
                "already",
                "enough",
                "only",
                "both",
                "either",
                "neither",
                "whether",
                "until",
                "unless",
                "since",
                "once",
                "if",
                "like",
            ],
            ConnectorsPer1000WordsAdditionalProperty,
        ],
        Field(max_length=20),
    ]
    """
    The samples' most used connectors (and, but, so, still...), at most 20, by rate: only words from newsroom_agents.fingerprint.CONNECTORS
    """
    openers: Annotated[
        dict[
            Literal[
                "a",
                "actually",
                "after",
                "again",
                "already",
                "also",
                "although",
                "always",
                "an",
                "and",
                "anyway",
                "apparently",
                "as",
                "at",
                "basically",
                "because",
                "before",
                "both",
                "but",
                "by",
                "clearly",
                "either",
                "enough",
                "essentially",
                "even",
                "eventually",
                "everyone",
                "everything",
                "few",
                "finally",
                "first",
                "for",
                "from",
                "he",
                "her",
                "here",
                "his",
                "honestly",
                "how",
                "however",
                "i",
                "if",
                "in",
                "instead",
                "it",
                "its",
                "just",
                "last",
                "like",
                "many",
                "maybe",
                "meanwhile",
                "most",
                "my",
                "neither",
                "never",
                "next",
                "no",
                "nobody",
                "not",
                "nothing",
                "now",
                "obviously",
                "of",
                "often",
                "on",
                "once",
                "one",
                "only",
                "otherwise",
                "our",
                "really",
                "she",
                "since",
                "so",
                "some",
                "sometimes",
                "still",
                "suddenly",
                "that",
                "the",
                "their",
                "then",
                "there",
                "these",
                "they",
                "this",
                "those",
                "though",
                "to",
                "ultimately",
                "unless",
                "until",
                "usually",
                "we",
                "what",
                "when",
                "whether",
                "while",
                "who",
                "why",
                "with",
                "yet",
                "you",
                "your",
            ],
            OpenersAdditionalProperty,
        ],
        Field(max_length=20),
    ]
    """
    The words the samples' paragraphs most often start with, at most 20, by count: only function words and connectors from newsroom_agents.fingerprint.OPENERS, never a name or subject
    """
    ttr: Annotated[float | None, Field(ge=0.0, le=1.0)]
    """
    Type-token ratio over each sample's first 200 words, averaged; null when no sample has 50
    """
