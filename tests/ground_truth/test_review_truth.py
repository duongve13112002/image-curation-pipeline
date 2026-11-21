"""T-025: the evaluation-only `review_truth` table (decisions 399, 401, 402; R-007, R-031, R-034). Plain `agent_reviews` rows,
a real temporary store and the module-scoped synthetic ground-truth world; no model, no network."""

from __future__ import annotations

import ast
import hashlib
import io
import json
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

from curation.decision.errors import DecisionInputError
from curation.decision.inputs import ALL, REVIEWS_FILE, REVIEWS_STAGE
from curation.decision.verdicts import AGENT, REVIEWS_SCHEMA, USER
from curation.ground_truth import __main__ as gt_cli
from curation.ground_truth import review_truth_cli
from curation.ground_truth.hooks import concept_reference_rows, invariance_pairs, load_scenario
from curation.ground_truth.review_truth import (
    AGREE,
    DISAGREE,
    MIXED,
    SCHEMA,
    STAGE,
    TIER,
    ReviewTruthError,
    ReviewTruthSettings,
    build_rows,
    canonical_digest,
    commit,
    evaluation_rows,
    read_agent_reviews,
    read_review_truth,
)
from curation.review.export import _put, review_prefix
from curation.review.import_ import _verdict_table
from curation.storage import Storage, StorageSettings, shard_id_for

ONE = ReviewTruthSettings(min_agent_judges=1)
SRC = Path(__file__).resolve().parents[2]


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


def put_reviews(store: Storage, rows: list[dict[str, Any]], digest: str = "sha256:d") -> None:
    shard = shard_id_for(REVIEWS_STAGE, ALL)
    with store.shard_writer(REVIEWS_STAGE, shard, "sha256:st", digest) as writer:
        writer.write_parquet(REVIEWS_FILE, pa.Table.from_pylist(rows, schema=REVIEWS_SCHEMA))


# ---- the pure builder ----------------------------------------------------------------------------------------------
def test_a_user_keep_agreeing_with_an_agent_keep_is_one_agree_row() -> None:
    [row] = build_rows([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "keep", ("Sen",))], ONE)
    assert (row["label"], row["tags"], row["agreement"], row["n_agree"]) == ("keep", ["Sen"], AGREE, 1)
    assert (row["tier"], row["annotator"], row["population"]) == (TIER, "user", "review_band")
    assert row["agent_families"] == ["claude"] and row["content_id"] == "c1"


def test_a_user_reject_against_an_agent_keep_is_kept_as_a_disagreement_with_the_users_label() -> None:
    [row] = build_rows([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "reject")], ONE)
    assert (row["label"], row["tags"], row["agreement"]) == ("reject", [], DISAGREE)


