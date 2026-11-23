"""T-025: the evaluation-only `review_truth` table (decisions 399, 401, 402; R-007, R-031, R-034), with the fix-round-1
evidence binding (F1 user-path receipts, F2 named families, F3 audit verdicts, F4 current content, F5 canonical times,
F6 the JSON contract). Plain verdict rows, a real temporary store and the module-scoped synthetic ground-truth world; no
model, no network."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from gt_helpers import open_store, storage_values
from gt_world import World
from hypothesis import given
from hypothesis import strategies as st
from jsonschema import Draft202012Validator

from curation.decision.errors import DecisionInputError
from curation.decision.inputs import ALL, REVIEWS_FILE, REVIEWS_STAGE
from curation.decision.verdicts import AGENT, REVIEWS_SCHEMA, USER
from curation.decode.index import INDEX_FILE, INDEX_STAGE, index_shard_id
from curation.ground_truth import __main__ as gt_cli
from curation.ground_truth import review_truth_cli
from curation.ground_truth.hooks import concept_reference_rows, invariance_pairs, load_scenario
from curation.ground_truth.review_truth import (
    AGREE,
    AGREEMENTS,
    ANNOTATOR,
    DISAGREE,
    FORMAT_VERSION,
    LABELS,
    MIXED,
    POPULATIONS,
    SCHEMA,
    STAGE,
    TIER,
    ReviewTruthError,
    ReviewTruthSettings,
    TruthInputs,
    build_rows,
    canonical_digest,
    check_rows,
    commit,
    evaluation_rows,
    read_agent_reviews,
    read_review_truth,
)
from curation.review.export import _put, review_prefix
from curation.review.import_ import _verdict_table
from curation.review.receipts import KINDS
from curation.review.receipts import STAGE as RECEIPTS_STAGE
from curation.storage import Storage, StorageSettings, shard_id_for

ONE = ReviewTruthSettings(min_agent_judges=1)
SRC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SRC / "tests" / "review"))


def v(
    path: str,
    source: str,
    verdict: str,
    tags: tuple[str, ...] = (),
    *,
    agent: str | None = None,
    content: str | None = "c1",
    at: str | None = "2026-11-20T10:00:00+00:00",
    model: str = "m1",
    run: str = "r1",
) -> dict[str, Any]:
    """One `agent_reviews` row (test values)."""
    return {
        "occurrence_id": {"source_id": "s", "relative_path": path},
        "batch_id": "b1",
        "verdict": verdict,
        "tags": list(tags),
        "source": source,
        "agent": agent,
        "model": model if source == AGENT else None,
        "effort": None,
        "prompt_id": "p1" if source == AGENT else None,
        "reason": None,
        "reviewed_at": at,
        "run_id": run,
        "content_id": content,
        "inputs_digest": "sha256:in",
        "stage_hash": "sha256:st",
    }


def agent(
    path: str, verdict: str, tags: tuple[str, ...] = (), family: str = "claude", **kw: Any
) -> dict[str, Any]:
    return v(path, AGENT, verdict, tags, agent=family, **kw)


def user(
    path: str, verdict: str, tags: tuple[str, ...] = (), at: str = "2026-11-21T10:00:00+00:00", **kw: Any
) -> dict[str, Any]:
    return v(path, USER, verdict, tags, at=at, **kw)


LATER = {"at": "2026-11-22T10:00:00+00:00"}  # a later user verdict replaces the user's earlier one


def receipts_for(rows: Sequence[dict[str, Any]], kind: str = "review") -> list[dict[str, Any]]:
    """What the user-folder import records for these user rows (test double of `record_receipts`' input)."""
    return [
        {**r, "review_kind": kind, "file": "review/r1/user/verdicts-1.parquet"}
        for r in rows
        if r["source"] == USER
    ]


def current_for(*groups: Sequence[dict[str, Any]]) -> dict[tuple[str, str], str | None]:
    """The S0 snapshot in which every named occurrence still holds the content its user verdict judged."""
    out: dict[tuple[str, str], str | None] = {}
    for r in sorted((r for g in groups for r in g), key=lambda r: r["source"] == USER):
        out[(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])] = r["content_id"]
    return out


def inputs(
    reviews: Sequence[dict[str, Any]],
    audits: Sequence[dict[str, Any]] = (),
    *,
    receipts: Sequence[dict[str, Any]] | None = None,
    current: dict[tuple[str, str], str | None] | None = None,
) -> TruthInputs:
    if receipts is None:
        receipts = [*receipts_for(reviews), *receipts_for(audits, "audit")]
    snapshot = current_for(reviews, audits) if current is None else current
    return TruthInputs(list(reviews), list(audits), list(receipts), snapshot)


