"""`python -m curation.fit collect-artifact --profile P --project-root R --run-id ID --name FILE` (T-022b).

Writes the identity-map calibration file a VLM collection run needs: S7 refuses to start without an entry for the
mode both roles' answers will carry (`vlm/answer_modes.py`, `vlm/stage.py` `run_adjudication`), and the first run is the one that collects the raw
answers the fit calibrates. The file has `identity.fit_id: collect-identity`; S7 never turns it into a probability
(`Calibration.collect`), so the rows keep `raw_p_present` and stay unadjudicated, and no decision can read a probability
from them. `FILE` is a plain file name and must not be the profile's `fit.vlm_artifact` (the fitted file); the collection run's profile
names it in `vlm.stage.calibration_artifact`. One entry per request kind (`vlm.stage.calibration_kinds`).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path

from curation.profile import ProfileError, load_profile, thaw
from curation.profile.paths import against_cwd
from curation.router.artifact import canonical
from curation.storage import ObjectNotFound, Storage, StorageError, StorageSettings
from curation.storage.base import write_bytes
from curation.storage.keys import same_key
from curation.vlm.answer_modes import expected_modes_of
from curation.vlm.errors import VlmConfigError
from curation.vlm.settings import VlmSettings
from curation.vlm.stage import request_identity
from curation.vlm.stage_calibration import CalibrationError, load_calibration
from curation.vlm.stage_settings import calibration_kinds_of

from .artifacts import collect_document
from .errors import FitError
from .pairs import (
    KEYWORD_SCORER,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_OWN,
    SCORER,
    RoleIdentity,
    calibration_key_of,
)


def write_collect_file(
    store: Storage, vlm: VlmSettings, name: str, fitted_name: str, kind_groups: Mapping[str, str]
) -> list[tuple[object, ...]]:
    """Write `name`; returns the keys it holds (one per request kind, T-VLMKINDS). Refuses a non-plain name and the fitted
    file's own name (`fit.vlm_artifact`)."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise FitError(f"--name must be a plain file name directly under the data root, got {name!r}")
    if same_key(name, fitted_name):
        raise FitError(
            f"--name {name!r} names the profile's fit.vlm_artifact {fitted_name!r} (equal up to case): the collection file "
            "must not overwrite the fitted calibration; name another file and point the collection run's "
            "vlm.stage.calibration_artifact at it"
        )
    # fix round 1 (G2): an existing file is replaced only when it is a collection file itself (a rewrite after a role or
    # backend change); a router head, a fitted VLM map or any other file under that name is never overwritten
    try:
        store.backend.read(name)
    except ObjectNotFound:
        pass
    else:
        try:
            existing = load_calibration(store, name).collect
        except CalibrationError:
            existing = False
        if not existing:
            raise FitError(
                f"--name {name!r}: a file of that name exists under the data root and is not a VLM collection file (a "
                "router head, a fitted VLM map or another file); the collection file never replaces it: name another file"
            )
    keys: list[tuple[object, ...]] = []
    for kind in (KIND_OWN, KIND_CANDIDATE, KIND_KEYWORD):
        role = vlm.roles[KEYWORD_SCORER if kind == KIND_KEYWORD else SCORER]
        backend = vlm.backends[role.backend]
        modes = expected_modes_of(role, backend)
        identity = RoleIdentity(
            role.prompt_id,
            backend.model_revision,
            vlm.image_max_side,
            role.mode,
            modes,
            request_identity(vlm),
        )
        # the mode the answers will carry (`vlm/answer_modes.py`), the one S7's start check looks for
        mode = modes[0]
        keys.append(calibration_key_of(identity, mode, backend.provider, backend.model_id, kind_groups[kind]))
    doc = collect_document(keys)
    write_bytes(store.backend, name, canonical(doc))
    if not load_calibration(store, name).collect:
        raise FitError(f"{name!r} was written but does not read back as a collection file")
    return keys


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.fit collect-artifact", description=__doc__)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--name", required=True, help="plain file name of the collection file under the data root"
    )
    args = parser.parse_args(argv)
    args.profile = against_cwd(args.profile)
    root = args.project_root.resolve()
    try:
        config = load_profile(args.profile, project_root=root, mode="fit")
        vlm = VlmSettings.from_config(config, root, (SCORER, KEYWORD_SCORER))
        fitted_name = str(thaw(config.values)["fit"]["vlm_artifact"])
        kind_groups = calibration_kinds_of(config)
        store = Storage.open(StorageSettings.from_config(config), root, args.run_id)
    except (ProfileError, FitError, VlmConfigError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        keys = write_collect_file(store, vlm, args.name, fitted_name, kind_groups)
    except (FitError, VlmConfigError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(args.run_id)
    print(
        f"collection file {args.name!r}: {len(set(keys))} key(s); S7 keeps raw answers and gives no probability from it"
    )
    return 0
