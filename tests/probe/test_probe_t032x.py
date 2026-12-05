"""T-032X (decision 473): hard negatives from the nearest other concepts (arm a) and the probe-doubt S7 order (arm c).
Every new key gets a non-default override test, a refusal test and a required test; the inert values keep every probe
hash byte for byte. Values are test values (never fitted ones)."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from probe_values import decision_probe_values, probe_values, router_probe_values

from curation.concepts.tree.settings import SearchSettings
from curation.probe.errors import ProbeConfigError
from curation.probe.folds import hard_negatives, negatives, permutation
from curation.probe.settings import DecisionProbe, ProbeSettings, RouterProbe, calibrator_required
from curation.probe.stage import build_plan, nearest_concepts
from curation.profile.config import hashed_values

SEARCH = {
    "method": "faiss",
    "exact_below_concepts": 50,
    "block_rows": 4,
    "index": {"factory": "IVF2,Flat", "nprobe": 1, "train_rows": 10},
}


def _values(
    *, hard: dict[str, Any] | None = None, priority: str = "p_own", enabled: bool = True
) -> dict[str, Any]:
    stage = probe_values(enabled=enabled)
    if hard is not None:
        stage["hard_negatives"] = hard
    router = router_probe_values()
    router["priority"] = priority
    return {
        "concepts": {"probe": stage, "tree": {"search": copy.deepcopy(SEARCH)}},
        "router": {"probe": router},
        "decision": {"probe": decision_probe_values()},
    }


# ---- settings --------------------------------------------------------------------------------------------------------
def test_hard_negatives_override_and_inert_default() -> None:
    off = ProbeSettings.from_values(_values())
    assert (off.hard_count, off.hard_search) == (0, None)
    on = ProbeSettings.from_values(_values(hard={"count": 7, "neighbors": 3}))
    assert (on.hard_count, on.hard_neighbors) == (7, 3)
    assert on.hard_search == SearchSettings("faiss", 50, 4, "IVF2,Flat", 1, 10)
    # count 0 hashes as before the key existed; any count > 0 moves the stage view, and so does the search it uses
    assert "hard_negatives" not in off.view()
    assert on.stage_view()["hard_negatives"]["search"]["route"] == "faiss_index_v1"
    v = _values(hard={"count": 7, "neighbors": 3})
    v["concepts"]["tree"]["search"]["exact_below_concepts"] = 9
    assert ProbeSettings.from_values(v).view() == on.view()


@pytest.mark.parametrize(
    ("key", "bad"),
    [("count", -1), ("count", 1.5), ("count", True), ("count", "3"), ("neighbors", 0), ("neighbors", None)],
)
def test_hard_negatives_refuse_a_bad_value(key: str, bad: Any) -> None:
    hard: dict[str, Any] = {"count": 2, "neighbors": 2}
    hard[key] = bad
    with pytest.raises(ProbeConfigError, match=f"concepts.probe.hard_negatives.{key}"):
        ProbeSettings.from_values(_values(hard=hard))


@pytest.mark.parametrize("key", ["count", "neighbors"])
def test_hard_negatives_keys_are_required(key: str) -> None:
    hard = {"count": 2, "neighbors": 2}
    del hard[key]
    with pytest.raises(ProbeConfigError, match=f"hard_negatives.{key} is missing"):
        ProbeSettings.from_values(_values(hard=hard))
    v = _values()
    del v["concepts"]["probe"]["hard_negatives"]
    with pytest.raises(ProbeConfigError, match="hard_negatives must be a mapping"):
        ProbeSettings.from_values(v)


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        (("exact_below_concepts",), -1),
        (("block_rows",), 0),
        (("method",), "annoy"),
        (("index", "factory"), ""),
        (("index", "nprobe"), 0),
        (("index", "train_rows"), 0),
    ],
)
def test_the_reused_tree_search_is_validated_only_when_hard_negatives_are_on(
    path: tuple[str, ...], bad: Any
) -> None:
    v = _values(hard={"count": 2, "neighbors": 2})
    node = v["concepts"]["tree"]["search"]
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = bad
    with pytest.raises(ProbeConfigError, match="concepts.tree.search"):
        ProbeSettings.from_values(v)
    v["concepts"]["probe"]["hard_negatives"]["count"] = 0
    assert ProbeSettings.from_values(v).hard_search is None  # off: the tree block is not this stage's input


def test_priority_override_refusal_and_calibrator_rule() -> None:
    today = RouterProbe.from_values(_values())
    doubt = RouterProbe.from_values(_values(priority="probe_doubt"))
    assert today is not None and doubt is not None
    assert (today.orders_by_probe, doubt.orders_by_probe) == (False, True)
    assert "priority" not in today.view() and doubt.view()["priority"] == "probe_doubt"
    # every cut is a sentinel: only the ordering needs the calibrator
    assert not calibrator_required(today, DecisionProbe.from_values(_values()))
    assert calibrator_required(doubt, DecisionProbe.from_values(_values()))
    for bad in ("probe", "", None, 1):
        with pytest.raises(ProbeConfigError, match="router.probe.priority"):
            RouterProbe.from_values(_values(priority=bad))  # type: ignore[arg-type]
    v = _values()
    del v["router"]["probe"]["priority"]
    with pytest.raises(ProbeConfigError, match="router.probe.priority is missing"):
        RouterProbe.from_values(v)


def test_inert_options_leave_every_hash_and_active_ones_enter() -> None:
    def hv(**kw: Any) -> Any:
        return hashed_values(_values(**kw))

    base = hv()
    assert "hard_negatives" not in base["concepts"]["probe"]
    # sentinels plus today's order: the whole use block leaves, as in T-032
    assert "probe" not in base["router"]
    assert hv(hard={"count": 0, "neighbors": 9}) == base  # neighbors means nothing while count is 0
    assert hv(hard={"count": 3, "neighbors": 2})["concepts"]["probe"]["hard_negatives"]["count"] == 3
    assert hv(priority="probe_doubt")["router"]["probe"]["priority"] == "probe_doubt"
    off = hashed_values(_values(enabled=False, hard={"count": 3, "neighbors": 2}, priority="probe_doubt"))
    # probe off: every probe key leaves
    assert "probe" not in off["concepts"] and "probe" not in off["router"]


# ---- arm a: the draw, the plan, the search ---------------------------------------------------------------------------
@given(
    pool=st.lists(st.text("abcdefgh", min_size=1, max_size=3), unique=True, max_size=30),
    excluded=st.sets(st.text("abcdefgh", min_size=1, max_size=3), max_size=10),
    count=st.integers(0, 12),
    seed=st.integers(0, 3),
)
def test_hard_negatives_property(pool: list[str], excluded: set[str], count: int, seed: int) -> None:
    group_of = {c: c[0] for c in pool}  # a test grouping: the first letter is the near-duplicate cluster
    groups = {group_of.get(c, c) for c in excluded}
    order = permutation(pool, seed)
    out = hard_negatives("k", order, excluded, groups, group_of, seed, count)
    assert len(out) == len(set(out)) <= count
    assert set(out) <= set(pool)
    assert not set(out) & excluded and not {group_of[c] for c in out} & groups
    allowed = [c for c in order if c not in excluded and group_of[c] not in groups]
    assert len(out) == min(count, len(allowed))
    assert out == hard_negatives("k", order, excluded, groups, group_of, seed, count)  # deterministic
    if len(allowed) > 1 and count == 1:  # the salt: never the random walk's start key
        assert hard_negatives("k", order, excluded, groups, group_of, seed, 1) == negatives(
            "hard:k", order, excluded, groups, group_of, seed, 1
        )


def _plan_settings(count: int) -> ProbeSettings:
    v = _values(hard={"count": count, "neighbors": 1})
    v["concepts"]["probe"]["negatives_per_concept"] = 1
    return ProbeSettings.from_values(v)


def test_plan_draws_hard_negatives_only_from_the_nearest_concepts() -> None:
    members = {0: {f"a{i}" for i in range(4)}, 1: {f"b{i}" for i in range(6)}, 2: {f"c{i}" for i in range(6)}}
    folders = [("A", 0), ("B", 1), ("C", 2)]
    cluster_of: dict[str, str] = {}
    near = {0: [1], 1: [0], 2: [1]}
    on = _plan_settings(3)

    def negs(t: Any, o: int) -> list[str]:
        cols = (t[k].to_pylist() for k in ("concept_ordinal", "content_id", "positive"))
        return [c for oo, c, p in zip(*cols, strict=True) if oo == o and not p]

    t = build_plan(members, folders, cluster_of, on, "h", near)
    off = build_plan(members, folders, cluster_of, _plan_settings(0), "h")
    for o in (0, 1, 2):
        mine, before = negs(t, o), negs(off, o)
        assert len(mine) == len(set(mine)) == len(before) + 3  # one random plus three hard
        assert set(before) <= set(mine) and not set(mine) & members[o]
        hard = set(mine) - set(before)
        assert {c[0] for c in hard} == {"abc"[near[o][0]]}  # only the members of the nearest concept
    with pytest.raises(ValueError, match="needs the nearest concepts"):
        build_plan(members, folders, cluster_of, on, "h", None)


def test_nearest_concepts_index_matches_exact_and_ignores_old_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(0)
    centres = rng.normal(size=(6, 16))
    cents = {o * 10: (v / np.linalg.norm(v)) for o, v in enumerate(centres)}
    import curation.concepts.tree.neighbors as nb

    _, exact_ids = nb.exact_neighbors(np.stack(list(cents.values())).astype(np.float32), 2, 4)
    ordinals = sorted(cents)
    exact = {o: [ordinals[j] for j in row] for o, row in zip(ordinals, exact_ids.tolist(), strict=True)}
    faiss = nearest_concepts(cents, _with_cut(cents, 6))  # 6 concepts reach a cut of 6: the FAISS engine
    assert set(faiss) == set(exact)
    assert all(set(v) <= set(ordinals) - {o} for o, v in faiss.items())
    assert all(len(v) == 2 and o not in v for o, v in exact.items())

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("the approximate engine below the cut")

    monkeypatch.setattr(nb, "approximate_neighbors", boom)
    with pytest.raises(AssertionError):
        nearest_concepts(cents, _with_cut(cents, 7))  # the indexed route also applies below the old cut
    assert nearest_concepts({3: cents[0]}, _with_cut(cents, 7)) == {3: []}


def test_nearest_concepts_use_faiss_exactly_at_the_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-032 Part 3 (mutant M7): 6 concepts at `exact_below_concepts` 6 take the approximate engine, never the exact
    one, and its row indices map back to the concept ordinals."""
    import curation.concepts.tree.neighbors as nb

    rng = np.random.default_rng(1)
    centres = rng.normal(size=(6, 16))
    cents = {o * 10: (v / np.linalg.norm(v)) for o, v in enumerate(centres)}
    calls: list[tuple[int, int]] = []

    def exact(*a: Any, **k: Any) -> Any:
        raise AssertionError("the exact engine at the cut")

    def approx(vectors: Any, k: int, search: Any) -> Any:  # labelled double: deterministic neighbours
        calls.append((len(vectors), k))
        ids = np.array([[(i + 1) % 6, (i + 2) % 6] for i in range(6)], dtype=np.int64)
        return np.zeros(ids.shape, dtype=np.float32), ids

    monkeypatch.setattr(nb, "exact_neighbors", exact)
    monkeypatch.setattr(nb, "approximate_neighbors", approx)
    got = nearest_concepts(cents, _with_cut(cents, 6))
    assert calls == [(6, 2)]
    assert got == {o * 10: [((o + 1) % 6) * 10, ((o + 2) % 6) * 10] for o in range(6)}


