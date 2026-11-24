"""Install the per-split key tables of a built corpus into a run's data root.

`build` writes the answer key of each side (`calibration`, `held_out`) into its own Storage root below the output folder
(`<output_root>/key/<side>/`, listed in `<output_root>/key_index.json`). The fit and the evaluation read a scenario from
the RUN's data root, so the key of the side a run covers must be there under the run's source ids. This command copies
the finished `ground_truth` shards of one side into the data root of a profile: every path is resolved through links and
must lie inside the project, and a table that already exists is compared by content, never replaced (a different table
is refused, an identical one is left as it is). The pipeline's own stage state in that root is not touched.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from curation.fit.inputs import KIND_NEAR_DUP
from curation.fspath import is_under, resolve
from curation.ground_truth import LoadedScenario, load_scenario
from curation.ground_truth.build import (
    DEFECT_FILE,
    FILES_FILE,
    LABELS_FILE,
    REPORT_FILE,
    SCENARIOS_FILE,
    STAGE,
)
from curation.ground_truth.hooks import load_defect_rows
from curation.ground_truth.tables import (
    DEFECT_SCHEMA,
    FILES_SCHEMA,
    LABELS_SCHEMA,
    SCENARIOS_SCHEMA,
    make_table,
)
from curation.profile import load_profile
from curation.storage import Storage, StorageSettings, shard_id_for

from .label_table import KEY_INDEX
from .split import CALIBRATION, HELD_OUT


class InstallError(Exception):
    """A refusal: an outside path, a missing key table, or a different table already installed."""


EVIDENCE_README = """# What "gold" means in these evidence files

The fit evidence written under this folder (router cuts, Haiku calibration, decision cuts) says "gold", "hand-sorted"
and "clean images". In this run those words do NOT mean the user's hand-sorted set. The key tables of the calibration
data root carry `annotator user` only because the fit readers take nothing else (PM decision pending user review).
The rows are:

- public-benchmark class labels (a benchmark's own labels, marked `annotator user`), and
- construction rows made by the corpus builder (off-topic, edited, defect and near-duplicate images, `annotator builder`
  or `gold_partial`; an off-topic image is a construction negative, an ASSUMPTION), and
- the gold copy, built from the user's own gold folders (the only rows that are the user's own labels).

