"""The live X client: recent search over the watchlist, inside a hard daily read budget."""

import functools
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from newsroom_agents.x_api import BudgetExceeded, XApiError, XApiSource
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.usage import UsageLedger

NOW = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
TOKEN = "secret-token-123"


def page(posts: list[tuple[str, str, str]], next_token: str | None = None) -> dict[str, Any]:
    users = {author: f"u{n}" for n, (_, author, _) in enumerate(posts)}
    body: dict[str, Any] = {
        "data": [
            {
                "id": pid,
                "text": text,
                "created_at": "2026-11-24T13:30:00.000Z",
                "author_id": users[author],
            }
            for pid, author, text in posts
        ],
        "includes": {"users": [{"id": uid, "username": name} for name, uid in users.items()]},
        "meta": {"result_count": len(posts)},
    }
    if next_token:
        body["meta"]["next_token"] = next_token
    return body


class FakeX:
    def __init__(self, pages: list[tuple[int, dict[str, Any]]]) -> None:
        self.pages = pages
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        self.calls.append((url, headers))
        return self.pages.pop(0)


@pytest.fixture
def usage(tmp_path: Path) -> UsageLedger:
    engine = create_engine(f"sqlite:///{tmp_path / 'x.db'}")
    migrate(engine)
    return UsageLedger(engine)


def source(usage: UsageLedger, fake: FakeX, budget: int = 1500) -> XApiSource:
    return XApiSource(TOKEN, "city-hall", budget, usage, now=lambda: NOW, get=fake)


def test_posts_from_the_watchlist(usage: UsageLedger) -> None:
    fake = FakeX(
        [(200, page([("1", "CityCouncil", "Vote moves."), ("2", "MayorAlvarez", "Not done.")]))]
    )
    posts = source(usage, fake).posts(["@CityCouncil", "@MayorAlvarez"], NOW - timedelta(hours=3))
    assert [(p.id, p.handle, p.text) for p in posts] == [
        ("1", "@CityCouncil", "Vote moves."), ("2", "@MayorAlvarez", "Not done.")]  # fmt: skip
    url, headers = fake.calls[0]
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    query = parse_qs(urlparse(url).query)
    assert query["query"] == ["(from:CityCouncil OR from:MayorAlvarez) -is:retweet"]
    assert query["start_time"] == ["2026-11-24T15:00:00Z"]
    assert usage.today("city-hall", "x_reads", NOW) == 4  # 2 posts + 2 author records


def test_never_asks_for_more_than_the_budget_allows(usage: UsageLedger) -> None:
    usage.add("city-hall", "x_reads", 1475, NOW)
    fake = FakeX([(200, page([("1", "CityCouncil", "a")], next_token="t2")), (200, page([]))])
    source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert parse_qs(urlparse(fake.calls[0][0]).query)["max_results"] == ["25"]


def test_follows_pages_until_the_budget_runs_out(usage: UsageLedger) -> None:
    fake = FakeX([
        (200, page([(str(i), "CityCouncil", "x") for i in range(10)], next_token="t2")),
        (200, page([(str(i), "CityCouncil", "x") for i in range(10, 15)])),
    ])  # fmt: skip
    posts = source(usage, fake, budget=25).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert len(posts) == 15 and len(fake.calls) == 2
    assert parse_qs(urlparse(fake.calls[1][0]).query)["next_token"] == ["t2"]
    # 25 - (10 posts + 1 author record) = 14 left
    assert parse_qs(urlparse(fake.calls[1][0]).query)["max_results"] == ["14"]


def test_a_spent_budget_makes_no_call(usage: UsageLedger) -> None:
    usage.add("city-hall", "x_reads", 1495, NOW)  # 5 left: below X's minimum page of 10
    fake = FakeX([])
    with pytest.raises(BudgetExceeded, match="1495 of 1500"):
        source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert fake.calls == []


def test_long_watchlists_are_split_into_queries_under_the_limit(usage: UsageLedger) -> None:
    handles = [f"@Reporter{n:05d}" for n in range(60)]
    fake = FakeX([(200, page([])) for _ in range(10)])
    source(usage, fake).posts(handles, NOW - timedelta(hours=1))
    queries = [parse_qs(urlparse(u).query)["query"][0] for u, _ in fake.calls]
    assert len(queries) > 1 and all(len(q) <= 512 for q in queries)
    assert sum(q.count("from:") for q in queries) == 60


def test_since_is_clamped_to_the_seven_days_recent_search_covers(usage: UsageLedger) -> None:
    fake = FakeX([(200, page([]))])
    source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(days=30))
    start = parse_qs(urlparse(fake.calls[0][0]).query)["start_time"][0]
    assert datetime.fromisoformat(start.replace("Z", "+00:00")) > NOW - timedelta(days=7)


@pytest.mark.parametrize("status", [401, 429, 500])
def test_errors_never_carry_the_token(usage: UsageLedger, status: int) -> None:
    fake = FakeX([(status, {"title": "Unauthorized", "detail": f"bad token {TOKEN}"})])
    with pytest.raises(XApiError) as exc:
        source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert TOKEN not in str(exc.value) and str(status) in str(exc.value)


def test_a_bad_handle_is_refused(usage: UsageLedger) -> None:
    with pytest.raises(XApiError, match="handle"):
        source(usage, FakeX([])).posts(["@bad handle) OR from:everyone"], NOW)


