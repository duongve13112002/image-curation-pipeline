"""S9 on a real posix `Storage`: the S8 stage runs first on the labelled `MemInputs` double (`world()`), then `run_export`
writes the manifests, the report and `latest.json`. Resume (no-op, export-only rebuild, republish of a partial publish),
stale decisions and both formats."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from s8_helpers import MemInputs, settings, world
from s9_helpers import decision_row, decisions_table, export_settings

from curation.decision import run_decisions
from curation.export import LATEST_KEY, read_manifest, run_export
from curation.export.errors import ExportPublishError
from curation.export.report import SAFETY_STATEMENT, source_report
from curation.export.run import STAGE
from stage_helpers import open_store

S8 = settings()


def _world() -> MemInputs:
    w = world()
    # the double's `vlm_calls` rows carry the warnings column of the real table
    w.vlm = [dict(r, warnings=["SCORING_FALLBACK", "PARAM_UNSUPPORTED"]) for r in w.vlm]
    return w


def _decided(root: Path) -> tuple[Any, MemInputs]:
    store, w = open_store(root), _world()
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    return store, w


def _state_bytes(root: Path, stage: str) -> dict[str, bytes]:
    base = root / "data" / "registry" / "state" / stage
    return {p.name: p.read_bytes() for p in sorted(base.glob("*.json"))}


def _data(root: Path) -> Path:
    return root / "data"


def _exports(root: Path) -> dict[Path, tuple[int, bytes]]:
    files = (p for p in (_data(root) / "exports").rglob("*") if p.is_file())
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in files}


def _latest(root: Path) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((_data(root) / LATEST_KEY).read_bytes())
    return doc


def test_oversize_report_is_refused_before_shard_commit(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import curation.export.run as export_run

    store, w = _decided(root)
    monkeypatch.setattr(export_run, "MAX_EXPORT_REPORT_BYTES", 1)
    with pytest.raises(ExportPublishError, match="report exceeds"):
        run_export(store, export_settings(), S8, w, run_id="r1")
    assert store.read_state("export", "all") is None


def test_manifests_report_and_latest_for_folder_and_free_style_sources(root: Path) -> None:
    store, w = _decided(root)
    summary = run_export(store, export_settings(), S8, w, run_id="r1")
    assert summary.status == "done", summary.text()
    latest = _latest(root)
    assert latest["layout"] == "exports_latest.v1" and latest["run_id"] == "r1"
    prefix = f"exports/r1/{latest['attempt_id']}"
    assert latest["manifests"] == {"a": f"{prefix}/a/manifest.parquet", "f": f"{prefix}/f/manifest.parquet"}
    assert latest["report"] == f"{prefix}/report.json"
    a = read_manifest(_data(root) / latest["manifests"]["a"])
    cols = (a[c].to_pylist() for c in ("relative_path", "remove", "tags", "outcome"))
    got = {p: (r, t, o) for p, r, t, o in zip(*cols, strict=True)}
    assert got == {
        "cats/1.jpg": (False, ["Cat", "Feline"], "keep"),
        "cats/2.jpg": (False, [], "no_match"),
        "cats/3.jpg": (True, [], "duplicate"),
        "dogs/1.jpg": (False, ["Dog"], "keep"),
        "dogs/2.jpg": (False, [], "review"),
        "notes.txt": (True, [], "non_image"),
        "dogs/3.jpg": (True, [], "reject"),
    }
    assert a["content_id"].to_pylist()[got_index(a, "notes.txt")] is None
    f = read_manifest(_data(root) / latest["manifests"]["f"])
    assert f["tags"].to_pylist() == [[], []] and f.schema.field("tags").type == pa.list_(pa.string())
    assert f["remove"].to_pylist() == [False, False]  # free/2 is `review`: kept by default (decision 65)
    for key, entry in latest["files"].items():
        assert (_data(root) / key).stat().st_size == entry["size"]
    report = json.loads((_data(root) / latest["report"]).read_bytes())
    # re-pinned by T-NOREVIEW: layout v2 adds the `uncertain` counts and fractions
    assert report["layout"] == "export_report.v2" and report["safety"] == SAFETY_STATEMENT
    ra = report["sources"]["a"]
    once = ("no_match", "duplicate", "review", "non_image", "reject")
    assert ra["outcomes"] == {"keep": 2, **dict.fromkeys(once, 1)}
    assert ra["kept_rows_per_tag"] == {"Cat": 1, "Feline": 1, "Dog": 1}
    assert ra["kept_rows_with_several_tags"] == 1 and ra["kept_untagged_rows"] == 2
    # T-ROOTFREE: the root's files are free-style (decision 307), the root is no folder of the health list
    assert [h["folder"] for h in ra["folder_health"]] == ["cats", "dogs"] and ra["recrawl"] == []
    rf = report["sources"]["f"]
    assert rf["folder_health"] is None and rf["kept_untagged_rows"] == 2
    assert report["review"]["rows"] == 2 and report["review"]["fraction"] == 2 / 9
    assert report["warnings"]["vlm_calls"] == {
        "SCORING_FALLBACK": 1,
        "PARAM_UNSUPPORTED": 1,
        "PROVIDER_REFUSED": 0,
        "QUOTA_EXHAUSTED": 0,
    }
    assert "No hash-based CSAM screening ran" in summary.text()


def got_index(table: pa.Table, path: str) -> int:
    return int(table["relative_path"].to_pylist().index(path))


def test_rerun_with_an_unchanged_profile_writes_nothing_even_under_a_new_run(root: Path) -> None:
    store, w = _decided(root)
    run_export(store, export_settings(), S8, w, run_id="r1")
    before, state = _exports(root), _state_bytes(root, STAGE)
    again = run_export(store, export_settings(), S8, w, run_id="r2")
    assert again.status == "resumed" and again.latest is not None and again.latest["run_id"] == "r1"
    assert _exports(root) == before and _state_bytes(root, STAGE) == state
    assert not (_data(root) / "exports" / "r2").exists()


def test_an_export_only_change_rebuilds_without_touching_s8_state(root: Path) -> None:
    store, w = _decided(root)
    run_export(store, export_settings(), S8, w, run_id="r1")
    s8_state, reads = _state_bytes(root, "decisions"), w.shard_reads
    changed = export_settings(remove__no_match=True, extra_columns=[])
    summary = run_export(store, changed, S8, w, run_id="r2")
    assert summary.status == "done"
    assert _state_bytes(root, "decisions") == s8_state and w.shard_reads == reads  # no stage before S9 ran
    a = read_manifest(_data(root) / _latest(root)["manifests"]["a"])
    assert a.column_names == ["relative_path", "remove", "tags", "uncertain", "generated_tags"]
    assert a["remove"].to_pylist()[got_index(a, "cats/2.jpg")] is True  # no_match now removed
    assert _latest(root)["run_id"] == "r2"


def test_a_partial_publish_is_republished_from_the_commit_without_rebuilding(root: Path) -> None:
    store, w = _decided(root)
    run_export(store, export_settings(), S8, w, run_id="r1")
    state = _state_bytes(root, STAGE)
    manifest_path = _data(root) / _latest(root)["manifests"]["a"]
    original = manifest_path.read_bytes()
    manifest_path.unlink()  # killed after the commit, or deleted by hand
    summary = run_export(store, export_settings(), S8, w, run_id="r3")
    assert summary.status == "republished" and summary.latest is not None and summary.latest["run_id"] == "r1"
    assert manifest_path.read_bytes() == original
    assert _state_bytes(root, STAGE) == state and not (_data(root) / "exports/r3").exists()
    # a lost or foreign `latest.json` is republished too
    (_data(root) / LATEST_KEY).write_bytes(b"{not json")
    assert run_export(store, export_settings(), S8, w, run_id="r3").status == "republished"
    doc = _latest(root)
    doc["attempt_id"] = "0" * 32
    (_data(root) / LATEST_KEY).write_text(json.dumps(doc), encoding="utf-8")
    assert run_export(store, export_settings(), S8, w, run_id="r3").status == "republished"
    assert run_export(store, export_settings(), S8, w, run_id="r3").status == "resumed"


@pytest.mark.parametrize("damage", ["truncated", "same_size_altered"])
@pytest.mark.parametrize("name", ["a", "report"])
def test_a_damaged_published_file_is_republished_from_the_commit(root: Path, damage: str, name: str) -> None:
    store, w = _decided(root)
    run_export(store, export_settings(), S8, w, run_id="r1")
    latest = _latest(root)
    path, state = (
        _data(root) / (latest["report"] if name == "report" else latest["manifests"][name]),
        _state_bytes(root, STAGE),
    )
    original = path.read_bytes()
    if damage == "truncated":
        path.write_bytes(original[:-7])
    else:  # one byte flipped in the middle: the size check alone cannot see it
        mid = len(original) // 2
        path.write_bytes(original[:mid] + bytes([original[mid] ^ 0xFF]) + original[mid + 1 :])
        assert path.stat().st_size == len(original)
    summary = run_export(store, export_settings(), S8, w, run_id="r2")
    assert summary.status == "republished"
    assert path.read_bytes() == original and _state_bytes(root, STAGE) == state
    assert run_export(store, export_settings(), S8, w, run_id="r2").status == "resumed"


def test_new_decisions_rebuild_the_export(root: Path) -> None:
    store, w = _decided(root)
    first = run_export(store, export_settings(), S8, w, run_id="r1")
    w.digest += "+verdicts"  # an earlier stage was rerun: S8 recomputes, S9 must follow
    assert run_decisions(store, S8, w, run_id="r2").status == "done"
    second = run_export(store, export_settings(), S8, w, run_id="r2")
    assert second.status == "done" and first.latest and second.latest
    assert second.latest["input_digest"] != first.latest["input_digest"]


def test_stale_decisions_make_s9_not_run_and_write_nothing(root: Path) -> None:
    store, w = _decided(root)
    w.digest += "+changed"
    summary = run_export(store, export_settings(), S8, w, run_id="r1")
    assert summary.status == "not_run" and "run `decide` first" in summary.detail
    assert not (_data(root) / "exports").exists()


def test_arrow_format_end_to_end(root: Path) -> None:
    store, w = _decided(root)
    s = export_settings(format="arrow")
    assert run_export(store, s, S8, w, run_id="r1").status == "done"
    path = _data(root) / _latest(root)["manifests"]["a"]
    assert path.read_bytes()[:6] == b"ARROW1"
    assert read_manifest(path).num_rows == 7 and _latest(root)["format"] == "arrow"


def test_remove_flags_override_reaches_the_published_manifest(root: Path) -> None:
    store, w = _decided(root)
    run_export(store, export_settings(remove__flags=["blur"]), S8, w, run_id="r1")
    f = read_manifest(_data(root) / _latest(root)["manifests"]["f"])
    assert f["remove"].to_pylist() == [True, False]  # free/1 is kept with the `blur` flag


def test_folder_health_and_recrawl_list_come_from_folder_unhealthy_reasons() -> None:
    rows = [
        decision_row("bad/1.jpg", "review", reasons=["FOLDER_UNHEALTHY"]),
        decision_row("bad/2.jpg", "keep", ["Bad"]),
        decision_row("good/1.jpg", "keep", ["Good"]),
        decision_row("top.jpg", "no_match", reasons=["NO_MATCH"]),
    ]
    table = decisions_table(rows)
    remove = pa.array([False, False, False, False])
    none = pa.array([[]] * 4, pa.list_(pa.string()))
    rep = source_report(
        "folder", table, remove, pa.array([False, True, False, False]), none, generated_concepts=0
    )
    assert rep["recrawl"] == ["bad"] and rep["uncertain"] == 1  # T-NOREVIEW: the manifest column, counted
    assert rep["folder_health"] == [  # `top.jpg` sits in the root: free-style, no folder row (decision 307)
        {"folder": "bad", "rows": 2, "kept": 2, "unhealthy_rows": 1, "outcomes": {"keep": 1, "review": 1}},
        {"folder": "good", "rows": 1, "kept": 1, "unhealthy_rows": 0, "outcomes": {"keep": 1}},
    ]
    assert source_report("free_style", table, remove, remove, none, generated_concepts=0)["recrawl"] is None


def test_the_report_counts_generated_concepts_and_the_kept_rows_with_generated_tags() -> None:
    """T-CTXGEN: `generated_concepts` as given; per-tag and per-row counts only over kept rows."""
    rows = [decision_row("a/1.jpg", "keep", ["Cat", "Pet"]), decision_row("a/2.jpg", "keep", ["Cat"])]
    rows.append(decision_row("b/1.jpg", "keep", ["Dog"]))
    gen = pa.array([["Cat"], ["Cat"], []], pa.list_(pa.string()))
    rep = source_report(
        "folder",
        decisions_table(rows),
        pa.array([False, True, False]),
        pa.array([False] * 3),
        gen,
        generated_concepts=2,
    )
    assert rep["generated_concepts"] == 2
    assert rep["kept_rows_per_generated_tag"] == {"Cat": 1} and rep["kept_rows_with_generated_tags"] == 1


def test_the_decision_307_export_code_version_changes_the_stage_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-ROOTFREE: an `export.v2` shard (the root listed as a folder in the report) never resumes under `export.v3`;
    T-CTXGEN: nor an `export.v3` shard (no `generated_tags` column) under `export.v4`."""
    from curation.export import settings as export_settings_module

    assert export_settings_module.CODE_VERSION == b"export.v4"
    now = export_settings().stage_hash
    monkeypatch.setattr(export_settings_module, "CODE_VERSION", b"export.v3")
    assert export_settings().stage_hash != now
