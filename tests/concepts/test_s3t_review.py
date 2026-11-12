"""Contradictions, the agent review batches and the verdict import of the concept tree, end to end on the tiny tree
(all concept pairs asked: `neighbors` 7 of 8 concepts) against the loopback fake backend (a labelled TEST DOUBLE)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import jsonschema
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from c_helpers import Project, build_project
from curation.concepts import ConceptsInputError
from curation.concepts.tree import (
    RelationGraph,
    TreeReport,
    effective_relations,
    export_review,
    find_contradictions,
    import_verdicts,
    invert,
    open_tree,
    read_verdicts,
    read_verdicts_checked,
    run_concept_tree,
)
from curation.concepts.tree.plan import verdicts_shard_id
from curation.concepts.tree.relations import STAGE_VERDICTS, UNSURE, VERDICTS_SCHEMA
from curation.concepts.tree.review import JUDGES, VERDICT_COLUMNS, review_prefix
from curation.storage.tables import write_parquet
from doubles import Reply, openai_reply
from s3t_helpers import RELATIONS, Rig, labeler, make_rig, run_s3, shown

ALL: dict[str, Any] = {"neighbors": 7}  # every other concept is a neighbour: all 28 pairs are asked


@pytest.fixture
def proj(root: Path) -> Project:
    p = build_project(root)
    run_s3(p)
    return p


@pytest.fixture
def rig(proj: Project, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    return make_rig(proj, make_double(labeler()), tmp_path_factory.mktemp("v"))


def ordinal_of(infos: list[Any], text: str) -> int:
    (o,) = [i.ordinal for i in infos if shown(i) == text]
    return int(o)


def table_for(infos: list[Any], edges: dict[tuple[str, str], str]) -> dict[tuple[str, str], str]:
    """`{(X, Y): how X relates to Y}` as the fake backend is asked: the lower ordinal is concept A."""
    out: dict[tuple[str, str], str] = {}
    for (x, y), rel in edges.items():
        if ordinal_of(infos, x) < ordinal_of(infos, y):
            out[(x, y)] = rel
        else:
            out[(y, x)] = invert(rel)
    return out


CATS, DOGS, NEKO = "Cats | Kittens", "Dogs | Puppies", "猫 | 子猫"
CYCLE_EDGES = {
    (CATS, DOGS): "parent",
    (DOGS, NEKO): "parent",
    (NEKO, CATS): "parent",
}  # cats > dogs > neko > cats


def run(rig: Rig, *, run_id: str = "run-tree", **tree: Any) -> tuple[TreeReport, Any]:
    inputs = rig.inputs(**{**ALL, **tree})
    with rig.client(inputs) as client:
        return run_concept_tree(rig.p.store, inputs, client, run_id=run_id), inputs


def with_cycle(rig: Rig) -> Any:
    infos = rig.infos(rig.inputs(**ALL))
    rig.double.default = labeler(table_for(infos, CYCLE_EDGES))
    return infos


def batch_tables(rig: Rig, keys: list[str]) -> list[pa.Table]:
    return [pq.read_table(pa.BufferReader(rig.p.store.backend.read(k))) for k in keys]


def write_verdicts(
    rig: Rig, inputs: Any, run_id: str, n: int, rows: list[dict[str, Any]], *, run_batch: int | None = None
) -> str:
    cols = {c: [r.get(c) for r in rows] for c in VERDICT_COLUMNS}
    for c in ("a", "b"):
        cols[c] = pa.array(cols[c], pa.int32())
    cols["batch_id"] = [r.get("batch_id", str(run_batch or n)) for r in rows]
    key = f"{review_prefix(run_id, 'main')}/verdicts-{n}.parquet"
    writer = rig.p.store.open_writer(key)
    write_parquet(writer, pa.table(cols))
    writer.commit()
    return key


def verdict(a: int, b: int, v: str, source: str = "agent", **more: Any) -> dict[str, Any]:
    return {
        "a": a,
        "b": b,
        "verdict": v,
        "source": source,
        "agent": "test-agent",
        "model": "m",
        "effort": "e",
        "reason": "r",
        "reviewed_at": "2026-11-12T00:00:00Z",
        **more,
    }


def test_a_cycle_is_marked_exported_for_review_and_gives_no_tag_constraint_until_judged(rig: Rig) -> None:
    infos = with_cycle(rig)
    report, inputs = run(rig, review_batch_pairs=2)
    rep = report.sources["main"]
    (c,) = rep.contradictions
    cats, dogs, neko = (ordinal_of(infos, t) for t in (CATS, DOGS, NEKO))
    assert c.kind == "cycle" and set(c.concepts) == {cats, dogs, neko} and len(c.pairs) == 3
    assert len(rep.review_batches) == 2  # three pairs, two per batch
    batches = batch_tables(rig, rep.review_batches)
    assert [t.num_rows for t in batches] == [2, 1]
    rows = [r for t in batches for r in t.to_pylist()]
    assert {(r["a"], r["b"]) for r in rows} == set(c.pairs) and all(r["a"] < r["b"] for r in rows)
    assert all(
        r["reasons"] == ["cycle"] and r["model_status"] == "ok" and r["model_relation"] in ("parent", "child")
        for r in rows
    )
    by_pair = {(r["a"], r["b"]): r for r in rows}
    row = by_pair[min(cats, dogs), max(cats, dogs)]  # the concept text travels verbatim, in its own language
    assert {row["a_keywords"][0], row["b_keywords"][0]} == {"Cats", "Dogs"}
    neko_row = by_pair[min(cats, neko), max(cats, neko)]
    assert (
        "猫" in neko_row["a_keywords"] + neko_row["b_keywords"]
        and "子猫" in neko_row["a_keywords"] + neko_row["b_keywords"]
    )
    assert {r["batch_id"] for r in batches[0].to_pylist()} == {"1"} and {
        r["batch_id"] for r in batches[1].to_pylist()
    } == {"2"}
    chain = open_tree(rig.p.store, inputs, "main")
    graph = RelationGraph(effective_relations(rig.p.store, inputs, chain), rep.contradictions)
    assert graph.keep_compatible([cats, dogs, neko]) == [cats, dogs, neko]  # a tag is never lost on doubt


def test_an_unlabelled_pair_goes_to_review_with_the_status_of_its_call(rig: Rig) -> None:
    base = labeler()
    n = {"i": 0}

    def handle(rec: Any) -> Reply:
        n["i"] += 1
        return Reply(200, openai_reply(None, content="not json")) if n["i"] == 4 else base(rec)

    rig.double.default = handle
    report, _ = run(rig)
    rep = report.sources["main"]
    assert rep.contradictions == [] and len(rep.review_batches) == 1
    (row,) = batch_tables(rig, rep.review_batches)[0].to_pylist()
    assert (
        row["reasons"] == ["unlabelled"]
        and row["model_relation"] is None
        and row["model_status"] == "schema_invalid"
    )


def test_agent_review_off_still_marks_and_reports_but_writes_no_batch(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig, agent_review=False)
    rep = report.sources["main"]
    assert len(rep.contradictions) == 1 and rep.review_batches == []
    assert list(rig.p.store.list_pages("review/run-tree")) == [] or not any(
        page.items for page in rig.p.store.list_pages("review/run-tree")
    )


def test_a_batch_is_never_exported_twice_in_one_run_and_a_new_run_exports_what_is_still_open(
    rig: Rig,
) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    assert len(report.sources["main"].review_batches) == 1
    chain = open_tree(rig.p.store, inputs, "main")
    assert export_review(rig.p.store, inputs, chain, "run-tree") == []  # same run: held already
    second = export_review(rig.p.store, inputs, chain, "run-two")  # nobody judged them: they are open again
    assert len(second) == 1 and "run-two" in second[0]


def test_agent_verdicts_resolve_the_cycle_and_the_effective_graph_changes_with_them(rig: Rig) -> None:
    infos = with_cycle(rig)
    report, inputs = run(rig)
    cats, dogs, neko = (ordinal_of(infos, t) for t in (CATS, DOGS, NEKO))
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    chain = open_tree(rig.p.store, inputs, "main")
    verdicts = []
    for r in batch.to_pylist():  # the judge says: cats > dogs, cats > neko, dogs and neko are siblings
        pair = (r["a"], r["b"])
        want = {
            frozenset((cats, dogs)): (cats, "parent"),
            frozenset((cats, neko)): (cats, "parent"),
            frozenset((dogs, neko)): (None, "sibling"),
        }[frozenset(pair)]
        rel = want[1] if want[0] is None else ("parent" if want[0] == pair[0] else "child")
        verdicts.append(verdict(*pair, rel))
    write_verdicts(rig, inputs, "run-tree", 1, verdicts)
    imported = import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert imported.committed and imported.n_new == 3 and imported.n_unsure == 0
    merged = effective_relations(rig.p.store, inputs, chain)
    assert all(merged[(r["a"], r["b"])].source == "agent" for r in batch.to_pylist())
    assert find_contradictions({p: d.relation for p, d in merged.items()}, 8) == []  # the cycle is gone
    graph = RelationGraph(merged, [])
    assert graph.keep_compatible([cats, dogs, neko]) == [
        dogs,
        neko,
    ]  # the parent's tag is not added; siblings both stay
    # nothing is left to review, so a later run exports nothing
    report2, _ = run(rig, run_id="run-after")
    assert report2.sources["main"].review_batches == []
    assert read_verdicts(rig.p.store, inputs, chain.src).num_rows == 3


def test_importing_the_same_verdicts_again_changes_nothing(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    write_verdicts(
        rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()]
    )
    first = import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    shard = verdicts_shard_id("main")
    state = rig.p.store.read_state(STAGE_VERDICTS, shard)
    assert state is not None
    attempt = state.attempt_id
    second = import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert first.committed and not second.committed and second.n_new == 0
    after = rig.p.store.read_state(STAGE_VERDICTS, shard)
    assert after is not None and after.attempt_id == attempt  # no second shard attempt


def test_a_user_verdict_beats_an_agent_verdict_of_the_same_pair(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    first = batch.to_pylist()[0]
    pair = (first["a"], first["b"])
    write_verdicts(
        rig,
        inputs,
        "run-tree",
        1,
        [
            verdict(*pair, "same", "agent"),
            *[verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()[1:]],
        ],
    )
    import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert effective_relations(rig.p.store, inputs, chain)[pair].source == "agent"
    write_verdicts(
        rig,
        inputs,
        "run-tree",
        1,
        [
            verdict(*pair, "unrelated", "user"),
            *[verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()[1:]],
        ],
    )
    import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    d = effective_relations(rig.p.store, inputs, chain)[pair]
    assert (d.relation, d.source) == ("unrelated", "user")


def test_an_unsure_verdict_changes_nothing_and_the_pair_is_not_sent_again(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    rows = batch.to_pylist()
    write_verdicts(rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "unsure") for r in rows])
    imported = import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert imported.n_unsure == 3
    merged = effective_relations(rig.p.store, inputs, chain)
    assert all(merged[(r["a"], r["b"])].source == "model" for r in rows)  # the model's label stands
    assert export_review(rig.p.store, inputs, chain, "run-later") == []  # judged (unsure), so not asked again


def test_a_verdict_can_label_a_pair_the_model_could_not(rig: Rig) -> None:
    base = labeler()
    n = {"i": 0}

    def handle(rec: Any) -> Reply:
        n["i"] += 1
        return (
            Reply(200, openai_reply(None, content="{}")) if n["i"] == 5 else base(rec)
        )  # `{}` lacks `relation`

    rig.double.default = handle
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (row,) = batch_tables(rig, report.sources["main"].review_batches)[0].to_pylist()
    pair = (row["a"], row["b"])
    assert pair not in effective_relations(rig.p.store, inputs, chain)
    write_verdicts(rig, inputs, "run-tree", 1, [verdict(*pair, "parent")])
    import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    d = effective_relations(rig.p.store, inputs, chain)[pair]
    assert (d.relation, d.source) == ("parent", "agent")
    assert export_review(rig.p.store, inputs, chain, "run-later") == []


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: {**r, "b": r["b"] + 1}, "is not in the batch"),
        (lambda r: {**r, "verdict": "friends"}, "verdict 'friends'"),
        (lambda r: {**r, "source": "model"}, "source 'model'"),
        (lambda r: {**r, "batch_id": "99"}, "batch_id '99'"),
    ],
)
def test_a_wrong_verdict_is_refused_naming_the_file_and_nothing_is_committed(
    rig: Rig, edit: Any, message: str
) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    rows = [verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()]
    rows[0] = edit(rows[0])
    key = write_verdicts(rig, inputs, "run-tree", 1, rows)
    with pytest.raises(ConceptsInputError, match=message) as err:
        import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert key in str(err.value)
    assert read_verdicts(rig.p.store, inputs, chain.src).num_rows == 0


def test_a_duplicate_pair_a_missing_batch_or_other_columns_are_refused(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    rows = [verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()]
    write_verdicts(rig, inputs, "run-tree", 1, [rows[0], rows[0]])
    with pytest.raises(ConceptsInputError, match="appears twice"):
        import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    rig.p.store.delete(f"{review_prefix('run-tree', 'main')}/verdicts-1.parquet")
    write_verdicts(rig, inputs, "run-tree", 7, rows)  # there is no batch-7
    with pytest.raises(ConceptsInputError, match="no batch-7.parquet"):
        import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    key = f"{review_prefix('run-tree', 'main')}/verdicts-7.parquet"
    rig.p.store.delete(key)
    writer = rig.p.store.open_writer(f"{review_prefix('run-tree', 'main')}/verdicts-1.parquet")
    write_parquet(writer, pa.table({"a": [1], "b": [2], "verdict": ["same"]}))
    writer.commit()
    with pytest.raises(ConceptsInputError, match="columns must be exactly"):
        import_verdicts(rig.p.store, inputs, chain.src, "run-tree")


def test_verdicts_written_for_other_concept_text_are_never_applied(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    write_verdicts(
        rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()]
    )
    import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    changed = dataclasses.replace(chain.src, digest="sha256:other-text")  # the concepts' text changed since
    table, stale = read_verdicts_checked(rig.p.store, inputs, changed)
    assert table.num_rows == 0 and stale == batch.num_rows  # read as none, and the count is told
    assert read_verdicts(rig.p.store, inputs, changed).num_rows == 0
    assert read_verdicts_checked(rig.p.store, inputs, chain.src)[1] == 0  # the current text: nothing is stale
    key = f"{review_prefix('run-tree', 'main')}/batch-1.parquet"
    old = pq.read_table(pa.BufferReader(rig.p.store.backend.read(key)))
    stale = old.set_column(
        old.schema.get_field_index("inputs_digest"), "inputs_digest", pa.array(["sha256:old"] * old.num_rows)
    )
    rig.p.store.delete(key)
    writer = rig.p.store.open_writer(key)
    write_parquet(writer, stale)
    writer.commit()
    write_verdicts(rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "same") for r in batch.to_pylist()])
    skipped = import_verdicts(
        rig.p.store, inputs, chain.src, "run-tree"
    )  # never applied: skipped, with a note
    key1 = f"{review_prefix('run-tree', 'main')}/verdicts-1.parquet"
    assert skipped.skipped == [key1] and skipped.files == [] and not skipped.committed and skipped.n_new == 0
    assert "other concept text than the current one" in skipped.notes[0]


def test_the_judge_writes_the_documented_columns_and_the_import_adds_the_binding(rig: Rig) -> None:
    assert list(VERDICT_COLUMNS) == [
        "a",
        "b",
        "verdict",
        "source",
        "agent",
        "model",
        "effort",
        "reason",
        "reviewed_at",
        "batch_id",
    ]
    assert VERDICTS_SCHEMA.names == [*VERDICT_COLUMNS, "run_id", "inputs_digest", "stage_hash"]


SCHEMA_FILE = (
    Path(__file__).resolve().parents[2] / "contracts" / "schemas" / "concept_relation_verdict.v0.schema.json"
)


def test_a_file_the_importer_accepts_satisfies_the_published_schema_and_a_row_it_refuses_does_not(
    rig: Rig,
) -> None:
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["required"] == list(VERDICT_COLUMNS) and set(schema["properties"]) == set(VERDICT_COLUMNS)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["verdict"]["enum"] == [*RELATIONS, UNSURE]  # the importer's allowed set
    assert schema["properties"]["source"]["enum"] == list(JUDGES)
    validator = jsonschema.Draft202012Validator(schema)
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    rows = [
        verdict(r["a"], r["b"], v, s, reason=reason)
        for r, (v, s, reason) in zip(
            batch.to_pylist(),
            [("sibling", "agent", None), ("unsure", "user", "no idea"), ("same", "agent", "x")],
            strict=True,
        )
    ]
    key = write_verdicts(rig, inputs, "run-tree", 1, rows)
    written = pq.read_table(pa.BufferReader(rig.p.store.backend.read(key))).to_pylist()
    for row in written:
        validator.validate(row)  # what the importer will accept, the schema accepts
    imported = import_verdicts(rig.p.store, inputs, chain.src, "run-tree")
    assert imported.committed and imported.files == [key] and imported.n_unsure == 1
    for bad in (
        {**written[0], "verdict": "friend"},
        {**written[0], "source": "model"},
        {**written[0], "extra": 1},
    ):
        assert not validator.is_valid(bad)  # and what the importer refuses, the schema refuses
    rig.p.store.delete(key)
    write_verdicts(rig, inputs, "run-tree", 1, [verdict(written[0]["a"], written[0]["b"], "friend")])
    with pytest.raises(ConceptsInputError, match="is not one of"):
        import_verdicts(rig.p.store, inputs, chain.src, "run-tree")


def edit_cats(rig: Rig) -> str:
    """Change one keyword of the cats folder, rerun S3, and return the concept's new shown text."""
    (rig.p.root / "in" / "cats" / "info.txt").write_bytes(
        "﻿Cats | Kitties | cats\r\nSmall domestic cats.\r\n".encode()
    )
    run_s3(rig.p)
    return "Cats | Kitties"


