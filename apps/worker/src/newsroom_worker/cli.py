"""The `newsroom` command line."""

import argparse
import getpass
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from newsroom_agents.embeddings import QUERY_TIMEOUT_S, open_embedder
from newsroom_agents.models import ModelError, Models, open_models
from newsroom_agents.probe import REASONS, Prober, Reaction
from newsroom_agents.scout import FixtureXSource
from newsroom_agents.voices import list_voices
from newsroom_agents.web_search import SearchError, TavilySearch, WebSearch
from newsroom_agents.x_api import XApiError, XApiSource
from newsroom_connectors import FactSourceError
from newsroom_connectors.dictionary import to_review
from newsroom_connectors.sql.introspect import table_name
from newsroom_core.assignments import AssignmentError, TopicSearch, research, write
from newsroom_core.beat_settings import BeatSettings, change, overlay, view
from newsroom_core.beatpack import BeatPack, BeatPackError, find_pack, load_beat
from newsroom_core.beats import BeatLibrary, StaleBeat, check_data
from newsroom_core.connections import (
    ConnectionProblem,
    Connections,
    DatabaseCheck,
    SchemaReport,
    StaleDictionary,
    Usage,
    check_connection,
    read_only_role_sql,
    where,
)
from newsroom_core.fact_history import claim_states, unrecorded
from newsroom_core.home import DEFAULT_HOME, Home, home_root, open_home
from newsroom_core.probe.examples import DryRun
from newsroom_core.probe.generate import ProfileError, save_profile
from newsroom_core.probe.playback import describe
from newsroom_core.probe.session import ProbeError, ProbeSession
from newsroom_core.probe.settings import SettingsError as ChosenSettingsError
from newsroom_core.queue import Queue, QueueError, open_queue
from newsroom_core.recheck import recheck_now
from newsroom_core.run import GATE_ON, RunReport, run_once, write_by_hand, write_ready
from newsroom_core.safeyaml import safe_load
from newsroom_core.scheduler import BeatLocked, Scheduler, beat_lock
from newsroom_core.settings import (
    GROUPS,
    SETTINGS_FILE,
    SettingsError,
    apply_settings,
    current,
    hint,
    redact,
    redact_database,
    save_settings,
)
from newsroom_core.storyfile import StoryFileError, render_story
from newsroom_core.work import Step, data_work
from newsroom_memory.assignments import Assignment, AssignmentStore
from newsroom_memory.connections import StructureChange
from newsroom_memory.events import EventLog
from newsroom_memory.ledger import StoryLedger
from newsroom_memory.probes import ProbeStore
from newsroom_memory.research import Research, ResearchStore
from newsroom_memory.suggestions import Suggestions
from newsroom_memory.usage import UsageLedger
from newsroom_schema import BeatProfile
from newsroom_schema.beat_profile import Settings
from newsroom_schema.connection import Connection
from newsroom_schema.database_samples import DatabaseSamples
from newsroom_schema.database_schema import DatabaseSchema
from newsroom_schema.dictionary import Dictionary

