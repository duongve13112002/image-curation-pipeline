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

Read once: `<marker_dir>/cohort-reservation.json` is created exclusively before the CLI opens its input store,
so a second run (or one after a crash) is refused even if the answers change. Scored uncorrected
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
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from curation.cuts import at_or_above
from curation.fspath import is_under, resolve
from curation.router.artifact import body_sha256
from curation.vlm.stage_calibration import KEY_FIELDS, CalibrationError, Entry, parse_calibration

from .intervals import METHODS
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
    "calibration_key",
    "interval_method",
    "interval_confidence",
    "heldout_build_sha256",
    "heldout_label_table",
    "heldout_key_sha256",
    "exclusion_tables",
    "exclusion_ccal",
    "exclusions_unavailable",
    "calx_path",
    "question_count",
    "question_sha256",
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
    calibration_key: tuple[Any, ...]
    interval_method: str
    interval_confidence: float
    heldout_build_sha256: str
    heldout_label_table: Path
    heldout_key_sha256: str
    project_root: Path
    exclusion_tables: tuple[tuple[Path, str], ...]
    exclusion_ccal: tuple[Path, tuple[str, ...], str]
    exclusions_unavailable: tuple[tuple[str, str], ...]
    calx_path: Path
    question_count: int | str
    question_sha256: str
    freeze_sha256: str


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
    key = raw["calibration_key"]
    if not isinstance(key, Mapping) or set(key) != set(KEY_FIELDS):
        raise ConfirmRefused(f"freeze calibration_key: expected exactly {list(KEY_FIELDS)}")
    if any(
        not isinstance(key[k], str) or not key[k]
        for k in KEY_FIELDS
        if k not in ("model_revision", "image_max_side")
    ):
        raise ConfirmRefused("freeze calibration_key: expected non-empty text fields")
    if key["model_revision"] is not None and (
        not isinstance(key["model_revision"], str) or not key["model_revision"]
    ):
        raise ConfirmRefused("freeze calibration_key: invalid model revision")
    side = key["image_max_side"]
    if side is not None and (isinstance(side, bool) or not isinstance(side, int) or side < 1):
        raise ConfirmRefused("freeze calibration_key: invalid image size")
    if key["request_kind"] != kind:
        raise ConfirmRefused("freeze calibration_key: request kind does not match")
    method = raw["interval_method"]
    if method not in METHODS:
        raise ConfirmRefused("freeze interval_method: unknown method")
    confidence = _share(raw["interval_confidence"], "interval_confidence")
    if confidence == 1:
        raise ConfirmRefused("freeze interval_confidence: expected a number in (0, 1)")
    build_sha = raw["heldout_build_sha256"]
    if not isinstance(build_sha, str) or (
        build_sha != "fit_from_build" and DIGEST.fullmatch(build_sha) is None
    ):
        raise ConfirmRefused("freeze heldout_build_sha256: expected fit_from_build or a sha256 digest")
    key_sha = raw["heldout_key_sha256"]
    if not isinstance(key_sha, str) or (key_sha != "fit_from_build" and DIGEST.fullmatch(key_sha) is None):
        raise ConfirmRefused("freeze heldout_key_sha256: expected fit_from_build or a sha256 digest")

    def frozen_digest(value: Any) -> str:
        if not isinstance(value, str) or (value != "fit_from_build" and DIGEST.fullmatch(value) is None):
            raise ConfirmRefused("exclusion digest must be fit_from_build or a sha256 digest")
        return value

    tables = raw["exclusion_tables"]
    if not isinstance(tables, Mapping) or set(tables) != {"main", "x2", "h2"}:
        raise ConfirmRefused("exclusion_tables must name main, x2 and h2")
    sources = []
    for name in ("main", "x2", "h2"):
        item = tables[name]
        if not isinstance(item, Mapping) or set(item) != {"path", "sha256"}:
            raise ConfirmRefused(f"exclusion_tables {name}: expected path and sha256")
        sources.append((_inside(root, item["path"], name), frozen_digest(item["sha256"])))
    ccal = raw["exclusion_ccal"]
    if not isinstance(ccal, Mapping) or set(ccal) != {"profile", "scenarios", "sha256"}:
        raise ConfirmRefused("exclusion_ccal: expected profile, scenarios and sha256")
    scenarios = ccal["scenarios"]
    if (
        not isinstance(scenarios, list)
        or not scenarios
        or any(not isinstance(s, str) or not s for s in scenarios)
        or len(set(scenarios)) != len(scenarios)
    ):
        raise ConfirmRefused("exclusion_ccal scenarios must be nonempty unique strings")
    unavailable = raw["exclusions_unavailable"]
    if (
        not isinstance(unavailable, Mapping)
        or "calx" not in unavailable
        or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not v.strip()
            for k, v in unavailable.items()
        )
    ):
        raise ConfirmRefused("exclusions_unavailable must include calx and nonempty reasons")
    count = raw["question_count"]
    if count != "fit_from_collection" and (
        isinstance(count, bool) or not isinstance(count, int) or count < 1
    ):
        raise ConfirmRefused("question_count must be fit_from_collection or a positive integer")
    question_sha = raw["question_sha256"]
    if not isinstance(question_sha, str) or (
        question_sha != "fit_from_collection" and DIGEST.fullmatch(question_sha) is None
    ):
        raise ConfirmRefused("question_sha256 must be fit_from_collection or a sha256 digest")
    return Freeze(
        _inside(root, raw["artifact"], "artifact"),
        sha,
        kind,
        _share(raw["cut"], "cut"),
        _share(raw["precision_min"], "precision_min"),
        rule,
        floor,
        _inside(root, raw["marker_dir"], "marker_dir"),
        tuple(key[k] for k in KEY_FIELDS),
        method,
        confidence,
        build_sha,
        _inside(root, raw["heldout_label_table"], "heldout_label_table"),
        key_sha,
        root,
        tuple(sources),
        (
            _inside(root, ccal["profile"], "exclusion_ccal.profile"),
            tuple(scenarios),
            frozen_digest(ccal["sha256"]),
        ),
        tuple(sorted(unavailable.items())),
        _inside(root, raw["calx_path"], "calx_path"),
        count,
        question_sha,
        "sha256:" + hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
    )


