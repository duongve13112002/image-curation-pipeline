"""The manifest builder and the reader: the remove truth table over every `export.remove.*` key, `tags` written as
`list<string>` (N159, re-checked here on the installed pyarrow and on both CI platforms), and the reader's refusals
(Hypothesis `ci` profile for the reader)."""

from __future__ import annotations

import io
import re
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st
from s9_helpers import decision_row, decisions_table, export_settings

from curation.export import TAGS_TYPE, ManifestError, build_manifest, check_manifest, read_manifest, remove_of
from curation.export.manifest import _remove_column, encode, manifest_schema
from curation.profile.enums import FLAGS, OUTCOMES

DEFAULT_REMOVED = {"reject", "duplicate", "non_image", "invalid"}
EXTRAS = ("outcome", "reasons", "content_id", "run_id", "config_hash")


# ---- N159 on the installed pyarrow ------------------------------------------------------------------------------
def test_n159_facts_hold_on_the_installed_pyarrow() -> None:
    assert pa.array([[], []]).type == pa.list_(pa.null())  # inference picks list<null>: never infer
    assert pa.array([[], []], type=TAGS_TYPE).type == TAGS_TYPE
    assert pa.list_(pa.field("item", pa.string())) == pa.list_(pa.field("element", pa.string()))
    assert pa.list_(pa.string()) != pa.large_list(pa.string())
    # T-013: a null row passes a `nullable=False` field when building a table, so writers must count nulls themselves
    schema = pa.schema([pa.field("tags", TAGS_TYPE, nullable=False)])
    with_null = pa.Table.from_pydict({"tags": [None, ["x"]]}, schema=schema)
    assert with_null["tags"].null_count == 1
    # ... and Parquet then writes that null row as `[]` without an error (a silent change), while Arrow IPC keeps the
    # null: the builder refuses null rows before encoding, never after
    assert pq.read_table(io.BytesIO(_parquet(with_null)))["tags"].to_pylist() == [[], ["x"]]
    sink = io.BytesIO()
    with pa.ipc.new_file(sink, schema) as w:
        w.write_table(with_null)
    assert pa.ipc.open_file(io.BytesIO(sink.getvalue())).read_all()["tags"].null_count == 1


@pytest.mark.parametrize("fmt", ["parquet", "arrow"])
def test_an_all_empty_tags_column_keeps_its_type_in_both_formats(fmt: str) -> None:
    s = export_settings(format=fmt)
    rows = [decision_row("x/1.jpg", "keep"), decision_row("2.jpg", "no_match")]
    table = build_manifest("a", [decisions_table(rows)], s)
    back = read_manifest(encode(table, fmt), name="m")
    assert back.schema.field("tags").type == TAGS_TYPE and not back.schema.field("tags").nullable
    assert back["tags"].to_pylist() == [[], []] and back["tags"].null_count == 0


# ---- remove truth table -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("outcome", OUTCOMES)
@pytest.mark.parametrize("no_match", [False, True])
@pytest.mark.parametrize("unresolved", [False, True])
def test_remove_truth_table_over_outcomes_and_bools(outcome: str, no_match: bool, unresolved: bool) -> None:
    s = export_settings(remove__no_match=no_match, remove__unresolved_review=unresolved)
    expected = (
        outcome in DEFAULT_REMOVED
        or (outcome == "no_match" and no_match)
        or (outcome == "review" and unresolved)
    )
    assert remove_of(outcome, (), s) is expected


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_remove_outcomes_override_keeps_only_the_listed_outcomes(outcome: str) -> None:
    s = export_settings(remove__outcomes=["duplicate"])
    assert remove_of(outcome, (), s) is (outcome == "duplicate")
    nothing = export_settings(remove__outcomes=[])
    assert remove_of(outcome, (), nothing) is False  # R-001: an empty list removes nothing


def test_remove_flags_remove_even_kept_rows_and_only_listed_flags() -> None:
    s = export_settings(remove__flags=["nsfw_explicit"])
    assert remove_of("keep", ["blur", "nsfw_explicit"], s) is True
    assert remove_of("keep", ["blur"], s) is False
    assert remove_of("no_match", ["nsfw_explicit"], s) is True
    assert remove_of("keep", ["nsfw_explicit"], export_settings()) is False  # default: flags remove nothing


def test_defaults_never_remove_no_match_review_or_keep() -> None:
    s = export_settings()
    assert [remove_of(o, (), s) for o in ("keep", "no_match", "review")] == [False, False, False]


