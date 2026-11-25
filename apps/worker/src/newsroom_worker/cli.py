"""The `newsroom` command line."""

import argparse
import os
import sys
from pathlib import Path

from newsroom_connectors import FactSourceError, open_fact_source
from newsroom_core.beatpack import BeatPackError, load_beat

EXIT_CODES = "exit codes: 0 valid, 1 problems found, 2 usage error, 3 pack not found"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="newsroom", description="A self-hosted AI newsroom.")
    commands = parser.add_subparsers(dest="command", required=True)
    beat = commands.add_parser("beat", help="work with beat packs")
    beat_commands = beat.add_subparsers(dest="beat_command", required=True)
    validate = beat_commands.add_parser(
        "validate", help="check a beat pack and its data", epilog=EXIT_CODES
    )
    validate.add_argument(
        "pack", help="a beat name (e.g. city-hall), or a folder path (e.g. ./my-pack)"
    )
    validate.add_argument(
        "--beats-dir",
        type=Path,
        default=Path(os.environ.get("NEWSROOM_BEATS", "beats")),
        help="where to look up beat names, and its examples/ folder "
        "(default: $NEWSROOM_BEATS or ./beats)",
    )
    args = parser.parse_args(argv)
    return validate_beat(args.pack, args.beats_dir)


def validate_beat(name: str, beats_dir: Path = Path("beats")) -> int:
    """0 if the pack and its data are valid, 1 with every problem listed, 3 if not found."""
    search = (beats_dir, beats_dir / "examples")
    root = _find_pack(name, search)
    if root is None:
        looked = " and ".join(f"{d}/" for d in search)
        print(f"no beat pack {name!r} (looked for a folder, then in {looked})", file=sys.stderr)
        return 3
    try:
        pack = load_beat(root)
    except BeatPackError as exc:
        return _report(name, exc.problems)
    problems: list[str] = []
    if pack.beat.data_connector is not None:
        try:
            problems = open_fact_source(pack.root, pack.beat, pack.entities).check()
        except FactSourceError as exc:
            folder = pack.beat.data_connector.dir.rstrip("/")
            # Prefix bare file names ("orgs.csv: ...") with the pack's data folder.
            problems = [p if "/" in p.split(":", 1)[0] else f"{folder}/{p}" for p in exc.problems]
    if problems:
        return _report(name, problems)
    sources = pack.sources
    print(
        f"{pack.beat.beat}: OK ({_count(len(pack.entities), 'entity', 'entities')}, "
        f"{_count(len(sources.x_watchlist or []), 'X account')}, "
        f"{_count(len(sources.rss or []), 'RSS feed')}, approval: {pack.beat.approval})"
        f" [{root}]"
    )
    return 0


def _find_pack(name: str, search: tuple[Path, ...]) -> Path | None:
    """A bare name is only looked up in the beats folders, so a stray local folder can't
    shadow a real pack. Anything with a path separator is a path."""
    is_path = os.sep in name or "/" in name or name in (".", "..")
    candidates = [Path(name)] if is_path else [d / name for d in search]
    return next((c for c in candidates if (c / "beat.yaml").is_file()), None)


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _report(name: str, problems: list[str]) -> int:
    print(f"{name}: {_count(len(problems), 'problem')}")
    for problem in problems:
        print(f"  - {problem}")
    return 1
