"""Example stories to react to (docs/beat-probe.md; ADR 0036): an isolated dry-run sweep with its
own budget, a spread of ten, hypothetical examples to fill, reactions that update the profile
(inferred only, trust only ever lowered), the one follow-up question, and the fallbacks.
Scripted models and recorded sources only: nothing here touches the network."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from newsroom_agents.models import ModelError, Models, ModelTask, ScriptedModel
from newsroom_agents.probe import Labelled, Prober
from newsroom_agents.scout import XPost
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home
from newsroom_core.probe import examples as examples_module
from newsroom_core.probe.examples import (
    MAX_SEARCHES,
    MAX_X_READS,
    DryRun,
    Found,
    Sighting,
    find_examples,
    pick_spread,
    still_needed,
)
from newsroom_core.probe.session import ProbeError, ProbeSession
from newsroom_memory.probes import ProbeStore
from newsroom_memory.tables import evidence
from newsroom_schema import BeatProfile

NOW = datetime(2026, 11, 28, 10, 0, tzinfo=UTC)

FULL: dict[str, Any] = {
    "name_pitch": {"pitch": "UFC news for hardcore fans"},
    "scope_in": ["UFC", "PFL"],
    "scope_out": ["Boxing"],
    "entities": [{"id": "org/ufc", "kind": "org", "name": "UFC", "x_handles": ["@ufc"]}],
    "news_judgment": {"rules": ["Results and signings are news"]},
    "story_types": [{"type": "breaking", "weight": 0.6}, {"type": "recap", "weight": 0.4}],
    "sources": {
        "x_watchlist": [{"handle": "@ufc", "trust": "medium"}],
        "rss": [{"url": "https://mma.example.com/feed.xml", "trust": "medium"}],
        "search_seeds": ["UFC results"],
    },
    "audience_voice": {"audience": "Hardcore fans", "voice": ["Direct"]},
    "volume_cadence": {"max_stories_per_day": 6, "schedule": "0 */3 * * *", "fast_lane": True},
}
FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>MMA Example</title>
<item><title>UFC signs a new heavyweight</title><link>https://mma.example.com/a/1</link>
<description>&lt;p&gt;The UFC has signed a heavyweight prospect.&lt;/p&gt;</description>
<pubDate>Fri, 27 Nov 2026 18:00:00 GMT</pubDate></item>
<item><title>Boxing: a title fight</title><link>https://mma.example.com/a/2</link>
<pubDate>Fri, 27 Nov 2026 19:00:00 GMT</pubDate></item>
</channel></rss>"""


def _guesses(confidence: float, **values: Any) -> dict[str, Any]:
    return {k: {"value": v, "confidence": confidence} for k, v in values.items()}


def _profile(named_feed: bool = True, **changes: Any) -> BeatProfile:
    """The drafted profile; with `named_feed`, as if the owner had named its feed and account in
    an answer."""
    model = ScriptedModel({"probe.draft": [_guesses(0.9, **(FULL | changes))]})
    profile = Prober(Models(model, model)).draft("Cage Notes", "UFC news", "cage-notes")
    sources = profile.sources.value
    assert sources is not None and sources.rss
    sources.rss[0].unverified = not named_feed
    for watched in sources.x_watchlist or []:
        watched.unverified = not named_feed
    return profile


class Posts:
    def __init__(self, posts: list[XPost]) -> None:
        self._posts, self.calls = posts, 0

    def posts(self, handles: list[str], since: datetime) -> list[XPost]:
        self.calls += 1
        self.handles = list(handles)
        return [p for p in self._posts if p.created_at >= since]


class Feeds:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def fetch(self, url: str) -> bytes:
        self.urls.append(url)
        return FEED


POSTS = [
    XPost("1", "@ufc", "UFC 310 main event is official", NOW - timedelta(hours=2)),
    XPost("2", "@ufc", "Old news from last month about the UFC", NOW - timedelta(days=30)),
]


# The dry run.