def load_freeze(path: Path, project_root: Path) -> Freeze:
    data = Path(path).read_bytes()
    return replace(
        freeze_of(yaml.safe_load(data), project_root),
        freeze_sha256="sha256:" + hashlib.sha256(data).hexdigest(),
    )


def verified_build(path: Path, expected_sha: str, scenarios: Sequence[str]) -> list[dict[str, Any]]:
    """Read only cohort identity columns after binding the label-table bytes to the freeze."""
    import pyarrow.parquet as pq

    if not path.is_file():
        raise ConfirmRefused(f"held-out label table {str(path)!r} is missing")
    data = path.read_bytes()
    if "sha256:" + hashlib.sha256(data).hexdigest() != expected_sha:
        raise ConfirmRefused("held-out build label-table digest does not match the freeze")
    from io import BytesIO

    rows: list[dict[str, Any]] = pq.read_table(
        BytesIO(data), columns=["source_item_id", "sha256", "source_id", "split", "config_hash"]
    ).to_pylist()
    if not rows or any(r["split"] != "held_out" for r in rows):
        raise ConfirmRefused("held-out build must contain only held-out rows")
    if len(scenarios) != 1 or {r["source_id"] for r in rows} != set(scenarios):
        raise ConfirmRefused("held-out scenario does not match the build")
    try:
        state = json.loads((path.parent / "build_state.json").read_text(encoding="utf-8"))
        report = json.loads((path.parent / "build_report.json").read_text(encoding="utf-8"))
        if (
            report["side"] != "held_out"
            or report["label_rows"] != len(rows)
            or {r["config_hash"] for r in rows} != {state["spec_digest"]}
            or report["spec_digest"] != state["spec_digest"]
        ):
            raise ValueError("inconsistent build record")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ConfirmRefused(f"held-out build record is missing or inconsistent: {exc}") from exc
    return rows


def verify_installed_key(
    store: Any, scenario: str, expected_sha: str, build: Sequence[Mapping[str, Any]]
) -> None:
    from curation.ground_truth import load_scenario
    from experiments.e2elarge.install import digest

    key = load_scenario(store, scenario)
    if key is None or "sha256:" + digest(key) != expected_sha:
        raise ConfirmRefused("installed held-out key digest does not match the freeze")
    actual = sorted((r["source_relative_path"], r["sha256"]) for r in key.files if r["role"] == "image")
    expected = sorted((r["source_item_id"], r["sha256"]) for r in build)
    if actual != expected:
        raise ConfirmRefused("installed held-out key items do not match the build")