def cycle_through(rig: Rig, cats: str) -> None:
    infos = rig.infos(rig.inputs(**ALL))
    rig.double.default = labeler(
        table_for(infos, {(cats, DOGS): "parent", (DOGS, NEKO): "parent", (NEKO, cats): "parent"})
    )


def test_an_edit_of_the_concept_text_after_an_import_does_not_strand_the_stage(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    chain = open_tree(rig.p.store, inputs, "main")
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    write_verdicts(
        rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "sibling") for r in batch.to_pylist()]
    )
    assert import_verdicts(rig.p.store, inputs, chain.src, "run-tree").committed
    cycle_through(
        rig, edit_cats(rig)
    )  # the text of one concept changed: the held verdicts are for other text
    report2, inputs2 = run(rig, run_id="run-2")  # raised ConceptsStale at the end of the stage before
    rep2 = report2.sources["main"]
    assert rep2.stopped is None and not report2.stopped
    assert any("3 held verdict rows" in n and "not applied" in n for n in rep2.notes)
    assert (
        len(rep2.contradictions) == 1 and len(rep2.review_batches) == 1
    )  # the new cycle goes to review again
    chain2 = open_tree(rig.p.store, inputs2, "main")
    assert read_verdicts_checked(rig.p.store, inputs2, chain2.src)[1] == 3
    again = import_verdicts(
        rig.p.store, inputs2, chain2.src, "run-2"
    )  # no new file: the stale shard is replaced
    assert again.committed and again.n_new == 0 and "dropped" in again.notes[0]
    table, stale = read_verdicts_checked(rig.p.store, inputs2, chain2.src)
    assert table.num_rows == 0 and stale == 0
    (batch2,) = batch_tables(rig, rep2.review_batches)
    write_verdicts(rig, inputs2, "run-2", 1, [verdict(r["a"], r["b"], "sibling") for r in batch2.to_pylist()])
    assert import_verdicts(rig.p.store, inputs2, chain2.src, "run-2").n_new == 3
    decisions = effective_relations(rig.p.store, inputs2, chain2)
    assert {d.source for d in decisions.values()} == {"model", "agent"}
    assert sum(1 for d in decisions.values() if d.source == "agent") == 3
    assert not find_contradictions({k: d.relation for k, d in decisions.items()}, chain2.src.n_concepts)


