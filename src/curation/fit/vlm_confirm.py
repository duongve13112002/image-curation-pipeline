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

Read once: the S7 request identities are read without answer columns, and each is reserved by atomic
create-if-absent before the answer loader runs. A local marker also binds the freeze. Scored uncorrected
(decision 564): a row whose label a user verdict set is refused, and exclusions never touch `test` rows (`vlm_rows`).
"""

from __future__ import annotations

import argparse
import atexit
import copy
import hashlib
import json
import math
import os
import re
import socket
import sys
import uuid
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
SCHEMA = "vlm_calibration.v2"  # artifact-bound: the only calibration schema the fit writes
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
        raise ConfirmRefused(
            f"freeze calibration_key: expected exactly {list(KEY_FIELDS)}; old keys lack request_identity: refit"
        )
    if any(
        not isinstance(key[k], str) or not key[k]
        for k in KEY_FIELDS
        if k not in ("model_revision", "image_max_side")
    ):
        raise ConfirmRefused("freeze calibration_key: expected non-empty text fields")
    if DIGEST.fullmatch(key["request_identity"]) is None:
        raise ConfirmRefused("freeze calibration_key: invalid request_identity digest; refit")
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
        raise ConfirmRefused(f"held-out build label table {str(path)!r} is missing")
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
        raise ConfirmRefused(
            f"{str(f.artifact)!r} is not a {SCHEMA} file; old calibration lacks request_identity: refit it"
        )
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
_ACTIVE_SELECTION: ContextVar[dict[tuple[str, str | None], Any] | None] = ContextVar(
    "confirmation_selection", default=None
)
_ACTIVE_RESERVATION: ContextVar[Path | None] = ContextVar("confirmation_reservation", default=None)
_ACTIVE_SELECTION_SOURCES: ContextVar[dict[tuple[str, str | None], Any] | None] = ContextVar(
    "confirmation_selection_sources", default=None
)
_ACTIVE_VERIFIED_TABLES: ContextVar[dict[tuple[str, str | None], list[bytes]] | None] = ContextVar(
    "confirmation_verified_tables", default=None
)
_RESERVATION_OWNERS: dict[Path, Any] = {}


def _release_reservation_locks() -> None:
    for lock in list(_RESERVATION_OWNERS.values()):
        lock.__exit__(None, None, None)
    _RESERVATION_OWNERS.clear()


atexit.register(_release_reservation_locks)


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
    config: Any = None,
    _guarded_answer_loader: bool = False,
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
    request_sources: list[tuple[Any, str]] = []
    opened_sources: list[Any] = []
    selections: dict[tuple[str, str | None], Any] = {}
    selection_sources: dict[tuple[str, str | None], Any] = {}
    owned_claims: list[tuple[Any, str]] = []
    try:
        request_ids = confirmation_request_ids(
            store,
            cal,
            config,
            run_id,
            f.project_root,
            f.request_kind,
            request_sources=request_sources,
            opened_sources=opened_sources,
            selections=selections,
            selection_sources=selection_sources,
        )
        marker = reserve_cohort(
            f,
            run_id,
            item_ids,
            store.backend,
            request_ids,
            request_sources=request_sources,
            owned_claims=owned_claims,
        )
    except BaseException:
        for source in opened_sources:
            source.close()
        raise
    selection_token = _ACTIVE_SELECTION.set(selections)
    sources_token = _ACTIVE_SELECTION_SOURCES.set(selection_sources)
    reservation_token = _ACTIVE_RESERVATION.set(marker if _guarded_answer_loader else None)
    tables_token = _ACTIVE_VERIFIED_TABLES.set({})
    try:
        if not _guarded_answer_loader:
            _mark_answer_read(marker)
        loaded = rows() if callable(rows) else rows
        if marker in _RESERVATION_OWNERS:
            raise ConfirmRefused("confirmation answer loader did not use the guarded S7 reader")
    except BaseException:
        if marker in _RESERVATION_OWNERS:
            try:
                for backend, key in owned_claims:
                    try:
                        record = json.loads(backend.read(key))
                        owner = _owner_record(marker)
                        if all(
                            record.get(field) == owner.get(field)
                            for field in (
                                "owner",
                                "owner_host",
                                "phase",
                                "freeze_sha256",
                                "heldout_build_sha256",
                                "item_ids",
                                "run_id",
                            )
                        ) and key in owner.get("claim_keys", []):
                            backend.delete(key)
                    except (OSError, ValueError, AttributeError):
                        pass
                marker.unlink(missing_ok=True)
            finally:
                _RESERVATION_OWNERS.pop(marker).__exit__(None, None, None)
        raise
    finally:
        _ACTIVE_RESERVATION.reset(reservation_token)
        _ACTIVE_SELECTION.reset(selection_token)
        _ACTIVE_SELECTION_SOURCES.reset(sources_token)
        _ACTIVE_VERIFIED_TABLES.reset(tables_token)
        for source in opened_sources:
            source.close()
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


def confirmation_request_ids(
    store: Any,
    cal: Any,
    config: Any,
    run_id: str,
    project_root: Path,
    kind: str,
    *,
    request_sources: list[tuple[Any, str]] | None = None,
    opened_sources: list[Any] | None = None,
    selections: dict[tuple[str, str | None], Any] | None = None,
    selection_sources: dict[tuple[str, str | None], Any] | None = None,
) -> list[str]:
    """Read only request identities from the committed S7 tables, before loading answer columns."""
    from curation.concepts.inputs import read_listed_table
    from curation.storage import Storage
    from curation.vlm.stage_tables import CALLS_FILE

    from .cal_inputs import _open_run_store, _run_chunks

    keys: set[str] = set()
    for entry_id, entry_root, chunk_set in cal.vlm_runs:
        if entry_root is not None and config is None:
            raise ConfirmRefused("confirmation of another data root requires its profile")
        source = (
            store if entry_root is None else _open_run_store(store, config, project_root, entry_root, run_id)
        )
        if source is not store and opened_sources is not None:
            opened_sources.append(source)
        try:
            chunks = _run_chunks(source, chunk_set)
            if chunks.extent is None or not chunks.reached or not chunks.states:
                raise ConfirmRefused(f"confirmation request metadata for {entry_id!r} is incomplete")
            if selections is not None:
                identity = (_reservation_root_identity(source.backend), chunk_set)
                frozen = copy.deepcopy(chunks)
                if identity in selections and selections[identity] != frozen:
                    raise ConfirmRefused("confirmation S7 selection changed during projection")
                selections[identity] = frozen
                if selection_sources is not None:
                    selection_sources[identity] = source
            for state in chunks.states:
                if isinstance(source, Storage):
                    import io

                    import pyarrow.parquet as pq

                    from curation.concepts.inputs import file_key

                    data = source.read_listed(state, file_key(state, CALLS_FILE))
                    projected = pq.read_table(io.BytesIO(data), columns=["ask_key", "request_kind"])
                else:
                    projected = read_listed_table(source, state, CALLS_FILE, ["ask_key", "request_kind"])
                for row in projected.to_pylist():
                    if row["request_kind"] != kind:
                        continue
                    key = row.get("ask_key")
                    if not isinstance(key, str) or not key:
                        raise ConfirmRefused("confirmation request metadata has an empty ask_key")
                    keys.add(key)
                    if request_sources is not None:
                        request_sources.append((source.backend, key))
        finally:
            if source is not store and opened_sources is None:
                source.close()
    if not keys:
        raise ConfirmRefused("confirmation request metadata is empty")
    return sorted(keys)


def guard_confirmation_selection(store: Any, chunk_set: str | None, current: Any) -> bool:
    """Refuse a reselected S7 state before any answer columns are decoded."""
    selections = _ACTIVE_SELECTION.get()
    if selections is None:
        return False
    key = (_reservation_root_identity(store.backend), chunk_set)
    if key not in selections or selections[key] != current:
        raise ConfirmRefused("confirmation S7 selection changed before answer read")
    return True


def confirmation_tables(store: Any, chunk_set: str | None) -> list[bytes]:
    """Verify the entire selection and retain the exact bytes before any answer decode."""
    from curation.concepts.inputs import file_key
    from curation.vlm.stage_tables import CALLS_FILE

    from .cal_inputs import _run_chunks

    selections = _ACTIVE_SELECTION.get()
    sources = _ACTIVE_SELECTION_SOURCES.get()
    cached = _ACTIVE_VERIFIED_TABLES.get()
    if selections is None or sources is None or cached is None:
        raise ConfirmRefused("confirmation selection is unavailable")
    if not cached:
        verified: dict[tuple[str, str | None], list[bytes]] = {}
        for identity, selected in selections.items():
            source = sources[identity]
            if _run_chunks(source, identity[1]) != selected:
                raise ConfirmRefused("confirmation S7 selection changed before answer read")
            verified[identity] = [
                source.read_listed(state, file_key(state, CALLS_FILE)) for state in selected.states
            ]
        for identity, selected in selections.items():
            source = sources[identity]
            if _run_chunks(source, identity[1]) != selected:
                raise ConfirmRefused("confirmation S7 selection changed before answer read")
        cached.update(verified)
        marker = _ACTIVE_RESERVATION.get()
        if marker is not None and marker in _RESERVATION_OWNERS:
            _mark_answer_read(marker)
    key = (_reservation_root_identity(store.backend), chunk_set)
    if key not in cached:
        raise ConfirmRefused("confirmation S7 selection changed before answer read")
    return cached[key]


def check_confirmation_requests(request: str) -> None:
    """Check request identities across the frozen cohort before the loader decodes answers."""
    from .cal_inputs import _check_request

    selections = _ACTIVE_SELECTION.get()
    sources = _ACTIVE_SELECTION_SOURCES.get()
    if selections is not None and sources is not None:
        for root, chunk_set in selections:
            source = sources[(root, chunk_set)]
            _check_request(source, root, chunk_set, request)


def _reservation_root_identity(backend: Any) -> str:
    """Bind request identities to the actual configured storage namespace."""
    from curation.storage.object_store import ObjectBackend
    from curation.storage.posix import PosixBackend

    if isinstance(backend, PosixBackend):
        parts = ["posix", str(resolve(backend.root))]
    elif isinstance(backend, ObjectBackend):
        parts = ["object", backend.settings.endpoint_url, backend.bucket, backend.prefix]
    else:
        raise ConfirmRefused("unsupported confirmation reservation backend")
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def _owner_record(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ConfirmRefused("confirmation reservation owner record is unavailable") from None
    if not isinstance(value, dict):
        raise ConfirmRefused("confirmation reservation owner record is invalid")
    return value


def _owner_directory(record: Mapping[str, Any], root: Path, claim_key: str) -> Path:
    owner = record.get("owner")
    host = record.get("owner_host")
    if not isinstance(owner, str) or host != socket.gethostname():
        claim_identity = record.get("claim_keys", claim_key) if claim_key == "cohort marker" else claim_key
        raise ConfirmRefused(
            f"confirmation reservation owner cannot be checked on this host: "
            f"claim={claim_identity}, owner={owner}, host={host}, "
            f"phase={Path(str(owner)) / 'answer-read'}"
        )
    path = resolve(Path(owner))
    if not is_under(path, resolve(root)):
        raise ConfirmRefused("confirmation reservation owner lies outside the project")
    return path


def _recover_reservation(
    record: Mapping[str, Any], root: Path, remove: Callable[[], None], claim_key: str = "cohort marker"
) -> None:
    from curation.apply.errors import ApplyLocked
    from curation.apply.lock import journal_lock

    if not isinstance(record, dict) or record.get("phase") != "reserved":
        raise ConfirmRefused("confirmation reservation record is invalid")
    owner = _owner_directory(record, root, claim_key)
    try:
        with journal_lock(owner):
            current = _owner_record(owner / "marker.json")
            claim_keys = current.get("claim_keys")
            if not isinstance(claim_keys, list) or not all(isinstance(key, str) for key in claim_keys):
                raise ConfirmRefused("confirmation reservation owner record is invalid")
            if any(
                current.get(field) != record.get(field)
                for field in (
                    "owner",
                    "owner_host",
                    "phase",
                    "freeze_sha256",
                    "heldout_build_sha256",
                    "item_ids",
                    "run_id",
                )
            ) or (claim_key != "cohort marker" and claim_key not in claim_keys):
                raise ConfirmRefused("confirmation reservation owner record changed")
            phase = owner / "answer-read"
            if (owner / "answer-read").exists():
                if _owner_record(phase) != {
                    "owner": str(owner),
                    "owner_host": record.get("owner_host"),
                    "phase": "answer-read",
                }:
                    raise ConfirmRefused("confirmation reservation phase record is invalid")
                raise ConfirmRefused("a confirmation request was read already")
            remove()
    except ApplyLocked:
        raise ConfirmRefused("a confirmation request was read already") from None


def _mark_answer_read(marker: Path) -> None:
    record = _owner_record(marker)
    owner = record.get("owner")
    if not isinstance(owner, str) or marker not in _RESERVATION_OWNERS:
        raise ConfirmRefused("confirmation reservation owner is unavailable")
    if record != _owner_record(Path(owner) / "marker.json") or record.get("phase") != "reserved":
        raise ConfirmRefused("confirmation reservation owner record changed")
    path = Path(owner) / "answer-read"
    _publish_local(path, {"owner": owner, "owner_host": record.get("owner_host"), "phase": "answer-read"})
    _RESERVATION_OWNERS.pop(marker).__exit__(None, None, None)


def _publish_local(path: Path, record: Mapping[str, Any]) -> None:
    from curation.storage.posix import fsync_dir, temp_name

    temporary = path.with_name(temp_name(path.name))
    try:
        with temporary.open("xb") as stream:
            stream.write(json.dumps(record, sort_keys=True).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
        fsync_dir(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def reserve_cohort(
    f: Freeze,
    run_id: str,
    item_ids: Sequence[str],
    backend: Any,
    request_ids: Sequence[str],
    *,
    request_sources: Sequence[tuple[Any, str]] | None = None,
    owned_claims: list[tuple[Any, str]] | None = None,
) -> Path:
    """Reserve the freeze's sole cohort before opening any answers or labels."""
    if not request_ids or any(not isinstance(key, str) or not key for key in request_ids):
        raise ConfirmRefused("confirmation request identities must be nonempty")
    sources = request_sources if request_sources is not None else [(backend, key) for key in request_ids]
    if not sources:
        raise ConfirmRefused("confirmation request sources are empty")
    claims: dict[tuple[str, str], Any] = {}
    for source_backend, request_id in sources:
        claims[(_reservation_root_identity(source_backend), request_id)] = source_backend
    keyed_claims = [
        (
            "registry/confirm-reservations/"
            + hashlib.sha256(
                json.dumps([root_identity, request_id], ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
            source_backend,
        )
        for (root_identity, request_id), source_backend in sorted(claims.items())
    ]
    from curation.apply.lock import journal_lock
    from curation.storage.posix import fsync_dir, make_dirs_durable

    make_dirs_durable(f.marker_dir)
    marker = f.marker_dir / "cohort-reservation.json"
    owner = f.marker_dir / ".owners" / uuid.uuid4().hex
    make_dirs_durable(owner)
    lock = journal_lock(owner)
    lock.__enter__()
    owner_data = {"owner": str(owner), "owner_host": socket.gethostname(), "phase": "reserved"}
    marker_data = {
        **owner_data,
        "artifact_sha256": f.artifact_sha256,
        "freeze_sha256": f.freeze_sha256,
        "run_id": run_id,
        "heldout_build_sha256": f.heldout_build_sha256,
        "item_ids": sorted(item_ids),
        "claim_keys": sorted(key for key, _ in keyed_claims),
    }
    try:
        owner_marker = owner / "marker.json"
        _publish_local(owner_marker, marker_data)
        try:
            os.link(owner_marker, marker)
        except FileExistsError:
            previous = _owner_record(marker)

            def remove_marker() -> None:
                if _owner_record(marker) == previous:
                    marker.unlink()

            _recover_reservation(previous, f.project_root, remove_marker)
            os.link(owner_marker, marker)
        fsync_dir(marker.parent)
    except BaseException:
        lock.__exit__(None, None, None)
        raise
    body = json.dumps(
        {
            "freeze_sha256": f.freeze_sha256,
            "heldout_build_sha256": f.heldout_build_sha256,
            "item_ids": sorted(item_ids),
            "run_id": run_id,
            **owner_data,
        },
        sort_keys=True,
    ).encode("utf-8")
    acquired: list[tuple[Any, str]] = []
    try:
        for key, source_backend in keyed_claims:
            if not source_backend.create_if_absent(key, body):
                previous_body = source_backend.read(key)
                try:
                    previous = json.loads(previous_body)
                except ValueError:
                    raise ConfirmRefused("confirmation reservation record is invalid") from None

                def remove_claim(
                    backend: Any = source_backend, claim_key: str = key, expected: bytes = previous_body
                ) -> None:
                    if backend.read(claim_key) == expected:
                        backend.delete(claim_key)

                _recover_reservation(previous, f.project_root, remove_claim, key)
                if not source_backend.create_if_absent(key, body):
                    raise ConfirmRefused("a confirmation request was read already")
            acquired.append((source_backend, key))
    except BaseException:
        try:
            for source_backend, key in acquired:
                if source_backend.read(key) == body:
                    source_backend.delete(key)
            marker.unlink()
        finally:
            lock.__exit__(None, None, None)
        raise
    _RESERVATION_OWNERS[marker] = lock
    if owned_claims is not None:
        owned_claims.extend(acquired)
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
        store = Storage.open(StorageSettings.from_config(config), root, args.run_id)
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
                config=config,
                _guarded_answer_loader=True,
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
