"""T-032 fix round 2 (Codex re-review of `cbfcbaa0`): the routing index and its probe evidence through the real S6 writer
(`run_router`) and the one shared reader. RR1-1, the probe fit refused a freshly routed probe-on store; RR1-2, an index
an older writer left unmarked was read as probe-off and a resumed S6 never marked it; RR1-3, a newly required or a
refit probe calibrator was not checked by an eager reader. The S3 inputs and the probe scores are labelled doubles
(`S6Inputs`, `ProbeDouble`); the calibrators are test values (p = sigmoid(a * logit + b))."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from s6_helpers import (
    FREE,
    MODEL,
    SRC,
    S6Inputs,
    s6_calibrator_doc,
    s6_rep,
    s6_score_row,
    s6_settings,
    s6_store,
    s6_values,
    s6_write_json,
)

import curation.router.run as run_mod
from curation.probe.calibrator import build_doc
from curation.probe.errors import ProbeCalibratorError
from curation.profile import FrozenDict
from curation.router import RouterInputError, RouterSettings
from curation.router.run import probe_identity, read_routing, run_router
from curation.router.tables import INDEX_SHARD, INDEX_STAGE
from curation.storage import Storage

ON = {"concepts.probe.enabled": True}
A_ON = {**ON, "router.probe.absent.healthy.p_own_max": 0.3, "router.probe.absent.healthy.p_probe_max": 0.2}
B_ON = {**ON, "decision.probe.doubt_p_max.healthy": 0.2}
IDS = [SRC, FREE]
LOW, HIGH = (1.0, 0.0), (1.0, 8.0)  # c1's logit -4: p 0.01799 (absent by the probe), then 0.98201 (uncertain)


class ProbeDouble:
    """TEST DOUBLE of `curation.probe.reader.ProbeScores`: one out-of-fold logit per own pair."""

    def __init__(self, logits: dict[tuple[str, int], float]) -> None:
        self._logits = logits

    def digest(self, source_id: str) -> str:
        return "probe-attempt-1"

    def logits(self, source_id: str) -> dict[tuple[str, int], float]:
        return self._logits


def scenario() -> S6Inputs:
    # c1: own `dog` at p_own 0.047 with a high prototype cosine, so only the probe can make it absent
    reps = [
        s6_rep("k1", "c1", "dog"),
        s6_rep("k2", "c2", "cat"),
        s6_rep("k6", "c6", "x", source=FREE, path="x/k6.jpg"),
    ]
    scores = [s6_score_row("c1", own={1: (-3.0, 0.9)}), s6_score_row("c2", own={0: (3.0, 0.9)})]
    inputs = S6Inputs(reps, scores)
    inputs.probe = ProbeDouble({("c1", 1): -4.0, ("c2", 0): 4.0})  # type: ignore[attr-defined]
    return inputs


def write_probe_cal(store: Storage, s: RouterSettings, ab: tuple[float, float]) -> None:
    assert s.probe is not None
    doc = build_doc(*ab, model_id=MODEL, probe=s.probe.stage, evidence={"run_id": "test"})
    s6_write_json(store, s.probe.stage.calibrator_artifact, doc)


def route(store: Storage, s: RouterSettings, inputs: S6Inputs, ab: tuple[float, float] | None) -> Any:
    s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
    if ab is not None:
        write_probe_cal(store, s, ab)
    return run_router(store, s, inputs)


def c1(tables: list[Any]) -> dict[str, Any]:
    return next(r for t in tables for r in t.to_pylist() if r["content_id"] == "c1")


def config_of(**overrides: Any) -> Any:
    return SimpleNamespace(values=FrozenDict(s6_values(**overrides)))


@pytest.fixture
def store(root: Path) -> Any:
    s = s6_store(root)
    yield s
    s.close()


def test_rr1_1_the_probe_fit_collector_reads_a_freshly_routed_probe_on_store(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.probe.reader as reader_mod
    from curation.concepts.settings import ConceptsSettings
    from curation.dedup import DedupSettings
    from curation.fit.probe import collect_rows

    inputs = scenario()
    route(store, s6_settings(**ON), inputs, None)
    # labelled doubles for the settings the collector does not test; the routing reader is the real one
    concepts = SimpleNamespace(gpu=SimpleNamespace(source_ids=tuple(IDS)), sources=[SimpleNamespace(id=SRC)])
    monkeypatch.setattr(ConceptsSettings, "from_config", staticmethod(lambda config: concepts))
    monkeypatch.setattr(DedupSettings, "from_config", staticmethod(lambda config: None))
    monkeypatch.setattr(reader_mod, "ProbeScores", lambda *a: inputs.probe)  # type: ignore[attr-defined]
    rows = collect_rows(store, config_of(**ON), {(SRC, "dog/k1.jpg"): (False, "dev")})
    assert [(r.relative_path, r.logit) for r in rows] == [("dog/k1.jpg", -4.0)]


def test_rr1_2_an_unmarked_probe_on_index_is_never_read_as_off_and_a_resumed_s6_marks_it(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, inputs = s6_settings(**A_ON), scenario()
    with monkeypatch.context() as m:
        m.setattr(run_mod, "probe_identity", lambda settings: None)  # the writer before the index parts
        route(store, s, inputs, LOW)
    legacy = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert legacy is not None and legacy.hash_parts is None
    # probe off: its `absent_by = probe` row would become NO_MATCH / PROBE_ABSENT
    with pytest.raises(RouterInputError, match="probe evidence"):
        read_routing(store, IDS)
    with pytest.raises(RouterInputError, match="probe"):
        read_routing(store, IDS, probe_identity(s))
    # the prescribed reroute: same hash and inputs, every shard resumes
    summary = route(store, s, inputs, LOW)
    assert {r.status for r in summary.shards} == {"resumed"}
    row = c1(read_routing(store, IDS, probe_identity(s))[0])
    assert (row["band"], row["absent_by"]) == ("absent", "probe")
    assert row["probe_p"] == pytest.approx(0.01798620996209155)
    marked = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert marked is not None and marked.attempt_id != legacy.attempt_id
    with pytest.raises(RouterInputError, match="probe"):
        read_routing(store, IDS)  # and probe-off still refuses the marked index


def test_rr1_3_a_newly_required_calibrator_refuses_the_eager_reader(store: Storage) -> None:
    on, inputs = s6_settings(**ON), scenario()
    route(store, on, inputs, None)  # every cut inert, no calibrator: probe_p null
    assert c1(read_routing(store, IDS, probe_identity(on))[0])["probe_p"] is None
    b = s6_settings(**B_ON)  # a B cut fitted in the same profile: S8 would read the null probe_p as evidence
    assert b.probe_calibrator_required
    with pytest.raises(RouterInputError, match="probe"):
        read_routing(store, IDS, probe_identity(b))
    with pytest.raises(ProbeCalibratorError, match="no file"):
        run_router(store, b, inputs)  # and S6 under that profile asks for the fit first


def test_rr1_3_a_refit_calibrator_refuses_the_routing_made_before_it(store: Storage) -> None:
    s, inputs = s6_settings(**A_ON), scenario()
    route(store, s, inputs, LOW)
    row = c1(read_routing(store, IDS, probe_identity(s))[0])
    assert (row["band"], row["absent_by"]) == ("absent", "probe")
    write_probe_cal(store, s, HIGH)  # refit: same settings and model, other parameters
    with pytest.raises(RouterInputError, match="probe calibrator"):
        read_routing(store, IDS, probe_identity(s))
    route(store, s, inputs, HIGH)
    row = c1(read_routing(store, IDS, probe_identity(s))[0])
    assert (row["band"], row["absent_by"]) == ("uncertain", None)
    assert row["probe_p"] == pytest.approx(0.9820137900379085)


def test_a_probe_off_routing_without_parts_is_read_as_off(store: Storage) -> None:
    off = s6_settings()
    route(store, off, scenario(), None)
    state = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert state is not None and state.hash_parts is None  # an off index keeps its pre-T-032 bytes
    row = c1(read_routing(store, IDS)[0])
    assert (row["band"], row["probe_p"], row["absent_by"]) == ("uncertain", None, None)
    with pytest.raises(RouterInputError, match="probe"):
        read_routing(store, IDS, probe_identity(s6_settings(**ON)))  # off-to-on


@pytest.mark.parametrize("overrides", [{}, ON, A_ON, B_ON], ids=["off", "on", "a", "b"])
def test_the_writer_and_every_reader_build_one_identity(overrides: dict[str, Any]) -> None:
    from curation.router.run import probe_identity_of

    values = s6_values(**overrides)
    assert probe_identity_of(config_of(**overrides)) == probe_identity(RouterSettings.from_values(values))


def test_the_identity_names_the_calibrator_requirement() -> None:
    on, b = probe_identity(s6_settings(**ON)), probe_identity(s6_settings(**B_ON))
    assert on is not None and b is not None and on.settings != b.settings