def test_the_dry_run_finds_real_stories_and_stores_nothing_in_the_newsroom(tmp_path: Path) -> None:
    home = open_home(tmp_path / "home")
    feeds = Feeds()
    found = DryRun(x=Posts(POSTS), feeds=feeds, env={})(_profile(), NOW)
    headlines = [s.headline for s in found.sightings]
    # Newest first; only what names the beat's entities; nothing older than the look-back.
    assert headlines == ["UFC 310 main event is official", "UFC signs a new heavyweight"]
    post, article = found.sightings
    assert (post.source, post.url, post.source_ref) == (
        "@ufc", "https://x.com/ufc/status/1", "@ufc")  # fmt: skip
    assert (article.source, article.source_ref) == (
        "MMA Example",
        "https://mma.example.com/feed.xml",
    )
    assert article.excerpt == "The UFC has signed a heavyweight prospect."
    assert feeds.urls == ["https://mma.example.com/feed.xml"]
    # Its own in-memory database: the newsroom's evidence store is untouched.
    with home.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(evidence)).scalar() == 0


def test_the_dry_run_needs_a_profile_that_makes_a_beat() -> None:
    thin = _profile()
    thin.audience_voice.state, thin.audience_voice.value = "empty", None
    found = DryRun(x=Posts(POSTS), feeds=Feeds(), env={})(thin, NOW)
    assert found.sightings == [] and "isn't a beat yet" in found.problems[0]


def test_offline_reads_nothing_even_with_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("offline must not open a live source")

    monkeypatch.setattr(examples_module, "XApiSource", no_network)
    monkeypatch.setattr(examples_module, "TavilySearch", no_network)
    monkeypatch.setattr(examples_module, "HttpFeedFetcher", no_network)
    env = {"X_BEARER_TOKEN": "t", "TAVILY_API_KEY": "k"}
    assert DryRun(offline=True, env=env)(_profile(), NOW) == Found([], [])


def test_the_dry_run_has_its_own_small_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    made: dict[str, Any] = {}

    class FakeX:
        def __init__(self, token: str, beat: str, reads: int, usage: Any, now: Any) -> None:
            made["x"] = (token, beat, reads)

        def posts(self, handles: list[str], since: datetime) -> list[XPost]:
            return []

    class FakeSearch:
        def __init__(self, key: str, beat: str, searches: int, usage: Any, now: Any) -> None:
            made["search"] = (key, beat, searches)

        def search(self, query: str, days: int, domains: Any = None) -> list[Any]:
            return []

    monkeypatch.setattr(examples_module, "XApiSource", FakeX)
    monkeypatch.setattr(examples_module, "TavilySearch", FakeSearch)
    env = {"X_BEARER_TOKEN": "t", "TAVILY_API_KEY": "k"}
    DryRun(feeds=Feeds(), env=env)(_profile(), NOW)
    assert made == {"x": ("t", "cage-notes", MAX_X_READS), "search": ("k", "cage-notes",
                                                                       MAX_SEARCHES)}  # fmt: skip
    assert (MAX_X_READS, MAX_SEARCHES) == (50, 5)
    # No keys: an RSS-only sweep.
    made.clear()
    feeds = Feeds()
    assert [s.headline for s in DryRun(feeds=feeds, env={})(_profile(), NOW).sightings] == [
        "UFC signs a new heavyweight"
    ]
    assert made == {} and feeds.urls


def test_a_feed_the_model_proposed_is_never_fetched() -> None:
    feeds = Feeds()
    found = DryRun(feeds=feeds, env={})(_profile(named_feed=False), NOW)
    assert found.sightings == [] and feeds.urls == []


# Picking ten.


def test_the_spread_is_four_wants_three_skips_three_unsures() -> None:
    ids = [f"c{i}" for i in range(1, 16)]
    labels = {i: Labelled("want", "scope_in") for i in ids[:8]}
    labels |= {i: Labelled("skip", "scope_out") for i in ids[8:12]}
    labels |= {i: Labelled("unsure", "news_judgment") for i in ids[12:14]}
    chosen = pick_spread(ids, labels)
    kinds = [labels[i].label for i in chosen if i in labels]
    assert len(chosen) == 10 and chosen == sorted(chosen, key=ids.index)
    # Only two unsures: the gap is filled from the others, in order.
    assert (kinds.count("want"), kinds.count("skip"), kinds.count("unsure")) == (5, 3, 2)
    assert pick_spread(ids[:3], {}) == ids[:3]


def test_hypothetical_examples_make_up_what_the_spread_lacks() -> None:
    assert still_needed({"want": 4, "skip": 0, "unsure": 1}, 5) == {
        "want": 0, "skip": 3, "unsure": 2}  # fmt: skip
    assert still_needed({"want": 0, "skip": 0, "unsure": 0}, 10) == {
        "want": 4, "skip": 3, "unsure": 3}  # fmt: skip
    assert sum(still_needed({"want": 7, "skip": 0, "unsure": 0}, 3).values()) == 3
    assert sum(still_needed({"want": 1, "skip": 0, "unsure": 0}, 2).values()) == 2