def _verify_provenance(
    f: Freeze, store: Any, scenarios: Sequence[str]
) -> tuple[set[tuple[str, str]], list[str]]:
    """Bind the key and all frozen exclusions before any answer loader is called."""
    import pyarrow.parquet as pq

    from curation.profile.load import load_profile
    from curation.profile.problems import ProfileError
    from curation.storage import Storage, StorageSettings

    from .errors import FitInputError
    from .inputs import _read_files

    if store is None:
        raise ConfirmRefused("confirmation requires a store for build provenance")
    if f.calx_path.exists():
        raise ConfirmRefused("calx is listed as unavailable but its path exists")
    digests = [
        f.heldout_build_sha256,
        f.heldout_key_sha256,
        *(sha for _, sha in f.exclusion_tables),
        f.exclusion_ccal[2],
    ]
    if "fit_from_build" in digests:
        raise ConfirmRefused("build provenance or exclusion digest is still fit_from_build")
    build = verified_build(f.heldout_label_table, f.heldout_build_sha256, scenarios)
    verify_installed_key(store, scenarios[0], f.heldout_key_sha256, build)
    excluded: set[str] = set()
    for path, expected in f.exclusion_tables:
        try:
            data = path.read_bytes()
            if "sha256:" + hashlib.sha256(data).hexdigest() != expected:
                raise ConfirmRefused(f"exclusion table digest changed: {path}")
            from io import BytesIO

            values = pq.read_table(BytesIO(data), columns=["sha256"]).column("sha256").to_pylist()
        except (OSError, ValueError, KeyError) as exc:
            raise ConfirmRefused(f"cannot read exclusion table {path}: {exc}") from exc
        for value in values:
            content = (
                "sha256:" + value if isinstance(value, str) and not value.startswith("sha256:") else value
            )
            if not isinstance(content, str) or DIGEST.fullmatch(content) is None:
                raise ConfirmRefused(f"invalid historical hash in {path}")
            excluded.add(content)
    profile, old_scenarios, expected = f.exclusion_ccal
    try:
        config = load_profile(profile, project_root=f.project_root)
        old_store = Storage.open_read_only(StorageSettings.from_config(config), f.project_root)
        try:
            contents = sorted(
                {
                    r["content_id"]
                    for sid in old_scenarios
                    for r in _read_files(old_store, sid)
                    if r.get("content_id") is not None
                }
            )
        finally:
            old_store.close()
    except (ProfileError, FitInputError) as exc:
        raise ConfirmRefused(f"cannot verify c-cal provenance: {exc}") from exc
    if not contents or any(not isinstance(v, str) or DIGEST.fullmatch(v) is None for v in contents):
        raise ConfirmRefused("c-cal contains no valid content IDs")
    actual = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(contents, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    )
    if actual != expected:
        raise ConfirmRefused("c-cal content digest changed")
    excluded.update(contents)
    allowed = {(r["source_id"], "sha256:" + r["sha256"]) for r in build}
    if any(content in excluded for _, content in allowed):
        raise ConfirmRefused("a held-out build or key item is historically excluded")
    return allowed, [r["source_item_id"] for r in build]


def verify_provenance(
    f: Freeze, store: Any, scenarios: Sequence[str]
) -> tuple[set[tuple[str, str]], list[str]]:
    from curation.profile.problems import ProfileError

    from .errors import FitInputError

    try:
        return _verify_provenance(f, store, scenarios)
    except (ProfileError, FitInputError) as exc:
        raise ConfirmRefused(f"cannot verify provenance: {exc}") from exc


def frozen_entries(f: Freeze) -> dict[tuple[Any, ...], Entry]:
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
    try:
        calibration = parse_calibration(doc)
    except CalibrationError as exc:
        raise ConfirmRefused(str(exc)) from exc
    if calibration.collect:
        raise ConfirmRefused("the collection identity artifact cannot adjudicate")
    return dict(calibration.entries)


def split_digest(rows: Sequence[VlmRow]) -> str:
    """The identity of a fresh split: every row's question, answer and label, order-free."""
    body = sorted(
        (r.source_id, r.content_id, r.kind, r.keyword or "", r.ask_key, repr(float(r.raw)), bool(r.label))
        for r in rows
    )
    return "sha256:" + hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()


