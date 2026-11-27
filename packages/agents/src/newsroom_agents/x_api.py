"""The live X source: recent search over the beat's watchlist, inside a hard daily read budget
(spec: Sourcing, Cost controls). X bills per post read, so every page asks for no more posts than
the budget has left, reads are recorded as they're returned, and a spent budget makes no call.

The token is sent only in the Authorization header and never appears in an error message.
"""

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from newsroom_agents.scout import XPost
from newsroom_memory.usage import UsageLedger

SEARCH = "https://api.x.com/2/tweets/search/recent"
MAX_QUERY = 512  # characters X allows in a recent-search query
MIN_PAGE, MAX_PAGE = 10, 100  # X's limits on max_results
_HANDLE = re.compile(r"^@[A-Za-z0-9_]{1,15}$")

Get = Callable[[str, dict[str, str]], tuple[int, dict[str, Any]]]


class XApiError(RuntimeError):
    pass


class BudgetExceeded(XApiError):
    pass


def _http_get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url)
    for name, value in headers.items():
        request.add_unredirected_header(name, value)  # never forwarded to a redirect's host
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read(5 * 1024 * 1024))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read(64 * 1024))
        except ValueError:
            body = {}
        return exc.code, body


class XApiSource:
    def __init__(
        self,
        token: str,
        beat: str,
        reads_per_day: int,
        usage: UsageLedger,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        get: Get | None = None,
    ) -> None:
        token = token.strip()  # a CRLF .env leaves "\r"; urllib's error would then echo it
        if any(ord(c) < 32 or ord(c) == 127 for c in token):
            raise XApiError("X_BEARER_TOKEN contains control characters")
        self._token, self._beat, self._budget = token, beat, reads_per_day
        self._usage, self._now, self._get = usage, now, get or _http_get
        self.warnings: list[str] = []  # problems in the last call that didn't lose its posts

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        """Posts since `since`. A problem after some posts were read (and paid for) goes in
        `warnings` instead of raising, so those posts aren't lost."""
        self.warnings = []
        for handle in handles:
            if not _HANDLE.fullmatch(handle):
                raise XApiError(f"not an X handle: {handle!r}")
        wanted = {h[1:].casefold() for h in handles}
        queries = _queries(handles)
        # When the budget runs out part-way, later queries go unsearched: start somewhere new
        # each day so the same handles aren't always the ones left out.
        today = self._now().astimezone(UTC).date().toordinal()
        start = today % len(queries) if queries else 0
        queries = queries[start:] + queries[:start]
        return self._run(queries, since, lambda p: p.handle[1:].casefold() in wanted)

    def search(self, topic: str, since: datetime, limit: int = 12) -> list[XPost]:
        """Recent posts from anyone about a topic a person asked to research (an assignment):
        one page of at most `limit` posts (X's minimum page is 10), inside the read budget."""
        self.warnings = []
        query = f"({' '.join(topic.split())}) -is:retweet"
        overhead = len(query) - len(" ".join(topic.split()))
        if not topic.strip() or len(query) > MAX_QUERY:
            raise XApiError(f"a topic must be 1 to {MAX_QUERY - overhead} characters")
        return self._run([query], since, lambda p: True, max_pages=1, page=max(MIN_PAGE, limit))

    def _run(
        self,
        queries: list[str],
        since: datetime,
        keep: Callable[[XPost], bool],
        max_pages: int | None = None,
        page: int = MAX_PAGE,
    ) -> list[XPost]:
        now = self._now()
        since = max(since, now - timedelta(days=7) + timedelta(minutes=1))  # recent search: 7 days
        posts: list[XPost] = []
        searched = False
        for n, query in enumerate(queries):
            next_token = None
            pages = 0
            while True:
                left = self._budget - int(self._usage.today(self._beat, "x_reads", now))
                if left < MIN_PAGE:
                    spent = f"daily X read budget reached ({self._budget - left} of {self._budget})"
                    if not searched:
                        raise BudgetExceeded(spent)
                    unsearched = len(queries) - n - (0 if next_token else 1)
                    self.warnings.append(f"{spent}; {unsearched} query(ies) not searched")
                    return posts
                params = {
                    "query": query,
                    "start_time": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "max_results": str(min(page, MAX_PAGE, left)),
                    "tweet.fields": "created_at,author_id,note_tweet",
                    "expansions": "author_id",
                    "user.fields": "username",
                }
                if next_token:
                    params["next_token"] = next_token
                url = f"{SEARCH}?{urllib.parse.urlencode(params)}"
                try:
                    status, body = self._get(url, {"Authorization": f"Bearer {self._token}"})
                except Exception as exc:  # the kind only: messages can echo the request headers
                    status, body = 0, {"title": f"request failed ({type(exc).__name__})"}
                if status != 200:
                    detail = str(body.get("title") or body.get("detail") or "error")
                    error = f"X API returned {status}: {detail.replace(self._token, '***')}"
                    if not searched:
                        raise XApiError(error)  # no backoff on 429 yet: the sweep reports it
                    self.warnings.append(error)
                    return posts
                searched = True
                # X bills every record it returns, author records included: count them all.
                billed = len(body.get("data") or []) + len(
                    body.get("includes", {}).get("users") or []
                )
                self._usage.add(self._beat, "x_reads", billed, now)
                posts += [p for p in _parse(body, self.warnings) if keep(p)]
                next_token = body.get("meta", {}).get("next_token")
                pages += 1
                if not next_token or (max_pages is not None and pages >= max_pages):
                    break
        return posts


def _queries(handles: list[str]) -> list[str]:
    """`(from:a OR from:b) -is:retweet`, split so each stays under X's length limit."""
    queries: list[list[str]] = []
    current: list[str] = []
    for handle in handles:
        candidate = [*current, f"from:{handle[1:]}"]
        if len(f"({' OR '.join(candidate)}) -is:retweet") > MAX_QUERY and current:
            queries.append(current)
            current = [f"from:{handle[1:]}"]
        else:
            current = candidate
    if current:
        queries.append(current)
    return [f"({' OR '.join(q)}) -is:retweet" for q in queries]


def _parse(body: dict[str, Any], warnings: list[str]) -> list[XPost]:
    try:
        users = {u["id"]: u["username"] for u in body.get("includes", {}).get("users") or []}
        posts = []
        for item in body.get("data") or []:
            username, created, pid = (
                users.get(item.get("author_id")),
                item.get("created_at"),
                item.get("id"),
            )
            if not username or not created or not str(pid).isdigit():
                warnings.append("skipped a post X returned without an author, date or numeric id")
                continue
            when = datetime.fromisoformat(str(created).replace("Z", "+00:00")).replace(
                microsecond=0
            )
            # Long posts are cut short in `text`; the whole post is in note_tweet. X escapes &<>.
            text = (item.get("note_tweet") or {}).get("text") or item.get("text") or ""
            posts.append(XPost(str(pid), f"@{username}", html.unescape(str(text)), when))
        return posts
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise XApiError(f"unexpected reply from X: {exc}") from exc
