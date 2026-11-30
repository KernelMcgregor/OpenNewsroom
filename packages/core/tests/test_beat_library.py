"""The newsroom's beats live in its database (ADR 0034): a pack folder is imported once, built
into the same pack the agents read, and exported on demand."""

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from newsroom_core.beatpack import BeatPackError, load_beat, read_pack
from newsroom_core.beats import BeatLibrary
from newsroom_core.home import Home, open_home

REPO = Path(__file__).parents[3]
EXAMPLES = REPO / "beats" / "examples"
CITY_HALL = EXAMPLES / "city-hall"
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return open_home(tmp_path / "home")


def test_an_imported_beat_is_the_same_pack_as_its_folder(home: Home) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    stored, folder = library.get("city-hall"), load_beat(CITY_HALL)
    assert stored.beat == folder.beat and stored.sources == folder.sources
    assert stored.entities == folder.entities and stored.style == folder.style
    assert stored.news == folder.news and stored.templates == folder.templates
    # Data files live in the home now, and the pack reads them from there.
    assert stored.root == library.files("city-hall")
    assert (stored.root / "data" / "votes.csv").is_file()
    assert stored.sources.x_fixture and (stored.root / stored.sources.x_fixture).is_file()


def test_the_folder_is_not_read_again_after_import(home: Home, tmp_path: Path) -> None:
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "packs" / "city-hall"))
    library = BeatLibrary(home)
    library.import_folder(copy, NOW)
    (copy / "style.md").write_text("Changed on disk.\n")
    shutil.rmtree(copy / "data")
    pack = library.get("city-hall")
    assert pack.style == load_beat(CITY_HALL).style  # the row is the beat
    assert (pack.root / "data" / "votes.csv").is_file()


def test_import_refuses_a_second_copy_unless_replacing(home: Home, tmp_path: Path) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    with pytest.raises(BeatPackError, match="already a beat"):
        library.import_folder(CITY_HALL, NOW)
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    (copy / "style.md").write_text("A new house style.\n\n## Voice\nPlain.\n")
    assert library.import_folder(copy, NOW, replace=True).style.startswith("A new house style")


def test_a_broken_folder_stores_nothing(home: Home, tmp_path: Path) -> None:
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    beat = copy / "beat.yaml"
    beat.write_text(beat.read_text().replace("approval: queue", "approval: yolo"))
    library = BeatLibrary(home)
    with pytest.raises(BeatPackError, match="approval"):
        library.import_folder(copy, NOW)
    assert library.slugs() == []


def test_a_row_is_held_to_the_same_rules_as_a_folder(home: Home) -> None:
    problems: list[str] = []
    source = read_pack(CITY_HALL, problems)
    assert problems == []
    library = BeatLibrary(home)
    broken = type(source)({**source.beat, "schedule": "every day"}, source.sources,
                          source.entities, source.style)  # fmt: skip
    with pytest.raises(BeatPackError, match="schedule"):
        library.save(broken, NOW)
    empty = type(source)(source.beat, source.sources, source.entities, "  ")
    with pytest.raises(BeatPackError, match="is empty"):
        library.save(empty, NOW)
    odd = type(source)(source.beat, source.sources, source.entities, source.style,
                       templates={"listicle": "Ten things."})  # fmt: skip
    with pytest.raises(BeatPackError, match="not a story type"):
        library.save(odd, NOW)
    assert library.slugs() == []


def test_export_writes_a_folder_that_imports_back(home: Home, tmp_path: Path) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    folder = library.export("city-hall", tmp_path / "out")
    exported = load_beat(folder)  # a valid pack folder
    assert exported.beat == load_beat(CITY_HALL).beat
    assert exported.templates == load_beat(CITY_HALL).templates
    with pytest.raises(BeatPackError, match="isn't empty"):
        library.export("city-hall", tmp_path / "out")
    other = BeatLibrary(open_home(tmp_path / "elsewhere"))
    assert other.import_folder(folder, NOW).beat == exported.beat
    assert not (folder / "voice.json").exists()  # only a beat with a custom voice has one


def test_a_voice_fingerprint_is_kept_on_the_row_and_exported(home: Home, tmp_path: Path) -> None:
    """ADR 0054: the fingerprint lives on the beat's row, and travels with its pack."""
    from newsroom_agents.fingerprint import build_fingerprint

    voice = build_fingerprint(["The vote was close, but it passed. So the buses run later now. "
                               "Riders asked for it. But the money is tight. So parks pay. "
                               "Nobody likes a cut. But this one was coming, and it came. "
                               "Still, the parks crowd is angry, and they will be back. The plan "
                               "lasts a year. So the fight comes back in spring, and it will "
                               "be louder."])  # fmt: skip
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "packs" / "city-hall"))
    (copy / "voice.json").write_text(voice.model_dump_json())
    library = BeatLibrary(home)
    library.import_folder(copy, NOW)
    shutil.rmtree(copy)  # the row is the beat now
    assert library.get("city-hall").voice == voice
    folder = library.export("city-hall", tmp_path / "out")
    assert load_beat(folder).voice == voice