def build(
    reviews: Sequence[dict[str, Any]], settings: ReviewTruthSettings = ONE, **kw: Any
) -> list[dict[str, Any]]:
    return build_rows(inputs(reviews, **kw), settings)[0]


def put_reviews(store: Storage, rows: list[dict[str, Any]], digest: str = "sha256:d") -> None:
    shard = shard_id_for(REVIEWS_STAGE, ALL)
    with store.shard_writer(REVIEWS_STAGE, shard, "sha256:st", digest) as writer:
        writer.write_parquet(REVIEWS_FILE, pa.Table.from_pylist(rows, schema=REVIEWS_SCHEMA))


def put_receipts(store: Storage, rows: list[dict[str, Any]]) -> None:
    from curation.review.receipts import FILE, SCHEMA, SHARD

    with store.shard_writer(RECEIPTS_STAGE, SHARD, "sha256:st", "sha256:d") as writer:
        writer.write_parquet(FILE, pa.Table.from_pylist(rows, schema=SCHEMA))


def put_decode(store: Storage, source: str, files: dict[str, str | None]) -> None:
    """A committed decode shard and the index that lists it (the real `read_current_rows` path reads them)."""
    shard = shard_id_for("decode", source)
    rows = [{"source_id": source, "relative_path": p, "content_id": c} for p, c in files.items()]
    with store.shard_writer("decode", shard, "sha256:h", "sha256:d") as writer:
        writer.write_parquet("files.parquet", pa.Table.from_pylist(rows))
    state = store.read_state("decode", shard)
    assert state is not None
    entry = {
        "source_id": source,
        "position": 0,
        "shard_id": shard,
        "files": len(rows),
        "input_digest": "sha256:d",
    }
    with store.shard_writer(INDEX_STAGE, index_shard_id(source), "sha256:h", "sha256:d") as writer:
        writer.write_parquet(INDEX_FILE, pa.Table.from_pylist([{**entry, "attempt_id": state.attempt_id}]))


# ---- the pure builder ----------------------------------------------------------------------------------------------
def test_a_user_keep_agreeing_with_an_agent_keep_is_one_agree_row() -> None:
    [row] = build([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "keep", ("Sen",))])
    assert (row["label"], row["tags"], row["agreement"], row["n_agree"]) == ("keep", ["Sen"], AGREE, 1)
    assert (row["tier"], row["annotator"], row["population"], row["review_kind"]) == (
        TIER, "user", "review_band", "review",
    )  # fmt: skip
    assert row["agent_families"] == ["claude"] and row["content_id"] == "c1" and row["n_unnamed"] == 0


def test_a_user_reject_against_an_agent_keep_is_kept_as_a_disagreement_with_the_users_label() -> None:
    [row] = build([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "reject")])
    assert (row["label"], row["tags"], row["agreement"]) == ("reject", [], DISAGREE)


def test_a_keep_with_other_tags_disagrees_and_two_free_style_keeps_agree() -> None:
    [row] = build([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "keep", ("Cuc",))])
    assert row["agreement"] == DISAGREE and row["tags"] == ["Cuc"]
    [free] = build([agent("f.jpg", "keep"), user("f.jpg", "keep")])
    assert free["agreement"] == AGREE