def test_small_population_flat_index_and_untrainable_index() -> None:
    from curation.concepts.errors import ConceptsConfigError

    cents = {0: np.array([1.0, 0.0]), 1: np.array([0.0, 1.0])}
    values = _values(hard={"count": 1, "neighbors": 1})
    index = values["concepts"]["tree"]["search"]["index"]
    index.update(factory="Flat", nprobe=1, train_rows=2)
    with pytest.raises(ConceptsConfigError, match=r"concepts.tree.search.index.factory"):
        nearest_concepts(cents, ProbeSettings.from_values(values))
    index["nprobe"] = 2
    with pytest.raises(ConceptsConfigError, match=r"concepts.tree.search.index.factory"):
        nearest_concepts(cents, ProbeSettings.from_values(values))
    index["nprobe"] = 1
    index["factory"] = "IVF4,Flat"
    with pytest.raises(ConceptsConfigError, match=r"concepts.tree.search.index.factory.*train_rows"):
        nearest_concepts(cents, ProbeSettings.from_values(values))


def _with_cut(cents: dict[int, Any], cut: int) -> ProbeSettings:
    v = _values(hard={"count": 1, "neighbors": 2})
    v["concepts"]["tree"]["search"]["exact_below_concepts"] = cut
    return ProbeSettings.from_values(v)


# ---- arm c: the queue priority ---------------------------------------------------------------------------------------
def test_queue_priority_orders_by_probe_doubt_only_when_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from curation.router import run as rr

    calls: list[Any] = []

    def today(s: Any, p_own: float | None) -> float:  # labelled double of `bands.priority`
        calls.append((s, p_own))
        return 0.25

    monkeypatch.setattr(rr, "priority", today)

    def settings(probe: Any) -> Any:
        return SimpleNamespace(probe=probe, branch=lambda own_ref: ("branch", own_ref))

    doubt = settings(RouterProbe.from_values(_values(priority="probe_doubt")))
    keep = settings(RouterProbe.from_values(_values()))
    off = settings(None)
    assert rr.queue_priority(doubt, False, 0.5, 0.2) == pytest.approx(0.8)
    assert rr.queue_priority(doubt, True, 0.5, None) == 0.25  # no probe score: today's priority
    assert rr.queue_priority(keep, False, 0.5, 0.2) == 0.25
    assert rr.queue_priority(off, False, 0.5, 0.2) == 0.25
    assert calls == [(("branch", True), 0.5), (("branch", False), 0.5), (("branch", False), 0.5)]