def test_entries_name_each_beat(home: Home, tmp_path: Path) -> None:
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    beat = copy / "beat.yaml"
    beat.write_text(
        beat.read_text() + 'name: "City Hall Desk"\ndescription: "The council, the mayor."\n'
    )
    library = BeatLibrary(home)
    library.import_folder(copy, NOW)
    [entry] = library.entries()
    assert (entry.slug, entry.name, entry.description) == (
        "city-hall",
        "City Hall Desk",
        "The council, the mayor.",
    )
    assert entry.pack is not None


def test_removing_a_beat_keeps_its_files(home: Home) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    assert library.remove("city-hall")
    assert library.slugs() == []
    assert (library.files("city-hall") / "data").is_dir()
    with pytest.raises(BeatPackError, match="no beat"):
        library.get("city-hall")


def test_a_row_cannot_name_files_outside_its_beat(home: Home, tmp_path: Path) -> None:
    problems: list[str] = []
    source = read_pack(CITY_HALL, problems)
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    escaping = type(source)({**source.beat, "sources": "../../ESCAPED.yaml"}, source.sources,
                            source.entities, source.style)  # fmt: skip
    library.save(escaping, NOW)  # stored under the standard names: the row's parts are columns
    out = tmp_path / "out" / "deep"
    folder = library.export("city-hall", out)
    assert not list(tmp_path.rglob("ESCAPED.yaml"))
    assert (folder / "sources.yaml").is_file()
    # build_pack refuses the escape on its own too, for anything that builds from a source.
    from newsroom_core.beatpack import build_pack

    with pytest.raises(BeatPackError, match="outside the pack"):
        build_pack(library.files("city-hall"), escaping)


def test_a_bad_slug_is_refused_before_anything_is_written(home: Home, tmp_path: Path) -> None:
    problems: list[str] = []
    source = read_pack(CITY_HALL, problems)
    library = BeatLibrary(home)
    evil = type(source)({**source.beat, "beat": "../../EVILDIR"}, source.sources,
                        source.entities, source.style)  # fmt: skip
    with pytest.raises(BeatPackError, match="not a beat name"):
        library.save(evil, NOW)
    assert not list(tmp_path.rglob("EVILDIR"))
    missing = type(source)(source.beat, None, source.entities, source.style)
    with pytest.raises(BeatPackError, match=r"sources.yaml: missing"):
        library.save(missing, NOW)


def test_a_removed_beat_comes_back_only_when_imported_again(home: Home) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    library.remove("city-hall")
    assert library.slugs() == [] and library.known() == ["city-hall"]
    library.import_folder(CITY_HALL, NOW)  # a person asks: it's back
    assert library.slugs() == ["city-hall"]


def test_imports_leave_out_links_and_replacing_clears_old_files(home: Home, tmp_path: Path) -> None:
    copy = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    secret = tmp_path / "secret.txt"
    secret.write_text("not for sharing")
    (copy / "data" / "linked.csv").symlink_to(secret)
    library = BeatLibrary(home)
    pack = library.import_folder(copy, NOW)
    assert not (pack.root / "data" / "linked.csv").exists()
    (pack.root / "data" / "stale.csv").write_text("id\n")
    (copy / "data" / "linked.csv").unlink()
    pack = library.import_folder(copy, NOW, replace=True)
    assert not (pack.root / "data" / "stale.csv").exists()
    assert (pack.root / "data" / "votes.csv").is_file()


def test_export_copies_only_the_data_files(home: Home, tmp_path: Path) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    (library.files("city-hall") / "notes.txt").write_text("private scratch")
    folder = library.export("city-hall", tmp_path / "out")
    assert not (folder / "notes.txt").exists()
    assert (folder / "data" / "votes.csv").is_file()


def test_a_failed_replace_leaves_the_old_beat_and_its_files(home: Home, tmp_path: Path) -> None:
    library = BeatLibrary(home)
    library.import_folder(CITY_HALL, NOW)
    broken = Path(shutil.copytree(CITY_HALL, tmp_path / "city-hall"))
    fixture = broken / "fixtures" / "x_posts.json"
    target = tmp_path / "elsewhere.json"
    target.write_text(fixture.read_text())
    fixture.unlink()
    fixture.symlink_to(target)  # skipped when copying, so the staged beat lacks it
    with pytest.raises(BeatPackError, match="x_fixture"):
        library.import_folder(broken, NOW, replace=True)
    pack = library.get("city-hall")
    assert pack.sources.x_fixture and (pack.root / pack.sources.x_fixture).is_file()
    assert (pack.root / "data" / "votes.csv").is_file()
    assert not list(library.files("city-hall").parent.glob(".city-hall.*"))