@pytest.mark.parametrize("verdict", ["unsure", "refused"])
def test_a_user_unsure_or_refused_makes_no_row(verdict: str) -> None:
    assert build([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", verdict)]) == []


def test_a_user_verdict_without_an_agent_verdict_or_an_agent_alone_makes_no_row() -> None:
    assert build([user("a.jpg", "reject")]) == []
    assert build([agent("a.jpg", "reject")]) == []


def test_two_agent_families_are_both_listed_once_and_mixed_agreement_is_reported() -> None:
    rows = [
        agent("a.jpg", "reject", family="Codex "),
        agent("a.jpg", "keep", ("Sen",), family="claude", model="m1", at="2026-11-19T10:00:00+00:00"),
        # the same family, later: replaces the earlier run
        agent("a.jpg", "reject", family="CLAUDE", model="m2"),
        user("a.jpg", "reject"),
    ]
    [row] = build(rows)
    assert row["agent_families"] == ["claude", "codex"] and row["n_agents"] == 2
    assert row["agreement"] == AGREE
    [mixed] = build([*rows[:2], user("a.jpg", "reject")])
    assert mixed["agreement"] == MIXED and mixed["n_agree"] == 1


def test_min_agent_judges_is_applied() -> None:
    rows = [agent("a.jpg", "reject"), user("a.jpg", "reject")]
    assert build(rows, ReviewTruthSettings(2)) == []
    assert len(build([*rows, agent("a.jpg", "reject", family="codex")], ReviewTruthSettings(2))) == 1


def test_a_verdict_of_other_pixels_never_joins_the_users_verdict() -> None:
    rows = [agent("a.jpg", "keep", ("Sen",), content="old"), user("a.jpg", "reject", content="new")]
    assert build(rows) == []


# ---- fix round 1 ---------------------------------------------------------------------------------------------------
def test_f1_a_user_row_without_a_user_path_receipt_makes_no_row_and_is_counted() -> None:
    rows = [agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "reject")]
    out, skips = build_rows(inputs(rows, receipts=[]), ONE)
    assert out == [] and skips.unverified_user == 1
    # a receipt of another verdict in the same slot does not vouch either
    other = receipts_for([user("a.jpg", "keep", ("Sen",))])
    out, skips = build_rows(inputs(rows, receipts=other), ONE)
    assert out == [] and skips.unverified_user == 1
    # the same verdict with other import metadata (a re-submitted legacy row of the same batch) is vouched; another
    # batch digest is not (R1-2, `test_r1_2_...`)
    meta = [{**r, "stage_hash": "old"} for r in receipts_for(rows)]
    assert len(build_rows(inputs(rows, receipts=meta), ONE)[0]) == 1


def test_f2_an_unnamed_agent_never_meets_the_floor_and_its_row_is_never_evaluated() -> None:
    blank = agent("a.jpg", "keep", ("Sen",), family="  ")
    out, skips = build_rows(inputs([blank, user("a.jpg", "reject")]), ONE)
    assert out == [] and skips.below_floor == 1 and skips.unnamed_votes == 1
    rows = [blank, agent("a.jpg", "reject", family="codex"), user("a.jpg", "reject")]
    [row] = build(rows)
    assert row["agent_families"] == ["codex"]
    assert (row["n_agents"], row["n_unnamed"], row["agreement"]) == (1, 1, AGREE)
    assert [json.loads(row["agent_verdicts"])[-1]["family"]] == [""]
    assert evaluation_rows([row], " CLAUDE ", current_for(rows)) == []
    two = [blank, agent("a.jpg", "reject", family="codex"), user("a.jpg", "reject")]
    assert build(two, ReviewTruthSettings(2)) == []


def test_f3_audit_verdicts_are_rows_of_their_own_kind_and_population() -> None:
    audits = [agent("r.jpg", "reject", run="a1"), user("r.jpg", "keep", run="a1")]
    reviews = [agent("r.jpg", "keep", ("Sen",)), user("r.jpg", "keep", ("Sen",))]
    rows = build_rows(inputs(reviews, audits), ONE)[0]
    assert [(r["review_kind"], r["label"], r["agreement"], r["population"]) for r in rows] == [
        ("audit", "keep", DISAGREE, "removal_audit"),
        ("review", "keep", AGREE, "review_band"),
    ]
    assert rows[0]["tags"] == []
    # an audit keep compares the outcome only (tags never enter the audit question)
    tagged = [agent("t.jpg", "keep", ("Sen",)), user("t.jpg", "keep")]
    [row] = build_rows(inputs([], tagged), ONE)[0]
    assert row["agreement"] == AGREE
    # an audit user row vouched only as a review receipt is not user-path evidence for the audit table
    out, skips = build_rows(inputs([], audits, receipts=receipts_for(audits, "review")), ONE)
    assert out == [] and skips.unverified_user == 1


def test_f4_a_panel_on_content_that_is_no_longer_current_makes_no_row() -> None:
    rows = [agent("a.jpg", "reject", content="old"), user("a.jpg", "reject", content="old")]
    newer = [*rows, user("a.jpg", "keep", ("Sen",), content="new", run="r2", **LATER)]
    out, skips = build_rows(inputs(newer, current={("s", "a.jpg"): "new"}), ONE)
    assert out == [] and skips.stale_content == 1
    out, skips = build_rows(inputs(rows, current={}), ONE)  # the occurrence is gone from the decode
    assert out == [] and skips.stale_content == 1
    [row] = build(rows)
    assert evaluation_rows([row], "other", {("s", "a.jpg"): "new"}) == []
    assert evaluation_rows([row], "other", {("s", "a.jpg"): "old"}) == [row]


_F5 = [
    agent("a.jpg", "reject"),
    user("a.jpg", "reject", at="2026-11-21T10:00:00+00:00"),
    {**user("a.jpg", "reject", at="2026-11-21T17:00:00+07:00"), "batch_id": "b1"},
]


@given(st.permutations(_F5), st.sampled_from([1, 2]))
def test_f5_offset_equivalent_times_give_the_same_rows_in_any_order(
    order: list[dict[str, Any]], kept: int
) -> None:
    # the two user rows tie in rank, so `panel` keeps whichever comes first; the receipt may hold the other spelling
    expected = build(_F5, receipts=receipts_for([_F5[1]]))
    [row] = build(order, receipts=receipts_for([_F5[kept]]))
    assert [row] == expected
    assert row["user_reviewed_at"] == "2026-11-21T10:00:00.000000+00:00"
    assert json.loads(row["agent_verdicts"])[0]["reviewed_at"] == "2026-11-20T10:00:00.000000+00:00"


def test_f5_a_swapped_spelling_resumes(store: Storage) -> None:
    first = commit(store, inputs([_F5[0], _F5[1]]), ONE)
    again = commit(store, inputs([_F5[2], _F5[0]]), ONE)
    assert not first.resumed and again.resumed and again.digest == first.digest


def test_r1_2_a_receipt_of_another_batch_digest_vouches_for_nothing() -> None:
    rows = [agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "reject")]
    [good] = receipts_for(rows)
    assert len(build(rows, receipts=[good])) == 1
    out, skips = build_rows(inputs(rows, receipts=[{**good, "inputs_digest": "sha256:other"}]), ONE)
    assert out == [] and skips.unverified_user == 1
    # control: another content id excludes too (the receipt's slot and pixels differ from the stored row)
    out, skips = build_rows(inputs(rows, receipts=[{**good, "content_id": "c2"}]), ONE)
    assert out == [] and skips.unverified_user == 1
    # import metadata alone does not unbind, and null and "" are one optional value (as in `_rank`)
    assert len(build(rows, receipts=[{**good, "stage_hash": "sha256:older", "model": ""}])) == 1


