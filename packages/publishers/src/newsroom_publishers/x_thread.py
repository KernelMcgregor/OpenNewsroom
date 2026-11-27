"""x_thread: an approved story as a thread on X (spec: Output format and publishers; ADR 0019).

render is pure and deterministic and refuses anything not approved. The thread is the story
file's own words: a hook (the headline, and the dek if it fits), then the body in at most five
posts, then a last post with the AI disclosure and the link to the story on the site. The body
is cut only between paragraphs, or between sentences of a paragraph with no quotation in it:
- a paragraph with any quotation mark (or a quotation running over paragraphs) stays whole;
- a blockquote gets curly quotation marks, so it still reads as a quote;
- markdown becomes plain words (emphasis markers dropped, links as "text (url)"), and a
  heading stands on its own line;
- what can't be shown faithfully (a blockquote mixed into other text, a unit over 280
  characters) is refused, never posted raw or cut;
- a thread cut short never ends on a quotation, whose speaker may come next.
The site's link comes from the story's site_markdown channel, so x_thread publishes after it.

publish posts the thread as a reply chain with OAuth 1.0a user keys (they don't expire), signed
with the standard library. The keys go only in an Authorization header that isn't forwarded on
redirects, and never appear in an error or a repr. Posts already made can't be taken back: if
X fails part-way, XThreadPartial carries the posts that went out (and says when one may have),
so the queue records them and never posts the thread again on its own.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from newsroom_publishers.site_markdown import Published, PublishError
from newsroom_schema import Story

TWEETS = "https://api.x.com/2/tweets"
MAX_CHARS = 280
MAX_BODY_POSTS = 5  # hook + 5 + the last post: a thread of up to 7
_ABBREVIATIONS = frozenset(
    ["mr", "mrs", "ms", "dr", "st", "jr", "sr", "no", "vs", "gov", "rep", "sen", "prof", "gen",
     "lt", "col", "sgt", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct",
     "nov", "dec", "inc", "co", "corp"]
)  # fmt: skip
_QUOTE_MARK = re.compile("[\"\u201c\u201d\u2018]|(?:^|[^\\w])[\u2019']\\w")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_EMPHASIS = re.compile(r"(?<![\w*])([*_])(?=\S)(.+?)(?<=\S)\1(?![\w*])")
_LIST = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_END = re.compile("[.!?][\"\u201d\u2019')\\]]*(?=\\s)")
_HEADING = re.compile(r"^#{1,6}\s+")

Post = Callable[[str, dict[str, Any], dict[str, str]], tuple[int, Any]]


class XThreadPartial(PublishError):
    """Some posts went out (or may have) before X failed. They can't be taken back."""

    def __init__(self, message: str, posted: list[str], uncertain: bool = False) -> None:
        super().__init__(message)
        self.posted = posted
        self.uncertain = uncertain  # a post may have gone out without a confirmed id


@dataclass(frozen=True)
class XCredentials:
    """OAuth 1.0a user keys for the account that posts (X developer portal: keys and tokens)."""

    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    access_token: str = field(repr=False)
    access_secret: str = field(repr=False)

    def secrets(self) -> tuple[str, ...]:
        return (self.api_key, self.api_secret, self.access_token, self.access_secret)


@dataclass(frozen=True)
class Thread:
    story_id: str
    posts: tuple[str, ...]