# Research older than this is marked stale: facts about the present move (ADR 0044).
STALE = timedelta(hours=24)
EXIT_CODES = "exit codes: 0 valid, 1 problems found, 2 usage error, 3 pack not found"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="newsroom", description="A self-hosted AI newsroom.")
    commands = parser.add_subparsers(dest="command", required=True)

    beat = commands.add_parser("beat", help="the newsroom's beats, and beat pack folders")
    beat_commands = beat.add_subparsers(dest="beat_command", required=True)
    validate = beat_commands.add_parser(
        "validate", help="check a beat pack and its data", epilog=EXIT_CODES
    )
    validate.add_argument(
        "pack", help="a beat name (e.g. city-hall), or a folder path (e.g. ./my-pack)"
    )
    _beats_dir_option(validate)
    _home_option(validate)
    listed_beats = beat_commands.add_parser("list", help="the newsroom's beats")
    imported = beat_commands.add_parser(
        "import", help="add a beat pack folder to the newsroom (its files are copied in)"
    )
    imported.add_argument("folder", type=Path)
    imported.add_argument("--replace", action="store_true", help="replace a beat of that name")
    exported = beat_commands.add_parser("export", help="write a beat as a pack folder, to share")
    exported.add_argument("slug")
    exported.add_argument("folder", type=Path, help="the folder to write <slug>/ into")
    removed = beat_commands.add_parser(
        "remove", help="remove a beat (its stories, memory and data files are kept)"
    )
    removed.add_argument("slug")
    probe = beat_commands.add_parser(
        "probe", help="set up a new beat by answering a few questions (or --from a profile)"
    )
    probe.add_argument("name", nargs="?", help='the beat\'s name, e.g. "Cage Notes"')
    probe.add_argument("--description", default="", help="the beat in your own words")
    probe.add_argument(
        "--from",
        dest="from_profile",
        type=Path,
        help="save a beat from a profile file you trust (its confirmations stand), no questions",
    )
    probe.add_argument(
        "--offline",
        action="store_true",
        help="no trial sweep for example stories: hypothetical examples only",
    )
    # The step-1 settings (ADR 0052): each one given is yours, and never asked about.
    _setting_options(probe.add_argument_group("settings (each one you give is yours, never "
                                              "asked about)"))  # fmt: skip
    settings = beat_commands.add_parser(
        "settings", help="a beat's settings; change them with the same flags as probe"
    )
    settings.add_argument("slug")
    _setting_options(
        settings.add_argument_group(
            "changes (each one given is saved, the rest kept; --quiet off clears quiet hours)"
        )
    )
    for sub in (listed_beats, imported, exported, removed, probe, settings):
        _home_option(sub)
    _beats_dir_option(listed_beats)

    run = commands.add_parser("run", help="sweep a beat: find, write and verify stories")
    run.add_argument("pack", help="a beat name (e.g. city-hall), or a folder path")
    run.add_argument(
        "--once",
        action="store_true",
        help="one sweep now, then exit (default: keep sweeping on the beat's schedule)",
    )
    run.add_argument(
        "--offline", action="store_true", help="skip RSS feeds and live X (recorded posts only)"
    )
    run.add_argument(
        "--hours",
        type=float,
        default=None,
        help="with --once: how far back to look (default: since the last full read, up to a day)",
    )
    _home_option(run)
    _beats_dir_option(run)

    assign = commands.add_parser("assign", help="research a topic you assign, then pick an angle")
    assign_commands = assign.add_subparsers(dest="assign_command", required=True)
    new = assign_commands.add_parser("new", help="research a topic and come back with a pitch")
    new.add_argument("pack", help="a beat name (e.g. city-hall), or a folder path")
    new.add_argument("topic", help="what to research, in your words")
    new.add_argument("--offline", action="store_true", help="the pack's recorded posts only")
    listed = assign_commands.add_parser("list", help="assignments, newest first")
    shown = assign_commands.add_parser("show", help="an assignment's pitch")
    shown.add_argument("assignment_id")
    pick = assign_commands.add_parser("pick", help="write a pitched angle through the pipeline")
    pick.add_argument("assignment_id")
    pick.add_argument("angle", type=int, help="the angle's number in the pitch")
    for sub in (new, listed, shown, pick):
        _home_option(sub)
    for sub in (new, pick):
        _beats_dir_option(sub)

    queue = commands.add_parser("queue", help="the stories waiting for a person")
    queue_commands = queue.add_subparsers(dest="queue_command", required=True)
    listing = queue_commands.add_parser("list", help="stories waiting for approval")
    show = queue_commands.add_parser("show", help="a story, its checks and its history")
    show.add_argument("story_id")
    written = queue_commands.add_parser(
        "write", help="write a story that waits as ready to write (auto-write off)"
    )
    written.add_argument("story_id")
    written.add_argument(
        "--outline",
        type=Path,
        help="a JSON file with your edit of the stored outline: {lede, points: [{text, via}]}",
    )
    approve = queue_commands.add_parser(
        "approve", help="re-verify against today's data, then publish"
    )
    approve.add_argument("story_id")
    approve.add_argument(
        "--despite-problems",
        action="store_true",
        help="approve even though the verifier still reports problems (recorded with your name)",
    )
    reject = queue_commands.add_parser("reject", help="reject a story (its evidence is freed)")
    reject.add_argument("story_id")
    reject.add_argument("--reason", required=True)
    retract = queue_commands.add_parser(
        "retract",
        help="retract a claim of a story that went out: never current again, kept as "
        "history (ADR 0074); the story's copy isn't changed",
    )
    retract.add_argument("story_id")
    retract.add_argument("claim", type=int, help="the claim's number, as `queue show` lists them")
    retract.add_argument("--reason", required=True)
    remember = queue_commands.add_parser(
        "remember",
        help="record a story's claims in the facts ledger again, after one failed to record "
        "(`queue show` lists them); a claim already kept is left as it is (ADR 0074)",
    )
    remember.add_argument("story_id")
    clear = queue_commands.add_parser(
        "clear-channel", help="forget a failed channel so the next approval posts to it again"
    )
    clear.add_argument("story_id")
    clear.add_argument("channel")
    export = queue_commands.add_parser(
        "export", help="write a live story's markdown copy to the home's stories/ again"
    )
    export.add_argument("story_id")
    drafted = queue_commands.add_parser(
        "draft", help="save your own story for one that waits as ready to write (I'll write it)"
    )
    drafted.add_argument("story_id")
    drafted.add_argument("--headline", required=True)
    drafted.add_argument("--dek", default=None)
    drafted.add_argument("--body-file", type=Path, required=True, help="the story, in markdown")
    drafted.add_argument("--by", default=getpass.getuser(), help="who wrote it (default: you)")
    for sub in (listing, show, written, drafted, approve, reject, retract, remember, clear, export):
        _home_option(sub)
        _beats_dir_option(sub)
    for sub in (approve, reject, retract, clear):
        sub.add_argument("--by", default=getpass.getuser(), help="who is deciding (default: you)")

    memory = commands.add_parser("memory", help="the newsroom's memory (ADR 0075)")
    memory_commands = memory.add_subparsers(dest="memory_command", required=True)
    reindex_command = memory_commands.add_parser(
        "reindex",
        help="build the keyword index again from every story, note, fetched item "
        "and fact stored (after an upgrade, or to repair it)",
    )
    _home_option(reindex_command)
    search_command = memory_commands.add_parser(
        "search", help="what memory has on a question, each passage with its labels"
    )
    search_command.add_argument("query")
    search_command.add_argument(
        "--beat",
        default=None,
        help="the asking beat: its aliases resolve names in the query, "
        "and its trust decides what only informs (without one, everything only informs)",
    )
    search_command.add_argument("--entity", action="append", default=[],
                                help="an entity id to link on (repeat for several)")  # fmt: skip
    search_command.add_argument("--limit", type=int, default=10,
                                help="how many passages (1 to 100, default 10)")  # fmt: skip
    _home_option(search_command)
    _beats_dir_option(search_command)
    embed_command = memory_commands.add_parser(
        "embed",
        help="embed what was used now, with NEWSROOM_EMBEDDING_MODEL (sweeps do this "
        "after their stories are queued)",
    )
    embed_command.add_argument("--limit", type=int, default=100,
                               help="how many items at most (1 to 1000, default 100)")  # fmt: skip
    _home_option(embed_command)
    questions_command = memory_commands.add_parser(
        "questions",
        help="what stories' research left open, kept on the entities it's about (ADR 0079)",
    )
    questions_command.add_argument("--beat", default=None, help="one beat (default: every beat)")
    questions_command.add_argument("--entity", action="append", default=None,
                                   help="an entity id (repeat for several)")  # fmt: skip
    _home_option(questions_command)
    leads_command = memory_commands.add_parser(
        "leads",
        help="follow-up leads memory found: new evidence that says other than what we "
        "published (ADR 0079)",
    )
    leads_command.add_argument("--beat", default=None, help="one beat (default: every beat)")
    settle_lead_group = leads_command.add_mutually_exclusive_group()
    settle_lead_group.add_argument("--done", type=int, metavar="ID",
                                   help="mark a lead used")  # fmt: skip
    settle_lead_group.add_argument(
        "--dismiss", type=int, metavar="ID",
        help="dismiss a lead; an answer's question opens again",
    )  # fmt: skip
    _home_option(leads_command)
    trim_command = memory_commands.add_parser(
        "trim",
        help="uncited X posts older than NEWSROOM_UNCITED_X_MONTHS lose their text now "
        "(full sweeps do this once a day; ADR 0078)",
    )
    trim_command.add_argument("--dry-run", action="store_true",
                              help="say how many would be trimmed, and trim nothing")  # fmt: skip
    _home_option(trim_command)
    import_command = memory_commands.add_parser(
        "import",
        help="past coverage into a beat's memory, so it isn't empty on day one: a feed (URL or "
        "file) or a folder of Markdown, text and HTML files (ADR 0078)",
    )
    import_command.add_argument("beat")
    import_command.add_argument("--from", dest="source", required=True,
                                help="a feed URL, a feed file, or a folder")  # fmt: skip
    _home_option(import_command)
    _beats_dir_option(import_command)

    voices = commands.add_parser("voices", help="the voice presets a beat can start from")
    voices.add_subparsers(dest="voices_command", required=True).add_parser(
        "list", help="each preset, what it sounds like, and its example"
    )

    serve = commands.add_parser("serve", help="the desk API for the web UI, on this machine only")
    serve.add_argument("--port", type=int, default=8210, help="port on 127.0.0.1 (default 8210)")
    _home_option(serve)
    _beats_dir_option(serve)

    desk = commands.add_parser(
        "desk", help="open the desk: the web app and its API together, in your browser"
    )
    desk.add_argument("--dev", action="store_true", help="the web app's dev server (contributors)")
    desk.add_argument("--no-open", action="store_true", help="don't open a browser tab")
    _home_option(desk)
    _beats_dir_option(desk)

    configured = commands.add_parser(
        "settings", help="API keys and model access, saved privately in the home (ADR 0037)"
    )
    settings_commands = configured.add_subparsers(dest="settings_command", required=True)
    listed_settings = settings_commands.add_parser("list", help="every setting (secrets masked)")
    set_setting = settings_commands.add_parser("set", help="save a setting")
    set_setting.add_argument("key")
    set_setting.add_argument(
        "value", nargs="?", help="the value (leave it out to type it hidden, off your history)"
    )
    unset_setting = settings_commands.add_parser("unset", help="clear a saved setting")
    unset_setting.add_argument("key")
    for sub in (listed_settings, set_setting, unset_setting):
        _home_option(sub)

    connect = commands.add_parser(
        "connect", help="the newsroom's databases, read-only (docs/memory.md; ADR 0068)"
    )
    connect_commands = connect.add_subparsers(dest="connect_command", required=True)
    added = connect_commands.add_parser(
        "add", help="connect a SQLite file or a Postgres database (a password is asked, hidden)"
    )
    added.add_argument("name", help="a-z, 0-9 and _, e.g. mma")
    where = added.add_mutually_exclusive_group(required=True)
    where.add_argument("--sqlite", metavar="FILE", help="a SQLite database file")
    where.add_argument("--postgres", action="store_true", help="a Postgres database")
    added.add_argument("--host")
    added.add_argument("--port", type=int)
    added.add_argument("--database")
    added.add_argument("--user", help="a read-only user (the SQL to make one is shown)")
    added.add_argument(
        "--sslmode", choices=["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
    )
    added.add_argument(
        "--url",
        action="store_true",
        help="give a whole postgresql:// URL instead of the fields (asked, hidden)",
    )
    added.add_argument("--no-password", action="store_true", help="the server asks for none")
    tested = connect_commands.add_parser(
        "test", help="open it, list what it sees, check it's read-only"
    )
    tested.add_argument("name")
    listed_connections = connect_commands.add_parser("list", help="the newsroom's connections")
    shown_schema = connect_commands.add_parser(
        "schema", help="read and show its tables, columns and keys (never a value)"
    )
    shown_schema.add_argument("name")
    checked_schema = connect_commands.add_parser(
        "check",
        help="read its structure again and say what changed since the last check (exit 2 "
        "if anything did; each change is reported once, then it's the new baseline, and kept "
        "for your review: until then claims on what it touched go to a person, ADR 0072)",
    )
    checked_schema.add_argument("name", nargs="?")
    checked_schema.add_argument("--all", action="store_true", help="check every connection")
    checked_schema.add_argument(
        "--reviewed",
        action="store_true",
        help="you've reviewed its open changes: claims on them can pass again (their "
        "meanings may still need confirming)",
    )
    usage = connect_commands.add_parser(
        "usage", help="what the owner's choices leave usable, and the joins they break"
    )
    usage.add_argument("name")
    sampling = connect_commands.add_parser(
        "sampling", help="turn sampling on or off for the whole connection (off: nothing is read)"
    )
    sampling.add_argument("name")
    sampling.add_argument("state", choices=["on", "off"])
    excluded = connect_commands.add_parser(
        "exclude", help="exclude a table: never sampled, never queried, as if it didn't exist"
    )
    excluded.add_argument("name")
    excluded.add_argument("table")
    included = connect_commands.add_parser("include", help="include an excluded table again")
    included.add_argument("name")
    included.add_argument("table", nargs="?")
    included.add_argument("--all", action="store_true", dest="everything",
                          help="include every table and switch every column back on")  # fmt: skip
    column = connect_commands.add_parser(
        "column", help="switch a column's sampling on or off (off: never sampled or queried)"
    )
    column.add_argument("name")
    column.add_argument("column", help="table.column")
    column.add_argument("state", choices=["on", "off"])
    sampled = connect_commands.add_parser(
        "sample",
        help="sample its usable columns: a few values each, and min and max for numbers and "
        "dates (only once sampling is on; switched-off columns never)",
    )
    sampled.add_argument("name")
    sampled.add_argument("--show", action="store_true", help="show the last samples, read nothing")
    attached = connect_commands.add_parser(
        "attach", help="let a beat use it: all it leaves usable, or only --table ones"
    )
    attached.add_argument("name")
    attached.add_argument("beat")
    attached.add_argument("--table", action="append", dest="tables",
                          help="a table the beat may read, with its schema on Postgres "
                          "(ufc.fighters); repeat for more")  # fmt: skip
    attached.add_argument("--schema", action="append", dest="schemas",
                          help="Postgres: every table in this schema, now and later")  # fmt: skip
    detached = connect_commands.add_parser("detach", help="stop a beat using it")
    detached.add_argument("name")
    detached.add_argument("beat")
    meanings = connect_commands.add_parser(
        "meanings", help="what each table and column means, inferred or confirmed (ADR 0070)"
    )
    meanings.add_argument("name")
    meanings.add_argument("--import", dest="import_from", type=Path,
                          help="read a dictionary.yaml back, as reviewed")  # fmt: skip
    described = connect_commands.add_parser(
        "describe",
        help="have the model draft what each usable table and column means, from the structure "
        "and samples (inferred; your confirmed meanings are never overwritten, only suggested)",
    )
    described.add_argument("name")
    described.add_argument(
        "--changed",
        action="store_true",
        help="only what open schema changes touched, and the tables joined to it (ADR 0072)",
    )
    meaning = connect_commands.add_parser(
        "meaning", help="say what a table or column means: confirmed, as yours"
    )
    meaning.add_argument("name")
    meaning.add_argument("target", help="table or table.column (schema.table.column on "
                         "Postgres; a name with a dot in it can't be named)")  # fmt: skip
    meaning.add_argument("--meaning", help="a column's meaning, in plain words")
    meaning.add_argument("--unit", help="a column's unit: kg, USD, minutes")
    meaning.add_argument("--null-means", dest="null_means", help="what an empty value means")
    meaning.add_argument("--description", help="what a table holds")
    meaning.add_argument("--kind", choices=["records", "log", "state", "model_output"],
                         help="a table's kind")  # fmt: skip
    confirmed = connect_commands.add_parser("confirm", help="agree with an inferred meaning")
    confirmed.add_argument("name")
    confirmed.add_argument("target")
    suggestion = connect_commands.add_parser(
        "suggestion", help="take or leave a suggested change to a confirmed meaning"
    )
    suggestion.add_argument("name")
    suggestion.add_argument("target")
    suggestion.add_argument("choice", choices=["accept", "dismiss"])
    examples = connect_commands.add_parser(
        "examples",
        help="the owner's example claims with the SQL that checks each, given to write-sql for "
        "claims like them (ADR 0071); add one with --claim and --sql, forget one with --remove",
    )
    examples.add_argument("name")
    examples.add_argument("--claim", help="an example claim, as a story would say it")
    examples.add_argument("--sql", help="the one plain SELECT that checks it")
    examples.add_argument("--remove", type=int, metavar="N", help="forget example N, as listed")
    rechecked = connect_commands.add_parser(
        "recheck",
        help="read again the database answers published stories of the last month rest on, and "
        "suggest a correction or follow-up where one changed (ADR 0072); --on or --off sets the "
        "nightly run (off unless you turn it on)",
    )
    rechecked.add_argument("name")
    switched = rechecked.add_mutually_exclusive_group()
    switched.add_argument("--on", action="store_true", help="re-check each night")
    switched.add_argument("--off", action="store_true", help="stop the nightly re-check")
    switched.add_argument("--list", action="store_true",
                          help="what the re-check suggests that waits for a person")  # fmt: skip
    dropped = connect_commands.add_parser("remove", help="forget a connection and its password")
    dropped.add_argument("name")
    for sub in (added, tested, listed_connections, dropped, shown_schema, checked_schema, usage,
                sampling, excluded, included, column, sampled, attached, detached, meanings,
                meaning, confirmed, suggestion, described, examples, rechecked):  # fmt: skip
        _home_option(sub)

    args = parser.parse_args(argv)
    if args.command == "voices":
        return run_voices()
    if args.command == "memory":
        return run_memory(args)
    if args.command == "settings":
        return run_settings(args)
    if args.command == "connect":
        return run_connect(args)
    if args.command == "serve":
        return run_serve(args)
    if args.command == "desk":
        return run_desk_command(args)
    if args.command == "beat":
        if args.beat_command == "validate":
            return validate_beat(args.pack, args.beats_dir, args.home)
        if args.beat_command == "probe":
            return run_probe(args)
        if args.beat_command == "settings":
            return run_beat_settings(args)
        return run_beat_command(args)
    if args.command == "run":
        return run_beat(args)
    if args.command == "assign":
        return run_assign(args)
    return run_queue(args)


def _setting_options(chosen: "argparse._ArgumentGroup") -> None:
    """The step-1 settings' flags, for `beat probe` and `beat settings` alike."""
    chosen.add_argument("--voice", help="a voice preset (see: newsroom voices list)")
    chosen.add_argument(
        "--sample",
        dest="voice_samples",
        action="append",
        type=Path,
        metavar="FILE",
        help="a custom voice instead of a preset: a file of writing you like; give 2 to 5",
    )
    chosen.add_argument("--audience", help="who the stories are for")
    chosen.add_argument(
        "--line", dest="editorial_line", help='the editorial line in your words; "" for neutral'
    )
    chosen.add_argument(
        "--single-source-briefs",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="one medium-trust outlet makes a short story",
    )
    chosen.add_argument(
        "--auto-write",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="write stories straight after research (default) or wait",
    )
    chosen.add_argument(
        "--humanize",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="a line edit for drafts with AI tells (default on)",
    )
    chosen.add_argument(
        "--depth",
        dest="research_depth",
        choices=("quick", "standard", "deep"),
        help="research before writing: quick, standard (default) or deep (ADR 0060)",
    )
    chosen.add_argument(
        "--sides",
        dest="research_perspectives",
        choices=("full_picture", "lean_to_line", "mostly_our_side"),
        help="at deep, which sides to look from (default full_picture)",
    )
    chosen.add_argument(
        "--every",
        dest="schedule",
        help='full sweeps: hours (1, 3, 6, 12) or a cron, e.g. "0 */3 * * *"',
    )
    chosen.add_argument("--stories-per-day", dest="max_stories_per_day", type=int)
    chosen.add_argument(
        "--fast-lane",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="poll the watchlist between sweeps",
    )
    chosen.add_argument(
        "--fast-lane-every",
        dest="fast_lane_minutes",
        type=int,
        choices=[5, 15, 30],
        help="minutes between fast-lane checks (default 15)",
    )
    chosen.add_argument("--timezone", help="the schedule's time zone, e.g. Europe/London")
    chosen.add_argument(
        "--quiet", dest="quiet_hours", metavar="HH:MM-HH:MM", help="no sweeps in this window"
    )
    chosen.add_argument(
        "--approval",
        choices=["queue", "auto_after_checks"],
        help="queue: you approve everything (default); auto_after_checks: "
        "clean stories publish on their own",
    )
    chosen.add_argument(
        "--breaking",
        dest="breaking_approval",
        choices=["wait", "follow"],
        help="with auto_after_checks: breaking stories always wait for you (default) or follow "
        "the approval setting",
    )
    chosen.add_argument(
        "--channel",
        dest="publish",
        action="append",
        choices=["site_markdown", "x_thread", "webhook"],
        help="where approved stories go; repeat for more (default: site)",
    )


def run_connect(args: argparse.Namespace) -> int:
    """`newsroom connect add|test|list|remove|schema|check` (ADR 0068, 0069): database
    connections, read-only; `schema` and `check` read their structure, never a value. A
    password or URL is asked for hidden and kept in the home's settings.env, never echoed."""
    home = open_home(args.home)
    connections = Connections(home)
    try:
        if args.connect_command == "list":
            names = connections.names()
            if not names:
                print("no connections yet: newsroom connect add NAME --sqlite FILE | --postgres")
            for name in names:
                c = connections.get(name)
                open_changes = connections.changes(name, open_only=True)
                drift = f"  schema changed: {_to_review(open_changes)}" if open_changes else ""
                nightly = "  re-checked nightly" if c.recheck else ""
                print(f"{name}  {c.kind}  {where(c)}{nightly}{drift}")
            return 0
        if args.connect_command == "remove":
            if not connections.remove(args.name):
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            print(f"{args.name}: removed, with its saved password")
            return 0
        if args.connect_command in ("usage", "sampling", "exclude", "include", "column"):
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            now = datetime.now(UTC)
            if args.connect_command == "sampling":
                connections.set_sampling(args.name, args.state == "on", now)
            elif args.connect_command == "exclude":
                connections.exclude_table(args.name, args.table, now)
            elif args.connect_command == "include" and args.everything == bool(args.table):
                print("name a table, or --all for the whole connection", file=sys.stderr)
                return 2
            elif args.connect_command == "include" and args.everything:
                connections.include_everything(args.name, now)
            elif args.connect_command == "include":
                connections.include_table(args.name, args.table, now)
            elif args.connect_command == "column":
                connections.switch_column(args.name, args.column, args.state == "on", now)
            _print_usage(connections.usage(args.name))
            for access in connections.beats(args.name):
                picked = [*(f"schema {s}" for s in access.schemas or ()), *(access.tables or ())]
                chosen = ", ".join(picked) if picked else "all usable tables"
                print(f"beat {access.beat}: {chosen}")
            return 0
        if args.connect_command == "check":
            return _check(connections, args)
        if args.connect_command == "recheck":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            now = datetime.now(UTC)
            if args.list:
                waiting = [s for s in Suggestions(home.engine).open() if s.connection == args.name]
                if not waiting:
                    print(f"{args.name}: nothing waits")
                for s in waiting:
                    kind = s.kind.replace("_", "-")
                    print(f"{s.id}. {kind} for {s.story_id} ({s.found:%Y-%m-%d}): {s.detail}")
                return 0
            if args.on or args.off:
                connections.set_recheck(args.name, args.on, now)
                print(f"{args.name}: nightly re-check {'on' if args.on else 'off'}")
                return 0
            said = recheck_now(home, args.name, now)
            if said is None:
                print("a re-check is running in a sweep now: try again shortly", file=sys.stderr)
                return 1
            print("\n".join(said) if said else f"{args.name}: nothing changed under a published "
                  "story")  # fmt: skip
            return 0
        if args.connect_command == "schema":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            # Looking isn't checking: only `check` moves the baseline a later check compares to.
            report = connections.read_schema(args.name, datetime.now(UTC), keep=False)
            _print_schema(report.schema)
            return 0
        if args.connect_command == "describe":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            if args.changed and not connections.policy(args.name).sampling:
                print(f"{args.name}: turn on sampling first: meanings are drafted from what it "
                      "holds", file=sys.stderr)  # fmt: skip
                return 1
            if args.changed and not connections.reinterpret_scope(args.name):
                print(f"{args.name}: nothing usable to redraft: no open change touches a usable "
                      "table (new names wait for your review)")  # fmt: skip
                return 0
            try:
                strong = open_models().strong
                if args.changed:
                    done = connections.reinterpret(args.name, strong, datetime.now(UTC))
                    if done is None:  # what changed was hidden since: nothing left to redraft
                        print(f"{args.name}: nothing usable to redraft")
                        return 0
                    dictionary, described = done
                else:
                    dictionary, described = connections.draft_meanings(
                        args.name, strong, datetime.now(UTC)
                    )
            except ModelError as exc:  # its text can echo a key or sampled data
                print(f"{args.name}: {redact(redact_database(home.root, str(exc)))}",
                      file=sys.stderr)  # fmt: skip
                return 1
            _print_dictionary(dictionary)
            if described.missing:
                print(f"note: left out by the model: {', '.join(described.missing)}")
            if described.dropped:
                print("note: the model described what it wasn't shown, dropped (a sign of text "
                      f"in the data giving it orders): {', '.join(described.dropped)}")  # fmt: skip
            if described.quoted:
                print("note: named a value from the data, so dropped for you to write: "
                      f"{', '.join(described.quoted)}")  # fmt: skip
            print(f"kept in {connections.dictionary_file(args.name)}")
            return 0
        if args.connect_command in ("meanings", "meaning", "confirm", "suggestion"):
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            now = datetime.now(UTC)
            if args.connect_command == "meanings" and args.import_from:
                connections.import_dictionary(args.name, args.import_from, now)
            elif args.connect_command == "meaning":
                fields = ("meaning", "unit", "null_means", "description", "kind")
                values = {f: getattr(args, f) for f in fields if getattr(args, f) is not None}
                if not values:
                    print("say what it means: --meaning, --unit, --null-means, --description "
                          "or --kind", file=sys.stderr)  # fmt: skip
                    return 2
                connections.describe(args.name, args.target, now, **values)
            elif args.connect_command == "confirm":
                connections.confirm_meaning(args.name, args.target, now)
            elif args.connect_command == "suggestion":
                connections.settle_suggestion(args.name, args.target, args.choice == "accept", now)
            _print_dictionary(connections.dictionary(args.name))
            print(f"kept in {connections.dictionary_file(args.name)}")
            return 0
        if args.connect_command == "examples":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            now = datetime.now(UTC)
            if args.remove is not None and (args.claim or args.sql):
                print("either add an example or remove one, not both", file=sys.stderr)
                return 2
            if args.remove is not None:
                connections.remove_example(args.name, args.remove, now)
            elif args.claim or args.sql:
                if not (args.claim and args.sql):
                    print("an example needs both --claim and --sql", file=sys.stderr)
                    return 2
                connections.add_example(args.name, args.claim, args.sql, now)
            listed = connections.dictionary(args.name).examples or []
            if not listed:
                print("no examples yet")
            for n, example in enumerate(listed, 1):
                flag = f"  (not used: {example.flag})" if example.flag else ""
                print(f"{n}. {example.claim}{flag}\n   {' '.join(example.sql.split())}")
            return 0
        if args.connect_command in ("attach", "detach"):
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            if args.connect_command == "detach":
                if not connections.detach(args.name, args.beat):
                    print(f"{args.name} isn't attached to {args.beat}", file=sys.stderr)
                    return 3
                print(f"{args.name}: detached from {args.beat}")
                return 0
            access = connections.attach(args.name, args.beat, datetime.now(UTC), args.tables,
                                        args.schemas)  # fmt: skip
            print(f"{args.name}: attached to {args.beat}")
            for table, columns in sorted(access.usable.items()):
                print(f"  {table}: {', '.join(columns)}")
            for note in access.notes:
                print(f"note: {note}")
            return 0
        if args.connect_command == "sample":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            if args.show:
                kept = connections.samples(args.name)
                if kept is None:
                    print(f"{args.name}: not sampled yet (newsroom connect sample {args.name})")
                    return 0
                print(f"taken {kept[0]:%Y-%m-%d %H:%M} UTC")
                _print_samples(kept[1])
                return 0
            _print_samples(connections.take_samples(args.name, datetime.now(UTC)))
            return 0
        if args.connect_command == "test":
            if args.name not in connections.names():
                print(f"no connection {args.name!r}", file=sys.stderr)
                return 3
            return _print_check(args.name, connections.test(args.name))
        settings, secret = _connection_from(args)
        connections.add(settings, secret, datetime.now(UTC))
        print(f"{settings.name}: saved")
        if settings.kind == "postgres" and settings.secret != "url":
            print("\nAsk for a read-only user. As an admin, this makes one:\n")
            print(read_only_role_sql(settings))
            print()
        # Saved either way: the test says whether it's safe to use yet, and why not.
        _print_check(settings.name, connections.test(settings.name))
        return 0
    except ConnectionProblem as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 1
    except StaleDictionary as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


def _connection_from(args: argparse.Namespace) -> tuple[Connection, str | None]:
    """The connection the flags describe, checked before its secret is asked for."""
    fields = {k: getattr(args, k) for k in ("host", "port", "database", "user", "sslmode")}
    given = {k: v for k, v in fields.items() if v}
    if args.sqlite:
        extra = [f"--{k}" for k in given] + [f for f in ("--url", "--no-password")
                                            if getattr(args, f[2:].replace("-", "_"))]  # fmt: skip
        if extra:
            raise ConnectionProblem(
                [f"a SQLite connection takes only a file, not {', '.join(extra)}"]
            )
        settings = Connection.model_validate({"name": args.name, "kind": "sqlite",
                                              "path": args.sqlite})  # fmt: skip
        return check_connection(settings, None), None
    if args.url and args.no_password:
        raise ConnectionProblem(["--url holds the password, if any: leave out --no-password"])
    secret_kind = "url" if args.url else "password"
    settings = Connection.model_validate({"name": args.name, "kind": "postgres", **given,
                                          "secret": secret_kind})  # fmt: skip
    check_connection(settings, None, asking=True)  # every other problem, before the prompt
    # A blank answer keeps what's saved for it, if anything; --no-password clears it.
    if args.url:
        url = getpass.getpass("Connection URL (postgresql://user:password@host/db): ")
        return settings, url or None
    if args.no_password:
        return settings, ""
    return settings, getpass.getpass(
        f"Password for {args.user} (blank keeps the saved one): "
    ) or None


def _print_usage(usage: Usage) -> None:
    policy = usage.policy
    print(f"sampling: {'on' if policy.sampling else 'off'}")
    for table, columns in sorted(usage.usable.items()):
        print(f"  {table}: {', '.join(columns) if columns else '(no columns)'}")
    for label, names in (("excluded", policy.excluded_tables), ("off", policy.off_columns),
                         ("waiting for review", policy.pending)):  # fmt: skip
        if names:
            print(f"{label}: {', '.join(sorted(names))}")
    for warning in usage.broken_joins:
        print(f"note: {warning}")
    for note in usage.notes:
        print(f"note: {note}")


def _print_dictionary(dictionary: Dictionary) -> None:
    """Each meaning, a dotted mark when inferred; what waits for review, flagged first."""
    if not dictionary.tables:
        print("no meanings yet")
    for table in dictionary.tables:
        mark = "·" if table.state == "inferred" else "✓"
        about = ", ".join(x for x in (table.kind, table.description) if x)
        print(f"{mark} {table.name}{': ' + about if about else ''}")
        if table.flag:
            print(f"    ? {table.flag}")
        if table.suggested is not None:
            shown = ", ".join(x for x in (table.suggested.kind, table.suggested.description) if x)
            print(f"    suggested: {shown or '(none)'}")
        for column in table.columns:
            mark = "·" if column.state == "inferred" else "✓"
            extra = "; ".join(x for x in (column.unit and f"unit {column.unit}",
                                          column.null_means and f"empty: {column.null_means}")
                              if x)  # fmt: skip
            print(f"  {mark} {column.name}: {column.meaning or '(no meaning yet)'}"
                  f"{' (' + extra + ')' if extra else ''}")  # fmt: skip
            if column.flag:
                print(f"      ? {column.flag}")
            if column.suggested is not None:
                print(f"      suggested: {column.suggested.meaning or '(none)'}")
    review = to_review(dictionary)
    if review:
        print(f"to review ({len(review)}): {', '.join(review)}")
    print(f"version {dictionary.version}")


def _print_samples(samples: DatabaseSamples) -> None:
    for column in samples.columns:
        where = f"{column.table}.{column.column}"
        if column.failed:
            print(f"{where}: couldn't be sampled: {column.failed}")
            continue
        span = f"  ({_plain(column.min)} to {_plain(column.max)})" if column.min is not None else ""
        values = ", ".join(_plain(v) for v in column.values) if column.values else "(all null)"
        print(f"{where}: {values}{', …' if column.more else ''}{span}")


def _plain(value: str | None) -> str:
    """A database's value as text the terminal shows, never acts on (no control characters)."""
    text = value or ""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def _print_schema(schema: DatabaseSchema) -> None:
    for table in schema.tables:
        rows = f", {_count(table.rows, 'row')}" if table.rows is not None else ""
        print(f"{table_name(table)}  ({table.kind}{rows})")
        for column in table.columns:
            marks = " key" if column.primary_key else ""
            marks += "" if column.nullable else " not null"
            print(f"  {column.name}  {column.type}{marks}")
        for key in table.foreign_keys:
            there = f"{key.schema_}.{key.table}" if key.schema_ else key.table
            for here, other in zip(key.columns, key.references, strict=False):
                print(f"  {table_name(table)}.{here} -> {there}.{other}")


def _to_review(changes: list[StructureChange]) -> str:
    count = sum(len(Connections.described(c)) for c in changes)
    return f"{count} change{'s' if count != 1 else ''} to review"


def _check(connections: Connections, args: argparse.Namespace) -> int:
    """`connect check` (ADR 0072): read each structure again and say what changed; with
    --reviewed, mark what's open as looked at."""
    if bool(args.all) == bool(args.name):
        print("name one connection, or --all", file=sys.stderr)
        return 2
    if args.name and args.name not in connections.names():
        print(f"no connection {args.name!r}", file=sys.stderr)
        return 3
    names = connections.names() if args.all else [args.name]
    if not names:
        print("no connections yet: newsroom connect add NAME --sqlite FILE | --postgres")
    now, worst, failed = datetime.now(UTC), 0, False
    for name in names:
        if args.reviewed:
            shown = connections.changes(name, open_only=True)
            if not shown:
                print(f"{name}: nothing to review")
                continue
            for change in reversed(shown):  # oldest first, as they happened
                for line in Connections.described(change):
                    print(f"  {change.found:%Y-%m-%d %H:%M}  {line}")
            closed = connections.review_changes(name, now, shown[0].id)  # those shown, no more
            count = sum(len(Connections.described(c)) for c in closed)
            print(f"{name}: {count} change{'s' if count != 1 else ''} marked reviewed")
            continue
        try:
            report = connections.read_schema(name, now, keep=True)
        except ConnectionProblem as exc:
            print(f"{name}: {'; '.join(exc.problems)}", file=sys.stderr)
            failed = True
            continue
        except Exception as exc:  # one connection's failure never leaves the rest unchecked
            print(f"{name}: its structure couldn't be checked ({type(exc).__name__})",
                  file=sys.stderr)  # fmt: skip
            failed = True
            continue
        worst = max(worst, _print_changes(name, report))
        open_changes = connections.changes(name, open_only=True)
        if open_changes:
            print(f"  {_to_review(open_changes)} since {open_changes[-1].found:%Y-%m-%d %H:%M}: "
                  f"look them over, then newsroom connect check {name} --reviewed")  # fmt: skip
    return 1 if failed else worst  # one it couldn't read outranks one that changed


def _print_changes(name: str, report: SchemaReport) -> int:
    print(f"{name}: fingerprint {report.fingerprint[:12]}")
    if report.changes is None:
        print("first read: nothing to compare with yet")
        return 0
    if not report.changes:
        print("unchanged since the last read")
        return 0
    for line in report.changes.described():
        print(f"  {line}")
    return 2


def _print_check(name: str, check: DatabaseCheck) -> int:
    if check.ok:
        print(f"{name}: connected, read-only; it sees {_count(len(check.tables), 'table')}")
    else:
        print(f"{name}: not safe to use yet", file=sys.stderr)
    for problem in check.problems:
        print(f"  - {problem}", file=sys.stderr)
    for note in check.notes:
        print(f"  note: {note}")
    for table in check.tables[:50]:
        print(f"  {table}")
    return 0 if check.ok else 1


def run_settings(args: argparse.Namespace) -> int:
    """`newsroom settings`: the home's settings.env (ADR 0037), the same file the desk's Settings
    page writes. Secrets show only as their last four characters. No database needed."""
    root = home_root(args.home)
    apply_settings(root)  # so a key the environment sets is known as the environment's
    if args.settings_command == "list":
        rows = {row.key: row for row in current(root)}
        print(f"settings in {root / SETTINGS_FILE} (the environment wins over the file)")
        for group in GROUPS:
            print(group.label)
            for setting in group.fields:
                row = rows[setting.key]
                if row.value is None:
                    shown = "not set"
                elif setting.secret:
                    shown = hint(row.value, setting.key) or "set"
                else:
                    shown = row.value
                where = "  (from the environment)" if row.source == "environment" else ""
                print(f"  {setting.key:<24} {shown}{where}")
        return 0
    value = "" if args.settings_command == "unset" else args.value
    if value is None:
        value = getpass.getpass(f"{args.key}: ")
    try:
        save_settings(root, {args.key: value})
    except SettingsError as exc:
        print(f"settings: {exc}", file=sys.stderr)
        return 2
    print(f"{args.key} {'saved' if value.strip() else 'cleared'} in {root / SETTINGS_FILE}")
    if any(r.key == args.key and r.source == "environment" for r in current(root)):
        print(f"  note: {args.key} is set in your environment, which wins over the file")
    return 0


def run_serve(args: argparse.Namespace) -> int:
    """`newsroom serve`: the desk API (ADR 0031) on 127.0.0.1 only, until stopped (Ctrl-C)."""
    _serve_api(args.home, args.beats_dir, args.port)
    return 0


def run_desk_command(args: argparse.Namespace) -> int:
    """`newsroom desk`: the web app and the desk API together, opened in the browser."""
    from newsroom_worker.desk import API_PORT, WEB_DIR, run_desk

    return run_desk(WEB_DIR, dev=args.dev, open_browser=not args.no_open,
                    serve=lambda: _serve_api(args.home, args.beats_dir, API_PORT))  # fmt: skip


def _serve_api(home_dir: Path | None, beats_dir: Path, port: int) -> None:
    import uvicorn

    from newsroom_api.app import create_app

    home = open_home(home_dir)
    app = create_app(home, (beats_dir, beats_dir / "examples"),
                     editor=f"{getpass.getuser()} (web)")  # fmt: skip
    print(f"desk API on http://127.0.0.1:{port}/api (home: {home.root})")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def run_beat(args: argparse.Namespace) -> int:
    """0 when the sweep finished (even with nothing new), 1 with errors, 3 if the pack's missing.
    Without --once, sweeps on the beat's schedule until stopped (Ctrl-C)."""
    if args.hours is not None and not args.once:
        print("--hours only works with --once", file=sys.stderr)
        return 2
    if args.hours is not None and args.hours <= 0:
        print("--hours must be more than 0", file=sys.stderr)
        return 2
    home = open_home(args.home)
    try:
        found = _open_beat(args.pack, home, args.beats_dir)
        if found is None:
            return 3
        pack = found
        models = open_models()
    except (BeatPackError, ModelError) as exc:
        print(f"{args.pack}: {exc}", file=sys.stderr)
        return 1
    if not args.once:
        return _schedule(pack, home, models, args.offline)
    now = datetime.now(UTC)
    try:
        with beat_lock(home, pack.beat.beat):
            since = now - timedelta(hours=args.hours) if args.hours else None
            report = run_once(pack, home, models, now, since=since, offline=args.offline,
                              queue=_gate_queue(pack, home),
                              embedder=None if args.offline else open_embedder())  # fmt: skip
    except BeatLocked as exc:
        print(f"{pack.beat.beat}: {exc}", file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()
    ready = f"{report.ready} ready to write, " if report.ready else ""
    print(f"{pack.beat.beat}: {_count(report.candidates, 'candidate')}, {report.queued} queued, "
          f"{ready}{report.published} published on their own, {report.blocked} blocked, "
          f"{report.skipped} skipped")  # fmt: skip
    for line in report.lines:
        print(f"  {line}")
    for error in report.errors:
        print(f"  error: {error}", file=sys.stderr)
    if report.queued or report.blocked or report.ready:
        print("review them with: newsroom queue list")
    return 1 if report.errors else 0


def _schedule(pack: BeatPack, home: Home, models: Models, offline: bool) -> int:
    queue = _gate_queue(pack, home)

    def sweep(pack: BeatPack, home: Home, models: Models, now: datetime, lane: str) -> RunReport:
        apply_settings(home.root)  # saved since this process started: a new setting applies
        return run_once(
            pack,
            home,
            models,
            now,
            offline=offline,
            lane=lane,
            queue=queue,
            embedder=None if offline else open_embedder(),  # offline: nothing leaves
        )

    log = lambda line: print(line, flush=True)  # noqa: E731
    scheduler = Scheduler(pack, home, models, sweep=sweep, log=log)
    fast = " plus the 15-minute fast lane" if pack.beat.fast_lane else ""
    print(f"{pack.beat.beat}: sweeping on {pack.beat.schedule!r} (UTC){fast}; Ctrl-C stops")
    try:
        scheduler.run()
    except KeyboardInterrupt:
        print(f"{pack.beat.beat}: stopped")
    except BeatLocked as exc:
        print(f"{pack.beat.beat}: {exc}", file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()
    return 0


def _gate_queue(pack: BeatPack, home: Home) -> Queue | None:
    """The publish gate's way out (ADR 0022): a queue only when the beat turns the gate on."""
    return _queue(home) if pack.beat.approval in GATE_ON else None


def _queue(home: Home) -> Queue:
    """The approval queue with the channels this machine is set up for."""
    return open_queue(home, warn=lambda note: print(note, file=sys.stderr))


def run_assign(args: argparse.Namespace) -> int:
    """`newsroom assign new|list|show|pick` (spec: Assignments; ADR 0023)."""
    home = open_home(args.home)
    store = AssignmentStore(home.engine)
    try:
        if args.assign_command == "list":
            for a in store.list():
                print(f"{a.id}  {a.status:8}  {a.beat}  {a.topic}")
            return 0
        if args.assign_command == "show":
            found = store.get(args.assignment_id)
            if found is None:
                print(f"no assignment {args.assignment_id}", file=sys.stderr)
                return 1
            _print_pitch(found)
            return 0
        beat = args.pack if args.assign_command == "new" else _assignment_beat(store, args)
        opened = _open_beat(beat, home, args.beats_dir)
        if opened is None:
            return 3
        pack, models, now = opened, open_models(), datetime.now(UTC)
        if args.assign_command == "new":
            x, web = _topic_sources(pack, home, args.offline, now)
            _print_pitch(research(pack, home, args.topic, now, models, x=x, web=web))
            print("pick an angle with: newsroom assign pick <id> <number>")
            return 0
        with beat_lock(home, pack.beat.beat):  # never alongside a sweep of the same beat
            result = write(pack, home, args.assignment_id, args.angle, now, models)
        label = {"queued": "queued", "blocked": "BLOCKED", "skipped": "not written",
                 "ready": "ready to write"}[result.action]  # fmt: skip
        print(f"{args.assignment_id}: {label} {result.story_id or result.reason}")
        if result.action != "skipped":
            print("review it with: newsroom queue list")
        return 0
    except (AssignmentError, BeatPackError, BeatLocked, FactSourceError, ModelError, XApiError,
            SearchError) as exc:  # fmt: skip
        print(f"assign: {exc}", file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


def _assignment_beat(store: AssignmentStore, args: argparse.Namespace) -> str:
    found = store.get(args.assignment_id)
    if found is None:
        raise AssignmentError(f"no assignment {args.assignment_id}")
    return found.beat


def _topic_sources(
    pack: BeatPack, home: Home, offline: bool, now: datetime
) -> tuple[TopicSearch | None, WebSearch | None]:
    """X and web search for an assignment: live with their keys and budgets, else the pack's
    recorded posts."""
    usage, budget = UsageLedger(home.engine), pack.beat.budget
    token, key = os.environ.get("X_BEARER_TOKEN"), os.environ.get("TAVILY_API_KEY")
    x: TopicSearch | None = None
    if not offline and token:
        x = XApiSource(token, pack.beat.beat, budget.x_reads_per_day, usage, now=lambda: now)
    elif pack.sources.x_fixture:
        x = FixtureXSource(pack.root / pack.sources.x_fixture)
    web = None
    if not offline and key and budget.searches_per_day:
        web = TavilySearch(key, pack.beat.beat, budget.searches_per_day, usage, now=lambda: now)
    return x, web


def _print_pitch(a: Assignment) -> None:
    pitch = a.pitch
    print(f"{a.id}: {a.topic} ({a.status}{', story ' + a.story_id if a.story_id else ''})")
    print(f"  sourcing: {pitch['sourcing']}: {pitch['sourcing_reason']}")
    memory = list(pitch.get("remembered") or [])  # what we already had (ADR 0077)
    if memory:
        print(f"  what we already have, from memory: {', '.join(memory)}")
    for answer in pitch.get("answers") or []:  # the beat's data on it (ADR 0071)
        print(f"  from the beat's data: {answer['id']} ({answer['connection']}): {answer['sql']}")
    for finding in pitch["findings"]:
        print(f"  - {finding['text']}")
    for n, angle in enumerate(pitch["angles"], 1):
        background = [e for e in angle["evidence_ids"] if e in memory]
        also = f" (with {len(background)} from memory, as background)" if background else ""
        print(f"  {n}. {angle['angle']} [{angle['story_type']}]{also}")
    if not pitch["angles"]:
        print("  no angles: nothing found supports a story yet")
    for problem in pitch.get("problems", []):
        print(f"  note: {problem}")


def run_memory(args: argparse.Namespace) -> int:
    """`newsroom memory reindex`: everything stored, indexed again; `newsroom memory search`:
    what memory has on a question (ADR 0075)."""
    from newsroom_memory.indexing import reindex

    if args.memory_command == "search":
        return _memory_search(args)
    if args.memory_command == "embed":
        return _memory_embed(args)
    if args.memory_command == "import":
        return _memory_import(args)
    if args.memory_command == "trim":
        return _memory_trim(args)
    if args.memory_command == "questions":
        return _memory_questions(args)
    if args.memory_command == "leads":
        return _memory_leads(args)
    home = open_home(args.home)
    try:
        counts = reindex(home.engine, datetime.now(UTC))
    finally:
        home.engine.dispose()
    print(f"went over {counts['story']} {'story' if counts['story'] == 1 else 'stories'}, "
          f"research for {counts['research']}, {counts['evidence']} evidence items and "
          f"{counts['fact']} facts")  # fmt: skip
    return 0


def _memory_leads(args: argparse.Namespace) -> int:
    """`newsroom memory leads`: each open lead. What either side says is our copy or scraped
    text: printed as plain text, on one line each."""
    from newsroom_core.needs import settle_lead
    from newsroom_memory.leads import Leads

    home = open_home(args.home)
    try:
        if args.done is not None or args.dismiss is not None:
            if args.beat is not None:
                print("--done and --dismiss take a lead's number alone, not --beat",
                      file=sys.stderr)  # fmt: skip
                return 2
            lead_id = args.done if args.done is not None else args.dismiss
            how: Literal["done", "dismissed"] = "done" if args.done is not None else "dismissed"
            if not settle_lead(home, lead_id, how):
                print(f"no lead {lead_id} waits", file=sys.stderr)
                return 1
            print(f"lead {lead_id}: {how}")
            return 0
        if args.beat is not None and args.beat not in BeatLibrary(home).slugs():
            print(f"no beat {args.beat!r} in this newsroom", file=sys.stderr)
            return 3
        found = Leads(home.engine).open(args.beat)
    finally:
        home.engine.dispose()
    if not found:
        print("no open leads")
        return 0
    for lead in found:
        print(f"{lead.id}. {lead.beat} · {lead.kind} · {lead.entity} · {lead.found_at:%Y-%m-%d} · "
              f"{lead.story_id or ''} · {lead.evidence_id}")  # fmt: skip
        print(f"  we said: {_plain(lead.said)}")
        print(f"  now: {_plain(lead.now_says)}")
    return 0


def _memory_questions(args: argparse.Namespace) -> int:
    """`newsroom memory questions`: each open question, on its entity. Questions are model
    text: printed as plain text, on one line."""
    from newsroom_memory.questions import OpenQuestions

    home = open_home(args.home)
    try:
        if args.beat is not None and args.beat not in BeatLibrary(home).slugs():
            print(f"no beat {args.beat!r} in this newsroom", file=sys.stderr)
            return 3
        beats = [args.beat] if args.beat else BeatLibrary(home).slugs()
        kept = OpenQuestions(home.engine)
        found = [q for beat in beats for q in kept.open_on(beat, args.entity)]
    finally:
        home.engine.dispose()
    if not found:
        print("no open questions")
        return 0
    for q in found:
        text = _plain(" ".join(q.question.split()))  # model text: never a terminal code
        print(f"{q.beat} · {q.entity} · {q.asked_at:%Y-%m-%d} · {q.source} · {q.story_id}")
        print(f"  {text}")
    return 0


def _memory_trim(args: argparse.Namespace) -> int:
    from newsroom_core.retention import MONTHS_KEY, months_kept, trim_uncited

    home = open_home(args.home)  # first: it brings in the saved settings
    try:
        months = months_kept()
        if months is None:
            print(f"retention is off: set it with newsroom settings set {MONTHS_KEY} 6 "
                  "(months, 1 to 120)", file=sys.stderr)  # fmt: skip
            return 1
        trimmed = trim_uncited(home.engine, datetime.now(UTC), months, dry_run=args.dry_run)
    finally:
        home.engine.dispose()
    posts = "post" if len(trimmed) == 1 else "posts"
    verb = "would trim at most" if args.dry_run else "trimmed"  # a story saved meanwhile keeps its
    print(f"{verb} {len(trimmed)} uncited X {posts} older than {months} months")
    return 0


def _memory_import(args: argparse.Namespace) -> int:
    from newsroom_core.past_coverage import CoverageImportError, import_coverage

    home = open_home(args.home)
    try:
        if args.beat not in BeatLibrary(home).slugs():
            print(f"no beat {args.beat!r} in this newsroom", file=sys.stderr)
            return 3
        pack = _open_beat(args.beat, home, args.beats_dir)
        if pack is None:
            return 3
        try:
            report = import_coverage(home, pack, args.source, datetime.now(UTC))
        except (CoverageImportError, ValueError, OSError) as exc:
            print(f"can't import {args.source}: {exc}", file=sys.stderr)
            return 1
    finally:
        home.engine.dispose()
    for problem in report.problems:
        print(f"note: {problem}", file=sys.stderr)
    print(f"imported {report.imported} {'item' if report.imported == 1 else 'items'} of past "
          f"coverage into {args.beat}'s memory")  # fmt: skip
    return 0


def _memory_embed(args: argparse.Namespace) -> int:
    from newsroom_core.embedding import embed_due

    if not 1 <= args.limit <= 1000:
        print("--limit is 1 to 1000", file=sys.stderr)
        return 2
    home = open_home(args.home)  # first: it brings in the saved settings
    try:
        embedder = open_embedder()
        if embedder is None:
            print("meaning search is off: set an embedding model, e.g. newsroom settings set "
                  "NEWSROOM_EMBEDDING_MODEL ollama/nomic-embed-text", file=sys.stderr)  # fmt: skip
            return 1
        said = embed_due(home, embedder, datetime.now(UTC), limit=args.limit)
    finally:
        home.engine.dispose()
    for line in said or ["nothing waits to be embedded (or a sweep is embedding now)"]:
        print(line)
    return 1 if any(line.startswith("embedding:") for line in said) else 0


def _memory_search(args: argparse.Namespace) -> int:
    from newsroom_memory.recall import Recall

    if not 1 <= args.limit <= 100:
        print("--limit is 1 to 100", file=sys.stderr)
        return 2
    home = open_home(args.home)
    try:
        names = None
        if args.beat is not None:  # the newsroom's beat, by name: its ratings are kept by it
            if args.beat not in BeatLibrary(home).slugs():
                print(f"no beat {args.beat!r} in this newsroom", file=sys.stderr)
                return 3
            pack = _open_beat(args.beat, home, args.beats_dir)
            if pack is None:
                return 3
            names = pack.index
        recall = Recall(home.engine, embedder=open_embedder(timeout=QUERY_TIMEOUT_S))
        found = recall.search(
            args.query, datetime.now(UTC), beat=args.beat, entities=args.entity,
            names=names if not args.entity else None, limit=args.limit,
        )  # fmt: skip
        if recall.last_note:
            print(recall.last_note, file=sys.stderr)
    finally:
        home.engine.dispose()
    if not found:
        print("nothing in memory on that")
        return 0
    for n, p in enumerate(found, 1):
        when = f"{p.as_of:%Y-%m-%d}" if p.as_of else "undated"
        counts = "only informs" if p.informs_only else f"may count for {args.beat}"
        print(f"{n}. {p.kind} {_plain(p.ref)} · {_plain(p.beat) or 'no beat'} · {when} · "
              f"{counts}" + (" · history" if p.history else ""))  # fmt: skip
        if p.title:
            print(f"   {_plain(p.title)}")
        labels = [f"source {_plain(p.source)}" if p.source else "",
                  f"trust {_plain(p.trust)}" if p.trust else "",
                  f"{p.sourcing} {'source' if p.sourcing == 1 else 'sources'}"
                  if p.sourcing is not None else "",
                  _plain(p.claim_kind), "cited" if p.cited else ""]  # fmt: skip
        if any(labels):
            print("   " + ", ".join(label for label in labels if label))
        if p.entities:
            print(f"   entities: {', '.join(_plain(e) for e in p.entities)}")
        print(f"   {_plain(p.snippet)}")
    return 0


def _home_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help=f"the newsroom's folder (default: $NEWSROOM_HOME or ./{DEFAULT_HOME})",
    )


def _beats_dir_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--beats-dir",
        type=Path,
        default=Path(os.environ.get("NEWSROOM_BEATS", "beats")),
        help="where to look up beat names, and its examples/ folder "
        "(default: $NEWSROOM_BEATS or ./beats)",
    )


QUOTE_MARKS = (
    "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb\u201e"  # unchecked words never print as a quote
)


def _printable(text: object) -> str:
    """Model or scraped text, safe for a terminal: control characters (escape sequences
    included) become spaces."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def _render_research(research: Research) -> str:
    """The notes and outline a story was written from (ADRs 0041, 0042), for `queue show`.
    Model output about scraped text: printed as plain text, quotes marked as checked."""
    lines = []
    notes, outline = research.notes, research.outline
    if notes is not None:
        lines.append("research:")
        for source in notes.get("sources", []):
            lines.append(f"  {source['id']}")
            for takeaway in source["takeaways"]:
                lines.append(f"    - {takeaway['fact']}")
                lines += [f'      quote (checked): "{q}"' for q in takeaway["quotes"]]
        lines.append(f"  summary: {notes.get('summary', '')}")
        if notes.get("corroborated"):
            lines.append(f"  corroboration added: {', '.join(notes['corroborated'])}")
        elif notes.get("corroboration_tried"):
            lines.append("  corroboration looked for another outlet and found none")
        for quote in notes.get("dropped_quotes", []):
            lines.append(f"  dropped, not in its source: {quote.strip(QUOTE_MARKS)}")
        for asked in notes.get("questions", []):  # the perspective step's (ADRs 0060, 0061)
            if not isinstance(asked, dict):
                continue  # an odd row: shown without it, as the API leaves it out
            state = "answered by the sources" if asked.get("answered") else "open"
            lines.append(f"  question ({state}): {asked.get('question', '')}")
    if outline is not None:
        lines.append("outline:")
        lines.append(f"  lede: {outline['lede']}")
        lines += [f"  {n}. {p['text']} [{', '.join(p['via'])}]"
                  for n, p in enumerate(outline["points"], 1)]  # fmt: skip
    return "\n".join(_printable(line) for line in lines) + "\n"


_LABELS = {"supported": "supported", "contradicted": "contradicted",
           "not_enough_info": "not enough info", "not_checked": "not checked",
           "found": "found", "open": "open: nothing answered it",
           "unasked": "not asked: over the cap"}  # fmt: skip


def _render_facts(engine: Any, story_id: str, front_claims: list[Any]) -> str:
    """Each claim as the facts ledger holds it (ADR 0074), counted from 1: current, superseded
    (by what) or retracted (by whom, why). Claims are model output and reasons free text:
    printed as plain text (control characters: #265)."""
    states = claim_states(engine, story_id)
    missing = unrecorded(engine, story_id)
    if not states and not missing:
        return ""
    lines = ["facts:"]
    for s in states:
        key = f" [{s.entity} {s.attribute}: {s.value}]" if s.entity and s.attribute else ""
        if s.retracted is not None:
            state = f"retracted by {s.retracted.by} ({s.retracted.reason})"
        elif s.state == "retracted":  # its log entry was never written
            state = "retracted (who and why weren't recorded)"
        elif s.superseded_by is not None:
            by = s.superseded_by
            state = f"superseded by {by.story_id} ({by.value}, {by.valid_at:%Y-%m-%d})"
        else:
            state = s.state
        text = front_claims[s.position].text if s.position < len(front_claims) else ""
        short = text if len(text) <= 80 else text[:77] + "..."
        lines.append(f"  claim {s.position + 1}: {state}{key}: {short}")
    for u in missing:  # #263: no fact yet, so it can't close an older one or be retracted
        lines.append(f"  claim {u.position + 1}: not recorded ({u.error[:120]}): record it again "
                     f"with newsroom queue remember {story_id}")  # fmt: skip
    return "\n".join(lines) + "\n"


def _render_data(steps: list[Step]) -> str:
    """Showing the work (ADR 0071): each claim checked against the beat's databases, each
    outline need asked of them and the verifier's own reading of each answer a claim cites,
    with what ran, the rows logged and what each verdict rests on, for `queue show`.
    The claims and needs are model output, the rows the owner's data: printed as plain text."""
    lines = ["database:"]
    for step in steps:
        what = {"checked": "checked", "verified": "verified"}.get(step.kind, "asked")
        lines.append(f"  {what}: {step.text}")
        lines.append(f"    {_LABELS.get(step.label, step.label)}"
                     + (f" ({step.why})" if step.why else ""))  # fmt: skip
        if step.span:
            lines.append(f'    rests on: "{" ".join(step.span.split())}"')
        lines += [f"    failed try: {t}" for t in step.tries]
        if step.sql and step.answer is None:
            lines.append(f"    sql: {' '.join(step.sql.split())}")
        shown = step.answer
        if shown is None:
            continue
        lines.append(f"    {shown.id} on {shown.connection}: {' '.join(shown.sql.split())}")
        if shown.scope:
            lines.append(f"    covers {shown.scope}")
        runs = f"{shown.runs} run{'s' if shown.runs != 1 else ''} logged"
        which = (
            "rows it read"
            if step.read_rows
            else "rows the story was checked against"
            if shown.as_checked
            else "newest rows"
        )
        since = "; changed since" if shown.changed_since else ""
        lines.append(f"    {runs}; {which}, {shown.last_ran:%Y-%m-%d %H:%M}{since}")
        for n, row in enumerate(shown.rows, 1):  # ">" marks a row the verdict rests on
            mark = "    > " if n in step.rests_on else "      "
            lines.append(mark + "; ".join(f"{c}: {v}" for c, v in zip(shown.columns, row,
                                                                     strict=False)))  # fmt: skip
        if shown.more or shown.truncated:
            lines.append(f"      ... {shown.more} more" + (", cut at the row limit"
                                                          if shown.truncated else ""))  # fmt: skip
        if shown.meanings:
            lines.append("    column meanings, as they stand now:")
            lines += [f"      {m.column}: {m.meaning} ({m.state})" if m.meaning
                      else f"      {m.column}: no meaning yet" for m in shown.meanings]  # fmt: skip
    return "\n".join(_printable(line) for line in lines) + "\n"


def run_voices() -> int:
    """The voice presets (ADR 0051): name, point of view, opinion, and its example."""
    for voice in list_voices():
        pov = {"first": "first person", "third": "third person"}.get(
            voice.fields.point_of_view or "", ""
        )
        label = {"opinion": "labelled Opinion", "analysis": "labelled Analysis"}.get(
            voice.fields.opinion or "", "no label"
        )
        print(f"{voice.slug}: {voice.name} ({', '.join(p for p in (pov, label) if p)})")
        print(f"  {voice.summary}")
        print(f"  e.g. {voice.example}")
    return 0


def run_queue(args: argparse.Namespace) -> int:
    home = open_home(args.home)
    queue = _queue(home)
    now = datetime.now(UTC)
    try:
        if args.queue_command == "list":
            items = queue.pending()
            waiting = StoryLedger(home.engine).ids_with_status("ready_to_write")
            if not items and not waiting:
                print("nothing waiting for approval")
            for story_id in waiting:  # auto-write off: researched, waiting for Write article
                front = queue.story(story_id).frontmatter
                stale = " (research over a day old)" if now - front.created > STALE else ""
                print(f"{story_id}  {front.created:%Y-%m-%d %H:%M}  READY TO WRITE{stale} "
                      f"{front.headline}")  # fmt: skip
                print(f"    - write it with: newsroom queue write {story_id}")
                print(f"    - or write it yourself: newsroom queue draft {story_id} --headline "
                      "... --body-file story.md")  # fmt: skip
            for item in items:
                flag = "BLOCKED " if item.blocked else ""
                print(f"{item.story_id}  {item.created:%Y-%m-%d %H:%M}  {flag}{item.headline}")
                for problem in item.problems:
                    print(f"    - problem: {problem}")
                for reason in item.needs_human:
                    print(f"    - needs you: {reason}")
            return 0
        if args.queue_command == "show":
            shown = queue.story(args.story_id)
            print(render_story(shown))
            if shown.frontmatter.author == "human":
                print("written by a person: not fact-checked; its claims are kept as needs review")
                drafted = [e for e in EventLog(home.engine).history(args.story_id)
                           if e.status == "drafted_by_hand"]  # fmt: skip
                if drafted and not drafted[-1].note.get("claims_listed", True):
                    print("its claims couldn't be listed: the claim ledger has none for it")
            research = ResearchStore(home.engine).get(args.story_id)
            if research is not None:
                try:
                    print(_render_research(research), end="")
                except (KeyError, TypeError, AttributeError) as exc:  # an odd row: say so, go on
                    print(f"research: unreadable ({exc!r})")
            checked = {q.id: q.rows_hash for q in shown.frontmatter.queries or []}
            try:
                steps = data_work(home, EventLog(home.engine).history(args.story_id), checked)
            except Exception as exc:  # an odd row: say so, go on, as research does
                print(f"database: unreadable ({exc!r})")
                steps = []
            if steps:
                print(_render_data(steps), end="")
            print(_render_facts(home.engine, args.story_id, shown.frontmatter.claims), end="")
            print("history:")
            for event in EventLog(home.engine).history(args.story_id):
                print(f"  {event.at:%Y-%m-%d %H:%M}  {event.status}")
            return 0
        if args.queue_command == "write":
            front = queue.story(args.story_id).frontmatter
            pack = _open_beat(front.beat, home, args.beats_dir)
            if pack is None:
                return 3
            outline = json.loads(args.outline.read_text("utf-8")) if args.outline else None
            with beat_lock(home, pack.beat.beat):  # never alongside a sweep of the same beat
                report = write_ready(pack, home, open_models(), args.story_id, now, outline,
                                     queue=_gate_queue(pack, home))  # fmt: skip
            for line in report.lines:
                print(f"  {line}")
            for error in report.errors:
                print(f"  error: {error}", file=sys.stderr)
            return 1 if report.errors else 0
        if args.queue_command == "draft":
            front = queue.story(args.story_id).frontmatter
            pack = _open_beat(front.beat, home, args.beats_dir)
            if pack is None:
                return 3
            body = args.body_file.read_text("utf-8")
            with beat_lock(home, pack.beat.beat):
                done = write_by_hand(pack, home, open_models(), args.story_id, now,
                                     args.headline, args.dek, body, args.by)  # fmt: skip
            print(f"{args.story_id}: saved as yours, queued for approval (not fact-checked: "
                  "quotes, titles and numbers publish as you wrote them)")  # fmt: skip
            for warning in done.warnings:
                print(f"  quote warning: {warning}")
            if not done.claims_listed:
                print("  its claims couldn't be listed; it's saved without them")
            print(f"approve it with: newsroom queue approve {args.story_id}")
            return 0
        if args.queue_command == "clear-channel":
            queue.clear_channel(args.story_id, args.channel, now, by=args.by)
            print(f"{args.story_id}: {args.channel} cleared; approve again to post it")
            return 0
        if args.queue_command == "export":
            print(queue.export(args.story_id))
            return 0
        if args.queue_command == "retract":
            count = len(queue.story(args.story_id).frontmatter.claims)
            if not 1 <= args.claim <= count:
                print(f"{args.story_id} has no claim {args.claim} (it has {count}, counted "
                      "from 1)", file=sys.stderr)  # fmt: skip
                return 1
            queue.retract(args.story_id, args.claim - 1, now, by=args.by, reason=args.reason)
            print(f"{args.story_id}: claim {args.claim} retracted ({args.reason}); it's history "
                  "now, never current")  # fmt: skip
            return 0
        if args.queue_command == "remember":
            left = queue.record_facts(args.story_id, now)
            if left:
                numbers = ", ".join(str(p + 1) for p in left)
                claims = "claim" if len(left) == 1 else "claims"
                print(f"{args.story_id}: {claims} {numbers} still couldn't be recorded: "
                      "`queue show` says why", file=sys.stderr)  # fmt: skip
                return 1
            print(f"{args.story_id}: every claim is in the facts ledger")
            return 0
        if args.queue_command == "reject":
            queue.reject(args.story_id, now, by=args.by, reason=args.reason)
            print(f"{args.story_id}: rejected ({args.reason})")
            return 0
        story = queue.story(args.story_id)
        pack = _open_beat(story.frontmatter.beat, home, args.beats_dir)
        if pack is None:
            return 3
        review = story.frontmatter.review
        for reason in review.needs_human if review else []:
            print(f"  signing off on: {reason}")
        approval = queue.approve(args.story_id, pack, now, by=args.by,
                                 despite_problems=args.despite_problems)  # fmt: skip
        print(f"{args.story_id}: approved")
        for name in approval.published:
            print(f"  published to {name}")
        if approval.export:
            print(f"  markdown copy: {approval.export}")
        for name in approval.failed:
            print(f"  FAILED to publish to {name}: {approval.errors.get(name, 'see the log')}")
        for name in approval.skipped:
            why = {"x_thread": "set X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN and X_ACCESS_SECRET",
                   "webhook": "set WEBHOOK_URL and WEBHOOK_SECRET"}.get(
                       name, "this publisher isn't built yet")  # fmt: skip
            print(f"  skipped {name}: {why}")
        return 1 if approval.failed else 0  # a failed channel can be retried with approve
    except (QueueError, BeatPackError, FactSourceError, StoryFileError, OSError, ValueError,
            ModelError, BeatLocked) as exc:  # fmt: skip
        print(f"{getattr(args, 'story_id', 'queue')}: {exc}", file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


def validate_beat(name: str, beats_dir: Path = Path("beats"), home_dir: Path | None = None) -> int:
    """0 if the beat and its data are valid, 1 with every problem listed, 3 if not found. A path
    is checked as a pack folder, before it's imported. A name is the newsroom's own beat, the
    one that runs; a pack folder of that name in the beats folders is checked only when the
    newsroom doesn't have the beat yet."""
    search = (beats_dir, beats_dir / "examples")
    is_path = os.sep in name or "/" in name or name in (".", "..")
    try:
        library = None if is_path else BeatLibrary(open_home(home_dir))
        if library is not None and name in library.slugs():
            pack, where = library.get(name), "this newsroom"
        else:
            root = find_pack(name, search)
            if root is None:
                looked = " and ".join(f"{d}/" for d in search)
                print(f"no beat {name!r} in this newsroom, and no pack folder for it in "
                      f"{looked}", file=sys.stderr)  # fmt: skip
                return 3
            pack, where = load_beat(root), str(root)
    except BeatPackError as exc:
        return _report(name, exc.problems)
    problems = check_data(pack)
    if problems:
        return _report(name, problems)
    sources = pack.sources
    print(
        f"{pack.beat.beat}: OK ({_count(len(pack.entities), 'entity', 'entities')}, "
        f"{_count(len(sources.x_watchlist or []), 'X account')}, "
        f"{_count(len(sources.rss or []), 'RSS feed')}, approval: {pack.beat.approval})"
        f" [{where}]"
    )
    return 0


def run_beat_command(args: argparse.Namespace) -> int:
    """`newsroom beat list|import|export|remove`: the newsroom's beats (ADR 0034)."""
    home = open_home(args.home)
    library = BeatLibrary(home)
    try:
        if args.beat_command == "list":
            for entry in library.entries():
                state = "ok" if entry.pack else "PROBLEMS: " + "; ".join(entry.problems)
                print(f"{entry.slug}  {entry.name}  ({state})")
            return 0
        if args.beat_command == "import":
            pack = library.import_folder(args.folder, datetime.now(UTC), replace=args.replace)
            print(f"{pack.beat.beat}: imported; its data files are in {pack.root}")
            print("the folder isn't read again: change the beat in the desk, or import again")
            return 0
        if args.beat_command == "export":
            print(library.export(args.slug, args.folder))
            return 0
        if not library.remove(args.slug):
            print(f"no beat {args.slug!r}", file=sys.stderr)
            return 3
        print(f"{args.slug}: removed (its stories, memory and data files are kept)")
        return 0
    except (BeatPackError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


SETTING_ARGS = ("voice", "voice_samples", "audience", "editorial_line", "single_source_briefs",
                "auto_write", "humanize", "research_depth", "research_perspectives", "schedule",
                "max_stories_per_day", "fast_lane", "fast_lane_minutes", "timezone", "quiet_hours",
                "approval", "breaking_approval", "publish")  # fmt: skip


def _probe_settings(args: argparse.Namespace) -> Settings | None:
    """The settings flags given (ADR 0052)."""
    given = {k: v for k, v in _setting_values(args).items() if v is not None}
    return Settings.model_validate(given) if given else None


def _setting_values(args: argparse.Namespace) -> dict[str, Any]:
    """The settings flags given, in the schema's words; "--every 3" means every 3 hours, and
    "--quiet off" is quiet hours cleared (None)."""
    given = {k: getattr(args, k) for k in SETTING_ARGS if getattr(args, k, None) is not None}
    schedule = given.get("schedule")
    if schedule is not None and schedule.strip().isdigit():
        hours = int(schedule)
        if not 1 <= hours <= 23:
            raise ValueError("--every takes 1 to 23 hours, or a cron")
        given["schedule"] = f"0 */{hours} * * *" if hours > 1 else "0 * * * *"
    if "quiet_hours" in given:  # "23:00-07:00" (ADR 0066)
        if given["quiet_hours"].strip().casefold() in ("off", "none"):
            given["quiet_hours"] = None
        else:
            match = re.fullmatch(r"\s*(\d\d:\d\d)\s*-\s*(\d\d:\d\d)\s*", given["quiet_hours"])
            if match is None:
                raise ValueError("--quiet takes HH:MM-HH:MM, e.g. 23:00-07:00, or off")
            given["quiet_hours"] = {"start": match.group(1), "end": match.group(2)}
    if "timezone" in given and not given["timezone"].strip():
        raise ValueError("--timezone takes an IANA name, e.g. Europe/London")
    if "breaking_approval" in given:  # the CLI's words for the schema's (ADR 0064)
        given["breaking_approval"] = {"wait": "queue", "follow": "follow_beat"}[
            given["breaking_approval"]
        ]
    if "voice_samples" in given:  # files, read here: a custom voice's samples (ADR 0057)
        given["voice_samples"] = [p.read_text("utf-8") for p in given["voice_samples"]]
    return given


def run_beat_settings(args: argparse.Namespace) -> int:
    """`newsroom beat settings <slug>`: every step-1 setting of a beat; with flags, those
    changed and saved after the same checks the probe makes (ADR 0067)."""
    home = open_home(args.home)
    library = BeatLibrary(home)
    try:
        if args.slug not in library.slugs():
            print(f"no beat {args.slug!r}", file=sys.stderr)
            return 3
        shown = view(library, args.slug)
        given = _setting_values(args)
        if given:
            chosen = overlay(shown.settings, given)
            shown = change(library, args.slug, chosen, datetime.now(UTC), updated=shown.updated)
            print(f"{args.slug}: saved; a running `newsroom run` uses them from its next start")
        print(f"{args.slug} settings:")
        for line in _settings_lines(shown):
            print(f"  {line}")
        return 0
    except ChosenSettingsError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 1
    except (BeatPackError, StaleBeat, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


def _settings_lines(shown: BeatSettings) -> list[str]:
    s, voice = shown.settings, shown.voice
    voices = {
        "preset": voice.preset or "",
        "edited": f"{voice.preset}, edited by hand",
        "custom": "custom, drafted from your samples",
        "own": "written in style.md",
    }
    quiet = s.quiet_hours

    def kept(name: str, value: object) -> object:
        return "as written in the beat's files" if name in shown.kept else value

    return [
        f"voice: {voices[voice.kind]}",
        f"audience: {kept('audience', s.audience or 'not stated')}",
        f"editorial line: {kept('editorial_line', s.editorial_line or 'neutral')}",
        f"approval: {s.approval}",
        f"breaking: {'wait for you' if s.breaking_approval == 'queue' else 'follow approval'}",
        f"publish: {', '.join(s.publish or [])}",
        f"writing: auto-write {_on(s.auto_write)}, humanize {_on(s.humanize)}",
        "research: "
        + (s.research_depth or "standard")
        + (f", sides {s.research_perspectives}" if s.research_perspectives else ""),
        f"single-source briefs: {_on(s.single_source_briefs)}",
        f"schedule: {kept('schedule', s.schedule)}",
        f"stories per day: {kept('max_stories_per_day', s.max_stories_per_day)}",
        f"fast lane: {f'every {s.fast_lane_minutes} min' if s.fast_lane else 'off'}",
        f"time zone: {s.timezone}",
        f"quiet hours: {f'{quiet.start}-{quiet.end}' if quiet else 'none'}",
    ]


def _on(value: bool | None) -> str:
    return "on" if value else "off"


def run_probe(args: argparse.Namespace) -> int:
    """`newsroom beat probe`: the beat probe's loop in the terminal (ADR 0035, ADR 0036), or a
    beat saved from a profile file with no questions. The same session the desk's web UI
    drives: questions, example stories to react to, then the playback."""
    if args.from_profile is None and not (args.name or "").strip():
        print("beat probe: give the beat's name, or --from a saved profile", file=sys.stderr)
        return 2
    home = open_home(args.home)
    library = BeatLibrary(home)
    try:
        if args.from_profile is not None:
            return _probe_from_file(library, args.from_profile)
        prober = Prober(open_models())
        session = ProbeSession.start(ProbeStore(home.engine), library, prober, args.name,
                                     args.description, sweep=DryRun(offline=args.offline),
                                     settings=_probe_settings(args))  # fmt: skip
        print(f"{session.id}: drafted from your description. Answer in a word, a number, or "
              "your own words; 'enough' stops the questions.")  # fmt: skip
        while session.status in ("asking", "reacting"):
            step = _ask_questions if session.status == "asking" else _react
            if not step(session):
                return 1
        for problem in session.problems:
            print(f"note: {problem}")
        return _play_back(session)
    except (ProbeError, ModelError, BeatPackError, ProfileError, OSError, ValueError) as exc:
        print(f"beat probe: {exc}", file=sys.stderr)
        return 1
    finally:
        home.engine.dispose()


def _probe_from_file(library: BeatLibrary, path: Path) -> int:
    data = safe_load(path.read_text("utf-8"))
    if isinstance(data, dict):  # a beat's stored profile carries notes beside the slots
        data = {k: v for k, v in data.items() if k not in ("unverified", "fact_source_suggestion")}
    profile = BeatProfile.model_validate(data)
    slug = profile.name_pitch.value.slug if profile.name_pitch.value else None
    if slug in library.known():
        print(f"beat probe: there is already a beat {slug!r}", file=sys.stderr)
        return 1
    pack = save_profile(library, profile, datetime.now(UTC))
    print(f"{pack.beat.beat}: saved from {path}; check it with: newsroom beat validate "
          f"{pack.beat.beat}")  # fmt: skip
    return 0


def _ask_questions(session: ProbeSession) -> bool:
    """The questions, one at a time, until there's nothing left to ask or you say enough.
    False if you leave (Ctrl-D); the session is kept."""
    while (question := session.next_question()) is not None:
        print(f"\n{session.asked + 1}. {question.text}")
        for n, chip in enumerate(question.chips, 1):
            print(f"   {n}. {chip}")
        reply = _read("> ")
        if reply is None:
            print(f"\nleft the probe; it's kept as {session.id}")
            return False
        if reply.casefold() in ("enough", "that's enough"):
            session.enough()
            break
        if reply.isdigit() and 1 <= int(reply) <= len(question.chips):
            reply = question.chips[int(reply) - 1]
        if not reply:
            continue
        try:
            session.answer(question.id, reply)
        except ProbeError as exc:
            if question.mode != "choice":
                raise
            print(exc)  # a custom voice's question takes one of its choices: ask again
    return True


_REACTION_KEYS: dict[str, Reaction] = {
    "c": "cover",
    "cover": "cover",
    "m": "maybe",
    "maybe": "maybe",
    "s": "skip",
    "skip": "skip",
}


def _react(session: ProbeSession) -> bool:
    """The example stories, one at a time: c, m or s, then reason numbers. A reaction that
    contradicts an earlier answer hands back to the questions for one follow-up. False if you
    leave (Ctrl-D); the session is kept."""
    for problem in session.problems:
        print(f"note: {problem}")
    session.problems = []
    print("\nSome stories to react to: c (cover it), m (maybe) or s (skip), then any reason "
          "numbers, e.g. 's 1 3'. Enter passes; 'enough' goes on to the playback.")  # fmt: skip
    for example in session.examples:
        if example.reaction is not None:
            continue
        mark = "  (hypothetical, not real news)" if example.kind == "hypothetical" else ""
        print(f"\n{example.id}. {example.headline}{mark}")
        about = " · ".join(x for x in (example.source, example.published_at) if x)
        for line in (about, example.excerpt):
            if line:
                print(f"    {line}")
        print("    " + " | ".join(
            f"{kind[0]}: " + ", ".join(f"{n} {r}" for n, r in enumerate(chips, 1))
            for kind, chips in REASONS.items()
        ))  # fmt: skip
        while True:
            reply = _read("> ")
            if reply is None:
                print(f"\nleft the probe; it's kept as {session.id}")
                return False
            if reply.casefold() in ("enough", "that's enough"):
                session.enough()
                return True
            if not reply:
                break
            key, *numbers = reply.split()
            reaction = _REACTION_KEYS.get(key.casefold())
            chips = REASONS[reaction] if reaction else ()
            numbered = all(n.isdigit() and 1 <= int(n) <= len(chips) for n in numbers)
            if reaction is None or not numbered:
                print("    c, m or s, then reason numbers from that list (or Enter to pass)")
                continue
            session.react(example.id, reaction, [chips[int(n) - 1] for n in numbers])
            if session.status == "asking":  # a follow-up question first
                return True
            break
    session.enough()
    return True


def _play_back(session: ProbeSession) -> int:
    """Here's what I understood: edit a line, confirm, or quit."""
    while True:
        lines = describe(session.profile)
        print("\nHere's what I understood:")
        for n, line in enumerate(lines, 1):
            guessed = "  (a guess)" if line.state == "inferred" else ""
            print(f"{n:>3}. {line.label}{guessed}")
            for sentence in line.sentences:
                print(f"     {sentence}")
        reply = _read("\n[y] save the beat  [e <number>] correct a line  [q] quit: ")
        if reply is None or reply.casefold() == "q":
            print(f"nothing saved; the probe is kept as {session.id}")
            return 1
        if reply.casefold() in ("y", "yes"):
            problems = session.confirm()
            if not problems:
                print(f"{session.beat}: saved. Start it with: newsroom run {session.beat} --once")
                return 0
            print("the beat can't be saved yet:")
            for problem in problems:
                print(f"  - {problem}")
            continue
        number = reply.removeprefix("e").strip()
        if number.isdigit() and 1 <= int(number) <= len(lines):
            line = lines[int(number) - 1]
            text = _read(f"{line.label}, in your words: ")
            if text:
                session.edit(line.slot, text)


def _read(prompt: str) -> str | None:
    """A line you typed, or None at the end of input."""
    try:
        return input(prompt).strip()
    except EOFError:
        return None


def _open_beat(name: str, home: Home, beats_dir: Path) -> BeatPack | None:
    """A beat to work on. A folder path is read as is (to try a pack before importing it);
    a name is the newsroom's beat. None, with a message, when there's no such beat."""
    if os.sep in name or "/" in name or name in (".", ".."):
        root = find_pack(name, ())
        if root is None:
            print(f"no beat pack folder at {name}", file=sys.stderr)
            return None
        return load_beat(root)
    library = BeatLibrary(home)
    if name not in library.slugs():
        folder = find_pack(name, (beats_dir, beats_dir / "examples"))
        hint = (f"; to add its pack folder: newsroom beat import {folder}" if folder
                else "; add one in the desk with Add a beat")  # fmt: skip
        print(f"no beat {name!r} in this newsroom{hint}", file=sys.stderr)
        return None
    return library.get(name)


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _report(name: str, problems: list[str]) -> int:
    print(f"{name}: {_count(len(problems), 'problem')}")
    for problem in problems:
        print(f"  - {problem}")
    return 1
