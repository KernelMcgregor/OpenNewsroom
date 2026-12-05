"""Assignments (spec: Assignments, "research this topic"; ADR 0023).

research: what the beat already has on the topic is looked up in memory first (ADR 0077): its
own evidence, never a lead, really about the topic, shown to the pitch as what we already have.
Then the topic is searched on X (recent search, one page of at most 12 posts, inside
the beat's read budget) and the web (inside the search budget); a source that fails is noted on
the pitch and the rest carry on; everything found is stored as evidence (untrusted data, with the
watchlist's trust for accounts it knows and low trust for anyone else, and web search results as
leads), and the pitch agent comes back with findings, angles and sourcing strength. Nothing is
written yet.

write: the angle the person picks becomes the desk's decision, and the normal pipeline takes over
(what it cites from memory goes in as background, never as the story's own sources):
the desk's rules, threads, the sourcing rule (a lead stays a lead), the writer, the editor pass and
the full verifier. An assigned story always waits in the queue for a person (the publish gate is
for sweeps), and it doesn't count against the daily cap a person asked past.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from newsroom_agents.budget import BudgetedModel, BudgetReached
from newsroom_agents.db_check import Found
from newsroom_agents.desk import DeskDecision
from newsroom_agents.models import Models, ModelUnavailable
from newsroom_agents.pitch import Pitch, Pitcher
from newsroom_agents.prompts import load_prompt
from newsroom_agents.scout import TRUST_ORDER, Candidate, XPost
from newsroom_agents.web_search import WebSearch
from newsroom_core.beatpack import BeatPack
from newsroom_core.home import Home
from newsroom_core.ids import new_story_id
from newsroom_core.pipeline import Pipeline, Result, is_lead
from newsroom_core.queries import BeatDatabase, wire_database
from newsroom_memory.assignments import Assignment, AssignmentStore
from newsroom_memory.evidence import EvidenceItem, EvidenceStore, StoredEvidence, Trust
from newsroom_memory.items import content_words
from newsroom_memory.recall import Recall
from newsroom_memory.usage import UsageLedger

LOOKBACK = timedelta(days=3)
MAX_POSTS, MAX_HITS = 12, 8  # what one assignment reads from X and from the web
MAX_REMEMBERED = 6  # what one assignment shows from memory (ADR 0077)
DATA_QUESTION = "What do the records show about {topic}?"  # asked of the beat's databases
SHARED_WORDS = 3  # words a remembered item shares with the topic (all of a shorter topic's)


class AssignmentError(ValueError):
    pass


Find = Callable[[str, datetime], Found | None]


class TopicSearch(Protocol):
    def search(self, topic: str, since: datetime) -> list[XPost]: ...


def research(
    pack: BeatPack,
    home: Home,
    topic: str,
    now: datetime,
    models: Models,
    x: TopicSearch | None = None,
    web: WebSearch | None = None,
    find: Find | None = None,
) -> Assignment:
    """Search for the topic, store what's found, and pitch it. Sources that fail are skipped
    (the pitch says what was found); a model outage or a spent budget raises. `find` asks the
    beat's databases (default: the ones attached to it, ADR 0071)."""
    topic = " ".join(topic.split())
    if not topic:
        raise AssignmentError("give a topic to research")
    now = now.astimezone(UTC).replace(microsecond=0)
    store = EvidenceStore(home.engine, beat=pack.beat.beat)  # this beat's trust (issue #22)
    kept = _remembered(pack, home, store, topic, now)  # what we already have, first
    budgeted = _budgeted(pack, home, models, now)
    problems: list[str] = []
    data: Found | None = None
    try:  # the beat's databases: a failure costs the data, not the assignment
        if find is None:
            database = BeatDatabase(home, pack.beat.beat, budgeted.strong)
            find = database.find if database.attached() else None
        asked = find(DATA_QUESTION.format(topic=topic), now) if find is not None else None
        if asked is not None and asked.answer is not None and asked.shown:
            data = asked
        elif asked is not None:
            problems.append(f"data: {asked.why or 'the answer held nothing to show'}")
    except (ModelUnavailable, BudgetReached):
        raise
    except Exception as exc:  # said with its type, so a bug isn't mistaken for a bad database
        problems.append(f"data: {type(exc).__name__}: {exc}")
    trust = {w.handle.casefold(): w.trust for w in pack.sources.x_watchlist or []}
    posts: list[EvidenceItem] = []
    hits: list[EvidenceItem] = []
    if x is not None:
        try:
            for post in x.search(topic, now - LOOKBACK)[:MAX_POSTS]:
                known: Trust = trust.get(post.handle.casefold(), "low")
                posts.append(EvidenceItem(post.url, "x_post", known, post.text, post.handle,
                                          None, post.created_at))  # fmt: skip
        except (ModelUnavailable, BudgetReached):
            raise
        except Exception as exc:  # a source failing costs that source, not the assignment
            problems.append(f"x: {exc}")
        problems += [f"x: {w}" for w in getattr(x, "warnings", [])]
    if web is not None:
        try:
            for hit in web.search(topic, LOOKBACK.days)[:MAX_HITS]:
                text = f"{hit.title}\n\n{hit.content}" if hit.content else hit.title
                host = hit.url.split("/")[2].removeprefix("www.") if "//" in hit.url else None
                hits.append(EvidenceItem(hit.url, "search_result", "low", text, host, hit.title,
                                         hit.published_at))  # fmt: skip
        except Exception as exc:
            problems.append(f"web: {exc}")
    items = posts + hits
    ids = list(dict.fromkeys(store.add(item, fetched_at=now) for item in items))
    remembered = [e.id for e in kept if e.id not in ids]  # found again today: today's
    evidence = [e for e in map(store.get, [*remembered, *ids]) if e is not None]
    pitcher = Pitcher(budgeted.strong, load_prompt("pitch"))
    answers = ((data.answer.id, data.shown),) if data is not None else ()
    pitch = pitcher.pitch(pack.beat.beat, topic, evidence, frozenset(remembered), answers)
    assignment_id = new_story_id(now).replace("st_", "as_", 1)
    AssignmentStore(home.engine).add(assignment_id, pack.beat.beat, topic, now,
                                     pitch.to_json() | {"evidence_ids": ids,
                                                        "remembered": remembered,
                                                        # what ran, never the rows (ADR 0071)
                                                        "answers": [data.answer.model_dump(
                                                            mode="json")] if data else [],
                                                        "problems": problems})  # fmt: skip
    found = AssignmentStore(home.engine).get(assignment_id)
    assert found is not None
    return found


