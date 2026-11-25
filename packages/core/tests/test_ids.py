from datetime import UTC, datetime

from newsroom_core.ids import new_story_id, slugify
from newsroom_schema import load_schema

T = datetime(2026, 11, 24, 14, 5, tzinfo=UTC)


def test_story_ids_match_the_schema_and_sort_by_time() -> None:
    import re

    pattern = load_schema("story")["$defs"]["StoryId"]["pattern"]
    a, b = new_story_id(T), new_story_id(datetime(2026, 11, 25, tzinfo=UTC))
    assert re.match(pattern, a) and re.match(pattern, b)
    assert a < b and new_story_id(T) != a  # random tail


def test_slugify() -> None:
    assert slugify("Council delays transit budget vote to March 12!") == (
        "council-delays-transit-budget-vote-to-march-12"
    )
    messy = f"  {chr(0xC1)}lvarez: {chr(0x2018)}We{chr(0x2019)}re not done{chr(0x2019)} "
    assert slugify(messy) == "alvarez-were-not-done"
    assert slugify("!!!") == "story"
    assert len(slugify("word " * 40)) <= 80