def test_a_keep_with_other_tags_disagrees_and_two_free_style_keeps_agree() -> None:
    [row] = build_rows([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", "keep", ("Cuc",))], ONE)
    assert row["agreement"] == DISAGREE and row["tags"] == ["Cuc"]
    [free] = build_rows([agent("f.jpg", "keep"), user("f.jpg", "keep")], ONE)
    assert free["agreement"] == AGREE


@pytest.mark.parametrize("verdict", ["unsure", "refused"])
def test_a_user_unsure_or_refused_makes_no_row(verdict: str) -> None:
    assert build_rows([agent("a.jpg", "keep", ("Sen",)), user("a.jpg", verdict)], ONE) == []


def test_a_user_verdict_without_an_agent_verdict_or_an_agent_alone_makes_no_row() -> None:
    assert build_rows([user("a.jpg", "reject")], ONE) == []
    assert build_rows([agent("a.jpg", "reject")], ONE) == []


def test_two_agent_families_are_both_listed_once_and_mixed_agreement_is_reported() -> None:
    rows = [
        agent("a.jpg", "reject", family="Codex "),
        agent("a.jpg", "keep", ("Sen",), family="claude", model="m1", at="2026-11-19T10:00:00+00:00"),
        # the same family, later: replaces the earlier run
        agent("a.jpg", "reject", family="CLAUDE", model="m2"),
        user("a.jpg", "reject"),
    ]
    [row] = build_rows(rows, ONE)
    assert row["agent_families"] == ["claude", "codex"] and row["n_agents"] == 2
    assert row["agreement"] == AGREE
    [mixed] = build_rows([*rows[:2], user("a.jpg", "reject")], ONE)
    assert mixed["agreement"] == MIXED and mixed["n_agree"] == 1


def test_min_agent_judges_is_applied() -> None:
    rows = [agent("a.jpg", "reject"), user("a.jpg", "reject")]
    assert build_rows(rows, ReviewTruthSettings(2)) == []
    assert len(build_rows([*rows, agent("a.jpg", "reject", family="codex")], ReviewTruthSettings(2))) == 1


def test_a_verdict_of_other_pixels_never_joins_the_users_verdict() -> None:
    rows = [agent("a.jpg", "keep", ("Sen",), content="old"), user("a.jpg", "reject", content="new")]
    assert build_rows(rows, ONE) == []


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
    expected = build_rows(_ROWS, ONE)
    got = build_rows(order, ONE)
    assert got == expected and canonical_digest(got) == canonical_digest(expected)
    assert [r["relative_path"] for r in got] == ["a.jpg", "b.jpg"]


# ---- the store -----------------------------------------------------------------------------------------------------
def test_commit_resumes_on_equal_rows_and_rewrites_on_a_new_verdict(store: Storage) -> None:
    first = commit(store, _ROWS, ONE)
    assert not first.resumed and first.counts.items == 2
    assert first.counts.by_agreement == {AGREE: 0, DISAGREE: 1, MIXED: 1}
    assert first.counts.by_family == {
        "claude": {"judged": 2, "agree": 1, "disagree": 1},
        "codex": {"judged": 1, "agree": 0, "disagree": 1},
    }
    assert "review_band" in first.report and "Evaluation only" in first.report
    again = commit(store, list(reversed(_ROWS)), ONE)
    assert again.resumed and again.digest == first.digest
    rows, record = read_review_truth(store)
    assert record["digest"] == first.digest and rows == build_rows(_ROWS, ONE)
    new = [*_ROWS, user("c.jpg", "keep", ("Sen",), **LATER)]
    changed = commit(store, new, ONE)
    assert not changed.resumed and changed.digest != first.digest
    assert [r["relative_path"] for r in read_review_truth(store)[0]] == ["a.jpg", "b.jpg", "c.jpg"]
    assert not commit(store, new, ReviewTruthSettings(2)).resumed  # other settings: another stage hash


def test_reading_before_a_build_or_without_imported_verdicts_is_refused(store: Storage) -> None:
    with pytest.raises(ReviewTruthError, match="no review_truth table"):
        read_review_truth(store)
    with pytest.raises(ReviewTruthError, match="no imported agent_reviews"):
        read_agent_reviews(store)
    put_reviews(store, _ROWS)
    assert len(read_agent_reviews(store)) == len(_ROWS)


def test_evaluation_rows_drop_every_row_the_scored_family_judged() -> None:
    rows = build_rows(_ROWS, ONE)
    assert [r["relative_path"] for r in evaluation_rows(rows, " CODEX")] == ["b.jpg"]
    assert [r["relative_path"] for r in evaluation_rows(rows, "claude")] == []
    assert len(evaluation_rows(rows, "other-vlm")) == 2
    with pytest.raises(ReviewTruthError, match="scored family"):
        evaluation_rows(rows, "  ")


def test_a_user_row_in_an_agent_path_is_refused_upstream_so_it_never_yields_a_row(store: Storage) -> None:
    """Rewritten test 14 (T-USERSRC on main): the agent path refuses a `source: user` file, so `agent_reviews` holds no
    user verdict for the item and the table has no row for it."""
    forged = {k: val for k, val in user("a.jpg", "reject").items() if k in REVIEWS_SCHEMA.names[:11]}
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist([forged], schema=pa.schema(list(REVIEWS_SCHEMA)[:11])), buf)
    name = f"{review_prefix('r1')}/claude/verdicts-1.parquet"
    _put(store, name, buf.getvalue())
    with pytest.raises(DecisionInputError, match="source 'user' is refused here"):
        _verdict_table(store, name, AGENT, review_prefix("r1"), "user")
    assert build_rows([agent("a.jpg", "keep", ("Sen",))], ONE) == []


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
    assert commit(world.store, _ROWS, ONE).counts.items == 2
    assert world.store.read_state(STAGE, shard_id_for(STAGE, ALL)) is not None
    assert _gold_view(world) == before
    assert _tree_digest(world.project / "gold") == gold  # the user's labelled set is never written
    # a review-truth row given to a gold filter is dropped by its tier
    exact = [{**r, "label_certainty": "gold_exact"} for r in build_rows(_ROWS, ONE)]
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


def test_the_table_schema_is_the_contract() -> None:
    import sys

    sys.path.insert(0, str(SRC / "tests" / "review"))
    from schema_helpers import row_schema

    loaded = json.loads((SRC / "contracts/schemas/review_truth.v1.schema.json").read_text(encoding="utf-8"))
    assert loaded["$id"] == "review_truth.v1"
    meta = {"$schema", "$id", "title", "$comment"}
    assert {k: val for k, val in loaded.items() if k not in meta} == row_schema(SCHEMA)


# ---- the CLI (labelled double: the profile loader returns plain test values) --------------------------------------------
def test_the_cli_commits_then_resumes_and_refuses_without_verdicts(
    monkeypatch: pytest.MonkeyPatch, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = {"review": {"truth": {"min_agent_judges": 1}}}
    monkeypatch.setattr(review_truth_cli, "load_profile", lambda *_a, **_k: SimpleNamespace(values=values))
    monkeypatch.setattr(review_truth_cli, "thaw", lambda x: x)
    settings = StorageSettings.from_values(storage_values(project), resume=True)
    monkeypatch.setattr(StorageSettings, "from_config", staticmethod(lambda _c: settings))
    profile = str(project / "p.yaml")
    args = ["review-truth", "--profile", profile, "--project-root", str(project), "--run-id", "rt-1"]
    assert gt_cli.main(args) == 2
    assert "no imported agent_reviews" in capsys.readouterr().err
    s = open_store(project)
    try:
        put_reviews(s, _ROWS)
    finally:
        s.close()
    assert gt_cli.main(args) == 0
    assert "2 item(s)" in capsys.readouterr().out
    assert gt_cli.main(args) == 0
    assert "(already committed)" in capsys.readouterr().out
    values["review"]["truth"] = {}
    assert gt_cli.main(args) == 2
    assert "min_agent_judges is missing" in capsys.readouterr().err
