"""Quotes in story copy, and the exact-match rule (CLAUDE.md hard rules; spec: Verification;
ADR 0008).

A quote passes only if its words appear, in order and unchanged, inside a single stored evidence
item, starting and ending on word boundaries. Allowed differences, none of which change a word:
- whitespace (spaces, line breaks);
- typographic quote marks and apostrophes (curly double and single quotes count as straight);
- one trailing comma or full stop inside the closing mark (US style: "Not yet," she said).
Everything else fails: paraphrase, changed case, elision ("..."), and stitching two sources.

It fails closed: text is decoded (HTML entities) and NFKC-normalised first, raw HTML is refused,
markdown blockquotes are checked as quotes, and invisible or control characters (zero-width
spaces, soft hyphens, direction overrides) are refused anywhere, since they make what a reader
sees differ from what was checked. Outside a matched, checked quote only an allowlist passes:
letters of the copy's main script, digits, spaces, dashes, currency signs, a short list of maths
signs and ordinary punctuation. Any other character, including letters from another script that
can look like quote marks, is a problem in itself, so an unforeseen look-alike fails.
A mark between two letters counts as an apostrophe only before a
lower-case contraction (it's, we'll) or after a single capital (O'Brien).
"""

import html
import re
import unicodedata
from collections import Counter

LDQ, RDQ, LOW_DQ, LSQ, RSQ = chr(0x201C), chr(0x201D), chr(0x201E), chr(0x2018), chr(0x2019)
LAQ, RAQ = chr(0x00AB), chr(0x00BB)  # guillemets

# A quote may run over a single line break, never a blank line (a new paragraph).
_INSIDE = r"(?:(?!\n\s*\n)[^{close}])+?"
_QUOTES = re.compile(
    "|".join(
        [
            rf'"(?P<d>{_INSIDE.format(close=chr(34))})"',
            rf"{LOW_DQ}(?P<de>{_INSIDE.format(close=LDQ)}){LDQ}",  # German: low ... high
            rf"{LDQ}(?P<c>{_INSIDE.format(close=RDQ)}){RDQ}",
            rf"{LAQ}(?P<fr>{_INSIDE.format(close=RAQ)}){RAQ}",  # French
            rf"{RAQ}(?P<de2>{_INSIDE.format(close=LAQ)}){LAQ}",  # German guillemets
            # Single quotes only at word boundaries, so apostrophes (It's, We're) never count.
            rf"(?<![\w'{RSQ}]){LSQ}(?P<cs>(?:(?!\n\s*\n).)+?){RSQ}(?!\w)",
            rf"(?<![\w'{RSQ}])'(?P<s>(?:(?!\n\s*\n).)+?)'(?!\w)",
        ]
    ),
    re.DOTALL,
)
_BLOCKQUOTE = re.compile(r"^[ \t]*>[ \t]?(.*)$", re.MULTILINE)
_CONTRACTION = re.compile(r"(?:s|re|ll|ve|t|d|m)(?![^\W\d_])")  # lower case only
# Punctuation allowed outside a quote (\\ * _ # [ ] are for markdown). Currency (Sc) and dashes
# (Pd) are allowed by category; quote marks are handled separately.
_MATHS = frozenset("+-=<>|~\u00d7\u00f7\u00b1\u2264\u2265\u2248\u2260\u00ac\u2044")
_PLAIN = frozenset(".,;:!?()[]{}&#%@*/\\_\u2026\u00b7\u2022\u00a7\u00b6\u00a1\u00bf\u00b0\u2030")
# Letters that look like quote marks (Unicode TR39 confusables for ' " `).
_LETTER_LOOKALIKES = frozenset(
    "\ua78b\ua78c\u02bb\u02bc\u02bd\u02c8\u02ca\u02cb\u05f3\u05f4\u01c0\u01c1\u01c2\u01c3"
)
# Characters NFKC would change that still display as themselves: no-break space, ellipsis.
_DISPLAY_SAFE = frozenset("\u00a0\u2026")
_STAND_INS = re.compile(r"<<|>>|,,")
_HTML_TAG = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")
_TYPOGRAPHIC = str.maketrans(
    {LDQ: '"', RDQ: '"', LOW_DQ: '"', LAQ: '"', RAQ: '"', LSQ: "'", RSQ: "'"}
)


def decode(text: str) -> str:
    """HTML entities decoded and NFKC-normalised, so look-alike marks become standard ones.
    An acute accent used as a quote mark becomes an apostrophe first (NFKC would split it)."""
    return unicodedata.normalize("NFKC", html.unescape(text).replace(chr(0xB4), "'"))


def quote_spans(text: str) -> list[tuple[int, int]]:
    """Where a source's words are in some decoded text (after `decode`): every quoted span,
    marks included, and every blockquote line, as (start, end) offsets. By position, so the
    same words outside the quote are never mistaken for it."""
    spans = [m.span() for m in _QUOTES.finditer(text)]
    spans += [m.span() for m in _BLOCKQUOTE.finditer(text)]
    return sorted(spans)


def without_quotes(copy: str, keep_ends: bool = False) -> str:
    """The decoded copy with every quoted span and blockquote line blanked out, by position, so
    a source's own words are never counted as the writer's, and the writer's are. With
    `keep_ends`, a quote that ends its sentence ("...a disaster.") leaves that end behind, so
    the sentence around it still reads as one."""
    text = decode(copy)
    chars = list(text)
    for start, end in quote_spans(text):
        ending = _QUOTE_ENDING.search(text, start, end) if keep_ends else None
        chars[start:end] = " " * (end - start)
        if ending is not None:
            chars[end - 1] = ending.group(1)
    return "".join(chars)