def test_reads_count_everything_x_returned_including_authors(usage: UsageLedger) -> None:
    body = page([("1", "CityCouncil", "a")])
    body["data"].append({"id": "9", "text": "no author", "created_at": "2026-11-24T13:30:00.000Z",
                         "author_id": "missing"})  # fmt: skip
    fake = FakeX([(200, body)])
    posts = source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert len(posts) == 1
    assert usage.today("city-hall", "x_reads", NOW) == 3  # two posts and one author record


def test_text_is_decoded_and_long_posts_are_whole(usage: UsageLedger) -> None:
    body = page(
        [("1", "CityCouncil", "Q&amp;A at 5 &lt;today&gt;"), ("2", "CityCouncil", "Cut off…")]
    )
    body["data"][1]["note_tweet"] = {"text": "The whole long post, with Q&amp;A."}
    fake = FakeX([(200, body)])
    posts = source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert [p.text for p in posts] == ["Q&A at 5 <today>", "The whole long post, with Q&A."]
    assert "note_tweet" in parse_qs(urlparse(fake.calls[0][0]).query)["tweet.fields"][0]


def test_an_error_part_way_keeps_what_was_paid_for(usage: UsageLedger) -> None:
    fake = FakeX(
        [
            (200, page([("1", "CityCouncil", "a")], next_token="t2")),
            (429, {"title": "Too Many Requests"}),
        ]
    )
    x = source(usage, fake)
    posts = x.posts(["@CityCouncil"], NOW - timedelta(hours=1))
    assert [p.id for p in posts] == ["1"]
    assert x.warnings and "429" in x.warnings[0]


def test_handles_x_did_not_ask_for_are_dropped(usage: UsageLedger) -> None:
    fake = FakeX([(200, page([("1", "SomeoneElse", "a")]))])
    assert source(usage, fake).posts(["@CityCouncil"], NOW - timedelta(hours=1)) == []


def test_the_token_is_not_sent_on_redirects() -> None:
    import urllib.request

    from newsroom_agents import x_api

    seen: list[urllib.request.Request] = []

    class Stop(Exception):
        pass

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Any:
        seen.append(request)
        raise Stop

    import pytest as _pytest

    with _pytest.MonkeyPatch.context() as mp:
        mp.setattr(urllib.request, "urlopen", fake_urlopen)
        with _pytest.raises(Stop):
            x_api._http_get("https://api.x.com/2/x", {"Authorization": "Bearer t"})
    assert (
        "Authorization" not in seen[0].headers
        and seen[0].unredirected_hdrs["Authorization"] == "Bearer t"
    )


def test_the_query_searched_first_rotates_daily_so_no_handle_is_always_last(
    usage: UsageLedger,
) -> None:
    handles = [f"@handle{n:08d}" for n in range(60)]  # too many for one query
    firsts = []
    for day in range(3):
        when = NOW + timedelta(days=day)
        fake = FakeX([(200, page([])) for _ in range(10)])
        x = XApiSource(
            TOKEN, "city-hall", 1500, usage, now=functools.partial(lambda w: w, when), get=fake
        )
        x.posts(handles, when - timedelta(hours=1))
        assert len(fake.calls) >= 2
        firsts.append(parse_qs(urlparse(fake.calls[0][0]).query)["query"][0])
    assert len(set(firsts)) > 1


def test_a_token_with_a_stray_newline_is_cleaned_and_errors_hide_it(usage: UsageLedger) -> None:
    fake = FakeX([(200, page([]))])
    XApiSource(TOKEN + "\n", "city-hall", 1500, usage, now=lambda: NOW, get=fake).posts(
        ["@CityCouncil"], NOW - timedelta(hours=1)
    )
    assert fake.calls[0][1]["Authorization"] == f"Bearer {TOKEN}"
    with pytest.raises(XApiError, match="control characters"):
        XApiSource("a\nb", "city-hall", 1500, usage)

    def broken(url: str, headers: dict[str, str]) -> Any:
        raise ValueError(f"Invalid header value {headers['Authorization']!r}")

    with pytest.raises(XApiError) as caught:
        XApiSource(TOKEN, "city-hall", 1500, usage, now=lambda: NOW, get=broken).posts(
            ["@CityCouncil"], NOW - timedelta(hours=1)
        )
    assert TOKEN not in str(caught.value) and "ValueError" in str(caught.value)


def test_a_topic_search_reads_one_budgeted_page_from_anyone(usage: UsageLedger) -> None:
    found = [
        ("1", "SomeResident", "The transit budget is a mess."),
        ("2", "CityCouncil", "Vote moves to March 12."),
    ]
    fake = FakeX([(200, page(found, next_token="t2"))])
    posts = source(usage, fake, budget=25).search("transit budget", NOW - timedelta(days=2))
    assert [p.handle for p in posts] == ["@SomeResident", "@CityCouncil"]
    query = parse_qs(urlparse(fake.calls[0][0]).query)
    assert query["query"] == ["(transit budget) -is:retweet"] and query["max_results"] == ["12"]
    assert len(fake.calls) == 1  # one page: an assignment doesn't page through all of X


def test_a_topic_that_is_too_long_or_empty_is_refused(usage: UsageLedger) -> None:
    with pytest.raises(XApiError, match="topic"):
        source(usage, FakeX([])).search(" ", NOW - timedelta(days=1))
    with pytest.raises(XApiError, match="topic"):
        source(usage, FakeX([])).search("x" * 600, NOW - timedelta(days=1))
