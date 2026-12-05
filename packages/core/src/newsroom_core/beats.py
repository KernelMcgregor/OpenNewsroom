"""The newsroom's beats (ADR 0034). A beat's row in the database is the beat; a pack folder is
how a beat is shared: imported when a person asks (`newsroom beat import`), exported on
demand, never read again after import. A newsroom starts with no beats. A beat's
data files (the fact source's CSVs, recorded posts, documents) live in the home, in
`beats/<slug>/`, which is the pack's root for everything that reads files.
"""

import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from newsroom_connectors import FactSourceError, open_fact_source
from newsroom_core.beatpack import (
    BeatPack,
    BeatPackError,
    PackSource,
    build_pack,
    display_name,
    load_beat,
    read_pack,
)
from newsroom_core.home import Home
from newsroom_memory.beats import BeatRecords, BeatRow

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # the beat schema's pattern
# In a row, the parts are columns: their pack file names are always these (ADR 0034).
FILE_NAMES = {"sources": "sources.yaml", "entities": "entities.yaml", "style": "style.md"}


class StaleBeat(BeatPackError):
    """The beat was saved by someone else after the version being saved over was read."""

    def __init__(self, slug: str) -> None:
        super().__init__([f"{slug}: changed since it was read; read it again"])


@dataclass(frozen=True)
class BeatEntry:
    """A beat as the desk lists it. `pack` is None when its configuration doesn't check out
    (an older row, say), with the reasons in `problems`."""

    slug: str
    name: str
    description: str
    pack: BeatPack | None
    problems: tuple[str, ...] = ()


class BeatLibrary:
    def __init__(self, home: Home) -> None:
        self._records = BeatRecords(home.engine)
        self._files = home.root / "beats"

    def files(self, slug: str) -> Path:
        """Where a beat's data files live: its pack's root."""
        return self._files / slug

    def slugs(self) -> list[str]:
        return self._records.slugs()

    def known(self) -> list[str]:
        """Every beat this newsroom has had, removed ones too: none is imported again unasked."""
        return self._records.slugs(removed=True)

    def get(self, slug: str) -> BeatPack:
        return build_pack(self.files(slug), _source(self.row(slug)))

    def row(self, slug: str) -> BeatRow:
        """The beat's stored row, as it is: its configuration, profile and when it last changed."""
        row = self._records.get(slug)
        if row is None:
            raise BeatPackError([f"no beat {slug!r} in this newsroom"])
        return row

    def source(self, slug: str) -> PackSource:
        """The beat's configuration, unchecked: what an edit starts from."""
        return _source(self.row(slug))

    def entries(self) -> list[BeatEntry]:
        entries = []
        for slug in self.slugs():
            row = self._records.get(slug)
            if row is None:
                continue
            description = str(row.beat.get("description") or "")
            try:
                pack = build_pack(self.files(slug), _source(row))
            except BeatPackError as exc:
                name = str(row.beat.get("name") or slug)
                entries.append(BeatEntry(slug, name, description, None, tuple(exc.problems)))
                continue
            entries.append(BeatEntry(slug, display_name(pack.beat), description, pack))
        return entries

    def save(
        self,
        source: PackSource,
        now: datetime,
        profile: dict[str, Any] | None = None,
        imported_from: str | None = None,
        expected: datetime | None = None,
    ) -> BeatPack:
        """Check a beat's configuration, then store it as the beat's row. Nothing is stored if
        any check fails, or, with `expected`, if the beat was saved since then (StaleBeat)."""
        slug = source.beat.get("beat") if isinstance(source.beat, dict) else None
        if not isinstance(slug, str) or not SLUG.match(slug):
            raise BeatPackError([f"beat.yaml: beat: {slug!r} is not a beat name (a-z, 0-9, -)"])
        source = _standard(source)
        pack = build_pack(self.files(slug), source)  # every check, before anything is written
        self.files(slug).mkdir(parents=True, exist_ok=True)
        if not self._records.save(_row(slug, source, profile, imported_from), now, expected):
            raise StaleBeat(slug)
        return pack

    def replace(
        self,
        slug: str,
        source: PackSource,
        now: datetime,
        profile: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        expected: datetime | None = None,
    ) -> BeatPack:
        """Save a changed configuration over an existing beat, keeping what an edit doesn't
        change: its profile and where it was imported from (ADR 0067). `profile` updates a
        probe-made beat's profile to match the change. With `expected`, only if the beat is
        still as last saved then (StaleBeat otherwise)."""
        row = self.row(slug)
        if source.beat.get("beat") != slug:
            raise BeatPackError([f"beat.yaml: beat: an edit can't rename {slug!r}"])
        stored = row.profile
        if stored is not None and profile is not None:
            stored = profile(stored)
        return self.save(source, now, profile=stored, imported_from=row.imported_from,
                         expected=expected)  # fmt: skip

    def import_folder(self, folder: Path, now: datetime, replace: bool = False) -> BeatPack:
        """Check a pack folder, copy its data files into the home, and store it as a beat."""
        pack = load_beat(folder)  # every check a folder gets, before anything is copied
        slug = pack.beat.beat
        if not replace and slug in self.slugs():
            raise BeatPackError([f"there is already a beat {slug!r}; import with replace"])
        problems: list[str] = []
        source = _standard(read_pack(pack.root, problems))
        # Copy into a staging folder and check the beat there: a failed import or replace
        # leaves the old beat and its files exactly as they were.
        target = self.files(slug)
        staging = self._files / f".{slug}.importing"
        if staging.exists():
            shutil.rmtree(staging)
        try:
            for relative in _data_files(pack):
                _copy_inside(pack.root, pack.root / relative, staging / relative)
            staging.mkdir(parents=True, exist_ok=True)
            build_pack(staging, source)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        old = self._files / f".{slug}.replaced"
        if target.exists():
            shutil.rmtree(old, ignore_errors=True)
            target.rename(old)
        staging.rename(target)  # a replaced beat keeps none of its old files
        shutil.rmtree(old, ignore_errors=True)
        return self.save(source, now, imported_from=str(pack.root))

    def export(self, slug: str, folder: Path) -> Path:
        """Write a beat as a pack folder, `folder/<slug>`, ready to share or import elsewhere."""
        row = self._records.get(slug)
        if row is None:
            raise BeatPackError([f"no beat {slug!r} in this newsroom"])
        pack = self.get(slug)  # a beat that doesn't check out isn't exported
        target = folder / slug
        if target.exists() and any(target.iterdir()):
            raise BeatPackError([f"{target} already exists and isn't empty"])
        target.mkdir(parents=True, exist_ok=True)
        beat = {**row.beat, **FILE_NAMES}  # the standard names, whatever a row says
        _write_yaml(target / "beat.yaml", beat)
        _write_yaml(target / beat["sources"], row.sources)
        _write_yaml(target / beat["entities"], row.entities)
        (target / beat["style"]).write_text(row.style, encoding="utf-8")
        if row.news.strip():
            (target / "news.md").write_text(row.news.strip() + "\n", encoding="utf-8")
        if row.voice is not None:
            text = json.dumps(row.voice, indent=2, ensure_ascii=False)
            (target / "voice.json").write_text(text + "\n", encoding="utf-8")
        for kind, text in sorted(row.templates.items()):
            (target / "story_types").mkdir(exist_ok=True)
            (target / "story_types" / f"{kind}.md").write_text(text.strip() + "\n", "utf-8")
        for relative in _data_files(pack):  # only the data files, never anything else there
            _copy_inside(pack.root, pack.root / relative, target / relative)
        return target

    def remove(self, slug: str) -> bool:
        """Remove a beat. Its stories, its memory (imported coverage included, #294) and its data
        files in the home are kept, and its folder, if it came from one, isn't imported again on
        its own (`import` brings it back, with them)."""
        return self._records.remove(slug)


