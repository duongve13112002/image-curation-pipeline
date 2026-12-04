"""Shard-level contracts: what a model may return, an unreadable thumbnail member, a stale decode attempt, a peak above the
budget. Doubles only (`gp_doubles.py`); thread workers so a monkeypatch reaches the code under test.

Platform note (Linux and Python 3.11): no OS call; the tar members are the ones the real decode pass wrote."""

from __future__ import annotations

import dataclasses
import tarfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.decode import IndexStale, read_current_rows, read_index
from curation.gpu_pass import GpuPassError, ModelContractError
from curation.gpu_pass import tables as T
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.settings import GpuPassSettings, SlotSpec
from curation.gpu_pass.shard import _check_output, read_thumbnails  # noqa: PLC2701 - the contract check is unit-tested
from gp_doubles import DoubleAdapter, FaultPlan, make_adapter
from gp_helpers import build_decoded, run_pass, settings_of


def _slot(settings: GpuPassSettings, name: str) -> SlotSpec:
    return next(s for s in settings.slots if s.slot == name)


def _adapter(settings: GpuPassSettings, name: str) -> DoubleAdapter:
    return DoubleAdapter(_slot(settings, name).model, FaultPlan(""))


@pytest.mark.parametrize(
    ("slot", "rows", "n", "message"),
    [
        ("main_embedding", np.zeros((3, 16), np.float32), 4, "3 rows for 4 images"),
        ("main_embedding", np.zeros((4, 15), np.float32), 4, "differs from output_dim 16"),
        ("main_embedding", np.zeros(4, np.float32), 4, "differs from output_dim"),
        ("copy_descriptor", np.zeros((4, 9), np.float32), 4, "differs from output_dim 8"),
        ("iqa", np.zeros((4, 2), np.float32), 4, "one number per image"),
        ("nsfw_level", np.zeros((4, 3), np.float32), 4, "do not match"),
        ("nsfw_level", np.zeros(4, np.float32), 4, "do not match"),
        ("watermark_p", np.zeros((4, 3), np.float32), 4, "do not match"),
    ],
)
def test_a_model_answer_of_the_wrong_shape_is_a_contract_error(
    root: Path, slot: str, rows: np.ndarray, n: int, message: str
) -> None:
    settings = settings_of(root)
    s = _slot(settings, slot)
    with pytest.raises(ModelContractError, match=message):
        _check_output(s, s.model, _adapter(settings, slot), rows, n)


def test_correct_shapes_pass_and_a_missing_positive_label_is_refused(root: Path) -> None:
    settings = settings_of(root)
    for slot, rows in (
        ("main_embedding", np.zeros((4, 16), np.float32)),
        ("copy_descriptor", np.zeros((4, 8), np.float32)),
        ("iqa", np.zeros(4, np.float32)),
        ("nsfw_level", np.zeros((4, 4), np.float32)),
        ("watermark_p", np.zeros((4, 2), np.float32)),
    ):
        s = _slot(settings, slot)
        _check_output(s, s.model, _adapter(settings, slot), rows, 4)
    wrong = settings_of(root, **{"gpu_pass.heads.watermark_p.positive_label": "logo"})
    s = _slot(wrong, "watermark_p")
    with pytest.raises(ModelContractError, match="positive_label 'logo'"):
        _check_output(s, s.model, _adapter(wrong, "watermark_p"), np.zeros((4, 2), np.float32), 4)
    unlabelled = _adapter(settings, "nsfw_level")
    unlabelled.labels = None
    s = _slot(settings, "nsfw_level")
    with pytest.raises(ModelContractError, match="do not match"):
        _check_output(s, s.model, unlabelled, np.zeros((4, 4), np.float32), 4)


def test_a_thumbnail_member_that_cannot_be_read_is_a_row_with_a_problem_not_a_failed_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    from curation.decode.thumbs import read_member as real

    seen: list[str] = []

    def flaky(read_range: Any, offset: int) -> tuple[str, bytes]:
        name, data = real(read_range, offset)
        seen.append(name)
        if len(seen) == 2:
            raise tarfile.ReadError("injected corrupt header")
        if len(seen) == 3:
            return "other.jpg", data  # a member that is not this image's thumbnail
        return name, data

    monkeypatch.setattr("curation.gpu_pass.shard.read_member", flaky)
    log = root / "ev"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    rows: list[dict[str, Any]] = []
    from curation.gpu_pass import read_tables

    for _, table in read_tables(store, settings, "main", T.INDEX_FILE):
        rows += table.to_pylist()
    statuses = [r["status"] for r in rows]
    assert statuses.count(T.STATUS_UNREADABLE) == 2 and statuses.count(T.STATUS_OK) == 2
    assert {r["problem"] for r in rows if r["status"] == T.STATUS_UNREADABLE} == {
        "member_unreadable: ReadError",
        "member_unreadable: ValueError",
    }
    unreadable = {r["content_id"] for r in rows if r["status"] == T.STATUS_UNREADABLE}
    embedded: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", T.EMBEDDING_FILE):
        embedded += table.to_pylist()
    assert len(embedded) == 2 and not unreadable & {r["content_id"] for r in embedded}


def test_a_decode_shard_replaced_after_planning_is_refused(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    job = plan_jobs(store, settings)[0]
    stale = dataclasses.replace(job, decode_attempt_id="attempt-that-the-index-does-not-list")
    with pytest.raises(IndexStale):
        read_thumbnails(store, stale)
    assert len(read_thumbnails(store, job)) == len(list(read_current_rows(store, "main", "features")))
    assert [e.shard_id for e in read_index(store, "main")] == [job.shard_id]


def test_oversize_thumbnail_is_recorded_in_the_shard(root: Path) -> None:
    from curation.gpu_pass import read_tables

    store, _, _ = build_decoded(root, 1)
    settings = settings_of(root, **{"integrity.max_image_pixels": 1})
    log = root / "ev"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    rows = [
        row for _, table in read_tables(store, settings, "main", T.INDEX_FILE) for row in table.to_pylist()
    ]
    assert len(rows) == 1
    assert rows[0]["status"] == T.STATUS_UNREADABLE
    assert rows[0]["problem"] == "thumbnail_oversize"


class _Hungry(DoubleAdapter):
    """TEST DOUBLE: reports a peak above the budget, as a model whose `vram_gb` was declared too low would."""

    def peak_vram_mb(self) -> float | None:
        return 9000.0


def test_a_peak_above_the_budget_fails_the_shard_and_commits_nothing(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)  # budget 8 GiB = 8192 MiB
    log = root / "ev"
    log.mkdir()
    plan = FaultPlan(str(log))  # the doubles write their event log there, never into the current directory

    def factory(spec: Any) -> Any:
        return _Hungry(spec, plan) if spec.model_id == "siglip2-so400m" else make_adapter(plan, spec)

    from curation.gpu_pass import run_gpu_pass
    from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher

    with pytest.raises(GpuPassError, match="above runtime.vram_budget_gb"):
        run_gpu_pass(
            store,
            settings,
            run_id="run-h",
            adapter_factory=factory,
            launcher=ThreadLauncher(),
            probe=FixedProbe(IDLE_GPU),
            sleep=lambda s: None,
        )
    assert all(store.read_state("gpu_pass", e.shard_id) is None for e in read_index(store, "main"))
