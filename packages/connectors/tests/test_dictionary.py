"""The data dictionary's rules (ADR 0070): the owner's words are confirmed; a draft never
overwrites them, only suggests; a schema change drops changed meanings back to inferred."""

import pytest

from newsroom_connectors.dictionary import (
    DictionaryError,
    accept,
    after_change,
    column_of,
    confirm,
    dismiss,
    edit,
    empty,
    merge_draft,
    table_of,
    to_review,
)
from newsroom_connectors.sql.introspect import SchemaChanges
from newsroom_schema.dictionary import ColumnMeaning, Dictionary, TableMeaning


def draft(*columns: tuple[str, str, str | None], kind: str | None = "records") -> Dictionary:
    return Dictionary.model_validate({"connection": "mma", "version": 0, "tables": [{
        "name": "fighters", "description": "One row per fighter", "kind": kind,
        "state": "inferred", "columns": [
            {"name": name, "meaning": meaning, "state": "inferred", "flag": flag}
            for name, meaning, flag in columns
        ]}]})  # fmt: skip


def test_a_draft_fills_inferred_meanings_with_their_flags() -> None:
    unsure = ("d2", "a date", "two date columns: not sure which")
    d = merge_draft(empty("mma"), draft(("dob", "date of birth", None), unsure))
    dob = column_of(d, "fighters", "dob")
    assert dob is not None and dob.meaning == "date of birth" and dob.state == "inferred"
    assert to_review(d)[0] == "fighters.d2"  # flagged first


def test_the_owners_edit_is_confirmed_and_never_overwritten_by_a_draft() -> None:
    d = merge_draft(empty("mma"), draft(("d2", "a date", "not sure")))
    d = edit(d, "fighters", "d2", meaning="date of the fighter's most recent bout")
    d2 = column_of(d, "fighters", "d2")
    assert d2 is not None and d2.state == "confirmed" and d2.flag is None
    redrafted = merge_draft(d, draft(("d2", "date of last fight", None)))
    kept = column_of(redrafted, "fighters", "d2")
    assert kept is not None and kept.meaning == "date of the fighter's most recent bout"
    assert kept.state == "confirmed"
    assert kept.suggested is not None and kept.suggested.meaning == "date of last fight"
    assert "fighters.d2" in to_review(redrafted)
    taken = column_of(accept(redrafted, "fighters", "d2"), "fighters", "d2")
    assert taken is not None and taken.meaning == "date of last fight" and taken.suggested is None
    kept_as_is = column_of(dismiss(redrafted, "fighters", "d2"), "fighters", "d2")
    assert kept_as_is is not None and kept_as_is.suggested is None
    assert kept_as_is.meaning == "date of the fighter's most recent bout"
    # The same draft again suggests nothing
    same = merge_draft(d, draft(("d2", "date of the fighter's most recent bout", None)))
    unchanged = column_of(same, "fighters", "d2")
    assert unchanged is not None and unchanged.suggested is None


def test_confirming_needs_something_to_confirm() -> None:
    d = merge_draft(empty("mma"), draft(("dob", "date of birth", "maybe")))
    confirmed = column_of(confirm(d, "fighters", "dob"), "fighters", "dob")
    assert confirmed is not None and confirmed.state == "confirmed" and confirmed.flag is None
    with pytest.raises(DictionaryError, match="no meaning yet"):
        confirm(d, "fighters", "weight")
    with pytest.raises(DictionaryError, match="has no kind"):
        edit(d, "fighters", "dob", kind="records")


def test_a_table_kind_and_description_are_edited_and_suggested_like_a_column() -> None:
    d = edit(merge_draft(empty("mma"), draft()), "fighters", kind="state")
    table = table_of(d, "fighters")
    assert table is not None and table.kind == "state" and table.state == "confirmed"
    assert table.description == "One row per fighter"  # a field not given keeps its text
    again = table_of(merge_draft(d, draft(kind="records")), "fighters")
    assert again is not None and again.kind == "state"
    assert again.suggested is not None and again.suggested.kind == "records"


def test_a_schema_change_drops_changed_meanings_back_and_forgets_gone_ones() -> None:
    d = merge_draft(empty("mma"), draft(("dob", "date of birth", None), ("w", "weight", None)))
    d = edit(edit(d, "fighters", "dob", meaning="date of birth"), "fighters", kind="records")
    d.tables.append(TableMeaning(name="old", state="confirmed", description="gone soon",
                                 columns=[ColumnMeaning(name="x", state="confirmed")]))  # fmt: skip
    after = after_change(d, SchemaChanges(removed_tables=["old"], changed_tables=["fighters"],
                                          retyped_columns=["fighters.dob"],
                                          removed_columns=["fighters.w"]))  # fmt: skip
    assert table_of(after, "old") is None
    fighters = table_of(after, "fighters")
    assert fighters is not None and fighters.state == "inferred" and fighters.flag
    dob = column_of(after, "fighters", "dob")
    assert dob is not None and dob.state == "inferred" and dob.meaning == "date of birth"
    assert column_of(after, "fighters", "w") is None


def test_on_sqlite_names_match_whatever_the_case() -> None:
    d = merge_draft(empty("mma"), draft(("DOB", "date of birth", None)), fold=True)
    d = edit(d, "FIGHTERS", "dob", fold=True, meaning="birth date")
    assert len(d.tables) == 1 and len(d.tables[0].columns) == 1
    after = after_change(d, SchemaChanges(retyped_columns=["fighters.DOB"]), fold=True)
    dob = column_of(after, "fighters", "dob", fold=True)
    assert dob is not None and dob.state == "inferred"