def _sightings(n: int) -> list[Sighting]:
    return [
        Sighting(f"Story {i}", "@ufc", f"https://x.com/ufc/status/{i}", NOW, f"About {i}.", "@ufc")
        for i in range(1, n + 1)
    ]


def _imagine(task: ModelTask) -> dict[str, Any]:
    count = int(task.request.split("Write ")[1].split(" ")[0])
    return {
        "examples": [
            {
                "headline": f"Imagined {i}",
                "excerpt": "A scenario.",
                "label": "unsure",
                "slot": "news_judgment",
            }
            for i in range(count)
        ]
    }


def _label_all(label: str) -> Callable[[ModelTask], dict[str, Any]]:
    def answer(task: ModelTask) -> dict[str, Any]:
        ids = task.schema["properties"]["labels"]["items"]["properties"]["id"]["enum"]
        return {"labels": [{"id": i, "label": label, "slot": "scope_in"} for i in ids]}

    return answer


def _prober(answers: dict[str, Any]) -> tuple[Prober, ScriptedModel]:
    model = ScriptedModel(answers)
    return Prober(Models(model, model)), model


def test_fewer_than_ten_real_are_topped_up_with_hypothetical_ones() -> None:
    prober, model = _prober({"probe.classify": _label_all("want"), "probe.hypothetical": _imagine})
    sweep = lambda profile, now: Found(_sightings(3))  # noqa: E731
    found, problems = find_examples(prober, _profile(), sweep, NOW)
    assert problems == [] and len(found) == 10
    assert [e.id for e in found] == [f"e{i}" for i in range(1, 11)]
    assert [e.kind for e in found] == ["real"] * 3 + ["hypothetical"] * 7
    imagined = found[3]
    # Hypothetical: no source, link or date, never presented as news.
    assert (imagined.source, imagined.url, imagined.published_at) == (None, None, None)
    hypothetical = next(t for t in model.tasks if t.name == "probe.hypothetical")
    assert "1 the profile would want, 3 it would skip, and 3 on a boundary" in hypothetical.request


def test_ten_real_need_no_hypothetical_ones() -> None:
    prober, model = _prober({"probe.classify": _label_all("unsure")})
    found, _ = find_examples(prober, _profile(), lambda p, n: Found(_sightings(14)), NOW)
    assert [e.kind for e in found] == ["real"] * 10
    assert [t.name for t in model.tasks] == ["probe.classify"]
    classify = model.tasks[0]
    assert [d.id for d in classify.data] == ["profile", "examples"]
    assert "Story 1" in classify.data[1].text and "Story 1" not in classify.request


def test_a_failed_sweep_falls_back_to_hypothetical_examples() -> None:
    def broken(profile: BeatProfile, now: datetime) -> Found:
        raise OSError("no network")

    prober, _ = _prober({"probe.hypothetical": _imagine})
    found, problems = find_examples(prober, _profile(), broken, NOW)
    assert [e.kind for e in found] == ["hypothetical"] * 10
    assert problems == ["the trial sweep failed: no network"]


def test_a_failed_classify_still_shows_the_real_ones() -> None:
    prober, _ = _prober({"probe.classify": [], "probe.hypothetical": _imagine})
    found, problems = find_examples(prober, _profile(), lambda p, n: Found(_sightings(2)), NOW)
    assert [e.kind for e in found] == ["real", "real"] + ["hypothetical"] * 8
    assert found[0].label is None and "couldn't sort" in problems[0]


def test_when_everything_fails_there_are_no_examples() -> None:
    prober, _ = _prober({"probe.hypothetical": []})
    found, problems = find_examples(prober, _profile(), lambda p, n: Found([], ["x: down"]), NOW)
    assert found == [] and problems[0] == "x: down" and "hypothetical" in problems[1]


# The session: reacting.


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


def _session(
    home: Home,
    answers: dict[str, Any],
    sightings: list[Sighting] | None = None,
    draft: dict[str, Any] | None = None,
) -> tuple[ProbeSession, ScriptedModel]:
    base: dict[str, Any] = {
        "probe.draft": [draft or _guesses(0.9, **FULL)],
        "probe.ask": lambda task: {"text": "Anything out?", "chips": ["Boxing", "No"]},
        "probe.classify": _label_all("want"),
        "probe.hypothetical": _imagine,
    }
    model = ScriptedModel(base | answers)
    sweep = lambda profile, now: Found(list(sightings or []))  # noqa: E731
    session = ProbeSession.start(ProbeStore(home.engine), BeatLibrary(home),
                                 Prober(Models(model, model)), "Cage Notes", "UFC news", NOW,
                                 sweep=sweep)  # fmt: skip
    return session, model


