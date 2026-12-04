"""`combine_cuts` (decision 256, R-004): the candidate-strong cut the profile holds is the stricter of two fitted cuts.

`router.candidate_strong_p_min` is fitted twice: on gold (the router fit, which refits the head it cuts) and on an external
human-labelled set (`external.py`, the same head frozen). Both are precision cuts, so the stricter one is the higher. It is
adopted only when **both** are fitted and confirmed; otherwise the key keeps its sentinel and the run writes the evidence with
a `not_run` reason that names which cut is missing (decision 253: the gold test result is never overridden by one cut alone).

No value is typed: each cut is read from the evidence record (`fit_result.json`) of the run that fitted it, the combined result
cites both records, and the value goes into the overlay through the one writer (`overlay.py`), so it passes the same checks as
any fitted value. The two cuts must stand on one probability scale: the external run's frozen calibrator must be the artifact
the gold run wrote (`fit_id` equal to the gold run id and, when the gold record carries the artifact's SHA-256, the same hash),
or the combination is refused (`not_run`). `combine` is the only adopter of the key (`owned.py`): the gold router fit keeps its
cut as evidence (`status: evidence_only`, value in `data.evidence_values`) and this module reads it from there; a record written
before that rule (`status: fitted`, value in `values`) reads the same.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.profile.rules import FIT_RECORD, FIT_RECORD_MAX_BYTES

from .artifacts import CALIBRATOR_ARTIFACTS
from .errors import FitError, FitInputError
from .evidence import REPORT_MD, report_dir
from .external import EXTERNAL_KEY, EXTERNAL_NAME
from .owned import COMBINE_NAME
from .result import EVIDENCE_ONLY, EVIDENCE_VALUES, FITTED, FitResult, not_run

GOLD_KEY = "router.candidate_strong_p_min"  # protocol-bound: the profile key both cuts are about
GOLD_NAME = (
    "router.candidate_strong"  # protocol-bound: the router fit's result name for that key (`router.NAMES[5]`)
)
COMBINED_NAME = COMBINE_NAME  # the one name the overlay merge lets adopt the key (`owned.OWNED_KEYS`)
FITTED_STATUSES = (
    EVIDENCE_ONLY,
    FITTED,
)  # protocol-bound: evidence_only is today's gold record, fitted an older one


@dataclass(frozen=True)
class Cut:
    """One fitted cut as its evidence record says it: the value, the record it is read from, or why there is none."""

    value: float | None
    evidence: str
    reason: str = ""
    record: Mapping[str, Any] | None = None


def combine_cuts(gold: float | None, external: float | None) -> float | None:
    """Decision 256: the higher (stricter) of the two cuts when both exist, else None (nothing is adopted)."""
    if gold is None or external is None:
        return None
    return max(gold, external)


def read_record(project_root: Path, rel: str) -> Mapping[str, Any]:
    """The fit record `<rel>` (project-relative, forward slashes), size-bounded and refused when it leaves the project."""
    root = project_root.resolve()
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise FitInputError(f"{rel!r} resolves outside the project root") from None
    try:
        if path.stat().st_size > FIT_RECORD_MAX_BYTES:
            raise FitInputError(f"{rel}: larger than {FIT_RECORD_MAX_BYTES} bytes")
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise FitInputError(f"{rel}: the fit record cannot be read: {exc}") from exc
    if not isinstance(body, dict):
        raise FitInputError(f"{rel}: the fit record is not a mapping")
    return body


def _cut_of(record: Mapping[str, Any], name: str, key: str, rel: str) -> Cut:
    """The fitted value of result `name` in `record`, or a `Cut` with the reason there is none (status, missing key)."""
    for item in record.get("results") or []:
        if isinstance(item, dict) and item.get("name") == name:
            if item.get("status") not in FITTED_STATUSES:
                return Cut(
                    None, rel, f"{name} is {item.get('status')!r} in {rel}: {item.get('reason')}", record
                )
            held = (item.get("values") or {}) or ((item.get("data") or {}).get(EVIDENCE_VALUES) or {})
            value = held.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return Cut(None, rel, f"{name} is fitted in {rel} but holds no number for {key}", record)
            return Cut(float(value), rel, "", record)
    return Cut(None, rel, f"{rel} holds no result named {name!r}", record)


def read_cuts(project_root: Path, evidence_root: str, gold_run: str, external_run: str) -> tuple[Cut, Cut]:
    """(gold cut, external cut) from the records `<evidence_root>/<run>/fit_result.json` of the two runs."""
    out: list[Cut] = []
    for run, name, key in ((gold_run, GOLD_NAME, GOLD_KEY), (external_run, EXTERNAL_NAME, EXTERNAL_KEY)):
        directory = report_dir(project_root, evidence_root, run)
        rel = (directory / FIT_RECORD).relative_to(project_root.resolve()).as_posix()
        out.append(_cut_of(read_record(project_root, rel), name, key, rel))
    return out[0], out[1]


BASIS_HASH = "run id and calibrator sha256"  # protocol-bound: what the same-scale check compared
BASIS_RUN = "run id only: the gold record carries no calibrator sha256 (written before fix round 1)"


def frozen_calibrator(external: Cut) -> Any:
    """The `frozen_calibrator` identity the external run recorded, or None."""
    frozen: Any = None
    for item in (external.record or {}).get("results") or []:
        if isinstance(item, dict) and item.get("name") == EXTERNAL_NAME:
            frozen = ((item.get("counts") or {}).get("external") or {}).get("frozen_calibrator")
    return frozen


def same_scale_problem(gold_run: str, external: Cut, gold: Cut | None = None) -> tuple[str | None, str]:
    """(why the two cuts are not on one probability scale or None, what was compared). The frozen calibrator of the external run
    must be the artifact the gold run wrote: its identity names the run that fitted it, and when the gold record carries the
    SHA-256 of the artifact it wrote (`info.calibrator_artifacts`), the frozen one must have the same hash, so a gold run id
    reused after a refit is caught."""
    frozen = frozen_calibrator(external)
    if not isinstance(frozen, dict) or "fit_id" not in frozen:
        return f"{external.evidence} records no frozen calibrator identity", BASIS_RUN
    if frozen["fit_id"] != gold_run:
        return (
            f"the external cut was fitted on the calibrator of run {frozen['fit_id']!r}, not the gold run {gold_run!r}: "
            "the two cuts are on different probability scales and are not combined"
        ), BASIS_RUN
    cited = ((gold.record if gold is not None else None) or {}).get("info") or {}
    hashes = cited.get(CALIBRATOR_ARTIFACTS) if isinstance(cited, dict) else None
    if not isinstance(hashes, dict) or not hashes:
        return None, BASIS_RUN
    name, sha = frozen.get("artifact"), frozen.get("sha256")
    if name not in hashes or hashes[name] != sha:
        return (
            f"the external cut was fitted on calibrator {name!r} with sha256 {sha!r}, but the gold run {gold_run!r} wrote "
            f"{hashes.get(name)!r} for it ({gold.evidence if gold is not None else 'its record'}): the artifact changed after "
            "the gold run, so the two cuts are on different probability scales and are not combined"
        ), BASIS_HASH
    return None, BASIS_HASH


def combined_result(
    gold: Cut, external: Cut, gold_run: str, external_run: str
) -> tuple[FitResult, dict[str, Any]]:
    """The result to write (fitted with the combined value, or `not_run` with the reason) and the facts it rests on."""
    facts: dict[str, Any] = {
        "decision": 256,
        "gold": {"run": gold_run, "evidence": gold.evidence, "value": gold.value, "reason": gold.reason},
        "external": {
            "run": external_run,
            "evidence": external.evidence,
            "value": external.value,
            "reason": external.reason,
        },
    }
    problems = [c.reason for c in (gold, external) if c.value is None]
    if not problems:
        scale, basis = same_scale_problem(gold_run, external, gold)
        facts["scale_check"] = basis
        if scale is not None:
            problems.append(scale)
    value = combine_cuts(gold.value, external.value)
    if problems or value is None:
        facts["combined"] = None
        reason = "no combined cut: " + "; ".join(problems or ["a cut is missing"])
        return not_run(
            COMBINED_NAME, reason, notes=(f"{GOLD_KEY} keeps its sentinel (decision 256 needs both cuts)",)
        ), facts
    facts["combined"] = value
    facts["stricter"] = (
        "gold" if gold.value is not None and gold.value >= (external.value or 0.0) else "external"
    )
    reason = (
        f"decision 256: the stricter (higher) of the gold cut {gold.value:.6g} ({gold.evidence}) and the external cut "
        f"{external.value:.6g} ({external.evidence}) is {value:.6g}"
    )
    return (
        FitResult(
            COMBINED_NAME,
            FITTED,
            reason,
            values={GOLD_KEY: value},
            data={"combined_from": facts},
            notes=(reason,),
        ),
        facts,
    )


def run_combine(
    config: Any,
    settings: Any,
    *,
    project_root: Path,
    run_id: str,
    overlay: Path,
    gold_run: str,
    external_run: str,
) -> tuple[FitResult, Path, dict[str, Any]]:
    """Read both cuts, write the evidence `<evidence_root>/<run_id>/`, and the overlay only when a value is adopted."""
    from . import evidence as evidence_mod
    from . import overlay as overlay_mod
    from .operating import apply_operating_points

    if run_id in (gold_run, external_run):
        raise FitError(
            "the combine run id must differ from the two runs it reads (their records are evidence)"
        )
    from curation.profile import thaw

    router = thaw(config.values).get("router")
    if isinstance(router, Mapping) and "reference" in router:
        from .router import REFERENCE_PHASE2

        raise FitError(REFERENCE_PHASE2.format(what="the `combine` mode"))
    root = project_root.resolve()
    gold, external = read_cuts(root, settings.evidence_root, gold_run, external_run)
    result, facts = combined_result(gold, external, gold_run, external_run)
    results = apply_operating_points([result], settings.operating_points)
    evidence = report_dir(root, settings.evidence_root, run_id)
    bulk = report_dir(root, settings.report_root, run_id)
    md_rel = (evidence / REPORT_MD).relative_to(root).as_posix()
    overlay_rel = overlay.resolve().relative_to(root).as_posix()
    model = ((external.record or {}).get("info") or {}).get("embedding_model")
    info: dict[str, Any] = {"scenarios": {}, "combine": facts}
    if model is not None:
        info["embedding_model"] = model
    adopted = any(r.adopted for r in results)
    frozen = frozen_calibrator(external)
    if (
        adopted
        and isinstance(frozen, dict)
        and isinstance(frozen.get("artifact"), str)
        and isinstance(frozen.get("sha256"), str)
    ):
        # RR1: the cut is on the scale of this exact artifact; the overlay releases it when a later run writes another one
        info[CALIBRATOR_ARTIFACTS] = {frozen["artifact"]: frozen["sha256"]}
    previous = None
    operating = {key: point.why() for key, point in settings.operating_points.items()}
    if adopted:
        previous, _ = overlay_mod.check_overlay(overlay, root, results, [md_rel], None, operating)
    old_record = {name: _read_bytes(evidence / name) for name in (REPORT_MD, evidence_mod.REPORT_JSON)}
    old_overlay = _read_bytes(overlay)
    bulk_snapshot = evidence_mod.BulkSnapshot.capture(bulk)
    try:
        evidence_mod.write_report(
            evidence,
            bulk,
            results,
            run_id=run_id,
            config_hash=config.config_hash(),
            settings=settings,
            info=info,
            overlay=overlay_rel if adopted else "none: nothing adopted, the overlay is not written",
            bulk=bulk.relative_to(root).as_posix(),
        )
        if adopted:
            overlay_mod.write_overlay(
                overlay, root, results, [md_rel], scenarios=None, previous=previous, operating=operating
            )
    except BaseException as exc:
        targets: list[tuple[Path, bytes | None]] = [
            (evidence / name, old) for name, old in old_record.items()
        ]
        targets.append((overlay, old_overlay))
        evidence_mod.restore_files(targets, exc)
        bulk_snapshot.restore(exc)
        raise
    bulk_snapshot.discard()
    return results[0], evidence / evidence_mod.REPORT_JSON, facts


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