def question_coverage(ask_keys: Sequence[str]) -> tuple[int, str]:
    """Freeze this value from collected questions before any answer is read."""
    if not ask_keys or any(not isinstance(key, str) or not key for key in ask_keys):
        raise ConfirmRefused("question coverage requires nonempty ask keys")
    body = json.dumps(sorted(ask_keys), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return len(ask_keys), "sha256:" + hashlib.sha256(body).hexdigest()


@dataclass(frozen=True)
class Prepared:
    rows: tuple[VlmRow, ...]
    map: Entry
    key: tuple[Any, ...]
    digest: str


_ACTIVE_VERIFIED: ContextVar[object | None] = ContextVar("confirm_verified", default=None)


def prepare(rows: Sequence[VlmRow], f: Freeze, *, _token: object = None) -> Prepared:
    """Every refusal before the read: one fresh `test` split, no user-set label, the frozen kind with exactly one key, an
    artifact entry for it, and (isotonic) a cut that is one of the map's levels (a rounded cut would move rows)."""
    if _token is None or _token is not _ACTIVE_VERIFIED.get():
        raise ConfirmRefused("preparation requires verified confirmation")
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
    if keys[0] != f.calibration_key:
        raise ConfirmRefused("rows do not match the frozen calibration key")
    entries = frozen_entries(f)
    if keys[0] not in entries:
        raise ConfirmRefused(f"the frozen artifact has no entry for {keys[0]}")
    m = entries[keys[0]]
    if m.method == "isotonic" and f.cut not in set(m.y):
        raise ConfirmRefused(f"cut {f.cut!r} is not a level of the frozen isotonic map {sorted(set(m.y))}")
    return Prepared(mine, m, keys[0], split_digest(mine))


def _score(
    p: Prepared, f: Freeze, method: str, confidence: float, *, _token: object = None
) -> dict[str, Any]:
    if _token is None or _token is not _ACTIVE_VERIFIED.get():
        raise ConfirmRefused("scoring requires verified confirmation")
    cal = [p.map.apply(r.raw) for r in p.rows]
    at = [r.label for r, v in zip(p.rows, cal, strict=True) if at_or_above(v, f.cut)]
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
    rows: Sequence[VlmRow] | Callable[[], Sequence[VlmRow]],
    f: Freeze,
    method: str,
    confidence: float,
    run_id: str,
    *,
    store: Any = None,
    scenarios: Sequence[str] = (),
    cal: Any = None,
) -> dict[str, Any]:
    """Verify provenance and reserve the cohort before loading or inspecting answers."""
    check_interval(f, method, confidence)
    if cal is None or cal.user_verdicts_file is not None or cal.vlm_label_exclusions_file is not None:
        raise ConfirmRefused("confirmation requires uncorrected labels: remove verdict and exclusion tables")
    if f.question_count == "fit_from_collection" or f.question_sha256 == "fit_from_collection":
        raise ConfirmRefused("question coverage is still fit_from_collection")
    allowed, item_ids = verify_provenance(f, store, scenarios)
    entries = frozen_entries(f)
    entry = entries.get(f.calibration_key)
    if entry is None or (entry.method == "isotonic" and f.cut not in set(entry.y)):
        raise ConfirmRefused("frozen calibration key is absent or cut is not a level")
    marker = reserve_cohort(f, run_id, item_ids)
    loaded = rows() if callable(rows) else rows
    if any((r.source_id, r.content_id) not in allowed for r in loaded):
        raise ConfirmRefused("a scored row is not in the frozen held-out build")
    keys = [r.ask_key for r in loaded if r.kind == f.request_kind]
    if question_coverage(keys) != (f.question_count, f.question_sha256):
        raise ConfirmRefused("loaded question coverage does not match the freeze")
    token = object()
    context = _ACTIVE_VERIFIED.set(token)
    try:
        p = prepare(loaded, f, _token=token)
        return {
            **_score(p, f, method, confidence, _token=token),
            "marker": str(marker),
            "run_id": run_id,
            "exclusions_unavailable": dict(f.exclusions_unavailable),
        }
    finally:
        _ACTIVE_VERIFIED.reset(context)


def check_interval(f: Freeze, method: str, confidence: float) -> None:
    if (method, confidence) != (f.interval_method, f.interval_confidence):
        raise ConfirmRefused("interval method and confidence do not match the freeze")