def _reload(session: ProbeSession, home: Home, model: ScriptedModel) -> ProbeSession:
    return ProbeSession.load(ProbeStore(home.engine), BeatLibrary(home),
                             Prober(Models(model, model)), session.id)  # fmt: skip


def _status(session: ProbeSession) -> str:
    """The status as it is now (a method call can change it, whatever mypy narrowed it to)."""
    return session.status


def _reading(**out: Any) -> dict[str, Any]:
    return {"changes": {}, "contradicts": None, "follow_up": None} | out


def test_when_the_questions_end_the_probe_shows_examples_then_plays_back(home: Home) -> None:
    session, _ = _session(home, {}, _sightings(2))
    assert session.next_question(NOW) is None
    assert _status(session) == "reacting" and len(session.examples) == 10
    session.enough(NOW)
    assert _status(session) == "playback"
    stored = _reload(session, home, ScriptedModel({}))
    assert _status(stored) == "playback" and len(stored.examples) == 10


def test_enough_while_asking_goes_to_the_examples(home: Home) -> None:
    unsure = {k: v for k, v in FULL.items() if k != "scope_out"}
    session, _ = _session(home, {}, draft=_guesses(0.9, **unsure))
    assert session.next_question(NOW) is not None
    session.enough(NOW)
    assert _status(session) == "reacting" and session.questions == []
    # The profile can't make a beat yet (no scope out): no sweep, all hypothetical.
    assert {e.kind for e in session.examples} == {"hypothetical"}


def test_a_reaction_updates_the_profile_as_inferred(home: Home) -> None:
    change = {"scope_out": {"value": ["Boxing", "Betting odds"], "confidence": 0.9}}
    session, model = _session(home, {"probe.react": [_reading(changes=change)]}, _sightings(1))
    session.next_question(NOW)
    session.react("e1", "skip", ["Off topic", "Off topic"], NOW)
    assert session.profile.scope_out.value == ["Boxing", "Betting odds"]
    assert (session.profile.scope_out.state, session.profile.scope_out.confidence) == (
        "inferred", 0.8)  # fmt: skip
    evidence = (session.profile.scope_out.evidence or [])[-1]
    assert (evidence.kind, evidence.ref, evidence.text) == ("reaction", "e1", "skip: Off topic")
    stored = _reload(session, home, model)
    assert (stored.examples[0].reaction, stored.examples[0].reasons) == ("skip", ["Off topic"])
    # The same reaction again: nothing to do, no model call.
    session.react("e1", "skip", ["Off topic"], NOW)
    assert [t.name for t in model.tasks].count("probe.react") == 1
    react = next(t for t in model.tasks if t.name == "probe.react")
    assert [d.id for d in react.data] == ["profile", "answers", "example"]
    assert "Story 1" in react.data[2].text and "Story 1" not in react.request


def test_reactions_are_checked(home: Home) -> None:
    session, _ = _session(home, {}, _sightings(1))
    with pytest.raises(ProbeError, match="isn't showing"):
        session.react("e1", "cover", [], NOW)
    session.next_question(NOW)
    with pytest.raises(ProbeError, match="not a reason"):
        session.react("e1", "cover", ["Off topic"], NOW)
    with pytest.raises(ProbeError, match="cover, maybe or skip"):
        session.react("e1", "love", [], NOW)
    with pytest.raises(ProbeError, match="e99"):
        session.react("e99", "cover", [], NOW)


def test_bad_source_lowers_the_examples_source_and_nothing_raises_it(home: Home) -> None:
    session, _ = _session(home, {"probe.react": lambda task: _reading()}, _sightings(2))
    session.next_question(NOW)
    session.react("e1", "skip", ["Bad source"], NOW)
    sources = session.profile.sources.value
    assert sources and sources.x_watchlist and sources.x_watchlist[0].trust == "low"
    with pytest.raises(ProbeError, match="final"):  # a reaction is final: none stack
        session.react("e1", "cover", ["Good source", "Big news"], NOW)
    session.react("e1", "skip", ["Bad source"], NOW)  # the same one again is a retry
    session.react("e2", "cover", ["Good source", "Big news"], NOW)
    sources = session.profile.sources.value
    assert sources and sources.x_watchlist and sources.x_watchlist[0].trust == "low"


