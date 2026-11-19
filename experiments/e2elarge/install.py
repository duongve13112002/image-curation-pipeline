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
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from curation.fspath import is_under, resolve
from curation.ground_truth import LoadedScenario, load_scenario
from curation.ground_truth.build import FILES_FILE, LABELS_FILE, REPORT_FILE, SCENARIOS_FILE, STAGE
from curation.ground_truth.tables import FILES_SCHEMA, LABELS_SCHEMA, SCENARIOS_SCHEMA, make_table
from curation.profile import load_profile
from curation.storage import Storage, StorageSettings, shard_id_for

from .label_table import KEY_INDEX
from .split import CALIBRATION, HELD_OUT


class InstallError(Exception):
    """A refusal: an outside path, a missing key table, or a different table already installed."""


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


def digest(loaded: LoadedScenario) -> str:
    """Content digest of a scenario's key (rows, files, scenario row, report), independent of attempt ids."""
    parts = {
        "labels": sorted(loaded.labels, key=lambda r: r["occurrence_id"]["relative_path"]),
        "files": sorted(loaded.files, key=lambda r: r["relative_path"]),
        "scenario": loaded.scenario,
        "report": loaded.report,
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _write(store: Storage, loaded: LoadedScenario, stage_hash: str) -> None:
    sid = str(loaded.scenario["scenario_id"])
    with store.shard_writer(
        STAGE, shard_id_for(sid), stage_hash, str(loaded.scenario["gold_fingerprint"])
    ) as w:
        w.write_parquet(LABELS_FILE, make_table(list(loaded.labels), LABELS_SCHEMA))
        w.write_parquet(FILES_FILE, make_table(list(loaded.files), FILES_SCHEMA))
        w.write_parquet(SCENARIOS_FILE, make_table([dict(loaded.scenario)], SCENARIOS_SCHEMA))
        w.write_bytes(REPORT_FILE, json.dumps(loaded.report, sort_keys=True).encode("utf-8"))


def install_key_tables(
    built: Path,
    side: str,
    settings: StorageSettings,
    project_root: Path,
    *,
    run_id: str = "e2e-install-key",
    dry_run: bool = False,
) -> list[Mapping[str, Any]]:
    """Copy every scenario key of `side` into the data root of `settings` (a run profile's storage). Returns one row per scenario:
    `scenario_id`, `kind`, `rows`, `status` (`installed`, `already_installed`, `would_install`)."""
    if side not in (CALIBRATION, HELD_OUT):
        raise InstallError(f"side must be {CALIBRATION!r} or {HELD_OUT!r}, got {side!r}")
    src_root, scenarios = read_index(built, side, project_root)
    src = open_store(settings, project_root, f"{run_id}-src", data_root=src_root)
    try:
        loaded = {sid: load_scenario(src, sid) for sid in sorted(scenarios)}
        states = {sid: src.read_state(STAGE, shard_id_for(sid)) for sid in loaded}
    finally:
        src.close(f"{run_id}-src")
    missing = sorted(sid for sid, v in loaded.items() if v is None or states[sid] is None)
    if missing:
        raise InstallError(f"the build's key store lacks the scenarios {missing}")
    dst = open_store(settings, project_root, run_id)
    out: list[Mapping[str, Any]] = []
    try:
        for sid, sc in loaded.items():
            assert sc is not None and states[sid] is not None
            have = load_scenario(dst, sid)
            if have is not None:
                if digest(have) != digest(sc):
                    raise InstallError(
                        f"scenario {sid!r} is already installed in this data root with a different key table; "
                        "refusing to overwrite it (use a new data root or remove the old key deliberately)"
                    )
                status = "already_installed"
            elif dry_run:
                status = "would_install"
            else:
                _write(dst, sc, states[sid].stage_hash)  # type: ignore[union-attr]
                status = "installed"
            out.append({"scenario_id": sid, "kind": scenarios[sid], "rows": len(sc.labels), "status": status})
    finally:
        dst.close(run_id)
    return out
