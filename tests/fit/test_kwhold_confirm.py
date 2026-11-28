"""T-KWHOLD (decisions 549, 564, 566): the score-only confirmation of a frozen cut reads one fresh test split once."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.fit.pairs import POP_GOLD, POP_USER_VERDICT, VlmRow
from curation.fit.vlm_confirm import (
    CONFIRMED,
    INSUFFICIENT,
    REJECTED,
    ConfirmRefused,
    freeze_of,
    prepare,
    split_digest,
)
from curation.fit.vlm_confirm import (
    confirm_once as confirm_verified,
)
from curation.router.artifact import body_sha256
from curation.vlm.stage_calibration import KEY_FIELDS

KEY = ("structured_answer", "anthropic", "m", None, "keyword_visibility_abcd_v0", 1024, "original", "keyword")
LEVEL = 91 / 93


def artifact(root: Path, level: float = LEVEL) -> tuple[Path, str]:
    names = ("scoring_mode", "provider", "model_id", "model_revision", "prompt_id", "image_max_side", "image_source",
             "request_kind")  # fmt: skip
    doc: dict[str, Any] = {
        "schema": "vlm_calibration.v1",
        "identity": {"fit_id": "f", "evidence_report": "e.md"},
        "entries": [
            {"key": dict(zip(names, KEY, strict=True)), "method": "isotonic",
             "x": [0.0, 0.5, 0.51, 0.9, 0.91, 1.0], "y": [0.0, 0.0, level, level, 1.0, 1.0]}
        ],
    }  # fmt: skip
    doc["sha256"] = body_sha256(doc)
    path = root / "cal.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path, doc["sha256"]


def freeze(root: Path, **over: Any) -> Any:
    _, sha = artifact(root)
    raw = {
        "artifact": "cal.json", "artifact_sha256": sha, "request_kind": "keyword", "cut": LEVEL,
        "precision_min": 0.99, "confirm": "point_estimate", "min_rows_at_cut": 10, "marker_dir": "markers",
        "calibration_key": dict(zip(KEY_FIELDS, KEY, strict=True)),
        "interval_method": "wilson", "interval_confidence": 0.95,
        "heldout_build_sha256": "sha256:" + "0" * 64,
        "heldout_label_table": "built.parquet",
        "heldout_key_sha256": "sha256:" + "1" * 64,
        "exclusion_tables": {name: {"path": name + ".parquet", "sha256": "sha256:" + "2" * 64}
                             for name in ("main", "x2", "h2")},
        "exclusion_ccal": {"profile": "old.yaml", "scenarios": ["old"], "sha256": "sha256:" + "3" * 64},
        "exclusions_unavailable": {"calx": "No surviving item list"},
    }  # fmt: skip
    return freeze_of({**raw, **over}, root)


def confirm_once(rows: Any, f: Any, method: str, confidence: float, run_id: str) -> dict[str, Any]:
    """Scoring unit double: provenance integration is exercised separately."""
    allowed = {(r.source_id, r.content_id) for r in rows}
    with patch("curation.fit.vlm_confirm.verify_provenance", return_value=allowed):
        return confirm_verified(rows, f, method, confidence, run_id, store=object(), scenarios=["fresh-hold"])


def row(i: int, raw: float, label: bool, **over: Any) -> VlmRow:
    values: dict[str, Any] = dict(
        source_id="fresh-hold", content_id=f"sha256:{i:064x}", split="test", role="keyword_scorer", kind="keyword",
        key=KEY, raw=raw, label=label, population=POP_GOLD, keyword=f"k{i}", ask_key=f"a{i}",
    )  # fmt: skip
    values.update(over)
    return VlmRow(**values)


def fresh(present_top: int, absent_top: int, mid: int = 5, low: int = 5) -> list[VlmRow]:
    """`present_top + absent_top` rows at the top level (raw 0.95), `mid` at the cut's level (raw 0.7, all present) and
    `low` below the cut (raw 0.2, absent)."""
    out, i = [], 0
    for n, raw, label in (
        (present_top, 0.95, True),
        (absent_top, 0.95, False),
        (mid, 0.7, True),
        (low, 0.2, False),
    ):
        for _ in range(n):
            out.append(row(i, raw, label))
            i += 1
    return out


def test_confirmation_uses_s7_cut_tolerance(tmp_path: Path) -> None:
    f = freeze(tmp_path, min_rows_at_cut=1)
    # Interpolation just below the frozen level is still accepted by S7.
    r = row(1, 0.51 - 1e-12, True)
    assert confirm_once([r], f, "wilson", 0.95, "r")["rows_at_cut"] == 1


def test_direct_confirmation_refuses_unverified_build(tmp_path: Path) -> None:
    f = freeze(tmp_path, min_rows_at_cut=1)
    with pytest.raises(ConfirmRefused, match="build|provenance"):
        confirm_verified([row(1, 0.95, True)], f, "wilson", 0.95, "r")


@pytest.mark.parametrize(
    "override",
    [
        {"exclusion_tables": {}},
        {
            "exclusion_tables": {
                n: {"path": "../outside", "sha256": "fit_from_build"} for n in ("main", "x2", "h2")
            }
        },
        {"exclusion_tables": {n: {"path": n, "sha256": "bad"} for n in ("main", "x2", "h2")}},
        {"exclusion_ccal": {"profile": "old", "scenarios": [], "sha256": "fit_from_build"}},
        {"exclusion_ccal": {"profile": "old", "scenarios": ["a", "a"], "sha256": "fit_from_build"}},
        {"exclusion_ccal": {"profile": "../outside", "scenarios": ["a"], "sha256": "fit_from_build"}},
        {"exclusion_ccal": {"profile": "old", "scenarios": ["a"], "sha256": "bad"}},
        {"exclusions_unavailable": {}},
        {"exclusions_unavailable": {"calx": " "}},
    ],
)
def test_exclusion_configuration_refuses_bad_values(tmp_path: Path, override: dict[str, Any]) -> None:
    with pytest.raises(ConfirmRefused):
        freeze(tmp_path, **override)


@pytest.mark.parametrize("source", ["main", "x2", "h2", "ccal"])
def test_each_exclusion_sentinel_refuses_before_build_read(tmp_path: Path, source: str) -> None:
    tables = {
        n: {"path": n, "sha256": "fit_from_build" if source == n else "sha256:" + "a" * 64}
        for n in ("main", "x2", "h2")
    }
    ccal = {
        "profile": "old",
        "scenarios": ["old"],
        "sha256": "fit_from_build" if source == "ccal" else "sha256:" + "b" * 64,
    }
    f = freeze(tmp_path, exclusion_tables=tables, exclusion_ccal=ccal)
    with pytest.raises(ConfirmRefused, match="fit_from_build"):
        confirm_verified(
            lambda: pytest.fail("answers read"),
            f,
            "wilson",
            0.95,
            "r",
            store=object(),
            scenarios=["fresh-hold"],
        )


@pytest.mark.parametrize(
    "index,value",
    [
        (0, "logprobs"),
        (1, "other-provider"),
        (2, "other-model"),
        (3, "revision"),
        (4, "other-prompt"),
        (5, 512),
        (6, "thumbnail"),
        (7, "own"),
    ],
)
def test_calibration_key_fields_override_and_refuse_mismatch(tmp_path: Path, index: int, value: Any) -> None:
    new = list(KEY)
    new[index] = value
    key = tuple(new)
    path, _ = artifact(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"][0]["key"] = dict(zip(KEY_FIELDS, key, strict=True))
    doc["sha256"] = body_sha256(doc)
    f = freeze(
        tmp_path,
        artifact_sha256=doc["sha256"],
        request_kind=key[-1],
        calibration_key=dict(zip(KEY_FIELDS, key, strict=True)),
    )
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert prepare([row(1, 0.95, True, key=key, kind=key[-1])], f).key == key
    with pytest.raises(ConfirmRefused):
        prepare([row(1, 0.95, True, key=KEY, kind=key[-1])], f)


def test_artifact_path_digest_cut_and_marker_overrides(tmp_path: Path) -> None:
    path, sha = artifact(tmp_path, level=0.97)
    content = path.read_text(encoding="utf-8")
    f = freeze(
        tmp_path,
        artifact="alternate.json",
        artifact_sha256=sha,
        cut=0.97,
        marker_dir="different",
        min_rows_at_cut=1,
    )
    (tmp_path / "alternate.json").write_text(content, encoding="utf-8")
    assert confirm_once([row(1, 0.7, True)], f, "wilson", 0.95, "r")["cut"] == 0.97
    assert (tmp_path / "different/cohort-reservation.json").is_file()
    (tmp_path / "alternate.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfirmRefused):
        prepare([row(1, 0.7, True)], f)


@pytest.mark.parametrize("out", ["wrong.json", "../outside.parquet", "existing.parquet"])
def test_cli_refuses_invalid_or_existing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, out: str
) -> None:
    from curation.fit import vlm_confirm

    f = freeze(tmp_path)
    monkeypatch.setattr(vlm_confirm, "load_freeze", lambda *_: f)
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: pytest.fail("profile opened"))
    (tmp_path / "existing.parquet").touch()
    args = [
        "--profile",
        "p",
        "--project-root",
        str(tmp_path),
        "--freeze",
        "f",
        "--scenario",
        "s",
        "--run-id",
        "r",
        "--out",
        out,
    ]
    assert vlm_confirm.main(args) == 2


@pytest.mark.parametrize(
    "option,value",
    [("--run-id", ""), ("--scenario", ""), ("--freeze", "../outside"), ("--profile", "../outside")],
)
def test_cli_refuses_invalid_identity_or_input_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str, value: str
) -> None:
    from curation.fit import vlm_confirm

    monkeypatch.setattr(vlm_confirm, "load_freeze", lambda *_: pytest.fail("freeze opened"))
    args = [
        "--profile",
        "p",
        "--project-root",
        str(tmp_path),
        "--freeze",
        "f",
        "--scenario",
        "s",
        "--run-id",
        "r",
        "--out",
        "out.parquet",
    ]
    args[args.index(option) + 1] = value
    assert vlm_confirm.main(args) == 2


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "build",
        "key",
        "excluded",
        "excluded_main",
        "excluded_h2",
        "excluded_ccal",
        "ccal",
        "scored",
        "table_digest",
    ],
)
def test_direct_confirmation_verifies_sources_before_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str | None
) -> None:
    import hashlib

    import pyarrow as pa
    import pyarrow.parquet as pq

    from curation.fit import inputs
    from curation.storage import Storage, StorageSettings

    h = f"{1:064x}"
    table = tmp_path / "built.parquet"
    pq.write_table(
        pa.table(
            {
                "source_item_id": ["item"],
                "sha256": [h],
                "source_id": ["fresh-hold"],
                "split": ["held_out"],
                "config_hash": ["build"],
            }
        ),
        table,
    )
    (tmp_path / "build_state.json").write_text(json.dumps({"spec_digest": "build"}), encoding="utf-8")
    (tmp_path / "build_report.json").write_text(
        json.dumps({"spec_digest": "build", "side": "held_out", "label_rows": 1}), encoding="utf-8"
    )
    build_sha = "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest()
    sources = {}
    for name in ("main", "x2", "h2"):
        path = tmp_path / f"{name}.parquet"
        overlaps = {"excluded": "x2", "excluded_main": "main", "excluded_h2": "h2"}
        pq.write_table(pa.table({"sha256": [h if overlaps.get(failure or "") == name else "a" * 64]}), path)
        sources[name] = {
            "path": path.name,
            "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    old_ids = ["sha256:" + (h if failure == "excluded_ccal" else "b" * 64)]
    old_sha = "sha256:" + hashlib.sha256(json.dumps(old_ids, separators=(",", ":")).encode()).hexdigest()
    f = freeze(
        tmp_path,
        min_rows_at_cut=1,
        heldout_build_sha256=build_sha,
        heldout_key_sha256="sha256:" + "c" * 64,
        exclusion_tables=sources,
        exclusion_ccal={"profile": "old.yaml", "scenarios": ["old"], "sha256": old_sha},
    )
    key = SimpleNamespace(
        files=[
            {"role": "image", "source_relative_path": "other" if failure == "key" else "item", "sha256": h}
        ]
    )
    monkeypatch.setattr("curation.ground_truth.load_scenario", lambda *a: key)
    monkeypatch.setattr("experiments.e2elarge.install.digest", lambda *a: "c" * 64)
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: object())
    monkeypatch.setattr(StorageSettings, "from_config", lambda *a, **k: object())
    monkeypatch.setattr(Storage, "open_read_only", lambda *a, **k: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(
        inputs,
        "_read_files",
        lambda *a: (
            [{"content_id": "sha256:" + "d" * 64}] if failure == "ccal" else [{"content_id": old_ids[0]}]
        ),
    )
    if failure == "build":
        changed = pq.read_table(table)
        pq.write_table(changed, table, compression="gzip")
    if failure == "table_digest":
        (tmp_path / "main.parquet").write_bytes(b"changed")
    reads: list[bool] = []

    def load() -> list[VlmRow]:
        reads.append(True)
        return [row(2 if failure == "scored" else 1, 0.95, True)]

    if failure:
        with pytest.raises(ConfirmRefused):
            confirm_verified(load, f, "wilson", 0.95, "r", store=object(), scenarios=["fresh-hold"])
        assert reads == ([True] if failure == "scored" else [])
    else:
        result = confirm_verified(load, f, "wilson", 0.95, "r", store=object(), scenarios=["fresh-hold"])
        assert reads == [True] and result["exclusions_unavailable"]["calx"] == "No surviving item list"
        from curation.fit.vlm_confirm import write_report

        write_report(tmp_path / "report.parquet", result)
        assert pq.read_table(tmp_path / "report.parquet").to_pylist()[0]["exclusions_unavailable"]["calx"]


def test_confirmation_refuses_unknown_calibration_method(tmp_path: Path) -> None:
    path, _ = artifact(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["entries"][0] = {"key": doc["entries"][0]["key"], "method": "unknown", "a": 1, "b": 0}
    doc["sha256"] = body_sha256(doc)
    path.write_text(json.dumps(doc), encoding="utf-8")
    # freeze() writes its own valid artifact, so construct the freeze before replacing it.
    f = freeze(tmp_path, artifact_sha256=doc["sha256"])
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ConfirmRefused):
        prepare([row(1, 0.5, True)], f)


def test_confirmation_requires_the_frozen_calibration_key(tmp_path: Path) -> None:
    other = (*KEY[:4], "other_prompt", *KEY[5:])
    path, _ = artifact(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    entry = {**doc["entries"][0], "key": dict(zip(KEY_FIELDS, other, strict=True))}
    doc["entries"].append(entry)
    doc["sha256"] = body_sha256(doc)
    f = freeze(tmp_path, artifact_sha256=doc["sha256"])
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ConfirmRefused, match="frozen.*key"):
        prepare([row(1, 0.7, True, key=other)], f)


@pytest.mark.parametrize("field", ["user_verdicts_file", "vlm_label_exclusions_file"])
def test_confirmation_refuses_corrections_before_loading_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    from curation.fit import vlm_confirm
    from curation.fit.cal_settings import CalSettings
    from curation.storage import Storage, StorageSettings

    settings = {"user_verdicts_file": None, "vlm_label_exclusions_file": None, "interval_method": "wilson", "confidence": 0.95, field: "corrections.parquet"}  # fmt: skip
    monkeypatch.setattr(vlm_confirm, "load_freeze", lambda *_: freeze(tmp_path))
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: object())
    monkeypatch.setattr(CalSettings, "from_config", lambda *a, **k: SimpleNamespace(**settings))
    monkeypatch.setattr(StorageSettings, "from_config", lambda *a, **k: object())
    monkeypatch.setattr(Storage, "open_read_only", lambda *a, **k: pytest.fail("rows could be loaded"))
    args = ["--profile", "p", "--project-root", str(tmp_path), "--freeze", "f", "--scenario", "s", "--run-id", "r", "--out", "out.parquet"]  # fmt: skip
    assert vlm_confirm.main(args) == 2


def test_second_cli_read_is_refused_before_loading_changed_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.fit import cal_inputs, vlm_confirm
    from curation.fit.cal_settings import CalSettings
    from curation.storage import Storage, StorageSettings

    f = freeze(tmp_path, min_rows_at_cut=1)
    monkeypatch.setattr(vlm_confirm, "load_freeze", lambda *_: f)
    monkeypatch.setattr(vlm_confirm, "verified_build", lambda *a: [{"source_item_id": "i", "source_id": "fresh-hold", "sha256": f"{1:064x}"}])  # fmt: skip
    monkeypatch.setattr(vlm_confirm, "verify_installed_key", lambda *a: None)
    monkeypatch.setattr(vlm_confirm, "verify_provenance", lambda *a: {("fresh-hold", f"sha256:{1:064x}")})
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: object())
    settings = SimpleNamespace(user_verdicts_file=None, vlm_label_exclusions_file=None,
                               interval_method="wilson", confidence=0.95)  # fmt: skip
    monkeypatch.setattr(CalSettings, "from_config", lambda *a, **k: settings)
    monkeypatch.setattr(StorageSettings, "from_config", lambda *a, **k: object())
    monkeypatch.setattr(Storage, "open_read_only", lambda *a, **k: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(
        cal_inputs, "load_cal_inputs", lambda *a, **k: SimpleNamespace(vlm=[row(1, 0.95, True)])
    )
    args = ["--profile", "p", "--project-root", str(tmp_path), "--freeze", "f", "--scenario", "s", "--run-id", "r", "--out", "one.parquet"]  # fmt: skip
    assert vlm_confirm.main(args) == 0
    monkeypatch.setattr(cal_inputs, "load_cal_inputs", lambda *a, **k: pytest.fail("second read"))
    args[-1] = "two.parquet"
    assert vlm_confirm.main(args) == 2


def test_confirmation_persists_metric_and_reliability_as_parquet(tmp_path: Path) -> None:
    import pyarrow.parquet as pq

    from curation.fit import vlm_confirm

    f = freeze(tmp_path, min_rows_at_cut=1)
    result = confirm_once([row(1, 0.95, True)], f, "wilson", 0.95, "r")
    output = tmp_path / "result.parquet"
    vlm_confirm.write_report(output, result)
    assert pq.read_table(output).to_pylist()[0]["rows_at_cut"] == 1
    levels = pq.read_table(tmp_path / "result.reliability.parquet").to_pylist()
    assert len(levels) == 1 and levels[0]["n"] == 1


@pytest.mark.parametrize(("method", "confidence"), [("normal", 0.95), ("wilson", 0.9)])
def test_confirmation_refuses_intervals_other_than_the_freeze(
    tmp_path: Path, method: str, confidence: float
) -> None:
    with pytest.raises(ConfirmRefused, match="interval"):
        confirm_once([row(1, 0.95, True)], freeze(tmp_path), method, confidence, "r")


def test_in_memory_confirmation_refuses_changed_answers_of_reserved_cohort(tmp_path: Path) -> None:
    f = freeze(tmp_path, min_rows_at_cut=1)
    confirm_once([row(1, 0.95, True)], f, "wilson", 0.95, "first")
    with pytest.raises(ConfirmRefused, match="read already"):
        confirm_once([row(1, 0.7, False)], f, "wilson", 0.95, "second")


def test_interval_override_and_invalid_freeze_values(tmp_path: Path) -> None:
    f = freeze(tmp_path, interval_method="normal", interval_confidence=0.9)
    result = confirm_once([row(1, 0.95, True)], f, "normal", 0.9, "r")
    assert result["interval"] == {"method": "normal", "confidence": 0.9}
    for over in ({"interval_method": "unknown"}, {"interval_confidence": 1}, {"interval_confidence": True}):
        with pytest.raises(ConfirmRefused):
            freeze(tmp_path, **over)


def test_a_cut_that_holds_is_confirmed_and_counts_the_level_at_the_cut(tmp_path: Path) -> None:
    got = confirm_once(fresh(995, 0), freeze(tmp_path), "wilson", 0.95, "r1")
    assert got["status"] == CONFIRMED and got["rows_at_cut"] == 1000 and got["metric"]["k"] == 1000
    assert got["rows"] == 1005 and got["labels"].startswith("uncorrected")
    levels = {r["level"]: (r["k"], r["n"]) for r in got["reliability"]}
    assert levels == {0.0: (0, 5), LEVEL: (5, 5), 1.0: (995, 995)}
    assert 0 < got["metric"]["lower"] < got["metric"]["upper"] <= 1


def test_the_point_estimate_rule_decides_at_the_boundary(tmp_path: Path) -> None:
    assert (
        confirm_once(fresh(985, 10), freeze(tmp_path, marker_dir="a"), "wilson", 0.95, "a")["status"]
        == CONFIRMED
    )  # 990/1000
    assert (
        confirm_once(fresh(984, 11), freeze(tmp_path, marker_dir="b"), "wilson", 0.95, "b")["status"]
        == REJECTED
    )  # 989/1000
    lower = confirm_once(
        fresh(985, 10, mid=6), freeze(tmp_path, confirm="ci_lower", marker_dir="c"), "wilson", 0.95, "c"
    )
    assert lower["status"] == REJECTED and lower["rule_met"] is False  # Wilson lower bound < 0.99


def test_fewer_rows_than_the_floor_are_insufficient(tmp_path: Path) -> None:
    got = confirm_once(fresh(5, 0), freeze(tmp_path, min_rows_at_cut=1000), "wilson", 0.95, "r")
    assert got["status"] == INSUFFICIENT and got["rule_met"] is True and got["rows_at_cut"] == 10


def test_a_second_read_of_the_frozen_cohort_is_refused_even_after_rows_change(tmp_path: Path) -> None:
    f = freeze(tmp_path)
    confirm_once(fresh(20, 0), f, "wilson", 0.95, "r1")
    with pytest.raises(ConfirmRefused, match="read already"):
        confirm_once(list(reversed(fresh(20, 0))), f, "wilson", 0.95, "r2")  # order-free digest
    with pytest.raises(ConfirmRefused, match="read already"):
        confirm_once(fresh(21, 0), f, "wilson", 0.95, "r3")
    assert len(list((tmp_path / "markers").iterdir())) == 1


def test_a_refusal_writes_no_marker(tmp_path: Path) -> None:
    f = freeze(tmp_path, cut=0.978495)  # the printed value, not the map's level
    with pytest.raises(ConfirmRefused, match="not a level"):
        confirm_once(fresh(20, 0), f, "wilson", 0.95, "r")
    assert not (tmp_path / "markers").exists() or not list((tmp_path / "markers").iterdir())


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda rs: [*rs, row(999, 0.95, True, split="dev")], "test"),
        (lambda rs: [*rs, row(999, 0.95, True, population=POP_USER_VERDICT)], "uncorrected"),
        (lambda rs: [*rs, row(999, 0.95, True, key=(*KEY[:-1], "other"))], "keys"),
        (
            lambda rs: [row(i, r.raw, r.label, key=(*KEY[:-1], "other")) for i, r in enumerate(rs)],
            "frozen.*key",
        ),
        (lambda rs: [], "no answered rows"),
    ],
)
def test_rows_that_are_not_one_fresh_test_split_are_refused(tmp_path: Path, change: Any, match: str) -> None:
    with pytest.raises(ConfirmRefused, match=match):
        prepare(change(fresh(10, 0)), freeze(tmp_path))


def test_an_artifact_of_another_digest_is_refused(tmp_path: Path) -> None:
    f = freeze(tmp_path)
    artifact(tmp_path, level=0.97)  # rewritten with another map: its digest moves
    with pytest.raises(ConfirmRefused, match="body digest"):
        prepare(fresh(10, 0), f)


@pytest.mark.parametrize(
    "over",
    [
        {"cut": 0}, {"cut": 1.5}, {"cut": True}, {"precision_min": "0.99"}, {"confirm": "majority"},
        {"min_rows_at_cut": 0}, {"min_rows_at_cut": 1.5}, {"request_kind": "router"},
        {"artifact_sha256": "d38d2a56"}, {"artifact": "../out.json"}, {"marker_dir": ""}, {"extra": 1},
        {"heldout_build_sha256": "bad"}, {"heldout_key_sha256": "bad"}, {"heldout_label_table": "../outside"},
    ],
)  # fmt: skip
def test_a_bad_freeze_value_is_refused(tmp_path: Path, over: dict[str, Any]) -> None:
    with pytest.raises(ConfirmRefused):
        freeze(tmp_path, **over)


@pytest.mark.parametrize(
    "key",
    [
        "artifact",
        "cut",
        "confirm",
        "min_rows_at_cut",
        "marker_dir",
        "calibration_key",
        "interval_method",
        "interval_confidence",
        "heldout_build_sha256",
        "heldout_label_table",
        "heldout_key_sha256",
        "exclusion_tables",
        "exclusion_ccal",
        "exclusions_unavailable",
    ],
)
def test_a_missing_freeze_key_is_refused(tmp_path: Path, key: str) -> None:
    _, sha = artifact(tmp_path)
    raw = {"artifact": "cal.json", "artifact_sha256": sha, "request_kind": "keyword", "cut": LEVEL, "precision_min": 0.99,
           "confirm": "point_estimate", "min_rows_at_cut": 10, "marker_dir": "m",
           "calibration_key": dict(zip(KEY_FIELDS, KEY, strict=True)), "interval_method": "wilson",
           "interval_confidence": 0.95, "heldout_build_sha256": "sha256:" + "0" * 64,
           "heldout_label_table": "built.parquet", "heldout_key_sha256": "sha256:" + "1" * 64,
           "exclusion_tables": {n: {"path": n, "sha256": "fit_from_build"} for n in ("main", "x2", "h2")},
           "exclusion_ccal": {"profile": "old", "scenarios": ["old"], "sha256": "fit_from_build"},
           "exclusions_unavailable": {"calx": "unavailable"}}  # fmt: skip
    del raw[key]
    with pytest.raises(ConfirmRefused, match=key):
        freeze_of(raw, tmp_path)


def test_a_non_default_floor_and_target_reach_the_decision(tmp_path: Path) -> None:
    got = confirm_once(
        fresh(90, 10), freeze(tmp_path, precision_min=0.9, min_rows_at_cut=50), "wilson", 0.95, "r"
    )
    assert got["status"] == CONFIRMED and got["precision_min"] == 0.9 and got["min_rows_at_cut"] == 50


@settings(max_examples=60, derandomize=True, deadline=None)
@given(st.lists(st.tuples(st.floats(0, 1), st.booleans()), min_size=1, max_size=30))
def test_split_digest_is_order_free_and_moves_with_a_label(pairs: list[tuple[float, bool]]) -> None:
    rs = [row(i, raw, label) for i, (raw, label) in enumerate(pairs)]
    assert split_digest(rs) == split_digest(list(reversed(rs)))
    flipped = [*rs[:-1], row(len(rs) - 1, rs[-1].raw, not rs[-1].label)]
    assert split_digest(flipped) != split_digest(rs)


def test_the_shipped_freeze_file_holds_the_frozen_values() -> None:
    from curation.fit.vlm_confirm import load_freeze

    repo = Path(__file__).resolve().parents[2]
    f = load_freeze(repo / "experiments" / "e2elarge" / "kwhold.freeze.yaml", repo)
    assert f.cut == 91 / 93 and f.precision_min == 0.99 and f.confirm == "point_estimate"
    assert f.min_rows_at_cut == 1000 and f.request_kind == "keyword"
    assert f.artifact_sha256 == "sha256:d38d2a563ef1f2bc6f303859ffd5b680f99cbb7c459615423d4d34fc982630bc"


def test_unbuilt_frozen_cohort_is_refused_before_any_input_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.fit import vlm_confirm

    repo = Path(__file__).resolve().parents[2]
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: pytest.fail("profile opened"))
    args = ["--profile", "p", "--project-root", str(repo), "--freeze", str(repo / "experiments/e2elarge/kwhold.freeze.yaml"), "--scenario", "s", "--run-id", "r", "--out", str(tmp_path / "report.parquet")]  # fmt: skip
    assert vlm_confirm.main(args) == 2


def test_build_identity_refuses_changed_bytes_and_non_held_out_rows(tmp_path: Path) -> None:
    import hashlib

    import pyarrow as pa
    import pyarrow.parquet as pq

    from curation.fit import vlm_confirm

    table = tmp_path / "built.parquet"
    pq.write_table(pa.table({"source_item_id": ["old/a"], "sha256": ["a" * 64], "source_id": ["fresh-hold"], "split": ["calibration"], "config_hash": ["build"]}), table)  # fmt: skip
    sha = "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest()
    with pytest.raises(ConfirmRefused, match="held.out"):
        vlm_confirm.verified_build(table, sha, ["fresh-hold"])
    with pytest.raises(ConfirmRefused, match="digest"):
        vlm_confirm.verified_build(table, "sha256:" + "0" * 64, ["fresh-hold"])

    pq.write_table(pa.table({"source_item_id": ["old/a"], "sha256": ["a" * 64], "source_id": ["fresh-hold"], "split": ["held_out"], "config_hash": ["build"]}), table)  # fmt: skip
    (tmp_path / "build_state.json").write_text(json.dumps({"spec_digest": "build"}), encoding="utf-8")
    (tmp_path / "build_report.json").write_text(json.dumps({"spec_digest": "build", "side": "held_out", "label_rows": 1}), encoding="utf-8")  # fmt: skip
    new_sha = "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest()
    assert vlm_confirm.verified_build(table, new_sha, ["fresh-hold"])[0]["source_item_id"] == "old/a"
    with pytest.raises(ConfirmRefused, match="scenario"):
        vlm_confirm.verified_build(table, new_sha, ["old-cal"])


def test_installed_key_must_match_frozen_digest_and_build_items(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.fit import vlm_confirm

    key = SimpleNamespace(files=[{"role": "image", "source_relative_path": "old/a", "sha256": "a" * 64}])
    monkeypatch.setattr("curation.ground_truth.load_scenario", lambda *a: key)
    monkeypatch.setattr("experiments.e2elarge.install.digest", lambda *a: "b" * 64)
    build = [{"source_item_id": "old/a", "sha256": "a" * 64}]
    vlm_confirm.verify_installed_key(object(), "fresh-hold", "sha256:" + "b" * 64, build)
    with pytest.raises(ConfirmRefused):
        vlm_confirm.verify_installed_key(object(), "fresh-hold", "sha256:" + "c" * 64, build)
    with pytest.raises(ConfirmRefused):
        vlm_confirm.verify_installed_key(object(), "fresh-hold", "sha256:" + "b" * 64, [{"source_item_id": "old/b", "sha256": "a" * 64}])  # fmt: skip


def test_foreign_installed_key_is_refused_before_answers_are_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.fit import cal_inputs, vlm_confirm
    from curation.fit.cal_settings import CalSettings
    from curation.storage import Storage, StorageSettings

    f = freeze(tmp_path)
    monkeypatch.setattr(vlm_confirm, "load_freeze", lambda *_: f)
    monkeypatch.setattr("curation.profile.load.load_profile", lambda *a, **k: object())
    settings = SimpleNamespace(user_verdicts_file=None, vlm_label_exclusions_file=None, interval_method="wilson", confidence=0.95)  # fmt: skip
    monkeypatch.setattr(CalSettings, "from_config", lambda *a, **k: settings)
    monkeypatch.setattr(StorageSettings, "from_config", lambda *a, **k: object())
    monkeypatch.setattr(Storage, "open_read_only", lambda *a, **k: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(vlm_confirm, "verified_build", lambda *a: [{"source_item_id": "old/a", "sha256": "a" * 64}])  # fmt: skip
    monkeypatch.setattr("curation.ground_truth.load_scenario", lambda *a: None)
    monkeypatch.setattr(cal_inputs, "load_cal_inputs", lambda *a, **k: pytest.fail("answers were loaded"))
    args = ["--profile", "p", "--project-root", str(tmp_path), "--freeze", "f", "--scenario", "s", "--run-id", "r", "--out", "out.parquet"]  # fmt: skip
    assert vlm_confirm.main(args) == 2


def test_heldout_table_without_build_record_is_refused(tmp_path: Path) -> None:
    import hashlib

    import pyarrow as pa
    import pyarrow.parquet as pq

    from curation.fit import vlm_confirm

    table = tmp_path / "label_table.parquet"
    pq.write_table(pa.table({"source_item_id": ["old/a"], "sha256": ["a" * 64], "source_id": ["fresh-hold"], "split": ["held_out"], "config_hash": ["build"]}), table)  # fmt: skip
    sha = "sha256:" + hashlib.sha256(table.read_bytes()).hexdigest()
    with pytest.raises(ConfirmRefused, match="build record"):
        vlm_confirm.verified_build(table, sha, ["fresh-hold"])