def write(
    pack: BeatPack, home: Home, assignment_id: str, angle: int, now: datetime, models: Models
) -> Result:
    """Write the picked angle (1-based) through the normal pipeline."""
    assignments = AssignmentStore(home.engine)
    assignment = assignments.get(assignment_id)
    if assignment is None or assignment.beat != pack.beat.beat:
        raise AssignmentError(f"no assignment {assignment_id} on {pack.beat.beat}")
    if assignment.status != "pitched":
        raise AssignmentError(f"{assignment_id} is {assignment.status}, not waiting for an angle")
    pitch = Pitch.from_json(assignment.pitch)
    if not 1 <= angle <= len(pitch.angles):
        raise AssignmentError(f"{assignment_id} has no angle {angle} "
                              f"(it has {len(pitch.angles)})")  # fmt: skip
    chosen = pitch.angles[angle - 1]
    now = now.astimezone(UTC).replace(microsecond=0)
    store = EvidenceStore(home.engine, beat=pack.beat.beat)
    memory = set(assignment.pitch.get("remembered") or [])
    answers = [a for a in assignment.pitch.get("answers") or []
               if a.get("id") in chosen.evidence_ids]  # fmt: skip
    data = {a["id"] for a in assignment.pitch.get("answers") or []}
    background = tuple(e for e in chosen.evidence_ids if e in memory)
    fresh = [e for e in chosen.evidence_ids if e not in memory and e not in data]
    evidence = [e for e in map(store.get, fresh) if e is not None]
    if not evidence and background:
        raise AssignmentError(f"angle {angle} rests only on what we already had: research found "
                              "nothing new to report it from")  # fmt: skip
    if not evidence:
        raise AssignmentError(f"angle {angle} has no source found now: the beat's data backs a "
                              "story, it doesn't make one" if answers else
                              f"angle {angle} has no source found now")  # fmt: skip
    texts = [assignment.topic, chosen.angle, *(e.item.text for e in evidence)]
    mentioned = {m.entity_id for t in texts for m in pack.index.find_mentions(t)}
    # A watched account's own post is about it, named or not (as the scout counts it).
    authors = {pack.index.resolve(e.item.source) for e in evidence
               if e.item.kind == "x_post" and e.item.source}  # fmt: skip
    entities = sorted(mentioned | {a for a in authors if a})
    seen = [e.item.published_at or now for e in evidence] or [now]
    candidate = Candidate(tuple(entities), tuple(e.id for e in evidence), min(seen), max(seen),
                          max((e.item.trust for e in evidence), key=TRUST_ORDER.__getitem__,
                              default="low"))  # fmt: skip
    decision = DeskDecision("pitch", f"assigned: {assignment.topic}", chosen.story_type,  # type: ignore[arg-type]
                            chosen.angle, None, candidate.evidence_ids)  # fmt: skip
    budgeted = _budgeted(pack, home, models, now)
    pipeline = Pipeline.open(pack, home.engine, budgeted.small, budgeted.strong,
                             judge=budgeted.strong, editor=budgeted.strong,
                             notes=budgeted.small, outline=budgeted.strong,
                             humanize=budgeted.strong, perspectives=budgeted.strong)  # fmt: skip
    wire_database(pipeline, home, pack.beat.beat, budgeted.strong)  # ADR 0071
    result = pipeline.process(
        candidate, now, decision=decision, remembered=background, answers=answers
    )  # read again before writing (ADR 0071)
    if result.story_id is not None:
        assignments.mark(assignment_id, "written", result.story_id)
    return result


