"""T-VLMKINDS step 3: the calibration probes of S7 (decision 260): extra keyword requests of a calibration collection, drawn by a
seeded hash of the cluster. Off (both fractions 0) the queue and the stage hash do not know them; on, the routed queue stays
an exact prefix. Synthetic routing rows; no backend."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from s7s_helpers import CONCEPTS, SRC, s7s_calibration_doc, s7s_row, s7s_settings, s7s_tables

from curation.decision.inputs import rebuild_queue
from curation.vlm.stage import QueueItem, build_queue, stage_hash
from curation.vlm.stage_calibration import parse_calibration

if TYPE_CHECKING:
    from curation.storage import Storage
    from doubles import Double

P = "vlm.stage.calibration_probes."
SEEDED: dict[str, Any] = {P + "other_keyword_source": "seeded_concept"}


def n_keywords(source: str, ordinal: int) -> int:
    return len(CONCEPTS[ordinal][1])


def rows(n: int, **kw):  # type: ignore[no-untyped-def]
    return [
        s7s_row(f"c{i:03d}", "uncertain", 0.9 - 0.001 * i, candidates=[(1, 0.8), (2, 0.4)], **kw)
        for i in range(n)
    ]


def probes_of(items: list[QueueItem], routed: int) -> list[QueueItem]:
    return items[routed:]


def on(root: Path, other: float = 1.0, own: float = 0.0, **extra):  # type: ignore[no-untyped-def]
    over = {P + "other_keyword_fraction": other, P + "own_keyword_fraction": own, **extra}
    return s7s_settings(root, **over)


def test_s7s_probes_off_leave_the_queue_and_the_stage_hash_as_they_were(root: Path) -> None:
    base = s7s_settings(root)
    assert not base.probes.enabled
    t = s7s_tables(rows(12))
    plain = build_queue(base, t)  # no keyword counter needed while off
    assert plain == build_queue(
        s7s_settings(root, **{P + "seed": 99, P + "other_keyword_source": "seeded_concept"}), t
    )
    cal = parse_calibration(s7s_calibration_doc(base))
    off_other = s7s_settings(root, **{P + "seed": 99, P + "other_keyword_source": "seeded_concept"})
    assert stage_hash(base, cal) == stage_hash(
        off_other, cal
    )  # off: seed and source mean nothing, so they are not hashed
    assert all(
        i.kind != "keyword" for i in plain
    )  # the routed queue of uncertain clusters holds no keyword request


def test_s7s_probes_on_change_the_stage_hash_by_each_probe_value(root: Path) -> None:
    cal = parse_calibration(s7s_calibration_doc(s7s_settings(root)))
    hashes = {
        stage_hash(s7s_settings(root), cal),
        stage_hash(on(root), cal),
        stage_hash(on(root, other=0.5), cal),
        stage_hash(on(root, own=0.5), cal),
        stage_hash(on(root, **{P + "seed": 1}), cal),
        stage_hash(on(root, **SEEDED), cal),
    }
    assert len(hashes) == 6


def test_s7s_probes_need_the_keyword_counter(root: Path) -> None:
    with pytest.raises(ValueError, match="keywords_of"):
        build_queue(on(root), s7s_tables(rows(2)))


def test_s7s_the_routed_queue_is_an_exact_prefix_and_probes_follow_in_cluster_order(root: Path) -> None:
    t = s7s_tables(rows(10))
    routed = build_queue(s7s_settings(root), t)
    full = build_queue(on(root, own=1.0), t, n_keywords)
    assert full[: len(routed)] == routed
    extra = probes_of(full, len(routed))
    assert extra and all(i.kind == "keyword" and i.role == "keyword_scorer" for i in extra)
    seen = list(dict.fromkeys(i.cluster_id for i in extra))
    assert seen == sorted(
        seen
    )  # the clusters follow the routed order (priority falls with the id in these rows)
    # the S8 rebuild knows no probes: it gives the routed queue, whatever the collection profile says
    s = on(root, own=1.0)
    r = s.vlm.roles
    assert (
        rebuild_queue(
            s.max_calls_per_cluster,
            r["scorer"].prompt_id,
            r["keyword_scorer"].prompt_id,
            s.keyword_auto_accept,
            t,
        )
        == routed
    )


def test_s7s_the_other_concept_probe_asks_the_top_candidate_and_never_the_own_concept(root: Path) -> None:
    t = s7s_tables(rows(6))
    extra = probes_of(build_queue(on(root), t, n_keywords), len(build_queue(s7s_settings(root), t)))
    assert len(extra) == 6  # fraction 1: one per cluster
    for i in extra:
        assert (i.concept_source_id, i.concept_ordinal) == (
            SRC,
            1,
        )  # the first candidate; the own concept is 0
        assert i.keyword_index is not None and 0 <= i.keyword_index < n_keywords(SRC, 1)


def test_s7s_the_own_concept_is_never_the_other_concept_even_when_it_is_the_top_candidate(root: Path) -> None:
    r = [s7s_row("a", "uncertain", 0.9, ordinal=0, candidates=[(0, 0.9), (2, 0.5)])]
    extra = probes_of(build_queue(on(root), s7s_tables(r), n_keywords), 3)
    assert [(i.concept_ordinal, i.kind) for i in extra] == [(2, "keyword")]


def test_s7s_without_a_candidate_the_other_concept_is_a_seeded_draw_among_the_sources_concepts(
    root: Path,
) -> None:
    r = [
        s7s_row("a", "uncertain", 0.9, ordinal=0, candidates=[]),
        s7s_row("b", "uncertain", 0.8, ordinal=1, candidates=[(2, 0.5), (3, 0.4)]),
    ]
    t = s7s_tables(r)
    extra = probes_of(
        build_queue(on(root), t, n_keywords), 2 + 2
    )  # a: own; b: own + 2 candidates (cut at 3 calls)
    by = {i.cluster_id: i for i in extra}
    assert (
        by["a"].concept_ordinal in {1, 2, 3} and by["a"].concept_ordinal != 0
    )  # a pool the routing itself mentions
    assert by["b"].concept_ordinal == 2  # b has a candidate: the top one
    # `seeded_concept` ignores the candidates altogether
    seeded = build_queue(on(root, **SEEDED), t, n_keywords)
    sb = {
        i.cluster_id: i for i in probes_of(seeded, 4) if i.kind == "keyword" and i.keyword_index is not None
    }
    assert sb["b"].concept_ordinal != 1 and sb["b"].concept_ordinal in {0, 2, 3}


def test_s7s_an_own_keyword_probe_asks_a_keyword_of_the_own_concept_and_never_repeats_a_routed_request(
    root: Path,
) -> None:
    # concept 3 has two keywords; every keyword is routed in the partial band (switch off), so the probe is a repeat: skipped
    r = [
        s7s_row("a", "partial", 0.9, ordinal=3, keyword_p=[(0, 0.2, False), (1, 0.3, False)]),
        s7s_row("b", "uncertain", 0.8, ordinal=3),
    ]
    t = s7s_tables(r)
    base = {"router.keyword_auto_accept": False, "vlm.max_calls_per_cluster": 9}
    routed = build_queue(s7s_settings(root, **base), t)
    full = build_queue(on(root, other=0.0, own=1.0, **base), t, n_keywords)
    extra = probes_of(full, len(routed))
    assert [(i.cluster_id, i.concept_ordinal) for i in extra] == [
        ("b", 3)
    ]  # only b: a's keywords are already routed
    assert extra[0].keyword_index in (0, 1)
    assert len({i.call_id for i in full}) == len(full)


def test_s7s_probes_are_pure_seeded_and_order_independent(root: Path) -> None:
    r = rows(40)
    s = on(root, other=0.5, own=0.5)
    a = build_queue(s, s7s_tables(r), n_keywords)
    b = build_queue(s, s7s_tables(list(reversed(r))), n_keywords)
    assert a == b
    other_seed = build_queue(on(root, other=0.5, own=0.5, **{P + "seed": 5}), s7s_tables(r), n_keywords)
    assert (
        other_seed != a
        and other_seed[: len(build_queue(s7s_settings(root), s7s_tables(r)))]
        == a[: len(build_queue(s7s_settings(root), s7s_tables(r)))]
    )


@pytest.mark.parametrize("fraction", [0.1, 0.5, 0.9])
def test_s7s_a_fraction_is_the_share_of_clusters_asked(root: Path, fraction: float) -> None:
    n = 400
    t = s7s_tables(rows(n))
    routed = len(build_queue(s7s_settings(root), t))
    got = len(probes_of(build_queue(on(root, other=fraction), t, n_keywords), routed))
    assert abs(got / n - fraction) < 0.08  # a seeded hash is uniform enough; the bound is not a model number


def test_s7s_the_stage_asks_the_probes_with_their_own_concepts_keyword_prompt_and_never_repeats_a_routed_answer(
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
) -> None:
    from s7s_helpers import OK, S7Inputs, by_id, calls, prompts_of, settings_for

    from curation.vlm.stage import run_adjudication

    d = make_double(OK)
    rows_ = [s7s_row("c00", "uncertain", 0.9, ordinal=0, candidates=[(3, 0.5)])]
    off = settings_for(root, posix_store, d)
    run_adjudication(posix_store, off, S7Inputs(rows_))
    assert d.count == 2  # own + the candidate, as before the probes existed
    sent = d.count
    probes = {P + "other_keyword_fraction": 1.0, P + "own_keyword_fraction": 1.0}
    s = settings_for(root, posix_store, d, over=probes)
    summary = run_adjudication(posix_store, s, S7Inputs(rows_))
    assert (
        summary.n_queued == 4 and d.count == sent + 2
    )  # the two routed answers are read from the store, never re-asked
    got = by_id(calls(posix_store))
    assert set(got) >= {"c00/own" + "None", "c00/candidate" + "None"}
    keyword_rows = [r for r in calls(posix_store) if r["request_kind"] == "keyword"]
    assert sorted((r["concept_ordinal"], r["prompt_id"]) for r in keyword_rows) == [
        (0, "keyword_visibility_abcd_v0"),  # the own concept's keyword (a gold-present positive)
        (
            3,
            "keyword_visibility_abcd_v0",
        ),  # a keyword of the top candidate's concept (a construction negative)
    ]
    texts = prompts_of(d.received[sent:])
    assert any('Question about one part of this concept: "cat".' in t for t in texts)
    assert any('Concept: "red | blue". Two colours.' in t and "Question about one part" in t for t in texts)
    assert all(r["status"] == "ok" and r["raw_p_present"] is not None for r in keyword_rows)


_ROOT: list[Path] = []


@pytest.fixture(autouse=True, scope="module")
def _property_root(tmp_path_factory: pytest.TempPathFactory) -> None:
    from vlm_helpers import new_root

    _ROOT[:] = [new_root(tmp_path_factory.mktemp("p"))]


@settings(max_examples=40, deadline=None)
@given(
    other=st.floats(0, 1),
    own=st.floats(0, 1),
    seed=st.integers(0, 2**31),
    source=st.sampled_from(["top_candidate", "seeded_concept"]),
    n=st.integers(1, 25),
)
def test_s7s_property_probes_never_disturb_the_routed_queue_and_never_ask_a_keyword_that_is_not_there(
    other: float, own: float, seed: int, source: str, n: int
) -> None:
    t = s7s_tables(rows(n))
    base = s7s_settings(_ROOT[0])
    s = s7s_settings(
        _ROOT[0],
        **{
            P + "other_keyword_fraction": other,
            P + "own_keyword_fraction": own,
            P + "seed": seed,
            P + "other_keyword_source": source,
        },
    )
    routed = build_queue(base, t)
    full = build_queue(s, t, n_keywords)
    assert full[: len(routed)] == routed
    assert len({i.call_id for i in full}) == len(full)
    for i in probes_of(full, len(routed)):
        assert (
            i.kind == "keyword"
            and i.keyword_index is not None
            and i.keyword_index < n_keywords(i.concept_source_id, i.concept_ordinal)
        )
        assert (i.concept_source_id, i.concept_ordinal) != (SRC, 0) or i.keyword_index < n_keywords(SRC, 0)