The silver, keyword-review and technical fits are NOT run on these data roots (their inputs would treat benchmark
class labels as the user's hand-sorted gold). The fits run here fit on the calibration side's `dev` rows and confirm
on its `test` rows; the held-out side is never fitted on.
"""


def write_evidence_readme(path: Path, project_root: Path) -> Path:
    """Write the fixed statement `EVIDENCE_README` to `path` (inside the project, resolved through links)."""
    root = resolve(project_root)
    got = resolve(path if path.is_absolute() else root / path)
    if not is_under(got, root):
        raise InstallError(f"{str(path)!r} resolves outside the project root")
    got.parent.mkdir(parents=True, exist_ok=True)
    got.write_text(EVIDENCE_README, encoding="utf-8", newline="\n")
    return got


def profile_storage(profile: Path, project_root: Path) -> StorageSettings:
    """The `storage` settings of a run profile (a data root of that profile receives the key)."""
    config = load_profile(profile, project_root=resolve(project_root), mode="score")
    return StorageSettings.from_config(config)


def open_store(
    settings: StorageSettings, project_root: Path, run_id: str, data_root: Path | None = None
) -> Storage:
    """A Storage with `settings` (`data_root`: another root of the same project, same storage settings)."""
    root = resolve(project_root)
    if data_root is not None:
        got = resolve(data_root if data_root.is_absolute() else root / data_root)
        if not is_under(got, root):
            raise InstallError(f"{str(data_root)!r} resolves outside the project root")
        settings = dataclasses.replace(settings, data_root=got.relative_to(root).as_posix())
    return Storage.open(settings, root, run_id)


def read_index(built: Path, side: str, project_root: Path) -> tuple[Path, dict[str, str]]:
    """(root of the side's key store, scenario id -> kind) from the build's `key_index.json`."""
    root = resolve(project_root)
    built_dir = resolve(built if built.is_absolute() else root / built)
    if not is_under(built_dir, root):
        raise InstallError(f"--built {str(built)!r} resolves outside the project root")
    path = built_dir / KEY_INDEX
    if not path.is_file():
        raise InstallError(
            f"{str(path)!r} is missing: this folder holds no finished build (run `build` first)"
        )
    index = json.loads(path.read_text(encoding="utf-8"))
    if side not in index:
        raise InstallError(f"side {side!r} is not in the key index (has {sorted(index)})")
    return built_dir / index[side]["root"], dict(index[side]["scenarios"])


def digest(loaded: LoadedScenario, defect: Sequence[Mapping[str, Any]] = ()) -> str:
    """Content digest of a scenario's key (rows, files, scenario row, report, and the `labels_defect` rows of a
    `defect_positives` scenario), independent of attempt ids. The defect part is added only when there are rows, so the
    digest of every other scenario is unchanged."""
    parts: dict[str, Any] = {
        "labels": sorted(loaded.labels, key=lambda r: r["occurrence_id"]["relative_path"]),
        "files": sorted(loaded.files, key=lambda r: r["relative_path"]),
        "scenario": loaded.scenario,
        "report": loaded.report,
    }
    if defect:
        parts["defect"] = sorted(
            defect,
            key=lambda r: (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"], r["field"]),
        )
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def as_near_duplicates(
    loaded: Mapping[str, LoadedScenario | None], ids: Collection[str]
) -> dict[str, LoadedScenario]:
    """The scenarios `ids` re-kinded `KIND_NEAR_DUP` (T-NDREFIT, decision 458): the dedup fit reads true pairs only from
    scenarios of that kind (`fit/inputs.py` `dup_data`), and a scenario id is a decoded source id, so the key of an
    existing source is installed under its own id with ONLY the scenario row's and the report's `kind` changed (labels,
    files, fingerprint stay the build's; `near_dup_group` is read from the existing label rows, no new rule). A scenario
    without a group row is a legitimate all-negative member (its pairs count as foreign); at least one id must carry a
    group, else the fit would see no true pair. Refused: an id the build lacks."""
    missing = sorted(set(ids) - set(loaded))
    if missing:
        raise InstallError(f"--as-near-duplicates names scenarios the build's key store lacks: {missing}")
    out: dict[str, LoadedScenario] = {}
    for sid in sorted(ids):
        sc = loaded[sid]
        assert sc is not None  # the caller refused a missing scenario before
        out[sid] = dataclasses.replace(
            sc, scenario={**sc.scenario, "kind": KIND_NEAR_DUP}, report={**sc.report, "kind": KIND_NEAR_DUP}
        )
    if out and not any(r["near_dup_group"] is not None for sc in out.values() for r in sc.labels):
        raise InstallError(
            f"none of the scenarios {sorted(out)} has a `near_dup_group` row: no true pair to fit on"
        )
    return out


def _write(
    store: Storage, loaded: LoadedScenario, stage_hash: str, defect: Sequence[Mapping[str, Any]] = ()
) -> None:
    sid = str(loaded.scenario["scenario_id"])
    with store.shard_writer(
        STAGE, shard_id_for(sid), stage_hash, str(loaded.scenario["gold_fingerprint"])
    ) as w:
        w.write_parquet(LABELS_FILE, make_table(list(loaded.labels), LABELS_SCHEMA))
        w.write_parquet(FILES_FILE, make_table(list(loaded.files), FILES_SCHEMA))
        w.write_parquet(SCENARIOS_FILE, make_table([dict(loaded.scenario)], SCENARIOS_SCHEMA))
        if defect:
            w.write_parquet(DEFECT_FILE, make_table([dict(r) for r in defect], DEFECT_SCHEMA))
        w.write_bytes(REPORT_FILE, json.dumps(loaded.report, sort_keys=True).encode("utf-8"))


def install_key_tables(
    built: Path,
    side: str,
    settings: StorageSettings,
    project_root: Path,
    *,
    run_id: str = "e2e-install-key",
    dry_run: bool = False,
    replace: bool = False,
    near_duplicates: Collection[str] = (),
) -> list[Mapping[str, Any]]:
    """Copy every scenario key of `side` into the data root of `settings` (a run profile's storage). Returns one row per scenario:
    `scenario_id`, `kind`, `rows`, `status` (`installed`, `already_installed`, `would_install`, and with `replace`:
    `replaced`, `would_replace`).

    `replace` (explicit, never a default) lets an installed scenario whose key table differs be rewritten from the build:
    one new `ground_truth` shard attempt for that scenario and nothing else. Only the fit readers load that shard (the
    pipeline stages S0-S7 keep their own stage state), so no stage state is invalidated; an identical table is still
    left as it is.

    `near_duplicates` (explicit, empty by default) installs those scenario ids with kind `near_duplicates` (see
    `as_near_duplicates`); it differs from an installed table of the build's kind, so it needs `replace`, and the build's
    own kind comes back by installing again with `replace` and no `near_duplicates`."""
    if side not in (CALIBRATION, HELD_OUT):
        raise InstallError(f"side must be {CALIBRATION!r} or {HELD_OUT!r}, got {side!r}")
    src_root, scenarios = read_index(built, side, project_root)
    src = open_store(settings, project_root, f"{run_id}-src", data_root=src_root)
    try:
        loaded = {sid: load_scenario(src, sid) for sid in sorted(scenarios)}
        defects = {
            sid: load_defect_rows(src, sid) for sid in sorted(scenarios)
        }  # [] unless `defect_positives`
        states = {sid: src.read_state(STAGE, shard_id_for(sid)) for sid in loaded}
    finally:
        src.close(f"{run_id}-src")
    missing = sorted(sid for sid, v in loaded.items() if v is None or states[sid] is None)
    if missing:
        raise InstallError(f"the build's key store lacks the scenarios {missing}")
    loaded.update(as_near_duplicates(loaded, near_duplicates))
    dst = open_store(settings, project_root, run_id)
    out: list[Mapping[str, Any]] = []
    try:
        for sid, sc in loaded.items():
            assert sc is not None and states[sid] is not None
            have = load_scenario(dst, sid)
            if have is not None:
                if digest(have, load_defect_rows(dst, sid)) == digest(sc, defects[sid]):
                    status = "already_installed"
                elif not replace:
                    raise InstallError(
                        f"scenario {sid!r} is already installed in this data root with a different key table; "
                        "refusing to overwrite it (use a new data root, or `--replace` to rewrite this key from the build)"
                    )
                elif dry_run:
                    status = "would_replace"
                else:
                    _write(dst, sc, states[sid].stage_hash, defects[sid])  # type: ignore[union-attr]
                    status = "replaced"
            elif dry_run:
                status = "would_install"
            else:
                _write(dst, sc, states[sid].stage_hash, defects[sid])  # type: ignore[union-attr]
                status = "installed"
            out.append(
                {"scenario_id": sid, "kind": sc.scenario["kind"], "rows": len(sc.labels), "status": status}
            )
    finally:
        dst.close(run_id)
    return out