class XThread:
    name = "x_thread"

    def __init__(self, credentials: XCredentials, post: Post | None = None) -> None:
        self._keys = credentials
        self._post = post or _http_post

    def render(self, story: Story, body: str) -> Thread:
        if story.status != "approved":
            raise PublishError(f"{story.id} is {story.status}; only approved stories publish")
        site = (story.channels or {}).get("site_markdown")
        link = site.url if site is not None and site.status == "published" else None
        if not link:
            raise PublishError("x_thread links to the story on the site: publish site_markdown "
                               "first, with NEWSROOM_SITE_URL set")  # fmt: skip
        hook = story.headline
        if story.dek and len(f"{hook}\n\n{story.dek}") <= MAX_CHARS:
            hook = f"{hook}\n\n{story.dek}"
        posts = [_fits(hook)]
        units = _units(body)
        current: list[tuple[int, str, bool]] = []  # (paragraph, text, quoted) in this post
        used = 0
        for unit in units:
            if len(_join([*current, unit])) <= MAX_CHARS:
                current.append(unit)
                used += 1
                continue
            if len(posts) == MAX_BODY_POSTS:
                break
            posts.append(_join(current))
            current = [unit]
            used += 1
        cut_short = used < len(units)
        if cut_short:  # never end on a quotation (its speaker may be next) or a bare heading
            while current and (current[-1][2] or current[-1][1].startswith("\x00")):
                current.pop()
        if current and len(posts) <= MAX_BODY_POSTS:
            posts.append(_join(current))
        posts = [p.replace("\x00", "") for p in posts]
        last = f"{story.ai_disclosure}\n\nFull story: {link}"
        posts += [last] if len(last) <= MAX_CHARS else [_fits(story.ai_disclosure), link]
        return Thread(story.id, tuple(posts))

    def publish(self, thread: Thread) -> Published:
        posted: list[str] = []
        for text in thread.posts:
            body: dict[str, Any] = {"text": text}
            if posted:
                body["reply"] = {"in_reply_to_tweet_id": posted[-1]}
            try:
                status, reply = self._post(TWEETS, body, {"Authorization": self._auth("POST")})
            except Exception as exc:  # the kind only: messages can echo the request headers
                what = (f"failed ({type(exc).__name__}); post {len(posted) + 1} may have gone "
                        "out: check the account")  # fmt: skip
                raise XThreadPartial(self._partial(posted, what), posted, uncertain=True) from exc
            post_id = (reply.get("data") or {}).get("id") if isinstance(reply, dict) else None
            if status not in (200, 201) or not isinstance(post_id, str) or not post_id.isdigit():
                detail = (
                    reply.get("detail") or reply.get("title") if isinstance(reply, dict) else ""
                )
                what = f"returned {status}: {detail or 'no detail'}"
                raise XThreadPartial(self._partial(posted, what), posted)
            posted.append(post_id)
        return Published(posted[0], f"https://x.com/i/status/{posted[0]}")

    def _auth(self, method: str) -> str:
        oauth = {
            "oauth_consumer_key": self._keys.api_key,
            "oauth_nonce": secrets.token_hex(16),
            "oauth_signature_method": "HMAC-SHA1",
            "oauth_timestamp": str(int(time.time())),
            "oauth_token": self._keys.access_token,
            "oauth_version": "1.0",
        }
        # A JSON body isn't part of the signature (OAuth 1.0a signs form fields only).
        oauth["oauth_signature"] = oauth_signature(
            method, TWEETS, oauth, self._keys.api_secret, self._keys.access_secret
        )
        return "OAuth " + ", ".join(f'{_quote(k)}="{_quote(v)}"' for k, v in sorted(oauth.items()))

    def _partial(self, posted: list[str], what: str) -> str:
        for secret in self._keys.secrets():
            what = what.replace(secret, "***")
        done = (f"; already posted {', '.join(posted)}: delete them or finish the thread by hand"
                if posted else "; nothing confirmed as posted")  # fmt: skip
        return f"X {what[:300]}{done}"


def oauth_signature(
    method: str, url: str, params: Mapping[str, str], consumer_secret: str, token_secret: str
) -> str:
    """HMAC-SHA1 over the OAuth 1.0a signature base string (RFC 5849, section 3.4)."""
    pairs = sorted((_quote(k), _quote(v)) for k, v in params.items())
    query = "&".join(f"{k}={v}" for k, v in pairs)
    base = "&".join([method.upper(), _quote(url), _quote(query)])
    key = f"{_quote(consumer_secret)}&{_quote(token_secret)}"
    digest = hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def _quote(value: str) -> str:
    return urllib.parse.quote(value, safe="-._~")


def _fits(text: str) -> str:
    if len(text) > MAX_CHARS:
        raise PublishError(f"a sentence is longer than {MAX_CHARS} characters, and a thread is "
                           f"never cut mid-sentence: {text[:60]!r}")  # fmt: skip
    return text


