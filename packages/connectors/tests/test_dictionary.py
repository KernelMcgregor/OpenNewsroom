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
    drafted = merge_draft(empty("mma"), draft())
    with pytest.raises(DictionaryError, match="description is still a draft"):
        edit(drafted, "fighters", kind="state")  # would confirm the drafted description unread
    d = edit(drafted, "fighters", kind="state", description="One row per fighter")
    table = table_of(d, "fighters")
    assert table is not None and table.kind == "state" and table.state == "confirmed"
    assert table.description == "One row per fighter"  # a field not given keeps its text
    again = table_of(merge_draft(d, draft(kind="records")), "fighters")
    assert again is not None and again.kind == "state"
    assert again.suggested is not None and again.suggested.kind == "records"


def test_a_schema_change_drops_changed_meanings_back_and_forgets_gone_ones() -> None:
    d = merge_draft(empty("mma"), draft(("dob", "date of birth", None), ("w", "weight", None)))
    d = edit(d, "fighters", "dob", meaning="date of birth")
    d = edit(d, "fighters", kind="records", description="One row per fighter")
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


def test_nothing_is_confirmed_unread_or_empty() -> None:
    d = merge_draft(empty("mma"), draft(("w", "weight", None)))
    with pytest.raises(DictionaryError, match="still a draft"):
        edit(d, "fighters", "w", unit="kg")  # would confirm a meaning no one read
    both = column_of(edit(d, "fighters", "w", meaning="weight", unit="kg"), "fighters", "w")
    assert both is not None and both.state == "confirmed" and both.unit == "kg"
    with pytest.raises(DictionaryError, match="would say nothing"):
        edit(d, "fighters", "new", meaning="   ")
    with pytest.raises(DictionaryError, match="would say nothing"):
        edit(d, "fighters", "new", unit="kg")
    with pytest.raises(DictionaryError, match="no suggested change to dismiss"):
        dismiss(d, "fighters", "w")


def test_a_draft_suggests_only_what_it_says() -> None:
    d = edit(empty("mma"), "fighters", "w", meaning="weight", unit="kg")
    quiet = column_of(merge_draft(d, draft(("w", "weight", None))), "fighters", "w")
    assert quiet is not None and quiet.suggested is None  # no unit drafted: nothing to suggest
    other = merge_draft(d, draft(("w", "weigh-in weight", None)))
    taken = column_of(accept(other, "fighters", "w"), "fighters", "w")
    assert taken is not None and taken.meaning == "weigh-in weight" and taken.unit == "kg"
    # A later draft that agrees again clears the old suggestion
    agreed = column_of(merge_draft(other, draft(("w", "weight", None))), "fighters", "w")
    assert agreed is not None and agreed.suggested is None


def test_every_drafted_field_is_read_before_an_entry_is_confirmed() -> None:
    d = merge_draft(empty("mma"), draft(("active", "still fighting", None)))
    d.tables[0].columns[0].null_means = "retired"
    with pytest.raises(DictionaryError, match="null_means is still a draft"):
        edit(d, "fighters", "active", meaning="still fighting")
    both = column_of(edit(d, "fighters", "active", meaning="still fighting", null_means=None),
                     "fighters", "active")  # fmt: skip
    assert both is not None and both.state == "confirmed" and both.null_means is None


def test_review_tells_a_postgres_table_from_a_column() -> None:
    """A Postgres table's name has a dot in it (schema.table): never read as a column."""
    total = {"name": "total", "meaning": "order total", "state": "inferred"}
    orders = {"name": "public.orders", "description": "one row per order", "state": "inferred",
              "columns": [total]}  # fmt: skip
    d = Dictionary.model_validate({"connection": "pg", "version": 0, "tables": [orders]})
    assert to_review(d) == ["public.orders", "public.orders.total"]


def test_an_example_reading_what_was_removed_is_flagged_never_deleted() -> None:
    """Schema drift (ADR 0072): an example on a gone table or column stops being used."""
    from newsroom_connectors.dictionary import flag_examples
    from newsroom_connectors.sql.introspect import SchemaChanges
    from newsroom_schema.dictionary import Dictionary, Example

    def ex(claim: str, tables: list[str], reads: list[str], flag: str | None = None) -> Example:
        return Example(claim=claim, sql="SELECT 1", tables=tables, reads=reads, flag=flag)

    kept = Dictionary(connection="hall", version=1, tables=[], examples=[
        ex("result", ["votes"], ["votes.title", "votes.Result"]),
        ex("member", ["members"], ["members.name"]),
        ex("gone table", ["wards"], ["wards.name"]),
        ex("already", ["votes"], ["votes.result"], flag="an earlier reason"),
    ])  # fmt: skip
    changes = SchemaChanges(removed_columns=["votes.result"], removed_tables=["wards"])
    flagged = {e.claim: e.flag for e in flag_examples(kept, changes, fold=True).examples or []}
    assert flagged["result"] == "it reads votes.Result, which was removed"  # any case on SQLite
    assert flagged["member"] is None
    assert flagged["gone table"] == "it reads wards, wards.name, which was removed"
    assert flagged["already"] == "an earlier reason"
    assert flag_examples(kept, SchemaChanges(added_columns=["votes.x"])).examples == kept.examples


def test_a_redraft_of_a_meaning_a_schema_change_set_back_is_only_suggested() -> None:
    """ADR 0072: the owner's words survive a reinterpretation run."""
    from newsroom_connectors.dictionary import (
        DROPPED_BACK,
        accept,
        after_change,
        edit,
        empty,
        merge_draft,
    )
    from newsroom_connectors.sql.introspect import SchemaChanges

    mine = edit(empty("hall"), "votes", "held_on", meaning="the day the council voted")
    set_back = after_change(mine, SchemaChanges(retyped_columns=["votes.held_on"]))
    draft = Dictionary(connection="hall", version=0, tables=[TableMeaning(
        name="votes", state="inferred", columns=[ColumnMeaning(
            name="held_on", meaning="the vote's day, as text", state="inferred")])])  # fmt: skip
    merged = merge_draft(set_back, draft)
    held = merged.tables[0].columns[0]
    assert (held.meaning, held.flag) == ("the day the council voted", DROPPED_BACK)
    assert held.suggested is not None and held.suggested.meaning == "the vote's day, as text"
    taken = accept(merged, "votes", "held_on").tables[0].columns[0]
    assert (taken.meaning, taken.state, taken.flag) == ("the vote's day, as text", "confirmed",
                                                        None)  # fmt: skip


def test_a_confirmed_meaning_with_a_flag_of_its_own_is_still_kept_when_set_back() -> None:
    from newsroom_connectors.dictionary import DROPPED_BACK, after_change, merge_draft
    from newsroom_connectors.sql.introspect import SchemaChanges

    mine = Dictionary(connection="hall", version=1, tables=[TableMeaning(
        name="votes", state="inferred", columns=[ColumnMeaning(
            name="held_on", meaning="the day the council voted", state="confirmed",
            flag="the owner's own note")])])  # fmt: skip
    set_back = after_change(mine, SchemaChanges(retyped_columns=["votes.held_on"]))
    held = set_back.tables[0].columns[0]
    assert held.flag == f"{DROPPED_BACK}; the owner's own note"
    draft = Dictionary(connection="hall", version=0, tables=[TableMeaning(
        name="votes", state="inferred", columns=[ColumnMeaning(
            name="held_on", meaning="a text date", state="inferred")])])  # fmt: skip
    kept = merge_draft(set_back, draft).tables[0].columns[0]
    assert kept.meaning == "the day the council voted"
    assert kept.suggested is not None and kept.suggested.meaning == "a text date"