def _remembered(
    pack: BeatPack, home: Home, store: EvidenceStore, topic: str, now: datetime
) -> list[StoredEvidence]:
    """This beat's evidence on the topic, kept before now, at most MAX_REMEMBERED: found by
    Recall (keyword, and the topic's names through the beat's aliases) and really about it (an
    entity it names, or SHARED_WORDS of its words, all of a shorter topic's); never a web search
    result or a low-trust post, as this beat rates them."""
    words = content_words(topic)
    if not words:
        return []
    beat = pack.beat.beat
    found = Recall(home.engine).search(topic, now, beat=beat, beats=[beat], kinds=["evidence"],
                                       names=pack.index, limit=MAX_REMEMBERED * 4)  # fmt: skip
    need = min(SHARED_WORDS, len(words))
    kept: list[StoredEvidence] = []
    for passage in found:
        e = store.get(passage.ref)
        if (e is None or passage.informs_only or e.fetched_at is None or e.fetched_at >= now
                or is_lead(e)):  # fmt: skip
            continue
        named = any(f in ("entities", "keyword+entity") for f in passage.found_by)
        if named or len(words & content_words(f"{e.item.title or ''} {e.item.text}")) >= need:
            kept.append(e)
        if len(kept) >= MAX_REMEMBERED:
            break
    return kept


def _budgeted(pack: BeatPack, home: Home, models: Models, now: datetime) -> Models:
    usage, limit = UsageLedger(home.engine), pack.beat.budget.llm_usd_per_day
    small, strong = (BudgetedModel(m, usage, pack.beat.beat, limit, now=lambda: now)
                     for m in (models.small, models.strong))  # fmt: skip
    return Models(small, strong)
