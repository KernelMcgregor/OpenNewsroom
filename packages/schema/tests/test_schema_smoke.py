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
