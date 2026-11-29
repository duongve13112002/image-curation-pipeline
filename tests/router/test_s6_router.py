"""Stage S6 end to end over synthetic S3 and representative tables (a labelled in-memory provider, `s6_helpers.S6Inputs`) and a
hand-made fitted calibrator: bands, candidates, folder review, keyword probabilities of the partial band, resume, and the
refusals. Probabilities are set through `z` (the calibrator double is p = sigmoid(z))."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from s6_helpers import (
    FREE,
    SRC,
    S6Inputs,
    s6_calibrator_doc,
    s6_keyword_row,
    s6_minus,
    s6_rep,
    s6_score_row,
    s6_settings,
    s6_store,
    s6_values,
    s6_write_json,
)

from curation.profile.sentinels import Sentinel
from curation.router import (
    RELATIONS_ABSENT,
    CalibratorError,
    RouterConfigError,
    RouterInputError,
    RouterSettings,
    read_routing,
    related_pairs_from_table,
    reps_from_rows,
    run_router,
)
from curation.router.inputs import check_health
from curation.storage import Storage


def sig(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


@pytest.fixture
def store(root: Path) -> Iterator[Storage]:
    s = s6_store(root)
    yield s
    s.close()


def scenario(**kw: Any) -> S6Inputs:
    reps = [
        s6_rep("k1", "c1", "cat"),
        s6_rep("k2", "c2", "dog"),
        s6_rep("k3", "c3", "bird"),
        s6_rep("k4", "c4", "bird"),
        s6_rep("k5", "c5", "duo"),
        s6_rep("k6", "c6", "x", source=FREE, path="x/k6.jpg"),
        s6_rep("k7", "c7", "dog"),
        s6_rep("k9", "c9", "cat", members=[("a", "cat"), ("a", "dog"), ("a", "bird")]),
        s6_rep("k10", "c10", "dog"),
    ]
    scores = [
        s6_score_row("c1", own={0: (3.0, 0.9)}),
        s6_score_row("c2", own={1: (-3.0, 0.05)}, topk=[(0, 0.9, 2.5), (1, 0.8, -3.0), (2, 0.1, -1.0)]),
        s6_score_row("c3", own={2: (-3.0, None)}),
        s6_score_row("c4", own={2: (0.0, 0.5)}),
        s6_score_row("c5", own={3: (-3.0, 0.1)}),
        s6_score_row("c9", own={0: (3.0, 0.9)}, topk=[(1, 0.7, 0.2)]),
        s6_score_row("c10", own={1: (0.0, 0.5)}),
    ]  # c7 has no score row at all
    keywords = [s6_keyword_row("c5", 3, 0, 2.0), s6_keyword_row("c5", 3, 1, -2.0)]
    return S6Inputs(reps, scores, keywords, healthy={2: False}, **kw)


def route(
    store: Storage,
    inputs: S6Inputs,
    settings: RouterSettings | None = None,
    *,
    relations: Any = None,
    write: bool = True,
) -> Any:
    s = settings or s6_settings()
    if write:
        s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
    return run_router(store, s, inputs, relations=relations)


def rows_of(store: Storage) -> dict[str, dict[str, Any]]:
    tables, _ = read_routing(store, [SRC, FREE])
    out = {r["cluster_id"]: r for t in tables for r in t.to_pylist()}
    assert sum(t.num_rows for t in tables) == len(out)  # one row per cluster
    return out


def test_s6_every_band_with_its_probabilities(store: Storage) -> None:
    summary = route(store, scenario())
    rows = rows_of(store)
    assert {k: r["band"] for k, r in rows.items()} == {
        "k1": "present",
        "k2": "absent",
        "k3": "uncertain",  # the prototype signal is null: never absent
        "k4": "uncertain",
        "k5": "partial",
        "k6": "general_only",
        "k7": "uncertain",  # no S3 row: no evidence, never absent
        "k9": "present",
        "k10": "uncertain",
    }
    assert rows["k1"]["p_present"] == pytest.approx(sig(3.0))
    assert rows["k2"]["p_present"] == pytest.approx(sig(-3.0)) and rows["k2"][
        "proto_cos_own"
    ] == pytest.approx(0.05)
    assert (
        rows["k7"]["p_present"] is None
        and rows["k7"]["priority"] == 1.0
        and rows["k7"]["concept_ordinal"] == 1
    )
    assert (
        rows["k6"]["priority"] is None
        and rows["k6"]["concept_ordinal"] is None
        and not rows["k6"]["candidates"]
    )
    assert rows["k10"]["priority"] == pytest.approx(1.0)  # z = 0 is the middle of the edges
    assert rows["k5"]["n_keywords"] == 2 and rows["k1"]["n_keywords"] == 1
    assert summary.band_counts() == {
        "present": 2,
        "absent": 1,
        "uncertain": 4,
        "partial": 1,
        "general_only": 1,
    }
    assert summary.warnings == [RELATIONS_ABSENT]  # no concept tree: candidates are not filtered


def test_s6_disabled_present_accept_routes_high_score_to_uncertain(store: Storage) -> None:
    route(
        store,
        scenario(),
        s6_settings(**{"router.present_auto_accept": False, "router.keyword_auto_accept": False}),
    )
    rows = rows_of(store)
    assert rows["k1"]["p_present"] > 0.9
    assert rows["k1"]["band"] == "uncertain"
    assert rows["k9"]["band"] == "uncertain"


def test_s6_folder_review_follows_the_unhealthy_folder_not_the_band(store: Storage) -> None:
    route(store, scenario())
    rows = rows_of(store)
    assert {k for k, r in rows.items() if r["folder_review"]} == {"k3", "k4"}  # folder `bird` is unhealthy
    assert rows["k3"]["band"] == "uncertain"  # the band is still computed; S7 skips the cluster


def test_s6_the_keyword_head_gives_per_keyword_probabilities_in_the_partial_band(store: Storage) -> None:
    route(store, scenario())
    kp = rows_of(store)["k5"]["keyword_p"]
    assert [k["keyword_index"] for k in kp] == [0, 1]
    assert kp[0]["p_present"] == pytest.approx(sig(2.0)) and kp[0]["present_by_score"] is True
    assert kp[1]["p_present"] == pytest.approx(sig(-2.0)) and kp[1]["present_by_score"] is False
    assert rows_of(store)["k1"]["keyword_p"] == []  # only the partial band carries them


def test_s6_a_keyword_without_an_s3_score_has_a_null_probability_and_is_not_present(store: Storage) -> None:
    inputs = scenario()
    inputs.keywords = [s6_keyword_row("c5", 3, 0, 2.0)]
    route(store, inputs)
    kp = rows_of(store)["k5"]["keyword_p"]
    assert kp[1] == {"keyword_index": 1, "p_present": None, "present_by_score": False}


def test_s6_candidates_come_from_the_top_k_and_from_member_folders(store: Storage) -> None:
    route(store, scenario())
    rows = rows_of(store)
    c2 = rows["k2"]["candidates"]
    assert [(c["folder"], c["via"]) for c in c2] == [
        ("cat", "topk")
    ]  # own `dog` excluded, `bird` below the limit
    assert c2[0]["p_present"] == pytest.approx(sig(2.5))
    c9 = rows["k9"]["candidates"]
    assert [(c["folder"], c["via"]) for c in c9] == [("dog", "topk+member_folder"), ("bird", "member_folder")]
    assert c9[0]["p_present"] == pytest.approx(sig(0.2)) and c9[1]["p_present"] is None  # nulls last
    assert rows["k1"]["candidates"] == []


def test_s6_related_pairs_drop_candidates_but_never_the_own_concept(store: Storage) -> None:
    related = pa.table({"a": [0], "b": [1], "relation": ["related"]})
    summary = route(store, scenario(), relations=lambda sid: related)
    rows = rows_of(store)
    assert summary.warnings == []
    assert rows["k2"]["candidates"] == []
    assert [c["folder"] for c in rows["k9"]["candidates"]] == [
        "bird"
    ]  # dog dropped from topk and from members
    assert rows["k2"]["band"] == "absent"


def test_s6_the_candidate_limit_and_top_k_come_from_the_profile(store: Storage) -> None:
    route(store, scenario(), s6_settings(**{"router.candidate_p_min": 0.2}))
    assert [c["folder"] for c in rows_of(store)["k2"]["candidates"]] == [
        "cat",
        "bird",
    ]  # bird: p = sigmoid(-1)
    tight = s6_settings(**{"concepts.top_k": 1})
    route(store, scenario(), tight)
    assert [c["folder"] for c in rows_of(store)["k2"]["candidates"]] == ["cat"]
    first = s6_settings(**{"concepts.top_k": 1, "router.candidate_p_min": 0.2})
    route(store, scenario(), first)
    assert [c["folder"] for c in rows_of(store)["k2"]["candidates"]] == ["cat"]


@pytest.mark.parametrize("kind", ["logistic", "gbm"])
def test_s6_both_calibrator_kinds_route(store: Storage, kind: str) -> None:
    route(store, scenario(), s6_settings(**{"router.calibrator.kind": kind}))
    rows = rows_of(store)
    assert rows["k1"]["band"] == "present" and rows["k2"]["band"] == "absent"
    if kind == "gbm":
        assert rows["k1"]["p_present"] == pytest.approx(sig(4.0))  # the stump's leaf


def test_s6_a_cluster_is_routed_once_across_several_shards(store: Storage) -> None:
    summary = route(store, scenario(shards=3))
    assert len([s for s in summary.shards if s.source_id == "a"]) == 3
    assert {r["cluster_id"] for r in rows_of(store).values()} == {
        "k1",
        "k2",
        "k3",
        "k4",
        "k5",
        "k6",
        "k7",
        "k9",
        "k10",
    }
    assert {k: r["band"] for k, r in rows_of(store).items()}["k5"] == "partial"


# ---- resume ----------------------------------------------------------------------------------------------------------
def test_s6_a_second_run_resumes_every_shard_and_a_changed_input_recomputes(store: Storage) -> None:
    inputs = scenario(shards=2)
    first = route(store, inputs)
    assert {s.status for s in first.shards} == {"done"}
    again = route(store, inputs, write=False)
    assert {s.status for s in again.shards} == {"resumed"}
    inputs.set_digest("digest-2")  # a new S3 or representative attempt
    third = route(store, inputs, write=False)
    assert {s.status for s in third.shards} == {"done"}
    assert len(rows_of(store)) == 9


@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("router.keyword_auto_accept", False),
        ("router.present_p_min", 0.8),
        ("router.absent_p_max", 0.2),
        ("router.absent_proto_cos_max", 0.3),
        ("router.candidate_p_min", 0.4),
        ("router.keyword_present_p_min", 0.7),
        ("router.precision_target", 0.9),
        ("concepts.top_k", 2),
    ],
)
def test_s6_every_value_that_changes_a_result_changes_the_stage_hash(
    store: Storage, dotted: str, value: Any
) -> None:
    inputs = scenario()
    base = route(store, inputs)
    changed = route(store, inputs, s6_settings(**{dotted: value}))
    assert changed.stage_hash != base.stage_hash
    assert {s.status for s in changed.shards} == {"done"}


def test_s6_a_new_calibrator_file_changes_the_stage_hash(store: Storage) -> None:
    inputs = scenario()
    base = route(store, inputs)
    doc = s6_calibrator_doc()
    doc["identity"]["fit_id"] = "fit-2"
    doc["heads"]["concept"]["intercept"] = 0.5
    from curation.router.artifact import body_sha256

    doc["sha256"] = body_sha256(doc)
    s6_write_json(store, "router_calibrator.json", doc)
    changed = route(store, inputs, write=False)
    assert changed.stage_hash != base.stage_hash and {s.status for s in changed.shards} == {"done"}


# ---- refusals ----------------------------------------------------------------------------------------------------------
def test_s6_a_missing_or_mismatched_calibrator_refuses_the_run(store: Storage) -> None:
    with pytest.raises(CalibratorError, match="router_calibrator.json"):
        route(store, scenario(), write=False)
    s6_write_json(store, "router_calibrator.json", s6_calibrator_doc(model_id="another-model"))
    with pytest.raises(CalibratorError, match="embedding model"):
        route(store, scenario(), write=False)


def test_s6_a_sentinel_profile_never_reaches_the_stage() -> None:
    with pytest.raises(RouterConfigError, match="sentinel"):
        RouterSettings.from_values(s6_values(**{"router.present_p_min": Sentinel("fit_from_gt")}))


def test_s6_present_auto_accept_changes_the_stage_hash(store: Storage) -> None:
    """The old hash row: flipping only `present_auto_accept` (the keyword switch stays false, a legal pair)."""
    keyword_off = {"router.keyword_auto_accept": False}
    inputs = scenario()
    on = route(store, inputs, s6_settings(**keyword_off))
    off = route(store, inputs, s6_settings(**keyword_off, **{"router.present_auto_accept": False}))
    assert off.stage_hash != on.stage_hash
    assert {s.status for s in off.shards} == {"done"}


def test_s6_unfitted_cut_changes_hash_and_resume(store: Storage) -> None:
    off = {"router.present_auto_accept": False, "router.keyword_auto_accept": False}
    base = route(store, scenario(), s6_settings(**off))
    unfitted = route(
        store,
        scenario(),
        s6_settings(**off, **{"router.present_p_min": Sentinel("fit_from_gt")}),
    )
    assert unfitted.stage_hash != base.stage_hash
    assert {s.status for s in unfitted.shards} == {"done"}


def test_s6_a_null_health_value_is_refused_not_guessed() -> None:
    table = pa.table({"concept_ordinal": pa.array([0, 1], pa.int32()), "healthy": pa.array([True, None])})
    with pytest.raises(RouterInputError, match="null `healthy`"):
        check_health(table, "a")
    assert check_health(table.slice(0, 1), "a") == {0: True}


def test_s6_without_a_committed_index_the_reader_refuses(store: Storage) -> None:
    with pytest.raises(RouterInputError, match="no committed index"):
        read_routing(store, [SRC, FREE])


def test_s6_a_shard_replaced_after_the_index_is_stale(store: Storage) -> None:
    inputs = scenario()
    route(store, inputs)
    from curation.router import ROUTING_FILE, STAGE
    from curation.router.inputs import route_shard_id

    shard = route_shard_id("a", "s0")
    old = store.read_state(STAGE, shard)
    assert old is not None
    with store.shard_writer(STAGE, shard, old.stage_hash, "other-digest") as w:  # another writer, same shard
        w.write_parquet(ROUTING_FILE, pa.table({"x": [1]}))
    with pytest.raises(RouterInputError, match="not the attempt the index lists"):
        read_routing(store, [SRC, FREE])


def test_s6_a_free_style_profile_needs_no_calibrator(store: Storage) -> None:
    only_free = s6_settings(**{"input.sources": [{"id": FREE, "mode": "free_style"}]})
    inputs = S6Inputs([s6_rep("k6", "c6", "x", source=FREE, path="x/k6.jpg")], [])
    summary = route(store, inputs, only_free, write=False)
    assert summary.warnings == [] and summary.band_counts() == {"general_only": 1}


# ---- the table readers ---------------------------------------------------------------------------------------------------
def occ(source: str, path: str) -> dict[str, str]:
    return {"source_id": source, "relative_path": path}


def rep_rows() -> list[dict[str, Any]]:
    return [
        {
            "occurrence_id": occ("a", "cat/1.jpg"),
            "content_id": "c1",
            "cluster_id": "k1",
            "is_rep": True,
            "rep_occurrence_id": occ("a", "cat/1.jpg"),
        },
        {
            "occurrence_id": occ("a", "dog/1.jpg"),
            "content_id": "c1",
            "cluster_id": "k1",
            "is_rep": False,
            "rep_occurrence_id": occ("a", "cat/1.jpg"),
        },
    ]


def test_s6_the_representative_table_is_joined_with_the_folder_of_every_occurrence() -> None:
    folders = {("a", "cat/1.jpg"): "cat", ("a", "dog/1.jpg"): "dog"}
    table = reps_from_rows(rep_rows(), folders)
    (row,) = table.to_pylist()
    assert (row["cluster_id"], row["source_id"], row["folder"], row["relative_path"]) == (
        "k1",
        "a",
        "cat",
        "cat/1.jpg",
    )
    assert row["members"] == [{"source_id": "a", "folder": "cat"}, {"source_id": "a", "folder": "dog"}]


def test_s6_a_representative_table_that_is_stale_or_inconsistent_is_refused() -> None:
    folders = {("a", "cat/1.jpg"): "cat", ("a", "dog/1.jpg"): "dog"}
    with pytest.raises(RouterInputError, match="no `files` row"):
        reps_from_rows(rep_rows(), {("a", "cat/1.jpg"): "cat"})
    no_rep = [dict(r, is_rep=False) for r in rep_rows()]
    with pytest.raises(RouterInputError, match="no representative"):
        reps_from_rows(no_rep, folders)
    two = [dict(r, is_rep=True) for r in rep_rows()]
    with pytest.raises(RouterInputError, match="more than one"):
        reps_from_rows(two, folders)


def test_s6_only_related_pairs_drop_candidates() -> None:
    t = pa.table(
        {
            "a": [0, 0, 1, 2, 3],
            "b": [1, 2, 2, 3, 0],
            "relation": ["parent", "sibling", "related", "unrelated", "child"],
        }
    )
    assert related_pairs_from_table(t) == {frozenset((1, 2))}


def test_s6_injected_parent_relation_keeps_topk_and_member_candidates(store: Storage) -> None:
    table = pa.table({"a": [0], "b": [1], "relation": ["parent"]})
    route(store, scenario(), relations=lambda sid: table)
    assert [c["folder"] for c in rows_of(store)["k9"]["candidates"]] == ["dog", "bird"]


def test_s6_the_missing_keys_of_the_profile_are_refused_before_any_work() -> None:
    for dotted in ("router.calibrator.artifact", "router.absent_proto_cos_max"):
        with pytest.raises(RouterConfigError):
            RouterSettings.from_values(s6_minus(s6_values(), dotted))


# ---- fix round 1: free-style representative (F3), relations in the resume key (F4), unrouted representatives (F5) ---------
def test_s6_a_free_style_representative_keeps_the_folder_concepts_of_its_members(store: Storage) -> None:
    """R-005: the folders of every member are candidate concepts, whichever member represents the cluster (F3)."""
    reps = [
        s6_rep("k1", "c1", "x", source=FREE, path="x/k1.jpg", members=[(FREE, "x"), ("a", "cat")]),
        s6_rep("k2", "c2", "x", source=FREE, path="x/k2.jpg", members=[(FREE, "x"), (FREE, "y")]),
        s6_rep(
            "k3", "c3", "x", source=FREE, path="x/k3.jpg", members=[(FREE, "x"), ("a", "dog"), ("a", "cat")]
        ),
    ]
    summary = route(store, S6Inputs(reps, []))
    rows = rows_of(store)
    k1 = rows["k1"]
    assert k1["band"] == "uncertain" and k1["concept_ordinal"] is None and k1["priority"] == 1.0
    assert [(c["source_id"], c["folder"], c["via"], c["p_present"]) for c in k1["candidates"]] == [
        ("a", "cat", "member_folder", None)
    ]
    assert rows["k2"]["band"] == "general_only" and rows["k2"]["candidates"] == []  # no folder-mode member
    assert [c["folder"] for c in rows["k3"]["candidates"]] == ["cat", "dog"]
    assert summary.band_counts() == {"uncertain": 2, "general_only": 1}


def test_s6_a_changed_relation_is_seen_on_resume_in_both_directions(store: Storage) -> None:
    """F4: `concept_relations` is an input of the folder shards: a change re-routes, the same relations resume."""
    inputs = scenario()
    first = route(
        store, inputs, relations=lambda sid: pa.table({"a": [0], "b": [1], "relation": ["related"]})
    )
    assert {s.status for s in first.shards if s.source_id == "a"} == {"done"}
    assert [c["folder"] for c in rows_of(store)["k9"]["candidates"]] == ["bird"]
    same = route(
        store,
        inputs,
        relations=lambda sid: pa.table({"a": [1], "b": [0], "relation": ["related"]}),
        write=False,
    )  # the same pair, other order
    assert {s.status for s in same.shards} == {"resumed"}
    gone = route(
        store, inputs, relations=lambda sid: pa.table({"a": [], "b": [], "relation": []}), write=False
    )
    assert {s.status for s in gone.shards if s.source_id == "a"} == {"done"}
    assert [c["folder"] for c in rows_of(store)["k9"]["candidates"]] == ["dog", "bird"]
    absent = route(store, inputs, relations=None, write=False)  # no relations at all: unfiltered, and said so
    assert {s.status for s in absent.shards if s.source_id == "a"} == {"done"}
    assert absent.warnings == [RELATIONS_ABSENT]
    back = route(
        store,
        inputs,
        relations=lambda sid: pa.table({"a": [0], "b": [1], "relation": ["related"]}),
        write=False,
    )
    assert {s.status for s in back.shards if s.source_id == "a"} == {"done"}
    assert back.warnings == [] and [c["folder"] for c in rows_of(store)["k9"]["candidates"]] == ["bird"]


class HoldsNothingOf(S6Inputs):
    """TEST DOUBLE: a provider whose score shards claim none of the occurrences in `lost` (a representative no shard holds)."""

    lost: set[str] = set()

    def shard_files(self, source_id: str, shard: str) -> pa.Table:
        t = super().shard_files(source_id, shard)
        keep = [i for i, p in enumerate(t["relative_path"].to_pylist()) if p not in self.lost]
        return t.take(pa.array(keep, pa.int64()))


def test_s6_a_representative_no_score_shard_holds_is_routed_uncertain_and_reported(store: Storage) -> None:
    """F5: a cluster never vanishes silently (R-001): it is routed `uncertain`, counted, warned and listed in the index."""
    base = scenario()
    inputs = HoldsNothingOf(base.reps, base.scores, base.keywords, healthy={2: False})
    inputs.lost = {"dog/k2.jpg"}
    summary = route(store, inputs)
    rows = rows_of(store)
    assert summary.unrouted == ["k2"] and "REPRESENTATIVE_UNROUTED" in summary.warnings
    k2 = rows["k2"]
    assert (k2["band"], k2["concept_ordinal"], k2["priority"], k2["p_present"]) == (
        "uncertain",
        None,
        1.0,
        None,
    )
    assert len(rows) == 9  # every cluster has exactly one row
    again = route(store, inputs, write=False)
    assert {s.status for s in again.shards} == {"resumed"} and again.unrouted == ["k2"]
    inputs.lost = set()  # the shard now holds it (a new S3 attempt): the orphan shard leaves the index
    inputs.set_digest("digest-2")
    fixed = route(store, inputs, write=False)
    assert fixed.unrouted == [] and "REPRESENTATIVE_UNROUTED" not in fixed.warnings
    assert rows_of(store)["k2"]["band"] == "absent"


def test_t030p3_a_bound_reader_reads_only_the_index_of_the_routing_the_check_validated(
    store: Storage,
) -> None:
    """T-030 Part 3, fix round 1 (review finding P3C2): `RoutingReader(current)` accepts the index only when it lists
    exactly the (source, shard, attempt) triples `routing_current` validated, under the current stage hash, and the
    orphan shard only when its digest is the one of the current base inputs and of the clusters it holds."""
    import dataclasses
    from types import SimpleNamespace
    from typing import cast

    from curation.router.run import ORPHAN_SHARD, ORPHAN_SOURCE, RoutingReader, routing_current
    from curation.storage import shard_id_for

    base = scenario()
    inputs = HoldsNothingOf(base.reps, base.scores, base.keywords, healthy={2: False})
    inputs.lost = {"dog/k2.jpg"}
    settings = s6_settings()
    route(store, inputs, settings)
    ids = [s.id for s in settings.sources]
    current = routing_current(store, settings, inputs)
    assert len(current.shards) >= 1

    def read(bound: Any) -> tuple[list[pa.Table], str]:
        return RoutingReader(store, ids)(bound)

    tables, digest = read(current)
    assert sum(t.num_rows for t in tables) == 9  # the planned shards and the orphan shard (k2)
    assert read(None)[1] == digest  # the unbound (eager) read is the same index
    with pytest.raises(RouterInputError, match="unrouted representatives"):
        read(dataclasses.replace(current, base_digest="sha256:other-inputs"))
    first = current.shards[0]
    unbound = (
        dataclasses.replace(current, shash="sha256:other-profile"),
        dataclasses.replace(current, shards=current.shards[1:]),  # the index lists an unvalidated shard
        dataclasses.replace(current, shards=(*current.shards, first)),  # a validated shard the index lacks
        dataclasses.replace(current, shards=((first[0], first[1], "another-attempt"), *current.shards[1:])),
    )
    for bad in unbound:
        with pytest.raises(RouterInputError, match="of another S6 run"):
            read(bad)
    # the orphan entry: at most one, after the planned ones, under the orphan shard id
    index = cast(Any, SimpleNamespace(stage_hash=current.shash))  # LABELLED DOUBLE of the index state
    entries = [{"source_id": s, "shard_id": i, "attempt_id": a} for s, i, a in current.shards]
    orphan = {"source_id": ORPHAN_SOURCE, "shard_id": shard_id_for(ORPHAN_SHARD), "attempt_id": "x"}
    RoutingReader._check_current(index, entries, current)
    RoutingReader._check_current(index, [*entries, orphan], current)
    for listed in (
        [*entries, orphan, orphan],
        [orphan, *entries],
        [*entries, {**orphan, "shard_id": "other"}],
    ):
        with pytest.raises(RouterInputError, match="of another S6 run"):
            RoutingReader._check_current(index, listed, current)
