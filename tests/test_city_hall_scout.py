"""The scout on the city-hall example: its recorded posts become one candidate, with the
mayor's words stored exactly as posted (what the verifier's quote check will read)."""

from datetime import UTC, datetime
from pathlib import Path

from newsroom_agents.scout import FixtureXSource, Scout
from newsroom_core.beatpack import load_beat
from newsroom_memory.db import create_engine, migrate
from newsroom_memory.evidence import EvidenceStore

CITY_HALL = Path(__file__).parents[1] / "beats" / "examples" / "city-hall"


def test_city_hall_fixture_sweep(tmp_path: Path) -> None:
    pack = load_beat(CITY_HALL)
    assert pack.sources.x_fixture
    engine = create_engine(f"sqlite:///{tmp_path / 'newsroom.db'}")
    migrate(engine)
    store = EvidenceStore(engine, beat="city-hall")
    scout = Scout(
        pack.sources, pack.index, store, x=FixtureXSource(pack.root / pack.sources.x_fixture)
    )
    result = scout.sweep(datetime(2026, 11, 24, tzinfo=UTC), datetime(2026, 11, 24, 18, tzinfo=UTC))

    [candidate] = result.candidates  # the road-closure post names no entity
    assert result.errors == []
    assert "event/transit-budget-vote" in candidate.entities
    assert candidate.max_trust == "high"
    sources = []
    for ev in candidate.evidence_ids:
        stored = store.get(ev)
        assert stored is not None
        sources.append(stored.item.source)
        if stored.item.source == "@MayorAlvarez":
            assert stored.item.text.startswith("We're not done yet.")
    assert sources == ["@CityCouncil", "@MayorAlvarez", "@CityHallNews"]
    engine.dispose()