_bool = st.booleans()


@given(
    rows=st.lists(
        st.tuples(st.sampled_from(OUTCOMES), st.lists(st.sampled_from(FLAGS), max_size=3, unique=True)),
        max_size=12,
    ),
    outcomes=st.lists(st.sampled_from(sorted(DEFAULT_REMOVED)), unique=True),
    flags=st.lists(st.sampled_from(FLAGS), unique=True, max_size=4),
    no_match=_bool,
    unresolved=_bool,
)
def test_vectorised_remove_equals_the_row_function(
    rows: list[tuple[str, list[str]]], outcomes: list[str], flags: list[str], no_match: bool, unresolved: bool
) -> None:
    s = export_settings(
        remove__outcomes=outcomes,
        remove__flags=flags,
        remove__no_match=no_match,
        remove__unresolved_review=unresolved,
    )
    outcome = pa.chunked_array([pa.array([r[0] for r in rows], pa.string())])
    flag_col = pa.chunked_array([pa.array([r[1] for r in rows], pa.list_(pa.string()))])
    got = _remove_column(outcome, flag_col, s).to_pylist()
    assert got == [remove_of(o, f, s) for o, f in rows]


# ---- builder ----------------------------------------------------------------------------------------------------
def test_manifest_columns_types_and_verbatim_tags() -> None:
    tags = ["Áo bà ba", "a;b", "c,d", "e|f"]
    rows = [
        decision_row("cats/1.jpg", "keep", tags, flags=["blur"]),
        decision_row("notes.txt", "non_image", reasons=["NON_IMAGE"], content=None),
        decision_row("cats/2.jpg", "no_match", reasons=["NO_MATCH"], flags=["text_heavy", "uncertain"]),
    ]
    m = build_manifest("a", [decisions_table(rows)], export_settings())
    assert m.schema == manifest_schema(EXTRAS)
    assert m.column_names == ["relative_path", "remove", "tags", "uncertain", "generated_tags", *EXTRAS]
    assert m["tags"].to_pylist() == [tags, [], []]
    assert m["generated_tags"].to_pylist() == [[], [], []]  # T-CTXGEN: always written
    # T-NOREVIEW: the decision flag, always a column
    assert m["uncertain"].to_pylist() == [False, False, True]
    assert m["remove"].to_pylist() == [False, True, False]
    assert m["content_id"].to_pylist()[1] is None
    check_manifest(m, name="m")


def test_extra_columns_follow_contract_order_and_none_gives_three_columns() -> None:
    rows = [decision_row("1.jpg", "keep")]
    s = export_settings(extra_columns=["config_hash", "outcome"])
    m = build_manifest("a", [decisions_table(rows)], s)
    required = ["relative_path", "remove", "tags", "uncertain", "generated_tags"]
    assert m.column_names == [*required, "outcome", "config_hash"]
    m = build_manifest("a", [decisions_table(rows)], export_settings(extra_columns=[]))
    assert m.column_names == required


def test_generated_tags_are_copied_from_the_decisions_and_must_be_a_subset_of_tags() -> None:
    """T-CTXGEN: the S8 column reaches the manifest unchanged; a builder and the reader refuse a broken one."""
    rows = [
        decision_row("1.jpg", "keep", ["Cat", "Bird"], generated=["Bird"]),
        decision_row("2.jpg", "keep", ["Cat"]),
    ]
    m = build_manifest("a", [decisions_table(rows)], export_settings())
    assert m["generated_tags"].to_pylist() == [["Bird"], []]
    assert check_manifest(m, name="m") is m
    bad = decisions_table([decision_row("1.jpg", "keep", ["Cat"], generated=["Dog"])])
    with pytest.raises(ManifestError, match=r"generated_tags.*\['Dog'\]"):
        build_manifest("a", [bad], export_settings())
    with pytest.raises(ManifestError, match="no column 'generated_tags'"):
        build_manifest("a", [decisions_table(rows).drop_columns(["generated_tags"])], export_settings())
    with pytest.raises(ManifestError, match="no column 'generated_tags'"):
        check_manifest(m.drop_columns(["generated_tags"]), name="m")
    nulls = m.set_column(4, "generated_tags", pa.array([None, []], TAGS_TYPE))
    with pytest.raises(ManifestError, match="'generated_tags' has 1 null rows"):
        check_manifest(nulls, name="m")
    text = m.set_column(4, "generated_tags", pa.array(["Bird", ""]))
    with pytest.raises(ManifestError, match="'generated_tags' has type string"):
        check_manifest(text, name="m")