def reserve_cohort(f: Freeze, run_id: str, item_ids: Sequence[str]) -> Path:
    """Reserve the freeze's sole cohort before opening any answers or labels."""
    registry = _inside(
        f.project_root, str(f.project_root / ".kwhold-confirm-reservations"), "reservation registry"
    )
    registry.mkdir(parents=True, exist_ok=True)
    global_marker = registry / (f.heldout_build_sha256.removeprefix("sha256:") + ".json")
    try:
        with global_marker.open("x", encoding="utf-8") as fh:
            json.dump(
                {
                    "freeze_sha256": f.freeze_sha256,
                    "heldout_build_sha256": f.heldout_build_sha256,
                    "item_ids": sorted(item_ids),
                    "run_id": run_id,
                },
                fh,
                sort_keys=True,
            )
    except FileExistsError:
        raise ConfirmRefused(f"the frozen cohort was read already ({global_marker})") from None
    f.marker_dir.mkdir(parents=True, exist_ok=True)
    marker = f.marker_dir / "cohort-reservation.json"
    try:
        with marker.open("x", encoding="utf-8") as fh:
            json.dump(
                {"artifact_sha256": f.artifact_sha256, "freeze_sha256": f.freeze_sha256, "run_id": run_id,
                 "heldout_build_sha256": f.heldout_build_sha256, "item_ids": sorted(item_ids)},
                fh, sort_keys=True,
            )  # fmt: skip
    except FileExistsError:
        raise ConfirmRefused(f"the frozen cohort was read already ({marker})") from None
    return marker


def reliability_path(out: Path) -> Path:
    return out.with_name(f"{out.stem}.reliability.parquet")


def write_report(out: Path, report: Mapping[str, Any]) -> None:
    """Write the aggregate and the reliability levels as separate Parquet tables."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    levels = report["reliability"]
    aggregate = {k: v for k, v in report.items() if k != "reliability"}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as fh:
        pq.write_table(pa.Table.from_pylist([aggregate]), fh)
    with reliability_path(out).open("xb") as fh:
        pq.write_table(pa.Table.from_pylist(levels), fh)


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
        "--out", type=Path, required=True, help="report Parquet (inside the project; never overwritten)"
    )
    args = ap.parse_args(argv)
    from curation.profile.load import load_profile
    from curation.storage import Storage, StorageSettings

    from .cal_inputs import load_cal_inputs
    from .cal_settings import CalSettings

    root = resolve(args.project_root)
    try:
        if not args.run_id.strip() or len(args.scenario) != 1 or not args.scenario[0].strip():
            raise ConfirmRefused("--run-id and exactly one --scenario must be nonempty")
        freeze_path = _inside(root, str(args.freeze), "--freeze")
        profile_path = _inside(root, str(args.profile), "--profile")
        f = load_freeze(freeze_path, root)
        if "fit_from_build" in (f.heldout_build_sha256, f.heldout_key_sha256):
            raise ConfirmRefused("held-out build or key digest is still fit_from_build")
        out = _inside(root, str(args.out), "--out")
        if out.suffix != ".parquet":
            raise ConfirmRefused("--out must end in .parquet")
        if out.exists() or reliability_path(out).exists():
            raise ConfirmRefused("a report output exists; reports are never overwritten")
        config = load_profile(profile_path, project_root=root)
        cal = CalSettings.from_config(config, router=False, vlm=True)
        check_interval(f, cal.interval_method, cal.confidence)
        if cal.user_verdicts_file is not None or cal.vlm_label_exclusions_file is not None:
            raise ConfirmRefused(
                "confirmation requires uncorrected labels: remove verdict and exclusion tables"
            )
        store = Storage.open_read_only(StorageSettings.from_config(config), root)
        try:
            report = confirm_once(
                lambda: (
                    load_cal_inputs(
                        store, config, root, args.scenario, cal, router=False, vlm=True, run_id=args.run_id
                    ).vlm
                    or []
                ),
                f,
                cal.interval_method,
                cal.confidence,
                args.run_id,
                store=store,
                scenarios=args.scenario,
                cal=cal,
            )
        finally:
            store.close()
    except ConfirmRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    write_report(out, report)
    m = report["metric"]
    print(
        f"{report['status']}: {m['k']}/{m['n']} at or above cut {f.cut!r} = {m['rate']}; "
        f"{report['interval']['method']} {report['interval']['confidence']}: [{m['lower']}, {m['upper']}]; report {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