_QUOTE_ENDING = re.compile(r"([.!?])\W*$")  # a quoted span's own sentence end


def extract_quotes(text: str) -> list[str]:
    """Every quoted span, in order, exactly as written (after `decode`)."""
    return [_group(m) for m in _QUOTES.finditer(decode(text))]


def quote_problems(copy: str, sources: list[str]) -> list[str]:
    """Everything wrong with the quotes in some copy, checked against the evidence texts."""
    problems = _display_problems(copy)
    text = decode(copy)
    main = _main_script(text)
    if _HTML_TAG.search(text):
        problems.append("raw HTML isn't allowed in story copy")
    for m in _BLOCKQUOTE.finditer(text):
        line = m.group(1).strip()
        if line and not quote_in(line, sources):
            problems.append(f'blockquote "{line}" is not in the story\'s evidence')
    spans = []
    for m in _QUOTES.finditer(text):
        spans.append(m.span())
        quote = _group(m)
        if not quote_in(quote, sources):
            problems.append(f'quote "{quote}" is not in the story\'s evidence')
    inside = set().union(*(range(start, end) for start, end in spans)) if spans else set()
    for m in _STAND_INS.finditer(text):
        if m.start() not in inside:
            problems.append(f"{m[0]!r} used as a quotation mark near {_context(text, m.start())!r}")
    for i, ch in enumerate(text):
        if i in inside or not _is_stray(text, i, ch, main):
            continue
        problems.append(f"unsupported character {ch!r} near {_context(text, i)!r}")
    return problems


def _display_problems(copy: str) -> list[str]:
    """The checked text must be the displayed text: no entities, invisible or control
    characters, odd spaces, or characters that normalise to something else."""
    problems = []
    if html.unescape(copy) != copy:  # every form decode() would change, with or without ";"
        problems.append("HTML entities aren't allowed in story copy: write the character itself")
    for i, ch in enumerate(copy):
        category = unicodedata.category(ch)
        if category[0] == "C" and ch not in "\n\t\r":
            reason = "invisible or control character"
        elif category in ("Zs", "Zl", "Zp") and ch not in " \u00a0":
            reason = "unusual space"
        elif ch not in _DISPLAY_SAFE and unicodedata.normalize("NFKC", ch) != ch:
            reason = "character that displays differently from what's checked"
        else:
            continue
        problems.append(f"{reason} U+{ord(ch):04X} near {_context(copy, i)!r}")
    return problems


def _context(text: str, i: int) -> str:
    return " ".join(text[max(0, i - 20) : i + 20].split())


_SCRIPT_FAMILIES = {"HIRAGANA": "CJK", "KATAKANA": "CJK", "IDEOGRAPHIC": "CJK"}


def _script(ch: str) -> str:
    """A letter's script, from its Unicode name (LATIN, GREEK, CJK...): no extra dependency."""
    word = unicodedata.name(ch, "?").split()[0]
    return _SCRIPT_FAMILIES.get(word, word)


def _main_script(text: str) -> str | None:
    scripts = Counter(
        _script(c) for c in text if unicodedata.category(c) in ("Lu", "Ll", "Lt", "Lo")
    )
    return scripts.most_common(1)[0][0] if scripts else None


def _is_quote_mark(ch: str, main: str | None) -> bool:
    """Anything outside the allowlist: see the module docstring."""
    if ch in _LETTER_LOOKALIKES:
        return True
    category = unicodedata.category(ch)
    if category[0] == "L":
        return category == "Lm" or _script(ch) != main  # modifier letters; other scripts
    if category[0] in "NZC" or category in ("Sc", "Pd"):
        return False  # control characters are refused separately
    if category == "Sm":
        return ch not in _MATHS
    if category == "Po" and _script(ch) == main:
        return False  # the main script's own punctuation, e.g. the Devanagari danda
    return ch not in _PLAIN


def _is_stray(text: str, i: int, ch: str, main: str | None) -> bool:
    """A character outside any matched quote that isn't allowed there (or a real apostrophe)."""
    if unicodedata.category(ch)[0] == "M":  # combining mark: fine on a main-script letter
        j = i - 1
        while j >= 0 and unicodedata.category(text[j])[0] == "M":
            j -= 1
        base = text[j] if j >= 0 else ""
        return not (base and unicodedata.category(base)[0] == "L" and _script(base) == main)
    if not _is_quote_mark(ch, main):
        return False
    if ch not in ("'", RSQ):
        return True
    before = text[i - 1] if i > 0 else " "
    after = text[i + 1] if i + 1 < len(text) else " "
    if before.isalpha() and after.isalpha():
        word_start = i - 1
        while word_start > 0 and text[word_start - 1].isalpha():
            word_start -= 1
        single_capital = i - word_start == 1 and before.isupper()  # O'Brien, D'Angelo
        return not (_CONTRACTION.match(text, i + 1) or single_capital)
    return not (before in "sS" and not after.isalnum())  # plural possessive: councils' vote


def normalize(text: str) -> str:
    return " ".join(decode(text).translate(_TYPOGRAPHIC).split())


def quote_in(quote: str, sources: list[str]) -> bool:
    """True if the quote appears exactly in one source, on word boundaries (module docstring)."""
    words = normalize(quote)
    if words[-1:] in (",", "."):
        words = words[:-1]
    if not any(c.isalnum() for c in words):
        return False
    pattern = re.compile(rf"(?<!\w){re.escape(words)}(?!\w)")
    return any(pattern.search(normalize(source)) for source in sources)


def _group(match: re.Match[str]) -> str:
    return next(g for g in match.groups() if g is not None)