def test_an_uncertain_row_is_kept_unless_the_flag_is_listed_for_removal() -> None:
    rows = [decision_row("1.jpg", "keep", ["x"], flags=["uncertain"]), decision_row("2.jpg", "keep", ["x"])]
    kept = build_manifest("a", [decisions_table(rows)], export_settings())
    assert kept["remove"].to_pylist() == [False, False]
    quarantine = export_settings(remove__flags=["uncertain"])  # non-default override: quarantine kept doubt
    assert build_manifest("a", [decisions_table(rows)], quarantine)["remove"].to_pylist() == [True, False]


def test_rows_keep_the_listing_order_of_the_shards() -> None:
    t1 = decisions_table([decision_row("b/1.jpg", "keep"), decision_row("b/2.jpg", "keep")])
    t2 = decisions_table([decision_row("a/1.jpg", "keep")])
    m = build_manifest("a", [t1, t2], export_settings())
    assert m["relative_path"].to_pylist() == ["b/1.jpg", "b/2.jpg", "a/1.jpg"]
    assert build_manifest("a", [], export_settings()).num_rows == 0


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([decision_row("1.jpg", "keep", ["x", "x"])], "repeats an element"),
        ([decision_row("1.jpg", "keep", ["x", ""])], "empty element"),
        ([decision_row("1.jpg", "keep", source="b")], "rows of another source"),
        (
            [decision_row("1.jpg", "keep"), decision_row("2.jpg", "removed")],
            "column 'outcome' holds the unknown value 'removed' in row 1 ('2.jpg')",
        ),
        (
            [
                decision_row("1.jpg", "keep", flags=["blur"]),
                decision_row("2.jpg", "keep", flags=["blur", "fuzzy"]),
            ],
            "column 'flags' holds the unknown value 'fuzzy' in row 1 ('2.jpg')",
        ),
        (
            [decision_row("1.jpg", "reject", reasons=["SPAM"])],
            "column 'reasons' holds the unknown value 'SPAM' in row 0 ('1.jpg')",
        ),
    ],
)
def test_builder_refuses_broken_decisions(rows: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ManifestError, match=re.escape(message)):
        build_manifest("a", [decisions_table(rows)], export_settings(), where=["k/decisions.parquet"])


def test_builder_refuses_a_null_tags_row_that_pyarrow_let_through() -> None:
    row = decision_row("1.jpg", "keep")
    row["tags"] = None
    with pytest.raises(ManifestError, match="k: column 'tags' has 1 null rows"):
        build_manifest("a", [decisions_table([row])], export_settings(), where=["k"])


def test_builder_refuses_a_string_tags_column_and_a_missing_column() -> None:
    t = decisions_table([decision_row("1.jpg", "keep", ["x"])])
    bad = t.set_column(t.schema.get_field_index("tags"), "tags", pa.array(["x"], pa.string()))
    with pytest.raises(ManifestError, match="column 'tags' has type string"):
        build_manifest("a", [bad], export_settings())
    with pytest.raises(ManifestError, match="no column 'flags'"):
        build_manifest("a", [t.drop_columns(["flags"])], export_settings())


