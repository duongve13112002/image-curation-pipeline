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
from curation.fit.pairs import truth_of
from curation.ground_truth import LoadedScenario, load_scenario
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
    Fit("router cuts (--router --router-only)", "3.4", CAL_KINDS, "truth"),
    Fit("Haiku calibration, own and candidate requests (--vlm-calls)", "3.7", CAL_KINDS, "truth"),
    Fit("Haiku calibration, keyword requests (--vlm-calls)", "3.7", CAL_KINDS, "keyword"),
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


def _count(fit: Fit, loaded: LoadedScenario) -> int:
    files = synth_files(loaded)
    sid = str(loaded.scenario["scenario_id"])
    if fit.reader == "truth":
        return len(truth_of(sid, loaded.labels, files)[0])
    if (
        fit.reader == "keyword"
    ):  # images whose folder keywords are not all known present: the partial-band keyword asks
        truth = truth_of(sid, loaded.labels, files)[0]
        return sum(1 for t in truth.values() if t.unknown or len(t.present) > 1)
    if fit.reader == "gold_images":
        return len(gold_images(loaded.labels, files)[0])
    return 0


def coverage_table(
    loaded: Mapping[str, LoadedScenario],
    fits: Sequence[Fit] = FITS,
    count: Callable[[Fit, LoadedScenario], int] = _count,
) -> list[dict[str, Any]]:
    """One row per (fit, scenario): the scenario's kind, whether the fit accepts it, and the rows its reader reads."""
    out: list[dict[str, Any]] = []
    for fit in fits:
        for sid, sc in sorted(loaded.items()):
            kind = str(sc.scenario["kind"])
            ok = kind in fit.kinds
            out.append(
                {
                    "fit": fit.name, "step": fit.step, "scenario": sid, "kind": kind, "accepted": ok,
                    "rows": count(fit, sc) if ok else 0,
                }
            )  # fmt: skip
    return out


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


def markdown(rows: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        "| fit | step | scenario | kind | accepted | rows read (upper bound) |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['fit']} | {r['step']} | {r['scenario']} | {r['kind']} | {'yes' if r['accepted'] else 'no'} | {r['rows']} |"
        for r in rows
    ]
    return "\n".join(lines)