def test_a_stale_verdict_file_is_skipped_and_the_valid_file_of_the_same_run_is_imported(rig: Rig) -> None:
    with_cycle(rig)
    report, inputs = run(rig)
    (batch,) = batch_tables(rig, report.sources["main"].review_batches)
    old_key = write_verdicts(
        rig, inputs, "run-tree", 1, [verdict(r["a"], r["b"], "same") for r in batch.to_pylist()]
    )  # the judge answered batch 1, exported for the text before the edit
    cycle_through(rig, edit_cats(rig))
    report2, inputs2 = run(
        rig
    )  # the same run id: batch 2 is exported for the new text next to the old batch 1
    chain2 = open_tree(rig.p.store, inputs2, "main")
    (batch2,) = batch_tables(rig, report2.sources["main"].review_batches)
    new_key = write_verdicts(
        rig, inputs2, "run-tree", 2, [verdict(r["a"], r["b"], "sibling") for r in batch2.to_pylist()]
    )
    imported = import_verdicts(rig.p.store, inputs2, chain2.src, "run-tree")  # refused as a whole before
    assert imported.committed and imported.n_new == 3
    assert imported.skipped == [old_key] and imported.files == [new_key]
    assert "skipped" in imported.notes[0] and "[2]" in imported.notes[0]  # names the batch that is current
    decisions = effective_relations(rig.p.store, inputs2, chain2)
    assert sum(1 for d in decisions.values() if d.source == "agent" and d.relation == "sibling") == 3
    again = import_verdicts(rig.p.store, inputs2, chain2.src, "run-tree")
    assert not again.committed and again.skipped == [old_key]  # idempotent, the stale file stays skipped


def test_a_batch_of_older_text_in_the_same_run_does_not_block_the_export_for_the_new_text(rig: Rig) -> None:
    with_cycle(rig)
    report, _ = run(rig)
    (old_key,) = report.sources["main"].review_batches
    cycle_through(rig, edit_cats(rig))
    report2, inputs2 = run(rig)  # the same run id: batch-1 of the old text is still in its folder
    (new_key,) = report2.sources["main"].review_batches
    assert new_key != old_key and new_key.endswith("batch-2.parquet")
    (table,) = batch_tables(rig, [new_key])
    assert set(table["inputs_digest"].to_pylist()) == {open_tree(rig.p.store, inputs2, "main").src.digest}
    assert table.num_rows == 3