# ---- reader -----------------------------------------------------------------------------------------------------
def _parquet(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def _with_tags(tags: pa.Array) -> pa.Table:
    n = len(tags)
    return pa.table(
        {
            "relative_path": pa.array(["1.jpg"] * n),
            "remove": [False] * n,
            "tags": tags,
            "uncertain": [False] * n,
            "generated_tags": pa.array([[]] * n, TAGS_TYPE),  # T-CTXGEN: required, always written
        }
    )


@pytest.mark.parametrize(
    ("tags", "found"),
    [
        (pa.array(["a;b"], pa.string()), "type string"),
        (pa.array([[]], pa.list_(pa.null())), "type list<item: null>"),
        (pa.array([["x"]], pa.large_list(pa.string())), "type large_list<item: string>"),
        (pa.array([[1]], pa.list_(pa.int64())), "type list<item: int64>"),
    ],
)
def test_reader_refuses_other_tags_types_naming_file_column_and_type(tags: pa.Array, found: str) -> None:
    with pytest.raises(ManifestError) as info:
        read_manifest(_parquet(_with_tags(tags)), name="exports/r/a/manifest.parquet")
    text = str(info.value)
    assert "exports/r/a/manifest.parquet" in text and "column 'tags'" in text
    assert "expected list<string>" in text
    assert found.split()[1].split("<")[0] in text  # the type found is named
    assert "rebuild it with S9" in text


def test_reader_refuses_null_row_null_element_empty_and_repeated_elements() -> None:
    for tags, message in (
        (pa.array([None, ["x"]], TAGS_TYPE), "1 null rows"),
        (pa.array([["x", None]], TAGS_TYPE), "null elements"),
        (pa.array([[""]], TAGS_TYPE), "empty element"),
        (pa.array([["x", "x"]], TAGS_TYPE), "repeats an element"),
    ):
        with pytest.raises(ManifestError, match=message):
            read_manifest(_parquet(_with_tags(tags)), name="m.parquet")


def test_reader_refuses_missing_unknown_and_mistyped_columns_and_non_tables(tmp_path: Any) -> None:
    good = _with_tags(pa.array([["x"]], TAGS_TYPE))
    with pytest.raises(ManifestError, match="no column 'remove'"):
        check_manifest(good.drop_columns(["remove"]), name="m")
    # a manifest written before T-NOREVIEW
    with pytest.raises(ManifestError, match="no column 'uncertain'; rebuild it with S9"):
        check_manifest(good.drop_columns(["uncertain"]), name="m")
    with pytest.raises(ManifestError, match="column 'uncertain' has type string"):
        check_manifest(good.set_column(3, "uncertain", pa.array(["no"])), name="m")
    with pytest.raises(ManifestError, match="unknown manifest column 'tag_text'"):
        check_manifest(good.append_column("tag_text", pa.array(["x"])), name="m")
    with pytest.raises(ManifestError, match="column 'remove' has type string"):
        check_manifest(good.set_column(1, "remove", pa.array(["no"])), name="m")
    with pytest.raises(ManifestError, match="column 'remove' has 1 null rows"):
        check_manifest(good.set_column(1, "remove", pa.array([None], pa.bool_())), name="m")
    path = tmp_path / "manifest.csv"
    path.write_bytes(b"relative_path,remove,tags\n")
    with pytest.raises(ManifestError, match="manifest.csv: not a Parquet file"):
        read_manifest(path)


_tag = st.text(min_size=1, max_size=6)


def _table(rows: list[Any], schema: pa.Schema) -> pa.Table:
    n = len(rows)
    return pa.Table.from_pydict(
        {
            "relative_path": [f"{i}.jpg" for i in range(n)],
            "remove": [False] * n,
            "tags": rows,
            "uncertain": [False] * n,
            # T-CTXGEN: a subset of each row's tags (its first one), so the reader's subset check passes
            "generated_tags": [[] if r is None else r[:1] for r in rows],
        },
        schema=schema,
    )


_FMT = st.sampled_from(["parquet", "arrow"])


@given(rows=st.lists(st.lists(_tag, max_size=4, unique=True), max_size=8), fmt=_FMT)
def test_reader_round_trips_every_valid_tags_column(rows: list[list[str]], fmt: str) -> None:
    table = _table(rows, manifest_schema(()))
    back = read_manifest(encode(table, fmt), name="m")
    assert back["tags"].to_pylist() == rows
    assert back["generated_tags"].to_pylist() == [r[:1] for r in rows]


@given(
    rows=st.lists(st.one_of(st.none(), st.lists(_tag, max_size=3, unique=True)), min_size=1, max_size=8),
    fmt=st.sampled_from(["parquet", "arrow"]),
)
def test_reader_refuses_every_column_that_holds_a_null_row(rows: list[list[str] | None], fmt: str) -> None:
    # a foreign writer that declared `tags` nullable: the null survives both formats and the reader must refuse it
    fields = [
        ("relative_path", pa.string()),
        ("remove", pa.bool_()),
        ("tags", TAGS_TYPE),
        ("uncertain", pa.bool_()),
        ("generated_tags", TAGS_TYPE),
    ]
    table = _table(rows, pa.schema([pa.field(n, t) for n, t in fields]))
    if any(r is None for r in rows):
        with pytest.raises(ManifestError, match="null rows"):
            read_manifest(encode(table, fmt), name="m")
    else:
        assert read_manifest(encode(table, fmt), name="m")["tags"].to_pylist() == rows
