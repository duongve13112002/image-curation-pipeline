"""Which models share a family, and the one warning for a model id the map does not name.

R-007 and decisions 190 and 235: `ground_truth.silver.families` is an admin setting (model id -> family name). A model id with
no entry is its own family and the run continues; the one thing it does is warn, once per id per process (`warn_unmapped`), so a
Claude model nobody mapped is visible in the log. This is the single warning path of the guards (`ground_truth.silver.family_of`)
and of the profile (`warn_unmapped_model_ids`, called by `Config.check_mode`). A run mode that reads no label (`score`, `route`,
`review-export`, `review-run`, `decide`, `apply`) never compares families and never warns.
Data, not logic: `FAMILY_MODES` names each mode and the profile keys whose model ids it compares. A value that is still a
sentinel (`deploy_required`, `fit_from_*`) names no model yet and is skipped.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from typing import Any

from .reads import get_path

LOG = logging.getLogger(
    "curation.profile.families"
)  # the project's warning path: a `curation.*` logger, as `curation.vlm`

_WARNED: set[str] = set()
_LOCK = threading.Lock()

# Model-id keys of the judges the agent CLIs run (`review.agents.providers.<name>.model`).
_JUDGES = ("review.agents.providers.*.model",)
# Scorer and teacher ids a fit compares with the judges: the VLM backends, the S3 embedding and the S2 quality head.
_SCORERS = ("vlm.backends.*.model.id", "embedding.main_model.chosen", "gpu_pass.heads.iqa.model")

# mode -> the key patterns (one `*` = every name of a map) whose model ids the mode compares.
FAMILY_MODES: dict[str, tuple[str, ...]] = {
    "fit": (*_JUDGES, *_SCORERS),
    "silver-judge": _JUDGES,
    "keyword-judge": _JUDGES,
}


def warn_unmapped(model_id: str, where: str) -> None:
    """Warn that `model_id` has no entry in `ground_truth.silver.families` and is treated as its own family. Once per id per
    process (a run is one process): the same id met again, by another guard or by the profile check, stays silent."""
    with _LOCK:
        if model_id in _WARNED:
            return
        _WARNED.add(model_id)
    LOG.warning(
        "model %r has no entry in ground_truth.silver.families: it is treated as its own family (%s); map it to the family "
        "of the models it must not judge or be scored against (R-007)",
        model_id,
        where,
    )


def reset_warned() -> None:
    """Forget which ids were warned about (the start of a run in a long-lived process; the tests)."""
    with _LOCK:
        _WARNED.clear()


def _expand(values: Mapping[str, Any], pattern: str) -> list[tuple[str, Any]]:
    paths: list[tuple[str, Any]] = [("", values)]
    for part in pattern.split("."):
        nxt: list[tuple[str, Any]] = []
        for path, node in paths:
            if not isinstance(node, Mapping):
                continue
            names = list(node) if part == "*" else [part]
            nxt += [(f"{path}.{n}" if path else n, node[n]) for n in names if n in node]
        paths = nxt
    return paths


def unmapped_model_ids(values: Mapping[str, Any], mode: str) -> list[tuple[str, str]]:
    """(key path, model id) of every model id `mode` compares that has no entry in `ground_truth.silver.families`."""
    patterns = FAMILY_MODES.get(mode)
    if patterns is None:
        return []
    mapping = get_path(values, "ground_truth.silver.families")
    mapped = mapping if isinstance(mapping, Mapping) else {}
    out: list[tuple[str, str]] = []
    for pattern in patterns:
        for path, value in _expand(values, pattern):
            # a sentinel is a `Sentinel` object, never a str: it names no model yet and is skipped here
            if isinstance(value, str) and not mapped.get(value):
                out.append((path, value))
    return out


def warn_unmapped_model_ids(values: Mapping[str, Any], mode: str) -> None:
    """The profile's side of the warning: every unmapped model id `mode` compares, once per id; never an error."""
    for path, model_id in unmapped_model_ids(values, mode):
        warn_unmapped(model_id, f"{path}, mode {mode!r}")
