"""The dev-fitted profile file: hand-written header above a marker, fitted values and provenance below it.

`write_overlay` merges this run into the generated region below the marker (T-FITMERGE, decision pending user review): a
run replaces only the keys it adopted, plus the keys of an experiment that ran on the same scenarios and refused them; every
other key keeps its value and the evidence report it was fitted by, so fits on different scenarios do not erase each other.
The `fitted` block (`origin`, `evidence`, `keys`, `records`) binds each key to its own evidence report; the profile loader
checks every value against that report's record (rules.py `fitted_origin`), and a production profile that inherits the
block is refused, so values fitted on the dev machine cannot reach a production run silently. The header is never touched.
The file is reloaded after the write; a file that does not load, or whose values differ from what was written, is restored to
its previous bytes and the run fails.

A block without `records` (written before T-FITMERGE) names one evidence report for all its keys; it is read as one record
and rewritten in the new shape on the next merge.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from curation.profile import ProfileError, load_profile, thaw
from curation.profile.rules import FIT_RECORD, FIT_RECORD_MAX_BYTES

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


@dataclass(frozen=True)
class Previous:
    """The generated region as it stands: each key with its value, the evidence report it is bound to, the experiment
    that adopted it and the scenario ids that report's run used (None when its record does not say)."""

    values: Mapping[str, Any] = field(default_factory=dict)
    source: Mapping[str, str] = field(default_factory=dict)
    owner: Mapping[str, str | None] = field(default_factory=dict)
    scope: Mapping[str, frozenset[str] | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Merged:
    """The generated region after this run: `released` lists each old key this run removes, with the reason."""

    values: Mapping[str, Any]
    source: Mapping[str, str]
    released: Mapping[str, str]
    adopted: Mapping[str, Any]  # the values of this run alone


def _bindings(block: Any, name: str) -> dict[str, str]:
    """{dotted key: evidence report} of a `fitted` block, in either shape."""
    if not isinstance(block, dict):
        raise FitError(f"the `fitted` block of {name} is not a mapping")
    records = block.get("records")
    out: dict[str, str] = {}
    if records is None:
        evidence, keys = block.get("evidence"), block.get("keys")
        if not (
            isinstance(evidence, list) and isinstance(keys, list) and all(isinstance(k, str) for k in keys)
        ):
            raise FitError(f"the `fitted` block of {name} has no readable `evidence` and `keys`")
        if len(evidence) != 1 or not isinstance(evidence[0], str):
            raise FitError(
                f"the `fitted` block of {name} names {len(evidence)} evidence reports without `records`: "
                "it cannot tell which report each key cites; repair the block by hand"
            )
        return {k: evidence[0] for k in keys}
    if not isinstance(records, list):
        raise FitError(f"`fitted.records` of {name} is not a list")
    for rec in records:
        if not (
            isinstance(rec, dict)
            and isinstance(rec.get("evidence"), str)
            and isinstance(rec.get("keys"), list)
            and all(isinstance(k, str) for k in rec["keys"])
        ):
            raise FitError(f"`fitted.records` of {name} holds an entry without `evidence` and `keys`")
        for key in rec["keys"]:
            if key in out:
                raise FitError(f"`fitted.records` of {name} binds {key!r} to two evidence reports")
            out[key] = rec["evidence"]
    return out


def _record_facts(project_root: Path, rel: str) -> tuple[frozenset[str] | None, dict[str, str]]:
    """(scenario ids, {dotted key: experiment name}) of the fit record beside an evidence report."""
    root = project_root.resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise FitError(f"the overlay cites {rel!r}, which lies outside the project root") from None
    record_file = target.with_name(FIT_RECORD)
    try:
        if record_file.stat().st_size > FIT_RECORD_MAX_BYTES:
            raise FitError(f"the fit record beside {rel!r} is larger than {FIT_RECORD_MAX_BYTES} bytes")
        record = json.loads(record_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise FitError(
            f"the overlay cites {rel!r} but its fit record cannot be read ({exc}): restore the record or repair the "
            "generated region of the overlay; a value that cannot be checked is never kept silently"
        ) from exc
    scenarios = (record.get("info") or {}).get("scenarios") if isinstance(record, dict) else None
    scope = frozenset(str(s) for s in scenarios) if isinstance(scenarios, dict) else None
    owner: dict[str, str] = {}
    for item in (record.get("results") or []) if isinstance(record, dict) else []:
        if (
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("values"), dict)
        ):
            owner.update({key: item["name"] for key in item["values"]})
    return scope, owner


def read_previous(path: Path, project_root: Path) -> Previous:
    """The generated region of `path`; refuses a region that disagrees with its own `fitted` block. Pure."""
    text = path.read_text(encoding="utf-8")
    tree = yaml.safe_load(text.split(MARKER, 1)[1]) if MARKER in text else None
    tree = tree or {}
    if not isinstance(tree, dict):
        raise FitError(f"the generated region of {path.name} is not a mapping")
    if "fitted" not in tree:
        if tree:
            raise FitError(f"the generated region of {path.name} holds values but no `fitted` block")
        return Previous()
    source = _bindings(tree.pop("fitted"), path.name)
    values: dict[str, Any] = {}
    for key in source:
        try:
            values[key] = _get(tree, key)
        except (KeyError, TypeError):
            raise FitError(f"{path.name} lists {key!r} in `fitted` but holds no such value") from None
    rebuilt: dict[str, Any] = {}
    for key in sorted(values):
        _set(rebuilt, key, values[key])
    if rebuilt != tree:
        raise FitError(
            f"the generated region of {path.name} holds values that `fitted` does not list (a hand edit?); "
            "the fit mode will not merge into a region it cannot account for"
        )
    owner: dict[str, str | None] = {}
    scope: dict[str, frozenset[str] | None] = {}
    for rel in sorted(set(source.values())):
        scope[rel], by_key = _record_facts(project_root, rel)
        owner.update({k: by_key.get(k) for k, r in source.items() if r == rel})
    return Previous(values, source, owner, scope)


def merge(
    previous: Previous,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None,
) -> Merged:
    """Pure. This run's adopted values replace the old ones key by key (the pointer moves with the value). An old key
    this run did not adopt is released only when the experiment that adopted it ran again on the same scenarios and
    did not adopt it (its sentinel then stays, as the report says); every other old key keeps value and pointer. A kept
    key bound to the evidence report this run rewrites cannot keep it, so that refuses the run."""
    if len(evidence) > 1:
        raise FitError("one run writes one evidence report")
    rel = evidence[0] if evidence else None
    adopted: dict[str, Any] = {}
    for r in results:
        if r.adopted:
            adopted.update(r.values)
    if adopted and rel is None:
        raise FitError("adopted values need the evidence report they come from")
    ran = {r.name for r in results}
    here = None if scenarios is None else frozenset(scenarios)
    values: dict[str, Any] = {}
    source: dict[str, str] = {}
    released: dict[str, str] = {}
    stranded: list[str] = []
    for key, value in previous.values.items():
        if key in adopted:
            continue
        old = previous.source[key]
        owner = previous.owner.get(key)
        if owner is not None and owner in ran and here is not None and previous.scope.get(old) == here:
            released[key] = f"{owner} ran again on the same scenarios and did not adopt it"
        elif old == rel:
            stranded.append(key)
        else:
            values[key], source[key] = value, old
    if stranded:
        raise FitError(
            f"this run rewrites the evidence report {rel!r} that {sorted(stranded)} still cite, and it does not refit "
            "them on the same scenarios: use a new run id, or refit them in this run"
        )
    for key, value in adopted.items():
        assert rel is not None
        values[key], source[key] = value, rel
    return Merged(values, source, released, adopted)


def generated_block(merged: Merged) -> str:
    """The YAML text below the marker; empty when no value is left."""
    if not merged.values:
        return ""
    tree: dict[str, Any] = {}
    for key in sorted(merged.values):
        _set(tree, key, merged.values[key])
    bound: dict[str, list[str]] = {}
    for key in sorted(merged.values):
        bound.setdefault(merged.source[key], []).append(key)
    records = [{"evidence": rel, "keys": keys} for rel, keys in sorted(bound.items())]
    tree["fitted"] = {
        "origin": ORIGIN,
        "evidence": [r["evidence"] for r in records],
        "keys": sorted(merged.values),
        "records": records,
    }
    text: str = yaml.dump(
        tree, Dumper=_NoAliasDumper, sort_keys=True, default_flow_style=False, allow_unicode=True
    )
    return text


def _plan(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None,
    previous: Previous | None,
) -> tuple[bytes, str, Merged]:
    """(old bytes, new text, merge) of a rewrite; refuses a hand-written header that sets a generated key. Pure:
    nothing is written."""
    old = path.read_bytes()
    text = old.decode("utf-8")
    head = text.split(MARKER, 1)[0].rstrip("\n")
    merged = merge(
        read_previous(path, project_root) if previous is None else previous, results, evidence, scenarios
    )
    body = generated_block(merged)
    header_keys = set((yaml.safe_load(head) or {}).keys())
    clash = sorted(header_keys & set(yaml.safe_load(body) or {})) if body else []
    if clash:
        raise FitError(
            f"the hand-written part of {path.name} already sets {clash}; the fit mode owns those keys"
        )
    return old, f"{head}\n\n{MARKER}\n{body}", merged


def check_overlay(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None = None,
) -> tuple[Previous, Merged]:
    """Refuse a rewrite that `write_overlay` would refuse before it looks at the profile, so the caller can do it
    before it touches the evidence record the overlay will cite (T-FUP-C, review N2). Returns the region as it stands
    and the merge: the caller hands the region back to `write_overlay`, because the record it was read against is
    rewritten in between, and prints the merge's `released` keys."""
    previous = read_previous(path, project_root)
    _, _, merged = _plan(path, project_root, results, evidence, scenarios, previous)
    return previous, merged


def write_overlay(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    *,
    scenarios: Sequence[str] | None = None,
    previous: Previous | None = None,
) -> dict[str, Any]:
    """Merge this run into the generated region of `path`; returns {dotted key: value} this run adopted. A caller that
    wants the released keys takes them from `check_overlay`, which it runs first."""
    old, new, merged = _plan(path, project_root, results, evidence, scenarios, previous)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(new.encode("utf-8"))
    os.replace(tmp, path)
    try:
        loaded = thaw(load_profile(path, project_root=project_root).values)
        for key, value in merged.values.items():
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
    return dict(merged.adopted)
