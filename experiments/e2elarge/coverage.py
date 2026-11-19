"""Which labelled rows each fit of the run procedure reads from the installed key tables.

Every count comes from the fit's OWN reader function (`fit.pairs.truth_of` for the router and Haiku fits,
`fit.inputs.gold_images` for the technical fit) on the key rows of one side, with the kinds the fit accepts
(`fit.cal_inputs.CAL_KINDS`, `fit.inputs.USED_KINDS`). The S0 `files` rows are synthesised (every file decoded): the
counts are therefore an UPPER BOUND on what a real run reads (a file S0 cannot decode is dropped by the reader). A
fit with no accepted scenario kind reads zero rows and the table says so. Nothing here runs a stage or a model.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.fit.cal_inputs import CAL_KINDS
from curation.fit.inputs import HEALTH_KINDS, KIND_NEAR_DUP, TECHNICAL_KINDS, gold_images
from curation.fit.pairs import label_concept, label_keyword, truth_of
from curation.fspath import resolve
from curation.ground_truth import LoadedScenario, load_scenario
from curation.profile import load_profile
from curation.storage import StorageSettings

from .install import open_store, read_index

Row = Mapping[str, Any]


@dataclass(frozen=True)
class Fit:
    name: str
    step: str  # the procedure step of tasks/active/T-E2ELARGE-cfg.md that runs it, or "not run"
    kinds: tuple[str, ...]
    reader: str  # truth | keyword | gold_images | none


# protocol-bound: the fits the run procedure runs, with the readers' scenario kinds (fit/cal_inputs.py, fit/inputs.py)
FITS: tuple[Fit, ...] = (
    Fit("router cuts (--router --calibration-only)", "3.4", CAL_KINDS, "truth"),
    Fit(
        "Haiku calibration, own and candidate requests (--vlm-calls --calibration-only)",
        "3.7",
        CAL_KINDS,
        "truth",
    ),
    Fit("Haiku calibration, keyword requests (--vlm-calls --calibration-only)", "3.7", CAL_KINDS, "keyword"),
    Fit("decision cuts decision.vlm_* (adopted by 3.7 from the Haiku fits)", "3.7", CAL_KINDS, "truth"),
    Fit("technical fit (min side, aspect, size)", "not run", TECHNICAL_KINDS, "gold_images"),
    Fit("folder health fit", "not run", HEALTH_KINDS, "none"),
    Fit("near-duplicate fit", "not run", (KIND_NEAR_DUP,), "none"),
)


def synth_files(loaded: LoadedScenario) -> list[dict[str, Any]]:
    """S0 `files` rows as a fully decoded run would have them (content id = the file hash)."""
    return [
        {
            "source_id": loaded.scenario["scenario_id"],
            "relative_path": f["relative_path"],
            "status": "ok",
            "content_id": "sha256:" + f["sha256"],
            "folder": f["relative_path"].rsplit("/", 1)[0] if "/" in f["relative_path"] else "",
            "width": 8,
            "height": 8,
            "size_bytes": f["size"],
        }
        for f in loaded.files
    ]


SPLIT_NAMES = ("dev", "test")
CLASS_KEYS = tuple(f"{s}_{c}" for s in SPLIT_NAMES for c in ("present", "absent"))


def _count(fit: Fit, loaded: LoadedScenario) -> dict[str, int]:
    """`rows` plus, per split, the two classes a fit needs (`<split>_present`, `<split>_absent`).

    Classes come from the fit's own labelling function on the key alone: `present` = (image, concept) pairs the key says
    are true, `absent` = pairs the key says are false (a concept is a distinct keyword set of a fully known image; for
    the keyword reader, a keyword of such a set). S3 proposes only some candidates, so both are UPPER BOUNDS. An
    off-topic image whose folder keywords the key cannot judge gives neither class (it is `unknown`, never `absent`)."""
    files = synth_files(loaded)
    sid = str(loaded.scenario["scenario_id"])
    counts = dict.fromkeys(("rows", *CLASS_KEYS), 0)
    if fit.reader == "gold_images":
        counts["rows"] = len(gold_images(loaded.labels, files)[0])
        return counts
    if fit.reader not in ("truth", "keyword"):
        return counts
    truth = truth_of(sid, loaded.labels, files)[0]
    if fit.reader == "truth":
        counts["rows"] = len(truth)
        concepts = {tuple(sorted(t.present)) for t in truth.values() if not t.unknown and t.present}
        for t in truth.values():
            for c in concepts:
                lab = label_concept(c, t)
                if lab is not None and t.split in SPLIT_NAMES:
                    counts[f"{t.split}_{'present' if lab else 'absent'}"] += 1
        return counts
    # images whose folder keywords are not all known present: the partial-band keyword asks
    chosen = [t for t in truth.values() if t.unknown or len(t.present) > 1]
    counts["rows"] = len(chosen)
    words = sorted({k for t in truth.values() if not t.unknown for k in t.present})
    for t in chosen:
        for k in words:
            lab = label_keyword(k, t)
            if lab is not None and t.split in SPLIT_NAMES:
                counts[f"{t.split}_{'present' if lab else 'absent'}"] += 1
    return counts


def coverage_table(
    loaded: Mapping[str, LoadedScenario],
    fits: Sequence[Fit] = FITS,
    count: Callable[[Fit, LoadedScenario], Mapping[str, int]] = _count,
) -> list[dict[str, Any]]:
    """One row per (fit, scenario): the scenario's kind, whether the fit accepts it, the rows its reader reads and the
    per-split class counts."""
    out: list[dict[str, Any]] = []
    for fit in fits:
        for sid, sc in sorted(loaded.items()):
            kind = str(sc.scenario["kind"])
            ok = kind in fit.kinds
            got = count(fit, sc) if ok else {}
            out.append(
                {
                    "fit": fit.name, "step": fit.step, "scenario": sid, "kind": kind, "accepted": ok,
                    "rows": got.get("rows", 0), **{k: got.get(k, 0) for k in CLASS_KEYS},
                }
            )  # fmt: skip
    return out


def coverage_problems(rows: Sequence[Mapping[str, Any]], min_items: int) -> list[str]:
    """The fits the procedure RUNS whose pooled classes fall below `min_items` (`ground_truth.min_items_per_class`) on
    `dev` or on `test`: such a fit cannot confirm any value and would end `not_run`, so the run must stop (step 3.1b)."""
    pooled: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["accepted"] and r["step"] != "not run":
            acc = pooled.setdefault(str(r["fit"]), dict.fromkeys(CLASS_KEYS, 0))
            for k in CLASS_KEYS:
                acc[k] += int(r[k])
    return [
        f"{fit} (step {next(r['step'] for r in rows if r['fit'] == fit)}): {k} = {n}, minimum {min_items}"
        for fit, acc in pooled.items()
        for k, n in acc.items()
        if n < min_items
    ]


def key_coverage(
    built: Path, side: str, settings: StorageSettings, project_root: Path
) -> list[dict[str, Any]]:
    """The table for the key of `side` in a finished build (read through the same Storage layer the fits use)."""
    root, scenarios = read_index(built, side, project_root)
    store = open_store(settings, project_root, "e2e-coverage", data_root=root)
    try:
        loaded = {}
        for sid in scenarios:
            sc = load_scenario(store, sid)
            if sc is None:
                raise ValueError(f"the key store of {side!r} lacks scenario {sid!r}")
            loaded[sid] = sc
    finally:
        store.close("e2e-coverage")
    return coverage_table(loaded)


def min_items_per_class(profile: Path, project_root: Path) -> int:
    """`ground_truth.min_items_per_class` of a run profile (the floor every fit applies to each class of each split)."""
    config = load_profile(profile, project_root=resolve(project_root), mode="score")
    return int(config.values["ground_truth"]["min_items_per_class"])


def markdown(rows: Sequence[Mapping[str, Any]], min_items: int | None = None) -> str:
    lines = [
        "| fit | step | scenario | kind | accepted | rows read (upper bound) | dev present | dev absent | test present | test absent |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['fit']} | {r['step']} | {r['scenario']} | {r['kind']} | {'yes' if r['accepted'] else 'no'} | {r['rows']} | "
        + " | ".join(str(r[k]) for k in CLASS_KEYS)
        + " |"
        for r in rows
    ]
    if min_items is not None:
        bad = coverage_problems(rows, min_items)
        lines += ["", f"Floor per class and split: {min_items} (`ground_truth.min_items_per_class`)."]
        lines += [f"STOP: {b}" for b in bad] or [
            "Every fit the procedure runs reaches the floor on dev and on test."
        ]
    return "\n".join(lines)
