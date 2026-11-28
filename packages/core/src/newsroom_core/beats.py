"""The newsroom's beats (ADR 0034). A beat's row in the database is the beat; a pack folder is
how a beat is shared: imported once, exported on demand, never read again after import. A beat's
data files (the fact source's CSVs, recorded posts, documents) live in the home, in
`beats/<slug>/`, which is the pack's root for everything that reads files.
"""

import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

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

    def get(self, slug: str) -> BeatPack:
        row = self._records.get(slug)
        if row is None:
            raise BeatPackError([f"no beat {slug!r} in this newsroom"])
        return build_pack(self.files(slug), _source(row))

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
    ) -> BeatPack:
        """Check a beat's configuration, then store it as the beat's row. Nothing is stored if
        any check fails."""
        slug = source.beat.get("beat") if isinstance(source.beat, dict) else None
        if not isinstance(slug, str):
            raise BeatPackError(["beat.yaml: beat: the beat needs a name (its slug)"])
        self.files(slug).mkdir(parents=True, exist_ok=True)
        pack = build_pack(self.files(slug), source)
        self._records.save(_row(slug, source, profile, imported_from), now)
        return pack

    def import_folder(self, folder: Path, now: datetime, replace: bool = False) -> BeatPack:
        """Check a pack folder, copy its data files into the home, and store it as a beat."""
        pack = load_beat(folder)  # every check a folder gets, before anything is copied
        slug = pack.beat.beat
        if not replace and self._records.get(slug) is not None:
            raise BeatPackError([f"there is already a beat {slug!r}; import with replace"])
        problems: list[str] = []
        source = read_pack(pack.root, problems)
        target = self.files(slug)
        for relative in _data_files(pack):
            origin = pack.root / relative
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if origin.is_dir():
                shutil.copytree(origin, destination, dirs_exist_ok=True)
            elif origin.is_file():
                shutil.copy2(origin, destination)
        return self.save(source, now, imported_from=str(pack.root))

    def export(self, slug: str, folder: Path) -> Path:
        """Write a beat as a pack folder, `folder/<slug>`, ready to share or import elsewhere."""
        row = self._records.get(slug)
        if row is None:
            raise BeatPackError([f"no beat {slug!r} in this newsroom"])
        target = folder / slug
        if target.exists() and any(target.iterdir()):
            raise BeatPackError([f"{target} already exists and isn't empty"])
        target.mkdir(parents=True, exist_ok=True)
        beat = dict(row.beat)
        files = {"sources": "sources.yaml", "entities": "entities.yaml", "style": "style.md"}
        beat.update({k: str(beat.get(k) or v) for k, v in files.items()})
        _write_yaml(target / "beat.yaml", beat)
        _write_yaml(target / beat["sources"], row.sources)
        _write_yaml(target / beat["entities"], row.entities)
        (target / beat["style"]).write_text(row.style, encoding="utf-8")
        if row.news.strip():
            (target / "news.md").write_text(row.news.strip() + "\n", encoding="utf-8")
        for kind, text in sorted(row.templates.items()):
            (target / "story_types").mkdir(exist_ok=True)
            (target / "story_types" / f"{kind}.md").write_text(text.strip() + "\n", "utf-8")
        if self.files(slug).is_dir():
            shutil.copytree(self.files(slug), target, dirs_exist_ok=True)
        return target

    def remove(self, slug: str) -> bool:
        """Remove a beat's row. Its stories and its data files in the home are kept."""
        return self._records.remove(slug)


def import_new_beats(
    library: BeatLibrary,
    folders: Iterable[Path],
    now: datetime | None = None,
    warn: Callable[[str], None] = lambda note: None,
) -> list[str]:
    """Import each pack folder whose beat this newsroom doesn't have yet: the first time a
    newsroom opens, its folder beats and the shipped examples become rows. A beat already in the
    newsroom is never touched by its folder again. A broken folder is passed to `warn`."""
    now = now or datetime.now(UTC)
    known = set(library.slugs())
    imported = []
    for parent in folders:
        if not parent.is_dir():
            continue
        for folder in sorted(parent.iterdir()):
            if folder.name in known or not (folder / "beat.yaml").is_file():
                continue
            try:
                library.import_folder(folder, now)
            except (BeatPackError, OSError) as exc:
                warn(f"{folder}: not imported: {exc}")
                continue
            known.add(folder.name)
            imported.append(folder.name)
    return imported


def _data_files(pack: BeatPack) -> list[str]:
    """The pack's files that aren't configuration: they stay files, next to the beat's row."""
    paths = []
    if pack.beat.data_connector is not None:
        paths.append(pack.beat.data_connector.dir)
    if pack.sources.x_fixture:
        paths.append(pack.sources.x_fixture)
    paths.extend(doc.path for doc in pack.sources.document_sources or [])
    return paths


def _source(row: BeatRow) -> PackSource:
    return PackSource(row.beat, row.sources, row.entities, row.style, row.news, row.templates)


def _row(
    slug: str, source: PackSource, profile: dict[str, Any] | None, imported_from: str | None
) -> BeatRow:
    return BeatRow(slug, dict(source.beat), dict(source.sources), list(source.entities),
                   source.style, source.news, dict(source.templates), profile,
                   imported_from)  # fmt: skip


def _write_yaml(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1_000_000)
    path.write_text(text, encoding="utf-8")
