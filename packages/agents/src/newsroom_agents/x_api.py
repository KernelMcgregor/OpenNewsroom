"""The live X source: recent search over the beat's watchlist, inside a hard daily read budget
(spec: Sourcing, Cost controls). X bills per post read, so every page asks for no more posts than
the budget has left, reads are recorded as they're returned, and a spent budget makes no call.

The token is sent only in the Authorization header and never appears in an error message.
"""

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
    request = urllib.request.Request(url, headers=headers)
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
        self._token, self._beat, self._budget = token, beat, reads_per_day
        self._usage, self._now, self._get = usage, now, get or _http_get

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        for handle in handles:
            if not _HANDLE.match(handle):
                raise XApiError(f"not an X handle: {handle!r}")
        now = self._now()
        since = max(since, now - timedelta(days=7) + timedelta(minutes=1))  # recent search: 7 days
        posts: list[XPost] = []
        for query in _queries(handles):
            next_token = None
            while True:
                left = self._budget - int(self._usage.today(self._beat, "x_reads", now))
                if left < MIN_PAGE:
                    if posts or next_token:
                        return posts  # spent part-way: keep what we have
                    raise BudgetExceeded(
                        f"daily X read budget reached ({self._budget - left} of {self._budget})"
                    )
                params = {
                    "query": query,
                    "start_time": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "max_results": str(min(MAX_PAGE, left)),
                    "tweet.fields": "created_at,author_id",
                    "expansions": "author_id",
                    "user.fields": "username",
                }
                if next_token:
                    params["next_token"] = next_token
                status, body = self._get(f"{SEARCH}?{urllib.parse.urlencode(params)}",
                                         {"Authorization": f"Bearer {self._token}"})  # fmt: skip
                if status != 200:
                    detail = str(body.get("title") or body.get("detail") or "error")
                    raise XApiError(
                        f"X API returned {status}: {detail.replace(self._token, '***')}"
                    )
                page = _parse(body)
                self._usage.add(self._beat, "x_reads", len(page), now)
                posts += page
                next_token = body.get("meta", {}).get("next_token")
                if not next_token:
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


def _parse(body: dict[str, Any]) -> list[XPost]:
    users = {u["id"]: u["username"] for u in body.get("includes", {}).get("users", [])}
    posts = []
    for item in body.get("data", []):
        username = users.get(item.get("author_id"))
        created = item.get("created_at")
        if not username or not created:
            continue
        when = datetime.fromisoformat(created.replace("Z", "+00:00")).replace(microsecond=0)
        posts.append(XPost(str(item["id"]), f"@{username}", str(item.get("text", "")), when))
    return posts
