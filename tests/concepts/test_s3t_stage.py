"""The concept-tree stage end to end on the tiny multi-language tree: neighbour pairs, one labelling request per pair
through the S7 client against a loopback fake OpenAI-compatible server (a labelled TEST DOUBLE), resume per pair block,
failure handling, budget and provider stops, the contracts of the tables."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from c_helpers import Project, build_project, multi_files, pair_files, s3_values
from curation.concepts import ConceptsConfigError, ConceptsInputError, ConceptsSettings, ConceptsStale
from curation.concepts.tree import (
    TreeInputs,
    TreeReport,
    effective_relations,
    locate,
    open_tree,
    read_calls,
    read_pairs,
    read_relations,
    run_concept_tree,
)
from curation.concepts.tree.paths import check_paths, tree_keys
from curation.concepts.tree.plan import block_shard_id
from curation.concepts.tree.relations import STAGE_RELATIONS
from doubles import Reply, openai_reply
from s3t_helpers import Rig, labeler, make_rig, pair_of, prompt_of, run_s3, shown


@pytest.fixture
def proj(root: Path) -> Project:
    p = build_project(root)
    run_s3(p)
    return p


@pytest.fixture
def rig(proj: Project, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    return make_rig(proj, make_double(labeler()), tmp_path_factory.mktemp("v"))


@pytest.fixture
def tri(root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    """A source of three concepts (folders a, b, c of the multi tree): three pairs, every pair touches every other."""
    files = {k: v for k, v in multi_files().items() if not k.startswith("d/")}
    p = build_project(root, files)
    run_s3(p)
    return make_rig(p, make_double(labeler()), tmp_path_factory.mktemp("v"))


@pytest.fixture
def duo(root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    """Two sources: `main` (four concepts, six pairs) and `second` (folders x and y: two concepts, ONE pair)."""
    p = build_project(root, multi_files(), extra_sources={"second": pair_files()})
    run_s3(p)
    return make_rig(p, make_double(labeler()), tmp_path_factory.mktemp("v"))


def second_first(rig: Rig) -> Rig:
    """The same project and double with the sources in the other order: `second` runs before `main`."""
    first, second = rig.p.sources
    return replace(rig, s3_overrides={"input.sources": [dict(second), dict(first)]})


def run(rig: Rig, *, run_id: str = "run-tree", budget: int | None = None, **tree: Any) -> TreeReport:
    inputs = rig.inputs(budget=budget, **tree)
    with rig.client(inputs) as client:
        return run_concept_tree(rig.p.store, inputs, client, run_id=run_id)


def test_the_tree_labels_every_neighbour_pair_once_and_writes_the_documented_tables(rig: Rig) -> None:
    report = run(rig)
    rep = report.sources["main"]
    inputs = rig.inputs()
    chain = open_tree(rig.p.store, inputs, "main")
    pairs = read_pairs(rig.p.store, chain)
    keys = list(zip(pairs["a"].to_pylist(), pairs["b"].to_pylist(), strict=True))
    n = len(rig.infos(inputs))
    assert n == 7 and rep.n_concepts == 7  # the source root is never a concept (decision 307)
    assert keys == sorted(set(keys)) and all(a < b for a, b in keys)  # canonical, unique, ordered
    assert all(1 <= len(v) for v in (keys,)) and rep.n_pairs == len(keys)
    assert (
        n * 3 // 2 <= len(keys) <= n * 3
    )  # K=3 neighbours each: at least half of C*K (all mutual), at most C*K
    assert rep.engine.startswith("faiss:") and rep.n_blocks == -(-len(keys) // 5)
    assert rig.double.count == len(keys)  # one request per unordered pair, the probe included
    calls = read_calls(rig.p.store, chain)
    assert calls.num_rows == len(keys) and set(calls["status"].to_pylist()) == {"ok"}
    assert sum(calls["probe"].to_pylist()) == 1  # the first request of the role is the capability probe
    relations = read_relations(rig.p.store, chain)
    assert relations.num_rows == len(keys)
    assert set(relations["source"].to_pylist()) == {"model"}
    assert (
        relations["confidence"].null_count == relations.num_rows
    )  # never a self-report, never a first-token guess
    assert not report.stopped and rep.stopped is None and rep.calls_sent == len(keys)
    assert rep.n_labelled == len(keys) and rep.n_unlabelled == 0
    # the documented columns of the three tables
    assert relations.column_names == ["a", "b", "relation", "source", "confidence", "stage_hash"]
    assert {"a", "b", "status", "relation", "request_hash", "prompt_id", "schema_hash", "warnings"} <= set(
        calls.column_names
    )
    assert set(pairs.column_names) == {"a", "b", "cosine", "rank_a", "rank_b", "stage_hash"}


def test_requests_carry_the_concept_text_verbatim_and_no_image(rig: Rig) -> None:
    run(rig)
    texts = [prompt_of(r) for r in rig.double.received]
    assert any("猫 | 子猫" in t and "かわいい猫の写真" in t for t in texts)
    assert any("Áo bà ba | Nón lá | Khăn rằn" in t for t in texts)
    for rec in rig.double.received:
        body = rec.json
        assert rec.path.endswith("/chat/completions")
        assert [p["type"] for p in body["messages"][0]["content"]] == ["text"]  # text only: no image part
        assert (
            body["response_format"]["type"] == "json_schema"
            and body["response_format"]["json_schema"]["strict"]
        )
        assert body["max_tokens"] == 256 and body["temperature"] == 0.2  # the profile's values, nothing else


def test_an_unchanged_rerun_sends_no_request(rig: Rig) -> None:
    first = run(rig)
    sent = rig.double.count
    again = run(rig)
    assert rig.double.count == sent
    rep = again.sources["main"]
    assert rep.pairs_done_before and rep.blocks_done_before == first.sources["main"].n_blocks
    assert rep.blocks_ran == 0 and rep.calls_sent == 0


def test_a_pair_found_from_both_sides_is_asked_once_with_the_lower_ordinal_first(rig: Rig) -> None:
    run(rig)
    inputs = rig.inputs()
    chain = open_tree(rig.p.store, inputs, "main")
    pairs = read_pairs(rig.p.store, chain)
    both = sum(
        1 for x, y in zip(pairs["rank_a"].to_pylist(), pairs["rank_b"].to_pylist(), strict=True) if x and y
    )
    assert both > 0  # the fixture does have mutual neighbours, so the test means something
    infos = rig.infos(inputs)
    asked = sorted(pair_of(r) for r in rig.double.received)
    wanted = sorted(
        (shown(infos[a]), shown(infos[b]))  # the two `owl` folders show the same text, so compare as lists
        for a, b in zip(pairs["a"].to_pylist(), pairs["b"].to_pylist(), strict=True)
    )
    assert asked == wanted  # one request per pair, (a, b) with a < b, never (b, a)


def test_a_single_concept_source_writes_empty_tables_and_a_reason(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    from c_helpers import tinted_jpeg

    p = build_project(
        root, {"only/a.jpg": tinted_jpeg((10, 20, 200), 5), "only/b.jpg": tinted_jpeg((12, 20, 200), 6)}
    )
    run_s3(p)
    rig = make_rig(p, make_double(labeler()), tmp_path_factory.mktemp("v"))
    rep = run(rig).sources["main"]
    assert rep.skipped == "single_concept" and rep.n_pairs == 0 and rep.n_blocks == 0
    assert rig.double.count == 0
    chain = open_tree(p.store, rig.inputs(), "main")
    assert read_pairs(p.store, chain).num_rows == 0 and read_relations(p.store, chain).num_rows == 0
    assert effective_relations(p.store, rig.inputs(), chain) == {}


def test_an_invalid_answer_leaves_the_pair_unlabelled_commits_the_block_and_is_never_asked_again(
    rig: Rig,
) -> None:
    bad = {"n": 0}
    base = labeler()

    def handle(rec: Any) -> Reply:
        bad["n"] += 1
        if bad["n"] == 3:  # the third request gets text that is not the schema
            return Reply(200, openai_reply(None, content="parent, I think"))
        return base(rec)

    rig.double.default = handle
    rep = run(rig).sources["main"]
    assert rep.stopped is None and rep.n_unlabelled == 1
    inputs = rig.inputs()
    chain = open_tree(rig.p.store, inputs, "main")
    calls = read_calls(rig.p.store, chain).to_pylist()
    failed = [c for c in calls if c["status"] != "ok"]
    assert [c["status"] for c in failed] == ["schema_invalid"]
    relations = read_relations(rig.p.store, chain)
    assert relations.num_rows == len(calls) - 1
    assert (failed[0]["a"], failed[0]["b"]) not in set(
        zip(relations["a"].to_pylist(), relations["b"].to_pylist(), strict=True)
    )
    sent = rig.double.count
    run(rig)
    assert rig.double.count == sent  # a plain rerun never re-asks it


def test_an_answer_the_profile_does_not_allow_is_recorded_not_stored(rig: Rig) -> None:
    rig.double.default = labeler(default="related")
    allowed = ["same", "parent", "child", "sibling", "unrelated"]
    rep = run(rig, relations=allowed).sources["main"]
    assert rep.n_labelled == 0 and rep.n_unlabelled == rep.n_pairs
    chain = open_tree(rig.p.store, rig.inputs(relations=allowed), "main")
    calls = read_calls(rig.p.store, chain)
    assert set(calls["status"].to_pylist()) == {"relation_not_allowed"}
    assert set(calls["relation"].to_pylist()) == {"related"}
    assert read_relations(rig.p.store, chain).num_rows == 0


def test_a_transient_error_is_retried_by_the_client_and_the_pair_is_labelled(rig: Rig) -> None:
    rig.double.script.append(Reply(500, {"error": {"message": "overloaded"}}))  # the first request fails once
    rep = run(rig).sources["main"]
    assert rep.n_unlabelled == 0 and rep.stopped is None
    calls = read_calls(rig.p.store, open_tree(rig.p.store, rig.inputs(), "main"))
    assert max(calls["attempts"].to_pylist()) == 2


def test_a_malformed_body_is_a_recorded_failure_of_that_pair_only(rig: Rig) -> None:
    base = labeler()
    count = {"n": 0}

    def handle(rec: Any) -> Reply:
        count["n"] += 1
        return (
            Reply(200, {"unexpected": True}) if count["n"] == 3 else base(rec)
        )  # not the probe: the third request

    rig.double.default = handle
    rep = run(rig).sources["main"]
    assert rep.stopped is None and rep.n_unlabelled == 1
    calls = read_calls(rig.p.store, open_tree(rig.p.store, rig.inputs(), "main")).to_pylist()
    assert [c["status"] for c in calls if c["status"] != "ok"] == ["malformed_response"]


def test_a_malformed_probe_answer_is_that_pairs_failure_and_the_rest_of_the_block_is_sent(rig: Rig) -> None:
    rig.double.script.append(Reply(200, {"unexpected": True}))  # the first request is the capability probe
    report = run(rig)
    rep = report.sources["main"]
    assert rep.stopped is None and not report.stopped and rep.n_unlabelled == 1
    chain = open_tree(rig.p.store, rig.inputs(), "main")
    calls = read_calls(rig.p.store, chain).to_pylist()
    assert [c["status"] for c in calls if c["status"] != "ok"] == ["malformed_response"]
    assert rig.double.count == len(
        calls
    )  # every pair was sent once: the probe pair, then the rest of its block
    assert sum(c["probe"] for c in calls) == 1  # the next pair probed in its place
    sent = rig.double.count
    run(rig)
    assert rig.double.count == sent  # a plain rerun sends nothing: the block is committed


def rejecting(base: Any, nth: int) -> tuple[Any, dict[str, Any]]:
    """A handler that answers like `base`, except that the text pair of the `nth` request is rejected (400) on every
    request, now and later. Returns the handler and its record (`victim` is that text pair once it is chosen)."""
    seen: dict[str, Any] = {"n": 0, "victim": None}
    lock = threading.Lock()

    def handle(rec: Any) -> Reply:
        pair = pair_of(rec)
        with lock:
            seen["n"] += 1
            if seen["n"] == nth:
                seen["victim"] = pair
            rejected = pair == seen["victim"]
        if rejected:  # a deterministic answer for this text: the same on every rerun
            return Reply(400, {"error": {"message": "prompt rejected"}})
        return base(rec)  # type: ignore[no-any-return]

    return handle, seen


@pytest.mark.parametrize("probe_pair", [True, False])
def test_a_pair_the_provider_always_rejects_is_that_pairs_failure_and_the_block_commits(
    rig: Rig, probe_pair: bool
) -> None:
    # The first request is the capability probe, alone: a rejected probe pair is held until the next pair answers.
    rig.double.default, seen = rejecting(labeler(), 1 if probe_pair else 3)
    report = run(rig, neighbors=7)
    rep = report.sources["main"]
    assert rep.stopped is None and not report.stopped  # later sources would run
    inputs = rig.inputs(neighbors=7)
    chain = open_tree(rig.p.store, inputs, "main")
    failed = [c for c in read_calls(rig.p.store, chain).to_pylist() if c["status"] != "ok"]
    # the fake rejects a text pair, and two folders show the same text: every pair of that text fails, no other
    assert failed and rep.n_unlabelled == len(failed) and rep.blocks_ran == rep.n_blocks
    assert {c["status"] for c in failed} == {"provider_rejected"}
    assert all("ProviderRejected" in c["error"] and "400" in c["error"] for c in failed)
    infos = rig.infos(inputs)
    assert {(shown(infos[c["a"]]), shown(infos[c["b"]])) for c in failed} == {seen["victim"]}
    rows = [
        r
        for key in rep.review_batches
        for r in pq.read_table(pa.BufferReader(rig.p.store.backend.read(key))).to_pylist()
    ]
    assert sorted((r["a"], r["b"]) for r in rows) == sorted((c["a"], c["b"]) for c in failed)
    assert all(r["reasons"] == ["unlabelled"] and r["model_status"] == "provider_rejected" for r in rows)
    sent = rig.double.count
    again = run(rig, neighbors=7).sources["main"]
    assert rig.double.count == sent and again.calls_sent == 0  # the committed block is never repaid


def test_a_backend_that_rejects_every_request_stops_after_one_block_and_commits_nothing(rig: Rig) -> None:
    rig.double.default = lambda rec: Reply(404, {"error": {"message": "no route"}})  # a wrong base URL
    report = run(rig)
    rep = report.sources["main"]
    assert (
        report.stopped
        and rep.stopped is not None
        and "ProviderRejected" in rep.stopped
        and "404" in rep.stopped
        and "answered yet" in rep.stopped
    )
    # Failures are held up to the cap, max(pair_block, 3) = 5 here: five calls, not one per pair.
    spent = rig.double.count
    assert spent == 5 and rep.calls_sent == spent < rep.n_pairs
    assert rep.blocks_ran == 0 and not rep.review_batches and rep.n_unlabelled == 0
    assert (
        rig.p.store.read_state(STAGE_RELATIONS, block_shard_id("main", 0, 5)) is None
    )  # nothing is committed
    rig.double.default = labeler()  # the route is fixed: the rerun asks every pair, none was marked as failed
    again = run(rig).sources["main"]
    assert again.stopped is None and again.n_labelled == again.n_pairs and again.n_unlabelled == 0
    assert rig.double.count == spent + again.n_pairs


def test_a_backend_that_answers_every_request_with_a_malformed_body_stops_and_is_asked_again_when_fixed(
    rig: Rig,
) -> None:
    rig.double.default = lambda rec: Reply(
        200, {"unexpected": True}
    )  # a 2xx body of the wrong shape, for every pair
    rep = run(rig).sources["main"]
    assert rep.stopped is not None and "MalformedResponse" in rep.stopped and "answered yet" in rep.stopped
    assert (
        2 <= rig.double.count <= 5 and rep.blocks_ran == 0 and rep.n_unlabelled == 0
    )  # at most pair_block calls paid, nothing committed
    spent = rig.double.count
    rig.double.default = (
        labeler()
    )  # fixed behind the same URL: every pair is asked, none was marked as failed
    again = run(rig).sources["main"]
    assert again.stopped is None and again.n_labelled == again.n_pairs and again.n_unlabelled == 0
    assert rig.double.count == spent + again.n_pairs


def test_a_stored_probe_record_does_not_prove_another_endpoint_and_the_labels_are_asked_when_it_is_fixed(
    rig: Rig, make_double: Any
) -> None:
    ok = labeler()
    state = {"n": 0}

    def first_run(rec: Any) -> Reply:
        state["n"] += 1
        return ok(rec) if state["n"] <= 2 else Reply(429, {"error": {"message": "slow down"}})

    rig.double.default = first_run
    first = run(rig, pair_block=2).sources[
        "main"
    ]  # one block committed and the probe record stored, then a stop
    assert first.stopped is not None and first.blocks_ran == 1
    # Another base URL of the same model (the ledger, hence the stored probe record, is the same): a wrong route.
    wrong = replace(rig, double=make_double(lambda rec: Reply(404, {"error": {"message": "no route"}})))
    rep = run(wrong, pair_block=2).sources["main"]
    assert rep.stopped is not None and "404" in rep.stopped and rep.blocks_ran == 0
    assert wrong.double.count == 3  # the cap, max(pair_block, 3); nothing is committed
    fixed = replace(rig, double=make_double(ok))
    done = run(fixed, pair_block=2).sources["main"]
    assert done.stopped is None and done.n_unlabelled == 0 and done.blocks_ran == done.n_blocks - 1
    calls = read_calls(rig.p.store, open_tree(rig.p.store, rig.inputs(pair_block=2), "main")).to_pylist()
    assert {c["status"] for c in calls} == {"ok"} and len(calls) == done.n_pairs


def test_a_wrong_route_with_blocks_of_one_pair_costs_three_calls_and_the_stop_names_the_concept_texts(
    rig: Rig,
) -> None:
    rig.double.default = lambda rec: Reply(404, {"error": {"message": "no route"}})
    rep = run(rig, pair_block=1).sources["main"]
    assert rep.stopped is not None and "404" in rep.stopped and "answered yet" in rep.stopped
    assert rep.blocks_ran == 0 and rig.double.count == 3  # max(pair_block, 3): the floor of the cap
    texts = {shown(i) for i in rig.infos(rig.inputs())}
    # Three pairs of the least failed concepts: six concepts are named (two folders share a text, so fewer texts).
    assert sum(1 for t in texts if t in rep.stopped) >= 4


def test_a_concept_text_the_provider_rejects_does_not_stall_the_stage_when_it_leads_the_first_block(
    rig: Rig,
) -> None:
    inputs = rig.inputs(neighbors=7)
    poison = shown(rig.infos(inputs)[0])
    base = labeler()

    def handle(rec: Any) -> Reply:
        if poison in pair_of(rec):  # every request that shows concept 0's text is rejected, now and later
            return Reply(400, {"error": {"message": "text rejected"}})
        return base(rec)

    rig.double.default = handle
    rep = run(rig, neighbors=7).sources[
        "main"
    ]  # concept 0 has 7 pairs: more than pair_block (5), so block 0 is all it
    assert rep.stopped is None and rep.blocks_ran == rep.n_blocks
    chain = open_tree(rig.p.store, inputs, "main")
    infos = rig.infos(inputs)
    calls = read_calls(rig.p.store, chain).to_pylist()
    failed = [c for c in calls if c["status"] != "ok"]
    assert failed and {c["status"] for c in failed} == {"provider_rejected"}
    assert all(poison in (shown(infos[c["a"]]), shown(infos[c["b"]])) for c in failed)
    assert not any(
        c["status"] == "ok" and poison in (shown(infos[c["a"]]), shown(infos[c["b"]])) for c in calls
    )
    sent = rig.double.count
    assert run(rig, neighbors=7).sources["main"].calls_sent == 0 and rig.double.count == sent  # reasks is 0


@pytest.mark.parametrize("pair_block", [1, 5])
@pytest.mark.parametrize("poisoned", [0, 1, 2])
def test_one_rejected_concept_text_does_not_stall_a_source_of_three_concepts(
    tri: Rig, poisoned: int, pair_block: int
) -> None:
    inputs = tri.inputs(neighbors=2, pair_block=pair_block)
    infos = tri.infos(inputs)
    assert len(infos) == 3
    poison = shown(infos[poisoned])
    base = labeler()

    def handle(rec: Any) -> Reply:
        if poison in pair_of(rec):  # every pair that shows this concept's text is rejected, now and later
            return Reply(400, {"error": {"message": "text rejected"}})
        return base(rec)

    tri.double.default = handle
    rep = run(tri, neighbors=2, pair_block=pair_block).sources["main"]
    assert rep.stopped is None and rep.n_pairs == 3 and rep.blocks_ran == rep.n_blocks
    calls = read_calls(tri.p.store, open_tree(tri.p.store, inputs, "main")).to_pylist()
    status = {(c["a"], c["b"]): c["status"] for c in calls}
    assert len(status) == 3
    assert {p for p, s in status.items() if s == "provider_rejected"} == {p for p in status if poisoned in p}
    assert {s for p, s in status.items() if poisoned not in p} == {"ok"}  # the rest is labelled
    sent = tri.double.count
    assert sent <= 3 and run(tri, neighbors=2, pair_block=pair_block).sources["main"].calls_sent == 0


@pytest.mark.parametrize("pair_block", [1, 5])
def test_a_source_of_three_concepts_where_every_pair_fails_stops_within_the_cap_and_commits_nothing(
    tri: Rig, pair_block: int
) -> None:
    tri.double.default = lambda rec: Reply(400, {"error": {"message": "rejected"}})
    rep = run(tri, neighbors=2, pair_block=pair_block).sources["main"]
    assert rep.stopped is not None and "400" in rep.stopped and "answered yet" in rep.stopped
    assert (
        rep.blocks_ran == 0 and tri.double.count == 3
    )  # every pair once: the cap is 3, and so are the pairs
    infos = tri.infos(tri.inputs(neighbors=2))
    assert all(shown(i) in rep.stopped for i in infos)  # the held concept texts are named
    tri.double.default = labeler()  # the provider is fixed: nothing was marked as failed
    again = run(tri, neighbors=2, pair_block=pair_block).sources["main"]
    assert again.stopped is None and again.n_labelled == 3 and tri.double.count == 6


def rejecting_second_source(rig: Rig) -> str:
    """Make the double reject every request that shows the text of the first concept of `second`; returns that text."""
    inputs = rig.inputs()
    poison = shown(locate(rig.p.store, inputs, inputs.settings.sources[1]).infos[0])
    base = labeler()

    def handle(rec: Any) -> Reply:
        if poison in pair_of(rec):
            return Reply(400, {"error": {"message": "text rejected"}})
        return base(rec)

    rig.double.default = handle
    return poison


def test_an_answer_of_an_earlier_source_proves_the_backend_for_a_later_source_with_one_rejected_pair(
    duo: Rig,
) -> None:
    rejecting_second_source(duo)
    report = run(duo)  # main answers all its pairs, then second's only pair is rejected
    first, second = report.sources["main"], report.sources["second"]
    assert not report.stopped and first.stopped is None and second.stopped is None
    assert first.n_unlabelled == 0 and second.n_pairs == 1 and second.n_unlabelled == 1
    assert second.calls_sent == 1  # the proof of the run was main's: second's pair is one concurrent call
    inputs = duo.inputs()
    calls = read_calls(duo.p.store, open_tree(duo.p.store, inputs, "second")).to_pylist()
    assert [c["status"] for c in calls] == ["provider_rejected"] and calls[0]["reasks"] == 0
    sent = duo.double.count
    assert run(duo).sources["second"].calls_sent == 0  # rejected_reasks is 0: a rerun asks nothing
    rep = run(duo, rejected_reasks=1).sources["second"]  # the profile allows one re-ask
    assert rep.n_reasked == 1 and duo.double.count == sent + 1 and rep.stopped is None
    calls = read_calls(
        duo.p.store, open_tree(duo.p.store, duo.inputs(rejected_reasks=1), "second")
    ).to_pylist()
    assert [(c["status"], c["reasks"]) for c in calls] == [("provider_rejected", 1)]
    assert (
        run(duo, rejected_reasks=1).sources["second"].calls_sent == 0
    )  # the limit is reached: nothing again


def test_a_source_run_first_whose_only_pair_is_rejected_stops_with_the_texts_named_and_commits_nothing(
    duo: Rig,
) -> None:
    rejecting_second_source(duo)
    reversed_rig = second_first(duo)
    report = run(reversed_rig)  # nothing in the run has answered yet when `second` is asked
    second, main = report.sources["second"], report.sources["main"]
    assert report.stopped and second.stopped is not None and "answered yet" in second.stopped
    assert (
        "400" in second.stopped and "x" in second.stopped and "y" in second.stopped
    )  # the held texts are named
    assert second.blocks_ran == 0 and duo.double.count == 1  # the one pair, once
    assert main.stopped is None and "not started" in main.notes[0] and main.blocks_ran == 0
    assert (
        duo.p.store.read_state(STAGE_RELATIONS, block_shard_id("second", 0, 1)) is None
    )  # nothing committed
    assert (
        run(reversed_rig).sources["second"].stopped is not None
    )  # the cautious case stays stopped on a rerun
    assert run(duo).sources["second"].stopped is None  # run after main, in the same run, it is the pair's own


def test_a_poison_first_pair_with_blocks_of_one_pair_does_not_stall_the_stage(rig: Rig) -> None:
    rig.double.default, seen = rejecting(
        labeler(), 1
    )  # the very first request is rejected, and so is its text
    rep = run(rig, pair_block=1).sources["main"]
    assert rep.stopped is None and rep.blocks_ran == rep.n_blocks
    inputs = rig.inputs(pair_block=1)
    infos = rig.infos(inputs)
    failed = [
        c
        for c in read_calls(rig.p.store, open_tree(rig.p.store, inputs, "main")).to_pylist()
        if c["status"] != "ok"
    ]
    assert failed and {(shown(infos[c["a"]]), shown(infos[c["b"]])) for c in failed} == {seen["victim"]}


def test_a_rejected_pair_is_asked_again_up_to_the_profile_limit_and_the_count_is_stored(rig: Rig) -> None:
    rig.double.default, seen = rejecting(labeler(), 3)
    run(rig)  # rejected_reasks is 0 in the rig: the failures are committed and never asked again
    inputs = rig.inputs()
    chain = open_tree(rig.p.store, inputs, "main")
    failed = {(c["a"], c["b"]) for c in read_calls(rig.p.store, chain).to_pylist() if c["status"] != "ok"}
    assert failed
    sent = rig.double.count
    assert run(rig).sources["main"].calls_sent == 0
    for spent in (1, 2):  # a limit of 2: two more asks, each pays one call per rejected pair and is stored
        before = rig.double.count
        rep = run(rig, rejected_reasks=2).sources["main"]
        assert (
            rep.stopped is None and rep.n_reasked == len(failed) and rig.double.count - before == len(failed)
        )
        calls = read_calls(
            rig.p.store, open_tree(rig.p.store, rig.inputs(rejected_reasks=2), "main")
        ).to_pylist()
        rows = {(c["a"], c["b"]): c for c in calls if (c["a"], c["b"]) in failed}
        assert {c["status"] for c in rows.values()} == {"provider_rejected"}
        assert {c["reasks"] for c in rows.values()} == {spent}
    before = rig.double.count
    rep = run(rig, rejected_reasks=2).sources["main"]  # the limit is reached: nothing is paid twice
    assert rig.double.count == before and rep.n_reasked == 0 and sent < before
    rep = run(rig, rejected_reasks=3).sources["main"]  # a higher limit asks once more
    assert rig.double.count - before == len(failed) and rep.n_reasked == len(failed)
    assert {
        c["reasks"]
        for c in read_calls(rig.p.store, open_tree(rig.p.store, rig.inputs(), "main")).to_pylist()
        if c["status"] != "ok"
    } == {3}
    assert seen["victim"] is not None


def test_a_rejected_pair_the_backend_accepts_on_a_rerun_is_labelled_with_the_count_kept(rig: Rig) -> None:
    rig.double.default, _ = rejecting(labeler(), 3)
    run(rig, rejected_reasks=1)
    chain = open_tree(rig.p.store, rig.inputs(rejected_reasks=1), "main")
    failed = {(c["a"], c["b"]) for c in read_calls(rig.p.store, chain).to_pylist() if c["status"] != "ok"}
    assert failed
    rig.double.default = labeler()  # the provider accepts the text now, behind the same URL
    rep = run(rig, rejected_reasks=1).sources["main"]
    assert rep.stopped is None and rep.n_reasked == len(failed) and rep.blocks_reasked >= 1
    chain = open_tree(rig.p.store, rig.inputs(rejected_reasks=1), "main")
    calls = read_calls(rig.p.store, chain).to_pylist()
    assert {c["status"] for c in calls} == {"ok"} and read_relations(rig.p.store, chain).num_rows == len(
        calls
    )
    assert {c["reasks"] for c in calls if (c["a"], c["b"]) in failed} == {1}
    assert {c["reasks"] for c in calls if (c["a"], c["b"]) not in failed} == {0}
    before = rig.double.count
    assert run(rig, rejected_reasks=1).sources["main"].calls_sent == 0 and rig.double.count == before


def test_the_rerun_of_a_rejected_pair_is_a_counted_call(rig: Rig) -> None:
    rig.double.default, _ = rejecting(labeler(), 3)
    first = run(rig)
    spent = first.sources["main"].calls_sent
    rep = run(rig, rejected_reasks=1, budget=spent).sources[
        "main"
    ]  # the budget is spent: the re-ask is refused
    assert rep.stopped is not None and "BudgetExhausted" in rep.stopped


def test_a_rerun_against_another_endpoint_asks_only_the_pairs_the_first_endpoint_rejected(
    rig: Rig, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    rig.double.default, seen = rejecting(labeler(), 3)
    first = run(rig).sources["main"]
    inputs = rig.inputs()
    chain = open_tree(rig.p.store, inputs, "main")
    failed = [c for c in read_calls(rig.p.store, chain).to_pylist() if c["status"] != "ok"]
    assert failed and first.n_unlabelled == len(failed) and first.blocks_reasked == 0
    old_ids = {c["backend_id"] for c in read_calls(rig.p.store, chain).to_pylist()}
    assert len(old_ids) == 1
    same = rig.double.count
    run(rig)  # the same endpoint: nothing to ask again
    assert rig.double.count == same
    other = make_rig(rig.p, make_double(labeler()), tmp_path_factory.mktemp("v2"))  # another base URL
    again = run(other).sources["main"]
    assert again.stopped is None and again.blocks_ran == 0 and again.blocks_reasked >= 1
    assert again.n_reasked == len(failed) and other.double.count == len(failed)  # only the rejected pairs
    chain = open_tree(other.p.store, other.inputs(), "main")
    calls = read_calls(other.p.store, chain).to_pylist()
    assert {c["status"] for c in calls} == {"ok"} and read_relations(other.p.store, chain).num_rows == len(
        calls
    )
    new_ids = {c["backend_id"] for c in calls if (c["a"], c["b"]) in {(f["a"], f["b"]) for f in failed}}
    assert len(new_ids) == 1 and not (
        new_ids & old_ids
    )  # the re-asked rows carry the new identity, the rest the old
    assert {c["backend_id"] for c in calls} == old_ids | new_ids
    done = other.double.count
    third = run(other).sources["main"]
    assert other.double.count == done and third.blocks_reasked == 0  # nothing is left to ask


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_on_the_last_request_of_a_block_does_not_commit_the_block(
    rig: Rig, status: int
) -> None:
    base = labeler()
    seen = {"n": 0}
    lock = threading.Lock()

    def handle(rec: Any) -> Reply:
        with lock:
            seen["n"] += 1
            last = (
                seen["n"] == 5
            )  # the fifth and last request of block 1: every other one is already answered
        return Reply(status, {"error": {"message": "refused"}}) if last else base(rec)

    rig.double.default = handle
    rep = run(rig).sources["main"]
    assert rep.stopped is not None and f"{status}" in rep.stopped
    assert (
        rep.blocks_ran == 0
    )  # the key is refused for the whole backend, not for that pair: nothing is committed


@pytest.mark.parametrize("status", [401, 402, 403])
def test_a_status_that_refuses_the_whole_backend_still_stops_the_stage(rig: Rig, status: int) -> None:
    rig.double.default = lambda rec: Reply(status, {"error": {"message": "refused"}})
    report = run(rig)
    rep = report.sources["main"]
    assert report.stopped and rep.stopped is not None and f"{status}" in rep.stopped
    assert rep.blocks_ran == 0 and rig.double.count == 1  # the probe only: nothing else was sent


def test_a_provider_stop_leaves_the_block_uncommitted_and_the_rerun_resumes(rig: Rig) -> None:
    ok = labeler()
    state = {"n": 0}

    def handle(rec: Any) -> Reply:
        state["n"] += 1
        if state["n"] >= 6:  # the second block meets a rate-limiting provider (429, retried, spent)
            return Reply(429, {"error": {"message": "slow down"}})
        return ok(rec)

    rig.double.default = handle
    first = run(rig).sources["main"]
    assert first.stopped is not None and "QuotaExhausted" in first.stopped
    assert first.blocks_ran == 1  # block 1 committed, block 2 not
    assert not first.review_batches
    with pytest.raises(ConceptsStale):  # the chain is incomplete: the reader refuses
        open_tree(rig.p.store, rig.inputs(), "main")
    state["n"] = 0
    rig.double.default = ok
    before = rig.double.count
    second = run(rig).sources["main"]
    assert second.stopped is None
    assert second.blocks_done_before == 1 and second.blocks_ran == second.n_blocks - 1
    assert rig.double.count - before == second.n_pairs - 5  # block 1 is not asked again
    assert len(read_pairs(rig.p.store, open_tree(rig.p.store, rig.inputs(), "main"))) == second.n_pairs


def test_a_spent_call_budget_stops_the_stage_cleanly_and_resumes_after_it_is_raised(rig: Rig) -> None:
    first = run(rig, budget=7).sources[
        "main"
    ]  # the probe and block 1 (5 calls) and one more request of block 2
    assert first.stopped is not None and "BudgetExhausted" in first.stopped
    assert first.blocks_ran == 1
    sent = rig.double.count
    assert sent <= 7  # no request is sent past the budget
    second = run(rig, budget=200).sources["main"]
    assert second.stopped is None and second.blocks_done_before == 1
    # the ledger gives no refund: the paid calls of the open block are paid again
    assert rig.double.count == sent + (second.n_pairs - 5)


def test_the_requests_of_a_block_run_concurrently(rig: Rig) -> None:
    rig.double.default = labeler(delay_s=0.15)
    run(rig)
    assert rig.double.max_in_flight >= 2


def test_what_changes_an_answer_redoes_the_labels_and_a_resource_bound_redoes_nothing(rig: Rig) -> None:
    first = run(rig).sources["main"]
    sent = rig.double.count

    def again(**tree: Any) -> Any:
        before = rig.double.count
        rep = run(rig, **tree).sources["main"]
        return rep, rig.double.count - before

    rep, n = again(**{"search.block_rows": 5, "review_batch_pairs": 2, "agent_review": False})
    assert (
        n == 0 and rep.pairs_done_before and rep.blocks_done_before == first.n_blocks
    )  # resource bounds, no hash input
    rep, n = again(**{"search.exact_below_concepts": 5000})
    assert not rep.pairs_done_before and n == rep.n_pairs  # the cutoff is part of the route identity
    rep, n = again(neighbors=2)  # another neighbour set: new pairs and new blocks
    assert not rep.pairs_done_before and n == rep.n_pairs and rep.n_pairs < first.n_pairs
    rep, n = again(
        neighbors=2, pair_block=4
    )  # another cut of the same pairs: new shards, every block asked again
    assert rep.pairs_done_before and rep.blocks_done_before == 0 and n == rep.n_pairs and sent > 0


def test_a_changed_role_value_redoes_every_label_but_not_the_pairs(rig: Rig) -> None:
    first = run(rig).sources["main"]
    sent = rig.double.count

    def hotter(data: dict[str, Any]) -> None:
        data["vlm"]["roles"]["relation_labeler"]["sampling"]["temperature"] = 0.9

    inputs = rig.inputs(vlm_tweak=hotter)
    with rig.client(inputs) as client:
        rep = run_concept_tree(rig.p.store, inputs, client, run_id="r2").sources["main"]
    assert rep.pairs_done_before and rep.blocks_done_before == 0
    assert rig.double.count - sent == first.n_pairs
    assert all(r.json["temperature"] == 0.9 for r in rig.double.received[sent:])
    # The recompute is said once, with its reason, not silent.
    assert any("stage_hash_mismatch" in n and "no longer match" in n for n in rep.notes)
    assert not any("no longer match" in n for n in first.notes)


def test_another_engine_is_another_stage_hash_and_the_exact_probe_of_all_lists_agrees(rig: Rig) -> None:
    pytest.importorskip("faiss")
    exact = run(rig).sources["main"]
    chain = open_tree(rig.p.store, rig.inputs(), "main")
    want = read_pairs(rig.p.store, chain).select(["a", "b"]).to_pylist()
    knobs: dict[str, Any] = {"search.exact_below_concepts": 0, "search.index.nprobe": 2}
    approx = run(rig, **knobs).sources["main"]
    assert (
        approx.engine.startswith("faiss:IVF2,Flat")
        and ":route=bounded:" in exact.engine
        and not approx.pairs_done_before
    )
    chain = open_tree(rig.p.store, rig.inputs(**knobs), "main")
    assert (
        read_pairs(rig.p.store, chain).select(["a", "b"]).to_pylist() == want
    )  # all lists probed: nothing missed


def test_the_input_digest_follows_the_concept_text_and_not_the_image_counts() -> None:
    from curation.concepts.tree.plan import ConceptInfo, inputs_digest

    base = [ConceptInfo(0, "a", ("x", "y"), "d"), ConceptInfo(1, "b", ("z",), None)]
    moved = [ConceptInfo(0, "renamed", ("x", "y"), "d"), ConceptInfo(1, "b2", ("z",), None)]
    assert inputs_digest(base) == inputs_digest(moved)  # the folder is not in the prompt
    for changed in (
        [ConceptInfo(0, "a", ("x", "Y"), "d"), base[1]],  # a keyword, case included
        [ConceptInfo(0, "a", ("x", "y"), "d2"), base[1]],
        [base[0], ConceptInfo(1, "b", ("z",), "now a description")],
        [base[1], base[0]],
    ):
        assert inputs_digest(changed) != inputs_digest(base)


def test_a_free_style_source_has_no_concepts_and_is_not_in_the_report(
    proj: Project, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    rig = make_rig(proj, make_double(labeler()), tmp_path_factory.mktemp("v"))
    inputs = rig.inputs()
    values = s3_values(proj.root)
    values["input"]["sources"][0]["mode"] = "free_style"
    free = TreeInputs(
        ConceptsSettings.from_values(values),
        inputs.tree,
        inputs.vlm,
        inputs.role,
        inputs.backend,
        inputs.schema_hash,
    )
    with rig.client(free) as client:
        report = run_concept_tree(proj.store, free, client, run_id="r")
    assert report.sources == {} and rig.double.count == 0


def test_a_missing_s3_result_is_refused_before_any_request(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    p = build_project(root)  # S3 not run
    rig = make_rig(p, make_double(labeler()), tmp_path_factory.mktemp("v"))
    with pytest.raises(ConceptsInputError, match="run the concepts stage first"):
        run(rig)
    assert rig.double.count == 0


def _needed(rig: Rig) -> tuple[int, str]:
    """The characters the longest tree key needs under this storage root, temporary suffix included, and that key."""
    from curation import fspath
    from curation.storage.posix import TEMP_SUFFIX_CHARS

    longest = max(tree_keys(rig.p.store, ["main"], "run-tree"), key=len)
    path = fspath.resolve(rig.p.store.backend.root.joinpath(*longest.split("/")))  # type: ignore[attr-defined]
    return len(str(path)) + TEMP_SUFFIX_CHARS, longest


def test_a_storage_root_too_long_for_the_tree_keys_is_refused_before_any_request(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.storage import keys

    monkeypatch.setattr(
        keys, "os", SimpleNamespace(name="nt")
    )  # the Windows rule applies on every platform here
    need, longest = _needed(rig)
    monkeypatch.setattr(keys, "WINDOWS_MAX_PATH_CHARS", need)  # exactly the longest key fits
    assert check_paths(rig.p.store, ["main"], "run-tree") == len(longest)
    monkeypatch.setattr(keys, "WINDOWS_MAX_PATH_CHARS", need - 1)  # one character short
    with pytest.raises(ConceptsConfigError, match="too long for the concept tree"):
        run(rig)
    assert rig.double.count == 0  # nothing was paid for a block that could not be written


def test_the_longest_tree_key_is_short_enough_for_a_normal_windows_workspace(rig: Rig) -> None:
    # `shards/<32>/<stage>/<32>/<file>`: with the names of this version the longest key is 108 characters, so a storage
    # root of about 100 characters still fits with the temporary suffix (round 1 of the review measured 132 before)
    assert max(len(k) for k in tree_keys(rig.p.store, ["main"], "run-tree")) <= 112
