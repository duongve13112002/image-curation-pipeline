"""T-KWHOLD (decisions 549, 564, 566): the score-only confirmation of a frozen cut reads one fresh test split once."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.fit.pairs import POP_GOLD, POP_USER_VERDICT, VlmRow
from curation.fit.vlm_confirm import (
    CONFIRMED,
    INSUFFICIENT,
    REJECTED,
    ConfirmRefused,
    confirm_once,
    freeze_of,
    prepare,
    split_digest,
)
from curation.router.artifact import body_sha256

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
    }  # fmt: skip
    return freeze_of({**raw, **over}, root)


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


def test_a_cut_that_holds_is_confirmed_and_counts_the_level_at_the_cut(tmp_path: Path) -> None:
    got = confirm_once(fresh(995, 0), freeze(tmp_path), "wilson", 0.95, "r1")
    assert got["status"] == CONFIRMED and got["rows_at_cut"] == 1000 and got["metric"]["k"] == 1000
    assert got["rows"] == 1005 and got["labels"].startswith("uncorrected")
    levels = {r["level"]: (r["k"], r["n"]) for r in got["reliability"]}
    assert levels == {0.0: (0, 5), LEVEL: (5, 5), 1.0: (995, 995)}
    assert 0 < got["metric"]["lower"] < got["metric"]["upper"] <= 1


def test_the_point_estimate_rule_decides_at_the_boundary(tmp_path: Path) -> None:
    assert (
        confirm_once(fresh(985, 10), freeze(tmp_path), "wilson", 0.95, "a")["status"] == CONFIRMED
    )  # 990/1000
    assert (
        confirm_once(fresh(984, 11), freeze(tmp_path), "wilson", 0.95, "b")["status"] == REJECTED
    )  # 989/1000
    lower = confirm_once(fresh(985, 10, mid=6), freeze(tmp_path, confirm="ci_lower"), "wilson", 0.95, "c")
    assert lower["status"] == REJECTED and lower["rule_met"] is False  # Wilson lower bound < 0.99


def test_fewer_rows_than_the_floor_are_insufficient(tmp_path: Path) -> None:
    got = confirm_once(fresh(5, 0), freeze(tmp_path, min_rows_at_cut=1000), "wilson", 0.95, "r")
    assert got["status"] == INSUFFICIENT and got["rule_met"] is True and got["rows_at_cut"] == 10


def test_a_second_read_of_the_same_split_is_refused_and_another_split_is_not(tmp_path: Path) -> None:
    f = freeze(tmp_path)
    confirm_once(fresh(20, 0), f, "wilson", 0.95, "r1")
    with pytest.raises(ConfirmRefused, match="read already"):
        confirm_once(list(reversed(fresh(20, 0))), f, "wilson", 0.95, "r2")  # order-free digest
    confirm_once(fresh(21, 0), f, "wilson", 0.95, "r3")
    assert len(list((tmp_path / "markers").iterdir())) == 2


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
        (lambda rs: [row(i, r.raw, r.label, key=(*KEY[:-1], "other")) for i, r in enumerate(rs)], "no entry"),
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
    ],
)  # fmt: skip
def test_a_bad_freeze_value_is_refused(tmp_path: Path, over: dict[str, Any]) -> None:
    with pytest.raises(ConfirmRefused):
        freeze(tmp_path, **over)


@pytest.mark.parametrize("key", ["artifact", "cut", "confirm", "min_rows_at_cut", "marker_dir"])
def test_a_missing_freeze_key_is_refused(tmp_path: Path, key: str) -> None:
    _, sha = artifact(tmp_path)
    raw = {"artifact": "cal.json", "artifact_sha256": sha, "request_kind": "keyword", "cut": LEVEL, "precision_min": 0.99,
           "confirm": "point_estimate", "min_rows_at_cut": 10, "marker_dir": "m"}  # fmt: skip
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