def check_data(pack: BeatPack) -> list[str]:
    """The beat's data, checked through its fact source (`newsroom beat validate`): every
    problem, each naming its file inside the pack's data folder; [] when it has none."""
    if pack.beat.data_connector is None:
        return []
    try:
        return open_fact_source(pack.root, pack.beat, pack.entities).check()
    except FactSourceError as exc:
        folder = pack.beat.data_connector.dir.rstrip("/")
        # Prefix bare file names ("orgs.csv: ...") with the pack's data folder.
        return [p if "/" in p.split(":", 1)[0] else f"{folder}/{p}" for p in exc.problems]


def _data_files(pack: BeatPack) -> list[str]:
    """The pack's files that aren't configuration: they stay files, next to the beat's row."""
    paths = []
    if pack.beat.data_connector is not None:
        paths.append(pack.beat.data_connector.dir)
    if pack.sources.x_fixture:
        paths.append(pack.sources.x_fixture)
    paths.extend(doc.path for doc in pack.sources.document_sources or [])
    return paths


def _copy_inside(root: Path, origin: Path, destination: Path) -> None:
    """Copy a data file or folder, leaving out symbolic links: a pack's files are its own, and a
    link could pull in anything on the machine (then into an export meant for sharing)."""
    if origin.is_symlink() or not origin.resolve().is_relative_to(root.resolve()):
        return
    if origin.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origin, destination)
        return
    for folder, dirs, files in os.walk(origin):
        here = Path(folder)
        dirs[:] = [d for d in dirs if not (here / d).is_symlink()]
        for name in files:
            if not (here / name).is_symlink():
                out = destination / (here / name).relative_to(origin)
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(here / name, out)


def _standard(source: PackSource) -> PackSource:
    """The source with the standard file names: in a row, the parts are columns."""
    beat = {**source.beat, **FILE_NAMES} if isinstance(source.beat, dict) else source.beat
    return PackSource(beat, source.sources, source.entities, source.style, source.news,
                      source.templates, source.voice)  # fmt: skip


def _source(row: BeatRow) -> PackSource:
    return PackSource(row.beat, row.sources, row.entities, row.style, row.news, row.templates,
                      row.voice)  # fmt: skip


def _row(
    slug: str, source: PackSource, profile: dict[str, Any] | None, imported_from: str | None
) -> BeatRow:
    return BeatRow(slug, dict(source.beat), dict(source.sources), list(source.entities),
                   source.style, source.news, dict(source.templates), profile,
                   imported_from, source.voice)  # fmt: skip


def _write_yaml(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1_000_000)
    path.write_text(text, encoding="utf-8")
