"""F-079 / RV1-06..08, R-004: transactional rollback across combine, overlay, probe and calibrator."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.fit import combine, evidence, overlay
from curation.fit.errors import FitError
from curation.fit.result import FITTED, FitResult
from curation.fit.settings import FitSettings


def _settings_stub(evidence_root: str = "evidence", report_root: str = "reports") -> FitSettings:
    import sys

    tests_fit = Path(__file__).resolve().parent
    if str(tests_fit) not in sys.path:
        sys.path.insert(0, str(tests_fit))
    from fit_helpers import fit_settings

    return fit_settings(**{"fit.evidence_root": evidence_root, "fit.report_root": report_root})


def test_evidence_rollback_on_overlay_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record = tmp_path / "evidence" / "same" / evidence.REPORT_JSON
    record.parent.mkdir(parents=True)
    record.write_text("old evidence")
    config = SimpleNamespace(values={}, config_hash=lambda: "hash")
    settings = SimpleNamespace(evidence_root="evidence", report_root="reports", operating_points={})
    cut = combine.Cut(0.9, "source", record={})
    # test double: isolate the combine transaction from fitting and profile parsing.
    monkeypatch.setattr(combine, "read_cuts", lambda *args: (cut, cut))
    monkeypatch.setattr(
        combine,
        "combined_result",
        lambda *args: (
            FitResult(combine.COMBINED_NAME, FITTED, "fitted", values={combine.GOLD_KEY: 0.95}),
            {},
        ),
    )
    monkeypatch.setattr(overlay, "check_overlay", lambda *args: (None, None))

    def write_report(*args: Any, **kwargs: Any) -> None:
        record.write_text("new evidence")

    monkeypatch.setattr(evidence, "write_report", write_report)

    def fail_overlay(*args: Any, **kwargs: Any) -> None:
        raise ValueError("overlay rejected")

    monkeypatch.setattr(overlay, "write_overlay", fail_overlay)
    with pytest.raises(ValueError, match="overlay rejected"):
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="same",
            overlay=tmp_path / "profile.yaml",
            gold_run="gold",
            external_run="external",
        )
    assert record.read_text() == "old evidence"


def test_overlay_and_both_evidence_files_byte_identical_after_second_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev_dir = tmp_path / "evidence" / "same"
    ev_dir.mkdir(parents=True)
    old_json = b'{"old": "json",\n"v": 1}\n'
    old_md = b"# Old Report\n\nline\n"
    old_overlay = (
        b"extends: curation.example.yaml\n\n" + overlay.MARKER.encode("utf-8") + b"\nfitted:\n  origin: dev\n"
    )
    json_path = ev_dir / evidence.REPORT_JSON
    md_path = ev_dir / evidence.REPORT_MD
    ov_path = tmp_path / "curation.dev.fitted.yaml"
    json_path.write_bytes(old_json)
    md_path.write_bytes(old_md)
    ov_path.write_bytes(old_overlay)

    config = SimpleNamespace(values={}, config_hash=lambda: "hash")
    settings = SimpleNamespace(evidence_root="evidence", report_root="reports", operating_points={})
    cut = combine.Cut(0.9, "source", record={})
    monkeypatch.setattr(combine, "read_cuts", lambda *args: (cut, cut))
    monkeypatch.setattr(
        combine,
        "combined_result",
        lambda *args: (
            FitResult(combine.COMBINED_NAME, FITTED, "fitted", values={combine.GOLD_KEY: 0.95}),
            {},
        ),
    )
    monkeypatch.setattr(overlay, "check_overlay", lambda *args: (None, None))

    def overwrite_evidence(*args: Any, **kwargs: Any) -> list[Path]:
        json_path.write_bytes(b'{"new": true}')
        md_path.write_bytes(b"# New Report")
        return [md_path, json_path]

    monkeypatch.setattr(evidence, "write_report", overwrite_evidence)

    def fail_during_overlay_write(path: Path, *args: Any, **kwargs: Any) -> None:
        raise OSError("disk full on overlay replace")

    monkeypatch.setattr(overlay, "write_overlay", fail_during_overlay_write)
    with pytest.raises(OSError, match="disk full on overlay replace"):
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="same",
            overlay=ov_path,
            gold_run="gold",
            external_run="external",
        )
    assert json_path.read_bytes() == old_json
    assert md_path.read_bytes() == old_md
    assert ov_path.read_bytes() == old_overlay


def test_combine_unlinks_newly_created_evidence_on_overlay_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev_dir = tmp_path / "evidence" / "fresh"
    json_path = ev_dir / evidence.REPORT_JSON
    md_path = ev_dir / evidence.REPORT_MD
    ov_path = tmp_path / "profile.yaml"
    ov_path.write_bytes(b"initial: true\n")
    config = SimpleNamespace(values={}, config_hash=lambda: "hash")
    settings = SimpleNamespace(evidence_root="evidence", report_root="reports", operating_points={})
    cut = combine.Cut(0.9, "source", record={})
    monkeypatch.setattr(combine, "read_cuts", lambda *args: (cut, cut))
    monkeypatch.setattr(
        combine,
        "combined_result",
        lambda *args: (
            FitResult(combine.COMBINED_NAME, FITTED, "fitted", values={combine.GOLD_KEY: 0.95}),
            {},
        ),
    )
    monkeypatch.setattr(overlay, "check_overlay", lambda *args: (None, None))

    def create_evidence(*args: Any, **kwargs: Any) -> list[Path]:
        ev_dir.mkdir(parents=True, exist_ok=True)
        json_path.write_bytes(b'{"fresh": true}')
        md_path.write_bytes(b"# Fresh")
        return [md_path, json_path]

    monkeypatch.setattr(evidence, "write_report", create_evidence)
    monkeypatch.setattr(
        overlay, "write_overlay", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    with pytest.raises(RuntimeError, match="boom"):
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="fresh",
            overlay=ov_path,
            gold_run="gold",
            external_run="external",
        )
    assert not json_path.exists()
    assert not md_path.exists()
    assert ov_path.read_bytes() == b"initial: true\n"


def test_combine_restores_all_parquet_evidence_and_overlay_on_parquet_and_overlay_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev_dir = tmp_path / "evidence" / "same"
    bulk_dir = tmp_path / "reports" / "same"
    ev_dir.mkdir(parents=True)
    bulk_dir.mkdir(parents=True)
    old_md = b"# Old Report\n"
    old_json = b'{"old": 1}\n'
    old_curve = b"OLD_CURVE_PARQUET"
    old_stale = b"STALE_PARQUET_REMOVED_BY_NEW_RUN"
    old_overlay = b"extends: curation.example.yaml\n\n" + overlay.MARKER.encode("utf-8") + b"\n"
    (ev_dir / evidence.REPORT_MD).write_bytes(old_md)
    (ev_dir / evidence.REPORT_JSON).write_bytes(old_json)
    (bulk_dir / f"curve_{combine.COMBINED_NAME}.parquet").write_bytes(old_curve)
    (bulk_dir / "old_extra.parquet").write_bytes(old_stale)
    ov_path = tmp_path / "overlay.yaml"
    ov_path.write_bytes(old_overlay)

    result = FitResult(
        combine.COMBINED_NAME,
        FITTED,
        "fitted",
        values={combine.GOLD_KEY: 0.95},
        curve=({"cut": 0.9, "precision": 0.95},),
        tables={"combine_new": ({"cut": 0.95},)},
    )
    config = SimpleNamespace(values={}, config_hash=lambda: "hash")
    settings = _settings_stub()
    cut = combine.Cut(
        0.9,
        "source",
        record={"info": {"embedding_model": {"model": "m", "repository": "r", "revision": "rev"}}},
    )
    monkeypatch.setattr(combine, "read_cuts", lambda *args: (cut, cut))
    monkeypatch.setattr(combine, "combined_result", lambda *args: (result, {}))
    monkeypatch.setattr(overlay, "check_overlay", lambda *args: (None, None))

    # Case A: fail during 2nd Parquet write inside real write_report
    real_parquet = evidence._parquet
    calls = 0

    def fail_second_parquet(path: Path, rows: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("second parquet failed")
        real_parquet(path, rows)

    monkeypatch.setattr(evidence, "_parquet", fail_second_parquet)
    with pytest.raises(OSError, match="second parquet failed"):
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="same",
            overlay=ov_path,
            gold_run="gold",
            external_run="external",
        )
    assert (ev_dir / evidence.REPORT_MD).read_bytes() == old_md
    assert (ev_dir / evidence.REPORT_JSON).read_bytes() == old_json
    assert (bulk_dir / f"curve_{combine.COMBINED_NAME}.parquet").read_bytes() == old_curve
    assert (bulk_dir / "old_extra.parquet").read_bytes() == old_stale
    assert not (bulk_dir / "combine_new.parquet").exists()
    assert not list(bulk_dir.glob("*.part"))
    assert ov_path.read_bytes() == old_overlay

    # Case B: all Parquets succeed (and old_extra.parquet is deleted by clear_owned), then write_overlay fails
    monkeypatch.setattr(evidence, "_parquet", real_parquet)
    monkeypatch.setattr(
        overlay,
        "write_overlay",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("overlay fail after parquet")),
    )
    with pytest.raises(RuntimeError, match="overlay fail after parquet"):
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="same",
            overlay=ov_path,
            gold_run="gold",
            external_run="external",
        )
    assert (ev_dir / evidence.REPORT_MD).read_bytes() == old_md
    assert (ev_dir / evidence.REPORT_JSON).read_bytes() == old_json
    assert (bulk_dir / f"curve_{combine.COMBINED_NAME}.parquet").read_bytes() == old_curve
    assert (bulk_dir / "old_extra.parquet").read_bytes() == old_stale
    assert not (bulk_dir / "combine_new.parquet").exists()
    assert ov_path.read_bytes() == old_overlay


def test_secondary_rollback_failure_does_not_mask_primary_or_skip_remaining_restores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev_dir = tmp_path / "evidence" / "same"
    ev_dir.mkdir(parents=True)
    md_path = ev_dir / evidence.REPORT_MD
    json_path = ev_dir / evidence.REPORT_JSON
    ov_path = tmp_path / "profile.yaml"
    old_md = b"old md\n"
    old_json = b"old json\n"
    old_ov = b"old ov\n"
    md_path.write_bytes(old_md)
    json_path.write_bytes(old_json)
    ov_path.write_bytes(old_ov)

    config = SimpleNamespace(values={}, config_hash=lambda: "hash")
    settings = SimpleNamespace(evidence_root="evidence", report_root="reports", operating_points={})
    cut = combine.Cut(0.9, "source", record={})
    monkeypatch.setattr(combine, "read_cuts", lambda *args: (cut, cut))
    monkeypatch.setattr(
        combine,
        "combined_result",
        lambda *args: (
            FitResult(combine.COMBINED_NAME, FITTED, "fitted", values={combine.GOLD_KEY: 0.95}),
            {},
        ),
    )
    monkeypatch.setattr(overlay, "check_overlay", lambda *args: (None, None))
    monkeypatch.setattr(
        evidence,
        "write_report",
        lambda *a, **kw: (md_path.write_bytes(b"new md"), json_path.write_bytes(b"new json")) and None,
    )
    real_write_overlay = overlay.write_overlay
    monkeypatch.setattr(
        overlay, "write_overlay", lambda *a, **kw: (_ for _ in ()).throw(ValueError("primary write failure"))
    )

    real_write_atomic = evidence.write_atomic

    def fail_on_first_restore(target: Path, data: bytes) -> None:
        if target == md_path:
            raise PermissionError("locked md during rollback")
        real_write_atomic(target, data)

    monkeypatch.setattr(evidence, "write_atomic", fail_on_first_restore)
    with pytest.raises(ValueError, match="primary write failure") as exc_info:
        combine.run_combine(
            config,
            settings,
            project_root=tmp_path,
            run_id="same",
            overlay=ov_path,
            gold_run="gold",
            external_run="external",
        )
    assert any("locked md during rollback" in note for note in getattr(exc_info.value, "__notes__", ()))
    assert json_path.read_bytes() == old_json
    assert ov_path.read_bytes() == old_ov

    # overlay.write_overlay itself preserves primary FitError when its own restore raises
    monkeypatch.setattr(evidence, "write_atomic", real_write_atomic)
    monkeypatch.setattr(overlay, "write_overlay", real_write_overlay)
    plan_ov = tmp_path / "ov_reload.yaml"
    plan_ov.write_bytes(b"extends: none.yaml\n" + overlay.MARKER.encode("utf-8") + b"\n")
    monkeypatch.setattr(
        overlay,
        "_plan",
        lambda *a, **kw: (
            b"old ov bytes",
            "new: 1\n",
            overlay.Merged({"k": 1}, {"k": "ev"}, {}, {"k": 1}, {}),
        ),
    )
    monkeypatch.setattr(
        overlay, "load_profile", lambda *a, **kw: (_ for _ in ()).throw(FitError("reload failed"))
    )
    monkeypatch.setattr(
        evidence,
        "restore_files",
        lambda entries, primary: (
            primary.add_note("overlay restore note") if hasattr(primary, "add_note") else None
        ),
    )
    with pytest.raises(FitError, match="reload failed") as ov_exc:
        overlay.write_overlay(plan_ov, tmp_path, [], ["ev"])
    assert any("overlay restore note" in note for note in getattr(ov_exc.value, "__notes__", ()))


def test_probe_main_rollback_keeps_files_byte_identical_on_overlay_write_failure(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    tests_fit = Path(__file__).resolve().parent
    if str(tests_fit) not in sys.path:
        sys.path.insert(0, str(tests_fit))
    from test_probe_fit import world

    from curation.fit import evidence, probe
    from curation.profile import load_profile, thaw
    from curation.storage import Storage

    cfg_path = configs / "probe.on.yaml"
    cfg_path.write_text(
        "extends: curation.dev.e2elarge.yaml\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    cfg = load_profile(cfg_path, project_root=project)
    vals = thaw(cfg.values)
    out_dir = project / vals["fit"]["report_root"] / "rb-1"
    out_dir.mkdir(parents=True, exist_ok=True)
    fit_path = out_dir / "probe_fit.json"
    ov_path = out_dir / "probe_overlay.yaml"
    old_fit = b'{"prior": "probe_fit"}\n'
    old_ov = b"# prior overlay\ndecision:\n  probe: {}\n"
    fit_path.write_bytes(old_fit)
    ov_path.write_bytes(old_ov)

    labels_path = project / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}),
        labels_path,
    )
    rows = world(n=80, gap=1.0)
    monkeypatch.chdir(project)
    monkeypatch.setattr(
        Storage, "open_read_only", classmethod(lambda cls, *a, **kw: SimpleNamespace(close=lambda: None))
    )
    monkeypatch.setattr(probe, "collect_rows", lambda s, c, labels: rows)
    monkeypatch.setattr(probe, "_model_id", lambda s, c: "m-1")

    real_write_atomic = evidence.write_atomic

    def fail_on_overlay(target: Path, data: bytes) -> None:
        if target.name == "probe_overlay.yaml":
            raise OSError("injected overlay write failure")
        real_write_atomic(target, data)

    monkeypatch.setattr(evidence, "write_atomic", fail_on_overlay)
    with pytest.raises(OSError, match="injected overlay write failure"):
        probe.main(["--profile", str(cfg_path), "--labels", str(labels_path), "--run-id", "rb-1"])
    assert fit_path.read_bytes() == old_fit
    assert ov_path.read_bytes() == old_ov


def test_probe_rolls_back_calibrator_on_store_close_failure_for_existing_and_fresh_targets(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    tests_fit = Path(__file__).resolve().parent
    if str(tests_fit) not in sys.path:
        sys.path.insert(0, str(tests_fit))
    from test_probe_fit import world

    from curation.fit import probe
    from curation.probe.settings import ProbeSettings
    from curation.profile import load_profile, thaw
    from curation.storage import Storage

    cfg_path = configs / "probe.cal.yaml"
    cfg_path.write_text(
        "extends: curation.dev.e2elarge.yaml\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    cfg = load_profile(cfg_path, project_root=project)
    vals = thaw(cfg.values)
    data_root = project / vals["storage"]["data_root"]
    data_root.mkdir(parents=True, exist_ok=True)
    cal_name = ProbeSettings.from_config(cfg).calibrator_artifact
    cal_file = data_root / cal_name
    labels_path = project / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}),
        labels_path,
    )
    rows = world(n=300, gap=1.0)
    monkeypatch.chdir(project)
    monkeypatch.setattr(
        Storage, "open_read_only", classmethod(lambda cls, *a, **kw: SimpleNamespace(close=lambda: None))
    )
    monkeypatch.setattr(probe, "collect_rows", lambda s, c, labels: rows)
    monkeypatch.setattr(probe, "_model_id", lambda s, c: "m-1")

    real_close = Storage.close
    fail_next = False

    def close_with_fault(self: Any, run_id: str | None = None) -> None:
        nonlocal fail_next
        if fail_next:
            fail_next = False
            real_close(self, run_id)
            raise RuntimeError("unsettled close after write")
        real_close(self, run_id)

    monkeypatch.setattr(Storage, "close", close_with_fault)

    # Case 1: fresh calibrator deleted when close raises
    fail_next = True
    with pytest.raises(RuntimeError, match="unsettled close after write"):
        probe.main(
            [
                "--profile",
                str(cfg_path),
                "--labels",
                str(labels_path),
                "--run-id",
                "fresh-cal",
                "--write-artifact",
            ]
        )
    assert not cal_file.exists()
    assert not (project / vals["fit"]["report_root"] / "fresh-cal" / "probe_fit.json").exists()

    # Case 2: pre-existing calibrator and report restored byte-for-byte when close raises
    old_cal = b'{"prior": "calibrator"}\n'
    cal_file.write_bytes(old_cal)
    old_dir = project / vals["fit"]["report_root"] / "old-cal"
    old_dir.mkdir(parents=True, exist_ok=True)
    old_fit = b'{"old": "fit"}\n'
    old_ov = b"# old ov\n"
    (old_dir / "probe_fit.json").write_bytes(old_fit)
    (old_dir / "probe_overlay.yaml").write_bytes(old_ov)
    fail_next = True
    with pytest.raises(RuntimeError, match="unsettled close after write"):
        probe.main(
            [
                "--profile",
                str(cfg_path),
                "--labels",
                str(labels_path),
                "--run-id",
                "old-cal",
                "--write-artifact",
            ]
        )
    assert cal_file.read_bytes() == old_cal
    assert (old_dir / "probe_fit.json").read_bytes() == old_fit
    assert (old_dir / "probe_overlay.yaml").read_bytes() == old_ov


def test_run_fit_restores_and_cleans_bulk_parquet_on_overlay_failure(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    tests_fit = Path(__file__).resolve().parent
    if str(tests_fit) not in sys.path:
        sys.path.insert(0, str(tests_fit))
    from test_fit_run import StubConfig, world

    from curation.fit import run as fit_run
    from fit_helpers import fit_open_store, fit_settings

    store = fit_open_store(project)
    overlay_path = unfitted / "curation.dev.fitted.yaml"
    old_overlay = overlay_path.read_bytes()
    ev_dir = project / "evidence" / "fit" / "r-bulk"
    bulk_dir = project / "runs" / "fit" / "r-bulk"
    ev_dir.mkdir(parents=True, exist_ok=True)
    bulk_dir.mkdir(parents=True, exist_ok=True)
    old_md = b"# Old Run Report\n"
    old_json = b'{"old": "run"}\n'
    old_curve = b"OLD_FIT_CURVE_BYTES"
    old_stale = b"OLD_FIT_STALE_BYTES"
    (ev_dir / evidence.REPORT_MD).write_bytes(old_md)
    (ev_dir / evidence.REPORT_JSON).write_bytes(old_json)
    curve_name = "curve_technical.min_side.parquet"
    (bulk_dir / curve_name).write_bytes(old_curve)
    (bulk_dir / "stale_table.parquet").write_bytes(old_stale)

    monkeypatch.setattr(fit_run, "load_inputs", lambda st, cfg, ids: world())
    monkeypatch.setattr(
        fit_run,
        "write_overlay",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("overlay failure in run_fit")),
    )
    try:
        with pytest.raises(RuntimeError, match="overlay failure in run_fit"):
            fit_run.run_fit(
                store,
                StubConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r-bulk",
                overlay=overlay_path,
            )
    finally:
        store.close("run-1")

    assert (ev_dir / evidence.REPORT_MD).read_bytes() == old_md
    assert (ev_dir / evidence.REPORT_JSON).read_bytes() == old_json
    assert (bulk_dir / curve_name).read_bytes() == old_curve
    assert (bulk_dir / "stale_table.parquet").read_bytes() == old_stale
    assert not (bulk_dir / "dedup_unlabelled_pairs.parquet").exists()
    assert not [p for p in bulk_dir.iterdir() if p.name.startswith(".bulk_snapshot")]
    assert overlay_path.read_bytes() == old_overlay


def test_bulk_snapshot_avoids_ram_read_skips_unchanged_and_falls_back_from_link_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    bulk_dir = tmp_path / "bulk"
    bulk_dir.mkdir()
    unchanged = bulk_dir / "unchanged.parquet"
    changed = bulk_dir / "changed.parquet"
    deleted = bulk_dir / "deleted.parquet"
    unchanged.write_bytes(b"UNCHANGED_DATA")
    changed.write_bytes(b"OLD_CHANGED_DATA")
    deleted.write_bytes(b"OLD_DELETED_DATA")
    unchanged_stat_before = unchanged.stat()

    orig_read_bytes = Path.read_bytes

    def forbid_bulk_read_bytes(self: Path) -> bytes:
        if self.parent == bulk_dir:
            raise AssertionError(f"BulkSnapshot must not read {self} into RAM")
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", forbid_bulk_read_bytes)

    snap = evidence.BulkSnapshot.capture(bulk_dir)
    assert hasattr(snap, "discard")
    # Simulate atomic Parquet replacement (`os.replace`) and stale deletion + fresh table creation
    tmp_changed = bulk_dir / "changed.parquet.part"
    tmp_changed.write_bytes(b"NEW_CHANGED_DATA")
    os.replace(tmp_changed, changed)
    deleted.unlink()
    added = bulk_dir / "added.parquet"
    added.write_bytes(b"NEW_ADDED_DATA")

    replaced_targets: list[Path] = []
    orig_replace = os.replace

    def track_replace(src: Any, dst: Any) -> None:
        replaced_targets.append(Path(dst))
        orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", track_replace)
    snap.restore(RuntimeError("boom"))
    # Unchanged file was neither read into RAM nor replaced via os.replace
    assert unchanged not in replaced_targets
    assert changed in replaced_targets and deleted in replaced_targets
    unchanged_stat_after = unchanged.stat()
    assert unchanged_stat_after.st_ino == unchanged_stat_before.st_ino
    assert unchanged_stat_after.st_mtime_ns == unchanged_stat_before.st_mtime_ns
    assert orig_read_bytes(unchanged) == b"UNCHANGED_DATA"
    assert orig_read_bytes(changed) == b"OLD_CHANGED_DATA"
    assert orig_read_bytes(deleted) == b"OLD_DELETED_DATA"
    assert not added.exists()
    assert not [p for p in bulk_dir.iterdir() if p.name.startswith(".bulk_snapshot")]

    # Fallback path when os.link raises OSError + .discard() cleanup on success
    def fail_link(src: Any, dst: Any) -> None:
        raise OSError("cross-device link not permitted")

    monkeypatch.setattr(os, "link", fail_link)
    snap2 = evidence.BulkSnapshot.capture(bulk_dir)
    snap2.discard()
    assert not [p for p in bulk_dir.iterdir() if p.name.startswith(".bulk_snapshot")]

    snap3 = evidence.BulkSnapshot.capture(bulk_dir)
    tmp_changed2 = bulk_dir / "changed.parquet.part"
    tmp_changed2.write_bytes(b"FALLBACK_NEW")
    os.replace(tmp_changed2, changed)
    deleted.unlink()
    unchanged_stat_fb_before = unchanged.stat()
    snap3.restore(RuntimeError("boom-fallback"))
    unchanged_stat_fb_after = unchanged.stat()
    assert unchanged_stat_fb_after.st_ino == unchanged_stat_fb_before.st_ino
    assert unchanged_stat_fb_after.st_mtime_ns == unchanged_stat_fb_before.st_mtime_ns
    assert orig_read_bytes(changed) == b"OLD_CHANGED_DATA"
    assert orig_read_bytes(deleted) == b"OLD_DELETED_DATA"
    assert not [p for p in bulk_dir.iterdir() if p.name.startswith(".bulk_snapshot")]


def test_probe_recovery_after_real_storage_close_failure_preserves_valid_run_records(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import sys

    tests_fit = Path(__file__).resolve().parent
    if str(tests_fit) not in sys.path:
        sys.path.insert(0, str(tests_fit))
    from test_probe_fit import world

    from curation.fit import probe
    from curation.probe.settings import ProbeSettings
    from curation.profile import load_profile, thaw
    from curation.storage import Storage
    from curation.storage.keys import REGISTRY
    from curation.storage.posix import PosixBackend

    cfg_path = configs / "probe.realstore.yaml"
    cfg_path.write_text(
        "extends: curation.dev.e2elarge.yaml\nconcepts:\n  probe:\n    enabled: true\n",
        encoding="utf-8",
    )
    cfg = load_profile(cfg_path, project_root=project)
    vals = thaw(cfg.values)
    data_root = project / vals["storage"]["data_root"]
    data_root.mkdir(parents=True, exist_ok=True)
    cal_name = ProbeSettings.from_config(cfg).calibrator_artifact
    cal_file = data_root / cal_name
    prior_cal = b'{"prior": "real-store-cal"}\n'
    cal_file.write_bytes(prior_cal)

    labels_path = project / "labels.parquet"
    pq.write_table(
        pa.table({"source_id": ["s"], "relative_path": ["a.jpg"], "label": [True], "split": ["dev"]}),
        labels_path,
    )
    rows = world(n=300, gap=1.0)
    monkeypatch.chdir(project)
    monkeypatch.setattr(
        Storage, "open_read_only", classmethod(lambda cls, *a, **kw: SimpleNamespace(close=lambda: None))
    )
    monkeypatch.setattr(probe, "collect_rows", lambda s, c, labels: rows)
    monkeypatch.setattr(probe, "_model_id", lambda s, c: "m-1")

    # Fault inside the real backend close on the first write Storage session; Storage.open and Storage.close stay real
    real_backend_close = PosixBackend.close
    fail_first = True

    def close_backend_with_fault(self: PosixBackend) -> None:
        nonlocal fail_first
        real_backend_close(self)
        if not getattr(self, "read_only", False) and fail_first:
            fail_first = False
            raise RuntimeError("injected real backend close fault")

    monkeypatch.setattr(PosixBackend, "close", close_backend_with_fault)

    with pytest.raises(Exception, match="injected real backend close fault"):
        probe.main(
            [
                "--profile",
                str(cfg_path),
                "--labels",
                str(labels_path),
                "--run-id",
                "real-rb",
                "--write-artifact",
            ]
        )

    assert cal_file.read_bytes() == prior_cal
    probe_records = sorted((data_root / REGISTRY / "storage" / "real-rb").glob("*.json"))
    assert len(probe_records) == 2
    assert len({p.stem for p in probe_records}) == 2
    for rec_path in probe_records:
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        assert rec["schema"] == "storage_probe.v1"
        assert rec["run_id"] == "real-rb"
        assert rec["process_id"] == rec_path.stem
        assert rec["capabilities"]["atomic_replace"]["status"] == "supported"
