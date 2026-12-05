"""S2 `runtime.adopt_stale_config` behaviour (T-ADOPTSTALE, decision 265): a listed `gpu_pass` keeps committed shards that
differ only in the detector gate, refuses (nothing kept, nothing written) on a model revision, a format key (class map,
positive label), a library or code version, and an unlisted pass is unchanged. CPU only: the labelled model doubles of
`gp_doubles.py` and thread workers of `gp_helpers.ThreadLauncher`; no GPU, no download."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from checkout_guard import refuse_checkout_target
from curation.gpu_pass import GpuPassSettings, GpuPassStale, check_current, read_tables, stagehash
from curation.gpu_pass import shard as shard_mod
from curation.gpu_pass.plan import STAGE
from curation.gpu_pass.stagehash import stage_hash_of
from curation.storage import Storage
from curation.storage.adopt import AdoptRefused
from gp_doubles import FaultPlan, reset_counters
from gp_helpers import MODELS_DIR, ThreadLauncher, build_decoded, gp_values, run_pass, write_model_files

ADOPT = "runtime.adopt_stale_config"
DET = "nudenet-test"
LEVELS = {
    "COVER_A": "suggestive",
    "COVER_B": "suggestive",
    "EXPOSED_A": "explicit",
    "EXPOSED_B": "explicit",
    "FACE": "ignore",
}
GATE = {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.5}


def _entry(root: Path) -> dict[str, Any]:
    data = b"detector weights"
    refuse_checkout_target(root)
    path = root / MODELS_DIR / DET / "weights.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "adapter": "onnx_detector",
        "source": "huggingface",
        "path": None,
        "repository": f"repo/{DET}",
        "revision": "rev-a",
        "files": [
            {"path": "weights.bin", "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        ],
        "precision": "fp32",
        "batch_size": 3,
        "vram_gb": 0.0,
        "input": {"resize": "pad", "size": 16, "resample": "BILINEAR", "mean": None, "std": None},
        "onnx": {"provider": "cpu", "intra_op_threads": 2, "inter_op_threads": 1},
    }


def settings(root: Path, **overrides: Any) -> GpuPassSettings:
    """Detector enabled (gate open) and the three classifier heads; `overrides` are dotted profile paths."""
    registry = write_model_files(root)
    registry[DET] = _entry(root)
    head = {
        "enabled": True,
        "model": DET,
        "class_levels": dict(LEVELS),
        "run_on": {"mode": "all", "min_nsfw_level": None},
    }
    return GpuPassSettings.from_values(
        gp_values(root, models=registry, **{"gpu_pass.heads.nudenet": head, **overrides})
    )


def attempts(store: Storage, s: GpuPassSettings) -> dict[str, Any]:
    from curation.gpu_pass.plan import plan_jobs

    return {j.shard_id: store.read_state(STAGE, j.shard_id) for j in plan_jobs(store, s)}


def first_run(root: Path, count: int = 8) -> tuple[Storage, GpuPassSettings, dict[str, Any]]:
    reset_counters()
    store, _, _ = build_decoded(root, count)
    base = settings(root)
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, base, FaultPlan(str(log))).failed
    return store, base, attempts(store, base)


def second(root: Path, store: Storage, s: GpuPassSettings, launcher: ThreadLauncher | None = None) -> Any:
    return run_pass(store, s, FaultPlan(str(root / "events")), launcher=launcher or ThreadLauncher())


def test_a_gate_change_keeps_every_shard_and_every_reader_accepts_it(root: Path) -> None:
    store, base, before = first_run(root)
    assert len(before) >= 2 and all(st.hash_parts is not None for st in before.values())
    gated = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE, ADOPT: ["gpu_pass"]})
    assert stage_hash_of(gated) != stage_hash_of(base)
    launcher = ThreadLauncher()
    report = second(root, store, gated, launcher)
    assert launcher.started == [] and not report.failed  # no worker, no model: nothing was recomputed
    assert sorted(report.already_done) == sorted(before) == sorted(report.kept_stale)
    assert report.adopted == {"current": 0, "kept_stale": len(before), "no_parts": 0, "redo": 0, "ran_new": 0}
    assert attempts(store, gated) == before  # a kept shard is not rewritten
    check_current(store, gated, "main")
    assert sum(t.num_rows for _, t in read_tables(store, gated, "main", "scores.parquet")) > 0
    # the same gate change without the listing is today's refusal of the readers and a plain redo
    plain = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE})
    with pytest.raises(GpuPassStale, match="stage_hash_mismatch"):
        check_current(store, plain, "main")


def test_an_unlisted_or_empty_list_redoes_the_shards_and_the_hash_ignores_the_list(root: Path) -> None:
    store, base, before = first_run(root)
    assert stage_hash_of(base) == stage_hash_of(settings(root, **{ADOPT: ["gpu_pass"]}))
    gated = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE, ADOPT: []})
    launcher = ThreadLauncher()
    report = second(root, store, gated, launcher)
    assert report.already_done == [] and report.adopted == {} and launcher.started
    assert all(attempts(store, gated)[sid].attempt_id != before[sid].attempt_id for sid in before)


@pytest.mark.parametrize(
    ("what", "message"),
    [
        ("revision", "model identity or revision changed: nudenet"),
        ("classes", "format key changed: gpu_pass.heads.nudenet.class_levels"),
        ("label", "format key changed: gpu_pass.heads.watermark_p.positive_label"),
        ("library", "library versions changed"),
        ("code", "stage code version changed"),
    ],
)
def test_an_identity_change_refuses_before_any_worker_or_write(
    root: Path, monkeypatch: pytest.MonkeyPatch, what: str, message: str
) -> None:
    store, _, before = first_run(root)
    extra: dict[str, Any] = {"gpu_pass.heads.nudenet.run_on": GATE, ADOPT: ["gpu_pass"]}
    if what == "revision":
        extra["models.nudenet-test.revision"] = "rev-b"
    if what == "classes":
        extra["gpu_pass.heads.nudenet.class_levels"] = {**LEVELS, "COVER_A": "explicit"}
    if what == "label":
        extra["gpu_pass.heads.watermark_p.positive_label"] = "clean"
    if what == "library":
        monkeypatch.setattr(stagehash, "library_versions", lambda s: {"numpy": "0.0.test"})
    if what == "code":
        monkeypatch.setattr(stagehash, "CODE_VERSION", "gpu_pass.v0-test")
    s = settings(root, **extra)
    launcher = ThreadLauncher()
    with pytest.raises(AdoptRefused, match=message):
        second(root, store, s, launcher)
    assert launcher.started == [] and attempts(store, s) == before


def test_a_v1_state_keeps_nothing_and_is_redone_without_a_refusal(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 8)
    monkeypatch.setattr(shard_mod, "hash_parts", lambda s: None)  # a state written before storage_state.v2
    log = root / "events"
    log.mkdir()
    base = settings(root)
    assert not run_pass(store, base, FaultPlan(str(log))).failed
    old = attempts(store, base)
    assert all(st.hash_parts is None for st in old.values())
    monkeypatch.undo()
    gated = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE, ADOPT: ["gpu_pass"]})
    report = second(root, store, gated)
    assert (
        report.already_done == []
        and report.adopted["no_parts"] == len(old)
        and report.adopted["kept_stale"] == 0
    )
    assert all(st.hash_parts is not None for st in attempts(store, gated).values())


def test_a_mixed_corpus_with_one_identity_stale_shard_keeps_nothing(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two of three shards are config-stale (adoptable) and one was made under another model identity: the pre-flight
    refuses the whole stage, so the adoptable ones are not kept either and nothing is written."""
    reset_counters()
    store, _, _ = build_decoded(root, 10)
    calls: list[int] = []
    real = Storage.shard_writer

    def one_foreign(self: Storage, stage: str, shard: str, h: str, d: str, parts: Any = None) -> Any:
        # the processor computes its parts once per worker, so the second committed shard is forged here instead
        calls.append(1)
        if len(calls) == 2 and parts is not None:
            parts = {**parts, "model.nudenet": "sha256:" + "0" * 64}
        return real(self, stage, shard, h, d, parts)

    monkeypatch.setattr(Storage, "shard_writer", one_foreign)
    base = settings(root)
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, base, FaultPlan(str(log))).failed
    monkeypatch.undo()
    before = attempts(store, base)
    assert len(before) == 3 and len(calls) == 3
    gated = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE, ADOPT: ["gpu_pass"]})
    launcher = ThreadLauncher()
    with pytest.raises(AdoptRefused, match=r"1 committed shard\(s\)"):
        second(root, store, gated, launcher)
    assert launcher.started == [] and attempts(store, gated) == before


def test_the_parts_and_the_adoption_are_computed_once_per_worker_not_per_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, before = first_run(root)
    calls: list[str] = []
    real_parts, real_adopt = getattr(shard_mod, "hash_parts"), getattr(shard_mod, "adoption_of")  # noqa: B009

    def counted(tag: str, real: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def wrapper(s: Any) -> Any:
            calls.append(tag)
            return real(s)

        return wrapper

    monkeypatch.setattr(shard_mod, "hash_parts", counted("parts", real_parts))
    monkeypatch.setattr(shard_mod, "adoption_of", counted("adopt", real_adopt))
    redo = settings(root, **{"gpu_pass.heads.nudenet.run_on": GATE})  # not listed: every shard is recomputed
    launcher = ThreadLauncher()
    assert not second(root, store, redo, launcher).failed
    workers = len(launcher.started)
    assert workers >= 1 and len(before) > workers  # more shards than workers, or the count proves nothing
    assert calls.count("parts") == workers and calls.count("adopt") == workers