def test_a_contradiction_asks_one_follow_up_then_returns_to_reacting(home: Home) -> None:
    unsure = {k: v for k, v in FULL.items() if k != "scope_out"}
    follow = {"text": "You said boxing is out. Crossover fights too?", "chips": ["Yes", "No"]}
    change = {
        "scope_out": {"value": ["Nothing"], "confidence": 0.9},
        "scope_in": {"value": ["UFC", "PFL", "Crossover boxing"], "confidence": 0.6},
    }
    answers = {
        "probe.update": [
            _guesses(0.9, scope_out=["Boxing"]),
            _guesses(0.9, scope_out=["Boxing, crossovers too"]),
        ],
        "probe.react": [_reading(changes=change, contradicts="q1", follow_up=follow)] * 2,
    }
    session, model = _session(home, answers, _sightings(2), draft=_guesses(0.9, **unsure))
    question = session.next_question(NOW)
    assert question is not None
    session.answer(question.id, "Boxing is out", NOW)
    assert session.next_question(NOW) is None and _status(session) == "reacting"

    session.react("e1", "cover", [], NOW)
    # Never a silent override: the answer's slot stays, the rest of the change applies.
    assert session.profile.scope_out.value == ["Boxing"]
    assert session.profile.scope_in.value == ["UFC", "PFL", "Crossover boxing"]
    assert _status(session) == "asking"
    follow_up = session.question
    assert follow_up is not None and (follow_up.id, follow_up.slot, follow_up.mode) == (
        "q2", "scope_out", "edge_case")  # fmt: skip
    assert _reload(session, home, model).question == follow_up
    session.answer("q2", "Boxing, crossovers too", NOW)
    assert _status(session) == "reacting" and session.next_question(NOW) is None
    # One follow-up per probe: a second contradiction asks nothing.
    session.react("e2", "cover", [], NOW)
    assert _status(session) == "reacting" and len(session.questions) == 2
    assert session.profile.scope_out.value == ["Boxing, crossovers too"]


def test_enough_during_a_follow_up_goes_back_to_the_examples(home: Home) -> None:
    follow = {"text": "Crossovers too?", "chips": ["Yes", "No"]}
    unsure = {k: v for k, v in FULL.items() if k != "scope_out"}
    answers = {
        "probe.update": [_guesses(0.9, scope_out=["Boxing"])],
        "probe.react": [_reading(contradicts="q1", follow_up=follow)],
    }
    session, _ = _session(home, answers, _sightings(1), draft=_guesses(0.9, **unsure))
    question = session.next_question(NOW)
    assert question is not None
    session.answer(question.id, "Boxing", NOW)
    session.next_question(NOW)
    session.react("e1", "cover", [], NOW)
    assert _status(session) == "asking" and session.asked == 1  # a follow-up is extra
    session.enough(NOW)
    assert _status(session) == "reacting" and session.question is None
    session.enough(NOW)
    assert _status(session) == "playback"


def test_a_model_error_on_a_reaction_changes_nothing(home: Home) -> None:
    session, model = _session(home, {"probe.react": []}, _sightings(1))
    session.next_question(NOW)
    before = session.profile
    with pytest.raises(ModelError, match="no scripted answer"):
        session.react("e1", "cover", [], NOW)
    stored = _reload(session, home, model)
    assert stored.examples[0].reaction is None and stored.profile == before


def test_with_no_examples_at_all_the_probe_plays_back_with_a_note(home: Home) -> None:
    session, _ = _session(home, {"probe.hypothetical": []})
    assert session.next_question(NOW) is None
    assert _status(session) == "playback" and session.examples == []
    assert any("No example stories" in p for p in session.problems)


def test_the_dry_run_reads_only_accounts_and_feeds_the_owner_named() -> None:
    x, feeds = Posts(POSTS), Feeds()
    DryRun(x=x, feeds=feeds, env={})(_profile(named_feed=False), NOW)
    assert x.calls == 0 and feeds.urls == []  # the model proposed them: never read
    DryRun(x=x, feeds=feeds, env={})(_profile(), NOW)
    assert x.handles == ["@ufc"] and feeds.urls == ["https://mma.example.com/feed.xml"]
