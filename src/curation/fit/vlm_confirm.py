"""Score-only confirmation of a frozen VLM cut on a fresh held-out split, read once (T-KWHOLD; decisions 549, 564, 566;
R-001, R-004, R-006, R-007): `python -m curation.fit.vlm_confirm`.

Nothing is fitted. The freeze file (written before any fresh image was read) names the calibration artifact by its body
digest, the request kind, the cut, the precision target, the confirmation rule, the row floor and the marker folder. The
fresh rows are the raw answers of a collection run on a held-out key (`pairs.vlm_rows` through `load_cal_inputs`, the
fit's own labels), every one on the `test` split. They are mapped through the frozen map; the rows at or above the cut
give k / n, its interval (`ground_truth.intervals`) and the decision under `fit.result.meets`:

- `confirmed`: n >= `min_rows_at_cut` and the rule holds; `rejected`: n >= `min_rows_at_cut` and it fails;
- `insufficient`: fewer rows than the floor at or above the cut (no decision; the sentinel stays).

Per-level reliability (rows, present, rate, interval per calibrated level) is reported beside it.

Read once: the marker `<marker_dir>/<split digest>.json` is created exclusively AFTER every refusal check and BEFORE the
first number is computed, so a second run on the same rows (or one after a crash) is refused. Scored uncorrected
(decision 564): a row whose label a user verdict set is refused, and exclusions never touch `test` rows (`vlm_rows`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from curation.fspath import is_under, resolve
from curation.router.artifact import body_sha256

from .calibration import IsotonicMap, PlattMap, apply_isotonic, apply_platt
from .pairs import POP_USER_VERDICT, VlmRow
from .result import TEST, meets, metric

CONFIRMED, REJECTED, INSUFFICIENT = "confirmed", "rejected", "insufficient"  # protocol-bound: report statuses
RULES = ("point_estimate", "ci_lower")  # protocol-bound: `fit.confirm`
KINDS = ("own", "candidate", "keyword")  # protocol-bound: `vlm_calls.request_kind`
SCHEMA = "vlm_calibration.v1"  # artifact-bound: the only calibration schema the fit writes
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")  # protocol-bound: a body digest
FREEZE_KEYS = (
    "artifact",
    "artifact_sha256",
    "request_kind",
    "cut",
    "precision_min",
    "confirm",
    "min_rows_at_cut",
    "marker_dir",
)


class ConfirmRefused(Exception):
    """A refusal: a bad freeze file, an artifact of another digest, rows that are not one fresh test split, or a second
    read of the same split."""


@dataclass(frozen=True)
class Freeze:
    artifact: Path
    artifact_sha256: str
    request_kind: str
    cut: float
    precision_min: float
    confirm: str
    min_rows_at_cut: int
    marker_dir: Path


def _inside(root: Path, raw: Any, key: str) -> Path:
    if not isinstance(raw, str) or not raw:
        raise ConfirmRefused(f"freeze {key}: expected a non-empty path, got {raw!r}")
    got = resolve(Path(raw) if Path(raw).is_absolute() else root / raw)
    if not is_under(got, root):
        raise ConfirmRefused(f"freeze {key}: {raw!r} resolves outside the project root")
    return got


def _share(raw: Any, key: str) -> float:
    if (
        isinstance(raw, bool)
        or not isinstance(raw, int | float)
        or not (0 < float(raw) <= 1)
        or math.isnan(raw)
    ):
        raise ConfirmRefused(f"freeze {key}: expected a number in (0, 1], got {raw!r}")
    return float(raw)


def freeze_of(raw: Any, project_root: Path) -> Freeze:
    """The validated freeze mapping: exactly `FREEZE_KEYS`, none defaulted."""
    if not isinstance(raw, Mapping):
        raise ConfirmRefused("the freeze file must be a YAML mapping")
    missing, extra = sorted(set(FREEZE_KEYS) - set(raw)), sorted(set(raw) - set(FREEZE_KEYS))
    if missing or extra:
        raise ConfirmRefused(f"freeze keys: missing {missing}, unknown {extra}")
    root = resolve(project_root)
    sha, kind, rule, floor = (
        raw["artifact_sha256"],
        raw["request_kind"],
        raw["confirm"],
        raw["min_rows_at_cut"],
    )
    if not isinstance(sha, str) or DIGEST.fullmatch(sha) is None:
        raise ConfirmRefused(
            f"freeze artifact_sha256: expected `sha256:` and 64 lowercase hex digits, got {sha!r}"
        )
    if kind not in KINDS:
        raise ConfirmRefused(f"freeze request_kind: one of {list(KINDS)}, got {kind!r}")
    if rule not in RULES:
        raise ConfirmRefused(f"freeze confirm: one of {list(RULES)}, got {rule!r}")
    if isinstance(floor, bool) or not isinstance(floor, int) or floor < 1:
        raise ConfirmRefused(f"freeze min_rows_at_cut: expected an integer >= 1, got {floor!r}")
    return Freeze(
        _inside(root, raw["artifact"], "artifact"),
        sha,
        kind,
        _share(raw["cut"], "cut"),
        _share(raw["precision_min"], "precision_min"),
        rule,
        floor,
        _inside(root, raw["marker_dir"], "marker_dir"),
    )


def load_freeze(path: Path, project_root: Path) -> Freeze:
    return freeze_of(yaml.safe_load(Path(path).read_text(encoding="utf-8")), project_root)


def frozen_entries(f: Freeze) -> dict[tuple[Any, ...], Mapping[str, Any]]:
    """Entries of the frozen artifact by key tuple (`KEY_FIELDS` order, as `VlmRow.key`); refused unless the file's own
    digest and its recomputed body digest both equal the freeze's."""
    if not f.artifact.is_file():
        raise ConfirmRefused(f"the frozen artifact {str(f.artifact)!r} is missing")
    doc = json.loads(f.artifact.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ConfirmRefused(f"{str(f.artifact)!r} is not a {SCHEMA} file")
    if doc.get("sha256") != f.artifact_sha256 or body_sha256(doc) != f.artifact_sha256:
        raise ConfirmRefused(
            f"{str(f.artifact)!r}: body digest {body_sha256(doc)} (member {doc.get('sha256')}) is not the frozen "
            f"{f.artifact_sha256}"
        )
    from curation.vlm.stage_calibration import KEY_FIELDS

    return {tuple(e["key"][k] for k in KEY_FIELDS): e for e in doc["entries"]}


def _map_of(entry: Mapping[str, Any]) -> IsotonicMap | PlattMap:
    if entry["method"] == "isotonic":
        return IsotonicMap(tuple(entry["x"]), tuple(entry["y"]))
    return PlattMap(float(entry["a"]), float(entry["b"]))


def split_digest(rows: Sequence[VlmRow]) -> str:
    """The identity of a fresh split: every row's question, answer and label, order-free."""
    body = sorted(
        (r.source_id, r.content_id, r.kind, r.keyword or "", r.ask_key, repr(float(r.raw)), bool(r.label))
        for r in rows
    )
    return "sha256:" + hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Prepared:
    rows: tuple[VlmRow, ...]
    map: IsotonicMap | PlattMap
    key: tuple[Any, ...]
    digest: str


def prepare(rows: Sequence[VlmRow], f: Freeze) -> Prepared:
    """Every refusal before the read: one fresh `test` split, no user-set label, the frozen kind with exactly one key, an
    artifact entry for it, and (isotonic) a cut that is one of the map's levels (a rounded cut would move rows)."""
    if not rows:
        raise ConfirmRefused("no answered rows: nothing to confirm")
    splits = sorted({r.split for r in rows})
    if splits != [TEST]:
        raise ConfirmRefused(
            f"the fresh rows must all be on the {TEST!r} split (a held-out key), got {splits}"
        )
    if any(r.population == POP_USER_VERDICT for r in rows):
        raise ConfirmRefused(
            "a row's label comes from a user verdict: the fresh split is scored uncorrected (decision 564)"
        )
    mine = tuple(r for r in rows if r.kind == f.request_kind)
    keys = sorted({r.key for r in mine}, key=str)
    if len(keys) != 1:
        raise ConfirmRefused(
            f"{len(keys)} calibration keys among the {f.request_kind!r} rows; exactly one is confirmed"
        )
    entries = frozen_entries(f)
    if keys[0] not in entries:
        raise ConfirmRefused(f"the frozen artifact has no entry for {keys[0]}")
    m = _map_of(entries[keys[0]])
    if isinstance(m, IsotonicMap) and f.cut not in set(m.y):
        raise ConfirmRefused(f"cut {f.cut!r} is not a level of the frozen isotonic map {sorted(set(m.y))}")
    return Prepared(mine, m, keys[0], split_digest(mine))


def score(p: Prepared, f: Freeze, method: str, confidence: float) -> dict[str, Any]:
    raw = np.array([r.raw for r in p.rows], dtype=float)
    cal = apply_isotonic(p.map, raw) if isinstance(p.map, IsotonicMap) else apply_platt(p.map, raw)
    at = [r.label for r, v in zip(p.rows, cal, strict=True) if float(v) >= f.cut]
    k, n = sum(1 for y in at if y), len(at)
    m = metric(f"vlm_{f.request_kind}_precision", TEST, k, n, method, confidence)
    met = meets(k, n, f.precision_min, f.confirm, method, confidence)
    status = INSUFFICIENT if n < f.min_rows_at_cut else (CONFIRMED if met else REJECTED)
    levels: dict[float, list[bool]] = defaultdict(list)
    for r, v in zip(p.rows, cal, strict=True):
        levels[float(v)].append(bool(r.label))
    reliability = [
        {**metric("level_reliability", TEST, sum(ys), len(ys), method, confidence).to_json(), "level": lv}
        for lv, ys in sorted(levels.items())
    ]
    return {
        "status": status, "rule_met": met, "metric": m.to_json(), "rows": len(p.rows), "rows_at_cut": n,
        "cut": f.cut, "precision_min": f.precision_min, "confirm": f.confirm, "min_rows_at_cut": f.min_rows_at_cut,
        "interval": {"method": method, "confidence": confidence}, "key": [str(x) for x in p.key],
        "split_digest": p.digest, "artifact_sha256": f.artifact_sha256, "reliability": reliability,
        "labels": "uncorrected (decision 564)",
    }  # fmt: skip


def confirm_once(
    rows: Sequence[VlmRow], f: Freeze, method: str, confidence: float, run_id: str
) -> dict[str, Any]:
    """`prepare`, then the exclusive marker, then `score`. A marker that exists refuses the read."""
    p = prepare(rows, f)
    f.marker_dir.mkdir(parents=True, exist_ok=True)
    marker = f.marker_dir / f"{p.digest.removeprefix('sha256:')}.json"
    record = {"split_digest": p.digest, "artifact_sha256": f.artifact_sha256, "cut": f.cut, "run_id": run_id}
    try:
        with open(marker, "x", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True))
    except FileExistsError:
        raise ConfirmRefused(
            f"the fresh split {p.digest} was read already ({str(marker)!r}): a held-out split is scored once"
        ) from None
    return {**score(p, f, method, confidence), "marker": str(marker), "run_id": run_id}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="curation.fit.vlm_confirm", description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--profile", type=Path, required=True, help="profile of the fresh data root (fit.vlm_runs)"
    )
    ap.add_argument("--project-root", type=Path, required=True)
    ap.add_argument(
        "--freeze", type=Path, required=True, help="the freeze YAML written before the fresh build"
    )
    ap.add_argument("--scenario", action="append", required=True, help="held-out scenario id (repeat)")
    ap.add_argument("--run-id", required=True)
    ap.add_argument(
        "--out", type=Path, required=True, help="report JSON (inside the project; never overwritten)"
    )
    args = ap.parse_args(argv)
    from curation.profile.load import load_profile
    from curation.storage import Storage, StorageSettings

    from .cal_inputs import load_cal_inputs
    from .cal_settings import CalSettings

    root = resolve(args.project_root)
    try:
        f = load_freeze(args.freeze, root)
        out = _inside(root, str(args.out), "--out")
        if out.exists():
            raise ConfirmRefused(f"{str(out)!r} exists; a report is never overwritten")
        config = load_profile(args.profile, project_root=root)
        cal = CalSettings.from_config(config, router=False, vlm=True)
        store = Storage.open_read_only(StorageSettings.from_config(config), root)
        try:
            data = load_cal_inputs(
                store, config, root, args.scenario, cal, router=False, vlm=True, run_id=args.run_id
            )
        finally:
            store.close()
        report = confirm_once(data.vlm or [], f, cal.interval_method, cal.confidence, args.run_id)
    except ConfirmRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    m = report["metric"]
    print(
        f"{report['status']}: {m['k']}/{m['n']} at or above cut {f.cut!r} = {m['rate']}; "
        f"{report['interval']['method']} {report['interval']['confidence']}: [{m['lower']}, {m['upper']}]; report {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
