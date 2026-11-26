"""T-032 fix round 3 (Codex re-review 2 of `101d7a25`). RR2-1: S6 published the identity of the probe calibrator file as
it was at index publication, while the rows were routed with the calibrator parsed at planning, so a refit between the
two made stale rows look current. RR2-2: the e2elarge exporter and the arm comparator read routing as probe-off. The
S6 writer and the routing reader are real; the S3 inputs and probe scores are labelled doubles (`S6Inputs`,
`ProbeDouble` of `test_probe_fix2`), and the comparator's unrelated settings are labelled doubles in that test."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from s6_helpers import s6_settings, s6_store
from test_probe_fix2 import (  # type: ignore[import-not-found]
    A_ON,
    HIGH,
    IDS,
    LOW,
    ON,
    c1,
    config_of,
    route,
    scenario,
    write_probe_cal,
)

import curation.router.run as run_mod
from curation.router import RouterInputError, RouterSettings
from curation.router.run import (
    ARTIFACT_ABSENT,
    PROBE_ARTIFACT_PART,
    probe_artifact_identity,
    probe_identity,
    probe_identity_of,
    read_routing,
    run_router,
    write_index,
)
from curation.router.tables import INDEX_SHARD, INDEX_STAGE
from curation.storage import Storage

ROOT = Path(__file__).resolve().parents[2]
# test-only: the tree `tools/bench` and `experiments` are loaded from; a before-fix or mutant run points it at a scratch
# copy (never set in the suite)
TOOLS_ROOT = Path(os.environ.get("T032_FIX3_TOOLS_ROOT") or ROOT)


@pytest.fixture
def store(root: Path) -> Any:
    s = s6_store(root)
    yield s
    s.close()


def refit_at_publication(
    m: pytest.MonkeyPatch, store: Storage, s: RouterSettings, ab: tuple[float, float]
) -> None:
    """Replace the calibrator file (through the store's atomic write) after every routing shard committed and right
    before the index is published: the interleaving of RR2-1, ordered deterministically at the `write_index` call."""
    original = run_mod.write_index

    def publish(*args: Any, **kw: Any) -> None:
        write_probe_cal(store, s, ab)
        original(*args, **kw)

    m.setattr(run_mod, "write_index", publish)


def index_artifact(store: Storage) -> str:
    state = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert state is not None
    return (state.parts() or {})[PROBE_ARTIFACT_PART]


def test_rr2_1_a_refit_between_planning_and_publication_leaves_an_index_every_reader_refuses(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, inputs = s6_settings(**A_ON), scenario()
    assert s.probe is not None
    with monkeypatch.context() as m:
        refit_at_publication(m, store, s, HIGH)
        route(store, s, inputs, LOW)  # rows routed with (1, 0): c1 absent by the probe at p 0.01799
    assert index_artifact(store) != probe_artifact_identity(store, s.probe.stage)
    # the S6/S7 identity and the one of eager S8, S9, the review export, the apply check and the probe fit
    for probe in (probe_identity(s), probe_identity_of(config_of(**A_ON))):
        with pytest.raises(RouterInputError, match="probe calibrator"):
            read_routing(store, IDS, probe)
    # a clean S6 rerun under the current file: c1 is uncertain (R-001), and that index is read
    run_router(store, s, inputs)
    row = c1(read_routing(store, IDS, probe_identity_of(config_of(**A_ON)))[0])
    assert (row["band"], row["absent_by"]) == ("uncertain", None)
    assert row["probe_p"] == pytest.approx(0.9820137900379085)


def test_rr2_1_a_calibrator_written_during_the_run_never_marks_rows_routed_without_it(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, inputs = s6_settings(**ON), scenario()
    with monkeypatch.context() as m:
        refit_at_publication(m, store, s, LOW)
        route(store, s, inputs, None)  # no file at planning: probe_p null
    assert index_artifact(store) == ARTIFACT_ABSENT  # the absence comes from the same snapshot
    with pytest.raises(RouterInputError, match="probe calibrator"):
        read_routing(store, IDS, probe_identity(s))


def test_s6_reads_the_calibrator_once_and_records_the_bytes_it_parsed(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, inputs = s6_settings(**A_ON), scenario()
    assert s.probe is not None
    key = s.probe.stage.calibrator_artifact
    original = store.backend.read
    seen: list[str] = []

    def read(k: str, *a: Any, **kw: Any) -> bytes:
        seen.append(k)
        return original(k, *a, **kw)

    monkeypatch.setattr(store.backend, "read", read)
    route(store, s, inputs, LOW)
    assert seen.count(key) == 1
    assert index_artifact(store) == "sha256:" + hashlib.sha256(original(key)).hexdigest()


def test_an_unchanged_resume_keeps_the_published_index(store: Storage) -> None:
    s, inputs = s6_settings(**A_ON), scenario()
    route(store, s, inputs, LOW)
    first = store.read_state(INDEX_STAGE, INDEX_SHARD)
    summary = run_router(store, s, inputs)
    again = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert {r.status for r in summary.shards} == {"resumed"}
    assert first is not None and again is not None and again.attempt_id == first.attempt_id


def test_the_index_writer_refuses_probe_settings_without_the_planned_identity(store: Storage) -> None:
    with pytest.raises(RouterInputError, match="wiring defect"):
        write_index(store, "sha256:" + "0" * 64, [], probe_identity(s6_settings(**ON)))


def test_rr2_2_the_e2elarge_exporter_reads_a_probe_on_store_with_the_profile_identity(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(TOOLS_ROOT))
    routing_bands = importlib.import_module("experiments.e2elarge.run_score").routing_bands
    route(store, s6_settings(**A_ON), scenario(), LOW)
    assert "absent" in {r["band"] for r in routing_bands(store, config_of(**A_ON), IDS)}
    with pytest.raises(RouterInputError, match="probe"):
        routing_bands(store, config_of(), IDS)  # a probe-off profile still refuses probe-on evidence


def _compare_runs() -> Any:
    spec = importlib.util.spec_from_file_location(
        "t032_compare_runs", TOOLS_ROOT / "tools" / "bench" / "compare_runs.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_rr2_2_the_arm_comparator_attaches_the_probe_scores_and_reads_with_the_profile_identity(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.flags as flags_mod
    import curation.router as router_pkg
    from curation.cli import compose
    from curation.export import ExportSettings
    from curation.flags import FlagsSettings

    s, routed = s6_settings(**A_ON), scenario()
    route(store, s, routed, LOW)
    bare = scenario()
    probe = bare.probe
    del bare.probe
    attached: list[Any] = []

    def attach(st: Any, config: Any, concepts: Any, s6_inputs: Any) -> None:
        # TEST DOUBLE of `compose.attach_probe` (the real one builds `ProbeScores` from a full profile)
        attached.append(s6_inputs)
        s6_inputs.probe = probe

    # labelled doubles for the settings the routing binding does not read; S6 planning and the reader are real
    concepts = SimpleNamespace(gpu=SimpleNamespace(source_ids=tuple(IDS)))
    monkeypatch.setattr(compose, "decision_parts", lambda config: (None, concepts))
    monkeypatch.setattr(compose, "lazy_hooks", lambda st, config: None)
    monkeypatch.setattr(compose, "attach_probe", attach)
    monkeypatch.setattr(compose, "decision_inputs", lambda *a: None)
    monkeypatch.setattr(flags_mod, "rep_hash", lambda settings: "rep")
    monkeypatch.setattr(FlagsSettings, "from_config", staticmethod(lambda config: None))
    monkeypatch.setattr(router_pkg, "StorageInputs", lambda *a, **kw: bare)
    monkeypatch.setattr(RouterSettings, "from_config", staticmethod(lambda config: s))
    monkeypatch.setattr(ExportSettings, "from_config", staticmethod(lambda config, root: None))
    arm = _compare_runs().compose_arm_b(store, config_of(**A_ON), ROOT)
    tables, _ = arm.routing()
    assert attached == [bare]
    row = c1(tables)
    assert (row["band"], row["absent_by"]) == ("absent", "probe")