def _units(body: str) -> list[tuple[int, str, bool]]:
    """The body as (paragraph, text, quoted) units a thread may be cut between. A heading is
    marked with a leading NUL so it can be dropped at a cut and is removed before posting."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    groups: list[str] = []
    last = ""
    for paragraph in paragraphs:  # a quotation that runs over paragraphs stays one unit
        # By convention each paragraph of a long quotation opens with a mark and only the last
        # closes: carry on while the previous paragraph left it open and this one continues it.
        if groups and _open_quote(last) and paragraph.startswith(("\u201c", '"')):
            groups[-1] = f"{groups[-1]}\n\n{paragraph}"
        else:
            groups.append(paragraph)
        last = paragraph
    units = []
    for n, group in enumerate(groups):
        lines = [ln.strip() for ln in group.splitlines() if ln.strip()]
        quoting = [ln.startswith(">") for ln in lines]
        if all(quoting):
            text = " ".join(_plain(ln.removeprefix(">").strip()) for ln in lines)
            units.append((n, _fits(f"\u201c{text}\u201d"), True))
            continue
        if any(quoting) or any(_LIST.sub("", ln).startswith(">") for ln in lines):
            raise PublishError("a blockquote mixed into other text can't be posted faithfully")
        if len(lines) == 1 and _HEADING.match(lines[0]):
            units.append((n, "\x00" + _fits(_plain(_HEADING.sub("", lines[0]))), False))
            continue
        if any(_LIST.match(ln) for ln in lines):  # a list: one unit per item, words unchanged
            for ln in lines:
                units.append((n, _fits(_plain(ln)), bool(_QUOTE_MARK.search(ln))))
            continue
        if "![" in group:
            raise PublishError("an image can't go in a thread (it would post as raw markdown)")
        if _QUOTE_MARK.search(group) and _LINK.search(group):
            raise PublishError("a link inside a quotation can't be posted without adding to it")
        text = _plain(" ".join(lines) if "\n\n" not in group else group)
        if _QUOTE_MARK.search(text):
            units.append((n, _fits(text), True))
            continue
        units += [(n, _fits(sentence), False) for sentence in _sentences(text)]
    return units


def _join(units: list[tuple[int, str, bool]]) -> str:
    """Units of one paragraph run on; a new paragraph or heading starts a new line."""
    out = ""
    for i, (paragraph, text, _) in enumerate(units):
        if i == 0:
            out = text
        elif paragraph == units[i - 1][0] and not text.startswith("\x00"):
            out += f" {text}"
        else:
            out += f"\n\n{text}"
    return out.replace("\x00", "")


def _plain(text: str) -> str:
    """Markdown as plain words: links as "text (url)", emphasis markers dropped."""
    text = _LINK.sub(lambda m: f"{m[1]} ({m[2]})", text)
    text = _STRONG.sub(lambda m: m[2], text)
    return _EMPHASIS.sub(lambda m: m[2], text)


def _sentences(text: str) -> list[str]:
    """A quote-free paragraph's sentences, never cut after an abbreviation or an initial."""
    found, start = [], 0
    for match in _END.finditer(text):
        word = text[start : match.start()].rsplit(" ", 1)[-1]
        if word.casefold() in _ABBREVIATIONS or re.fullmatch(r"(?:[A-Za-z]\.)*[A-Za-z]", word):
            continue
        found.append(text[start : match.end()].strip())
        start = match.end()
    if text[start:].strip():
        found.append(text[start:].strip())
    return found


def _open_quote(text: str) -> bool:
    """Is a quotation still open at the end of this text?"""
    straight = text.count('"') % 2 == 1
    curly = text.count("\u201c") > text.count("\u201d")
    return straight or curly


def _http_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, Any]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    request.add_header("Content-Type", "application/json")
    for name, value in headers.items():
        request.add_unredirected_header(name, value)  # never forwarded to a redirect's host
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return getattr(response, "status", 200), json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read(64 * 1024))
        except ValueError:
            return exc.code, {}
