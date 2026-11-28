"""Slice 3 done-when: `newsroom beat validate city-hall` passes, and "the mayor" resolves to the
right entity and a fact is read for it (docs/build-plan.md)."""

import shutil
import subprocess
import sys
from pathlib import Path

from newsroom_connectors import open_fact_source
from newsroom_connectors.facts import Fact
from newsroom_core.beatpack import load_beat

REPO = Path(__file__).parents[1]


def test_newsroom_beat_validate_city_hall_passes(tmp_path: Path) -> None:
    # The console script installed next to this interpreter (newsroom.exe on Windows).
    newsroom = shutil.which("newsroom", path=str(Path(sys.executable).parent))
    assert newsroom, "the newsroom script is not installed: run uv sync"
    result = subprocess.run(
        # A home of its own: never the developer's newsroom-data in the repo.
        [newsroom, "beat", "validate", "city-hall", "--home", str(tmp_path / "home")],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "city-hall: OK" in result.stdout


def test_the_mayor_resolves_and_has_a_cited_fact() -> None:
    pack = load_beat(REPO / "beats" / "examples" / "city-hall")
    facts = open_fact_source(pack.root, pack.beat, pack.entities)
    mayor = pack.index.resolve("the mayor")
    assert mayor == "person/maria-alvarez"
    assert facts.get_fact(mayor, "title") == Fact(mayor, "title", "Mayor", "data:people/1234")


def test_the_example_story_citation_resolves() -> None:
    # packages/schema/examples cites data:votes/5521 for "cleared committee 7-2".
    pack = load_beat(REPO / "beats" / "examples" / "city-hall")
    facts = open_fact_source(pack.root, pack.beat, pack.entities)
    yes = facts.get_fact("event/transit-budget-vote", "yes")
    no = facts.get_fact("event/transit-budget-vote", "no")
    assert yes is not None and no is not None
    assert (yes.value, no.value, yes.via) == ("7", "2", "data:votes/5521")
    # The full council vote is only scheduled: its tally is blank, so there is no fact.
    assert facts.get_fact("event/transit-budget-council-vote", "yes") is None
