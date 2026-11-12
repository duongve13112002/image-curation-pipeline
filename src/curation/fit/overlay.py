"""The dev-fitted profile file: hand-written header above a marker, fitted values and provenance below it.

`write_overlay` replaces everything below the marker with the adopted values of this run and a `fitted` block
(`origin`, `evidence`, `keys`) that the profile loader checks (rules.py `fitted_origin`): a production profile that
inherits the block is refused, so values fitted on the dev machine cannot reach a production run silently. The header is
never touched. The file is reloaded after the write; a file that does not load, or whose values differ from what was
written, is restored to its previous bytes and the run fails.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from curation.profile import ProfileError, load_profile, thaw

from .errors import FitError
from .result import FitResult

MARKER = "# --- below this line: written by `python -m curation.fit` ---"  # protocol-bound: splits the file
ORIGIN = "dev"  # protocol-bound: value of `fitted.origin` this mode writes (it refuses any non-smoke profile)


class _NoAliasDumper(yaml.SafeDumper):  # type: ignore[misc]  # PyYAML ships no stubs here
    def ignore_aliases(self, data: Any) -> bool:
        return True


def _set(tree: dict[str, Any], dotted: str, value: Any) -> None:
    *parents, leaf = dotted.split(".")
    node = tree
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = value


def _get(tree: Mapping[str, Any], dotted: str) -> Any:
    node: Any = tree
    for part in dotted.split("."):
        node = node[part]
    return node


def generated_block(results: Sequence[FitResult], evidence: Sequence[str]) -> tuple[str, dict[str, Any]]:
    """(YAML text, {dotted key: value}) of the adopted values; empty text when nothing is adopted."""
    values: dict[str, Any] = {}
    for r in results:
        if r.adopted:
            values.update(r.values)
    if not values:
        return "", {}
    tree: dict[str, Any] = {}
    for key in sorted(values):
        _set(tree, key, values[key])
    tree["fitted"] = {"origin": ORIGIN, "evidence": list(evidence), "keys": sorted(values)}
    text = yaml.dump(
        tree, Dumper=_NoAliasDumper, sort_keys=True, default_flow_style=False, allow_unicode=True
    )
    return text, values


def _plan(
    path: Path, results: Sequence[FitResult], evidence: Sequence[str]
) -> tuple[bytes, str, dict[str, Any]]:
    """(old bytes, new text, {dotted key: value}) of a rewrite; refuses a hand-written header that sets a generated
    key. Pure: nothing is written."""
    old = path.read_bytes()
    text = old.decode("utf-8")
    head = text.split(MARKER, 1)[0].rstrip("\n")
    body, values = generated_block(results, evidence)
    header_keys = set((yaml.safe_load(head) or {}).keys())
    clash = sorted(header_keys & set(yaml.safe_load(body) or {})) if body else []
    if clash:
        raise FitError(
            f"the hand-written part of {path.name} already sets {clash}; the fit mode owns those keys"
        )
    return old, f"{head}\n\n{MARKER}\n{body}", values


def check_overlay(path: Path, results: Sequence[FitResult], evidence: Sequence[str]) -> None:
    """Refuse a rewrite that `write_overlay` would refuse before it looks at the profile, so the caller can do it
    before it touches the evidence record the overlay will cite (T-FUP-C, review N2)."""
    _plan(path, results, evidence)


def write_overlay(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
) -> dict[str, Any]:
    """Rewrite the generated region of `path`; returns {dotted key: value} written."""
    old, new, values = _plan(path, results, evidence)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(new.encode("utf-8"))
    os.replace(tmp, path)
    try:
        loaded = thaw(load_profile(path, project_root=project_root).values)
        for key, value in values.items():
            if _get(loaded, key) != value:
                raise FitError(f"{key} reloads as {_get(loaded, key)!r}, not {value!r}")
    except BaseException as exc:
        # whatever interrupts the reload (an interrupt, memory exhaustion included) leaves the old overlay in place,
        # so it keeps matching the record `run_fit` restores (T-FUP-C fix 1, R1)
        path.write_bytes(old)
        if isinstance(exc, (ProfileError, FitError, KeyError)):
            raise FitError(
                f"the fitted values do not load back from {path.name} (file restored): {exc}"
            ) from exc
        raise
    return values