def test_r1_3_null_and_empty_provenance_give_the_same_rows_in_either_order(store: Storage) -> None:
    tied = [
        {**agent("a.jpg", "keep", ("Sen",)), "model": None, "prompt_id": ""},
        {**agent("a.jpg", "keep", ("Sen",)), "model": "", "prompt_id": None},
    ]
    rows = [*tied, user("a.jpg", "reject")]
    first = commit(store, inputs(rows), ONE)
    again = commit(store, inputs([rows[1], rows[0], rows[2]]), ONE)
    assert not first.resumed and again.resumed and again.digest == first.digest
    [vote] = json.loads(read_review_truth(store)[0][0]["agent_verdicts"])
    assert (vote["model"], vote["prompt_id"]) == (None, None)


def _row() -> dict[str, Any]:
    return build([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "keep", ("Sen",))])[0]


@pytest.mark.parametrize(
    "change",
    [
        {"version": "old"},
        {"tier": "gold"},
        {"annotator": "agent"},
        {"label": "unsure"},
        {"agreement": "unknown"},
        {"agent_families": []},
        {"agent_families": [""]},
        {"agent_families": ["  "]},  # R1-4: whitespace only
        {"agent_families": ["codex", "\t "]},
        {"review_kind": "other"},
        {"population": "removal_audit"},
    ],
)
def test_f6_the_json_contract_refuses_what_the_runtime_refuses(change: dict[str, Any]) -> None:
    schema = json.loads((SRC / "contracts/schemas/review_truth.v1.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    good = _row()
    assert not list(validator.iter_errors(good))
    check_rows([good], "test")
    bad = {**good, **change}
    assert list(validator.iter_errors(bad))
    with pytest.raises(ReviewTruthError):
        check_rows([bad], "test")


def test_the_table_schema_is_the_contract() -> None:
    from schema_helpers import row_schema

    loaded = json.loads((SRC / "contracts/schemas/review_truth.v1.schema.json").read_text(encoding="utf-8"))
    assert loaded["$id"] == FORMAT_VERSION
    props = loaded["properties"]
    # the value constraints equal the runtime constants
    assert props["version"]["const"] == FORMAT_VERSION and props["tier"]["const"] == TIER
    assert props["annotator"]["const"] == ANNOTATOR and props["label"]["enum"] == list(LABELS)
    assert props["agreement"]["enum"] == list(AGREEMENTS) and props["review_kind"]["enum"] == list(KINDS)
    assert props["population"]["enum"] == [POPULATIONS[k] for k in KINDS]
    expected = [POPULATIONS[k] for k in KINDS]
    assert [c["then"]["properties"]["population"]["const"] for c in loaded["allOf"]] == expected
    # the shape equals the Arrow schema
    assert props["agent_families"]["items"]["pattern"] == r"\S"
    strip = {"const", "enum", "minItems", "minLength", "pattern"}

    def shape(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: shape(x) for k, x in node.items() if k not in strip}
        return node

    meta = {"$schema", "$id", "title", "$comment", "allOf"}
    assert shape({k: x for k, x in loaded.items() if k not in meta}) == row_schema(SCHEMA)


_ROWS = [
    agent("a.jpg", "keep", ("Sen",)),
    agent("a.jpg", "reject", family="codex"),
    user("a.jpg", "keep", ("Sen",)),
    agent("b.jpg", "keep", ("Cuc",)),
    user("b.jpg", "reject"),
    user("c.jpg", "unsure"),
    agent("c.jpg", "keep", ("Sen",)),
    agent("d.jpg", "reject", content="x"),
    user("d.jpg", "reject", content="y"),
]


@given(st.permutations(_ROWS))
def test_any_row_order_gives_the_same_rows_and_digest(order: list[dict[str, Any]]) -> None:
    expected = build(_ROWS)
    got = build(order)
    assert got == expected and canonical_digest(got) == canonical_digest(expected)
    assert [r["relative_path"] for r in got] == ["a.jpg", "b.jpg"]


# ---- the store -----------------------------------------------------------------------------------------------------
def test_commit_resumes_on_equal_rows_and_rewrites_on_a_new_verdict(store: Storage) -> None:
    first = commit(store, inputs(_ROWS), ONE)
    assert not first.resumed and first.counts.items == 2
    assert first.counts.by_agreement == {AGREE: 0, DISAGREE: 1, MIXED: 1}
    assert first.counts.by_family == {
        "claude": {"judged": 2, "agree": 1, "disagree": 1},
        "codex": {"judged": 1, "agree": 0, "disagree": 1},
    }
    assert "review_band" in first.report and "Evaluation only" in first.report
    again = commit(store, inputs(list(reversed(_ROWS))), ONE)
    assert again.resumed and again.digest == first.digest
    rows, record = read_review_truth(store)
    assert record["digest"] == first.digest and rows == build(_ROWS)
    new = [*_ROWS, user("c.jpg", "keep", ("Sen",), **LATER)]
    changed = commit(store, inputs(new), ONE)
    assert not changed.resumed and changed.digest != first.digest
    assert [r["relative_path"] for r in read_review_truth(store)[0]] == ["a.jpg", "b.jpg", "c.jpg"]
    # other settings: another stage hash
    assert not commit(store, inputs(new), ReviewTruthSettings(2)).resumed
    # a changed count of left-out items rewrites the report even when the rows are equal
    assert not commit(store, inputs(new, receipts=receipts_for(new)[:-1]), ReviewTruthSettings(2)).resumed


def test_reading_before_a_build_or_without_imported_verdicts_is_refused(store: Storage) -> None:
    with pytest.raises(ReviewTruthError, match="no review_truth table"):
        read_review_truth(store)
    with pytest.raises(ReviewTruthError, match="no imported agent_reviews"):
        read_agent_reviews(store)
    put_reviews(store, _ROWS)
    assert len(read_agent_reviews(store)) == len(_ROWS)


def test_evaluation_rows_drop_every_row_the_scored_family_judged() -> None:
    rows, current = build(_ROWS), current_for(_ROWS)
    assert [r["relative_path"] for r in evaluation_rows(rows, " CODEX", current)] == ["b.jpg"]
    assert [r["relative_path"] for r in evaluation_rows(rows, "claude", current)] == []
    assert len(evaluation_rows(rows, "other-vlm", current)) == 2
    with pytest.raises(ReviewTruthError, match="scored family"):
        evaluation_rows(rows, "  ", current)


def test_a_user_row_in_an_agent_path_is_refused_upstream_so_it_never_yields_a_row(store: Storage) -> None:
    """Rewritten test 14 (T-USERSRC on main): the agent path refuses a `source: user` file, so no receipt and no stored
    user verdict exist for the item and the table has no row for it."""
    forged = {k: val for k, val in user("a.jpg", "reject").items() if k in REVIEWS_SCHEMA.names[:11]}
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist([forged], schema=pa.schema(list(REVIEWS_SCHEMA)[:11])), buf)
    name = f"{review_prefix('r1')}/claude/verdicts-1.parquet"
    _put(store, name, buf.getvalue())
    with pytest.raises(DecisionInputError, match="source 'user' is refused here"):
        _verdict_table(store, name, AGENT, review_prefix("r1"), "user")
    assert build([agent("a.jpg", "keep", ("Sen",))]) == []


# ---- isolation from the gold readers and from the fit ----------------------------------------------------------------
def _gold_view(world: World) -> bytes:
    out = {}
    for kind, loaded in sorted(world.loaded.items()):
        for sc in loaded:
            again = load_scenario(world.store, sc.scenario_id)
            assert again is not None
            out[sc.scenario_id] = [
                again.scenario, again.labels, again.files, again.report,
                concept_reference_rows(again.labels), invariance_pairs(again.labels), kind,
            ]  # fmt: skip
    return json.dumps(out, sort_keys=True, default=str).encode("utf-8")


def _tree_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def test_the_gold_readers_are_byte_equal_with_and_without_the_table(world: World) -> None:
    before, gold = _gold_view(world), _tree_digest(world.project / "gold")
    put_reviews(world.store, _ROWS)
    assert commit(world.store, inputs(_ROWS), ONE).counts.items == 2
    assert world.store.read_state(STAGE, shard_id_for(STAGE, ALL)) is not None
    assert _gold_view(world) == before
    assert _tree_digest(world.project / "gold") == gold  # the user's labelled set is never written
    # a review-truth row given to a gold filter is dropped by its tier
    exact = [{**r, "label_certainty": "gold_exact"} for r in build(_ROWS)]
    assert exact and concept_reference_rows(exact) == []


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    return names


def test_no_fit_entry_point_reads_the_table() -> None:
    """Decision 402: no fit module, experiment or the fit CLI imports the review-truth module or names its stage."""
    files = [*(SRC / "src/curation/fit").rglob("*.py"), *(SRC / "experiments").rglob("*.py")]
    assert files
    for path in files:
        mods = _imports(path)
        assert not any("review_truth" in m for m in mods), path
        assert "review_truth" not in path.read_text(encoding="utf-8"), path


# ---- the CLI (labelled double: the profile loader returns plain test values; the store, decode index and receipts are real)
def test_the_cli_commits_then_resumes_and_refuses_without_verdicts_or_a_decode_index(
    monkeypatch: pytest.MonkeyPatch, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = {"review": {"truth": {"min_agent_judges": 1}}}
    monkeypatch.setattr(review_truth_cli, "load_profile", lambda *_a, **_k: SimpleNamespace(values=values))
    monkeypatch.setattr(review_truth_cli, "thaw", lambda x: x)
    settings = StorageSettings.from_values(storage_values(project), teardown_timeout_s=5, resume=True)
    monkeypatch.setattr(StorageSettings, "from_config", staticmethod(lambda _c: settings))
    profile = str(project / "p.yaml")
    args = ["review-truth", "--profile", profile, "--project-root", str(project), "--run-id", "rt-1"]
    assert gt_cli.main(args) == 2
    assert "no imported agent_reviews" in capsys.readouterr().err
    legacy = user("e.jpg", "reject")
    s = open_store(project)
    try:
        put_reviews(s, [*_ROWS, agent("e.jpg", "keep", ("Sen",)), legacy])
        put_receipts(s, receipts_for(_ROWS))  # `legacy` has no receipt (stored before T-USERSRC)
    finally:
        s.close()
    assert gt_cli.main(args) == 2
    assert "current content of its verdicts cannot be checked" in capsys.readouterr().err
    s = open_store(project)
    try:
        put_decode(s, "s", {path: c for (_, path), c in current_for([*_ROWS, legacy]).items()})
    finally:
        s.close()
    assert gt_cli.main(args) == 0
    out = capsys.readouterr().out
    assert "2 item(s)" in out and "review-import" in out
    assert "1 user verdict(s) have no user-path provenance" in out
    assert gt_cli.main(args) == 0
    assert "(already committed)" in capsys.readouterr().out
    values["review"]["truth"] = {}
    assert gt_cli.main(args) == 2
    assert "min_agent_judges is missing" in capsys.readouterr().err
