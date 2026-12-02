import newsroom_schema


def test_imports() -> None:
    assert newsroom_schema.__doc__


def test_the_desks_step_settings_are_the_profiles_settings() -> None:
    """desk_api's StepSettings is a copy of beat_profile's Settings (ADR 0067), so the web app's
    types come from its own contract; the two must never drift."""
    from newsroom_schema import load_schema

    desk = dict(load_schema("desk_api")["$defs"]["StepSettings"])
    profile = dict(load_schema("beat_profile")["$defs"]["Settings"])
    desk.pop("description", None)
    profile.pop("description", None)
    assert desk == profile


def _resolved(node: object, defs: dict[str, object]) -> object:
    """A schema with its local $refs written out, to compare copies across files."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            return _resolved(defs[ref.removeprefix("#/$defs/")], defs)
        return {k: _resolved(v, defs) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [_resolved(v, defs) for v in node]
    return node


def test_the_desks_beat_details_are_the_packs_own_shapes() -> None:
    """desk_api's BeatSources, BeatEntity and BeatBudget copy the pack schemas (ADR 0067)."""
    from newsroom_schema import load_schema

    desk = load_schema("desk_api")["$defs"]
    sources, entities = load_schema("sources"), load_schema("entities")
    beat = load_schema("beat")
    edited = {k: sources["properties"][k] for k in ("x_watchlist", "rss", "search_seeds")}
    assert _resolved(desk["BeatSources"]["properties"], desk) == _resolved(edited, sources["$defs"])
    entity = entities["$defs"]["Entity"]
    assert _resolved(desk["BeatEntity"], desk) == _resolved(entity, entities["$defs"])
    assert _resolved(desk["BeatBudget"], desk) == _resolved(beat["properties"]["budget"], {})


def test_the_desks_connection_settings_are_the_connection_schema() -> None:
    """desk_api's DatabaseConnectionSettings copies connection.schema.json (ADR 0068)."""
    from newsroom_schema import load_schema

    desk = load_schema("desk_api")["$defs"]["DatabaseConnectionSettings"]
    connection = load_schema("connection")
    assert desk["properties"] == connection["properties"]
    assert desk["required"] == connection["required"]


def test_the_desks_dictionary_is_the_dictionary_schema() -> None:
    """desk_api's Dictionary copies dictionary.schema.json (ADR 0070), its parts renamed."""
    from newsroom_schema import load_schema

    desk = load_schema("desk_api")["$defs"]
    dictionary = load_schema("dictionary")
    root = {k: v for k, v in dictionary.items() if k in ("type", "additionalProperties",
                                                        "required", "properties")}  # fmt: skip
    copied = {k: v for k, v in desk["Dictionary"].items() if k != "description"}
    assert _resolved(copied, desk) == _resolved(root, dictionary["$defs"])
