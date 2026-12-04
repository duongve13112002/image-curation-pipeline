"""The fitted profile file: hand-written header above a marker, fitted values and provenance below it.

`write_overlay` merges this run into the generated region below the marker (T-FITMERGE, decision pending user review): a
run replaces only the keys it adopted, plus the keys of an experiment that ran on the same scenarios and refused them; every
other key keeps its value and the evidence report it was fitted by, so fits on different scenarios do not erase each other.
The `fitted` block (`origin`, `evidence`, `keys`, `records`) binds each key to its own evidence report; the profile loader
checks every value against that report's record (rules.py `fitted_origin`); production values have separate evidence
and dev values require the explicit `production_use` binding. The header is never touched.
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
from curation.profile.enums import FIT_WRITTEN_SENTINELS as _PROFILE_FIT_WRITTEN_SENTINELS
from curation.profile.rules import FIT_OVERLAY_MARKER, FIT_RECORD, FIT_RECORD_MAX_BYTES
from curation.profile.sentinels import Sentinel

from .artifacts import CALIBRATOR_ARTIFACTS
from .errors import FitError
from .operating import ineligible_reason
from .owned import DIGEST_OF, OWNED_KEYS, SCALE_BOUND
from .result import FitResult

MARKER = FIT_OVERLAY_MARKER  # protocol-bound: splits the file; defined once in curation.profile.rules (the loader checks it)
ORIGIN = "dev"  # protocol-bound: legacy default for dev-only callers
# protocol-bound: what the fit mode produces (sentinels.py); bench and pilot have other producers. One definition, in the
# profile package, because the loader's hand-copy rule reads it too (T-RESID)
FIT_WRITTEN_SENTINELS = _PROFILE_FIT_WRITTEN_SENTINELS
EXTENDS_DEPTH = 8  # bounded parser limit for the `extends` chain walk (the loader refuses cycles on its own)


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
    # evidence report -> {artifact name: SHA-256} that its record says it wrote or froze (`info.calibrator_artifacts`)
    hashes: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    # {key: value} the region holds for keys an earlier run released while a parent still held a fitted value (T-E2ESRC)
    restored: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Merged:
    """The generated region after this run: `released` lists each old key this run removes, with the reason. `restored`
    holds the keys whose region value is the chain-root value (T-E2ESRC): a release that left an ancestor's fitted value in
    force would bring that value back, so the overlay states the root's value (the sentinel of a fit-written key) itself."""

    values: Mapping[str, Any]
    source: Mapping[str, str]
    released: Mapping[str, str]
    adopted: Mapping[str, Any]  # the values of this run alone
    restored: Mapping[str, Any] = field(default_factory=dict)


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
        if not keys:  # a block that only releases (T-E2ESRC) binds nothing
            return {}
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


def _record_facts(
    project_root: Path, rel: str
) -> tuple[frozenset[str] | None, dict[str, str], dict[str, str]]:
    """(scenario ids, {dotted key: experiment name}, {artifact name: SHA-256}) of the fit record beside an evidence report."""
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
    cited = (record.get("info") or {}).get(CALIBRATOR_ARTIFACTS) if isinstance(record, dict) else None
    hashes = (
        {str(n): str(h) for n, h in cited.items() if isinstance(h, str)} if isinstance(cited, dict) else {}
    )
    owner: dict[str, str] = {}
    for item in (record.get("results") or []) if isinstance(record, dict) else []:
        if (
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("values"), dict)
        ):
            owner.update({key: item["name"] for key in item["values"]})
    return scope, owner, hashes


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
    block = tree.pop("fitted")
    source = _bindings(block, path.name)
    values: dict[str, Any] = {}
    for key in source:
        try:
            values[key] = _get(tree, key)
        except (KeyError, TypeError):
            raise FitError(f"{path.name} lists {key!r} in `fitted` but holds no such value") from None
    restored: dict[str, Any] = {}
    names = block.get("released") if isinstance(block, dict) else None
    for key in names if isinstance(names, list) else []:
        if not isinstance(key, str) or key in source:
            raise FitError(
                f"`fitted.released` of {path.name} holds {key!r}, which is not a key apart from `fitted.keys`"
            )
        try:
            restored[key] = _get(tree, key)
        except (KeyError, TypeError):
            raise FitError(
                f"{path.name} lists {key!r} in `fitted.released` but holds no such value"
            ) from None
    rebuilt: dict[str, Any] = {}
    for key in sorted({**values, **restored}):
        _set(rebuilt, key, values[key] if key in values else restored[key])
    if rebuilt != tree:
        raise FitError(
            f"the generated region of {path.name} holds values that `fitted` does not list (a hand edit?); "
            "the fit mode will not merge into a region it cannot account for"
        )
    owner: dict[str, str | None] = {}
    scope: dict[str, frozenset[str] | None] = {}
    hashes: dict[str, Mapping[str, str]] = {}
    for rel in sorted(set(source.values())):
        scope[rel], by_key, hashes[rel] = _record_facts(project_root, rel)
        owner.update({k: by_key.get(k) for k, r in source.items() if r == rel})
    return Previous(values, source, owner, scope, hashes, restored)


def _replaced_scale(
    key: str, previous: Previous, adopted: Mapping[str, Any], calibrators: Mapping[str, str]
) -> str | None:
    """Why the old value of a scale-bound `key` stands on a scale this run replaces, or None. The artifact is named by the
    key it is on the scale of (this run's value first, else the held one) and by the hashes its record cites; the run
    replaces it when it writes that name with another SHA-256. A record that names no hash for it cannot show the cut still
    fits, so the cut is released (R-001: the sentinel sends the item to review)."""
    pointer = SCALE_BOUND[key]
    cited = previous.hashes.get(previous.source[key], {})
    named = adopted.get(pointer, previous.values.get(pointer))
    for name in sorted({n for n in (named, *cited) if isinstance(n, str)}):
        if name in calibrators and cited.get(name) != calibrators[name]:
            was = cited.get(name)
            return (
                f"this run writes {name!r} with artifact sha256 {calibrators[name]} (the canonical-body hash of the file's "
                "`sha256` member, not the hash of its bytes), "
                + (
                    f"not the {was} the cut was fitted against"
                    if was
                    else "and its record names no hash the cut was fitted against"
                )
                + ": a cut on one probability scale never stands on another (R-004)"
            )
    # T-VLMCAL F3: the artifact a held cut stands on is also named by its digest sibling; a held or adopted digest that is
    # not the hash the cut's record cites (a renamed or copied file, another fit) means another scale
    digest_key = DIGEST_OF.get(pointer)
    digest = adopted.get(digest_key, previous.values.get(digest_key)) if digest_key else None
    if isinstance(named, str) and isinstance(digest, str) and cited.get(named) != digest:
        return (
            f"{digest_key} binds {named!r} to artifact sha256 {digest}, but the record the cut was fitted with cites "
            f"{cited.get(named) or 'no hash'} for it: a cut on one probability scale never stands on another (R-004)"
        )
    return None


def merge(
    previous: Previous,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None,
    operating: Mapping[str, str] | None = None,
    calibrators: Mapping[str, str] | None = None,
    parent_fitted: Mapping[str, Any] | None = None,
) -> Merged:
    """Pure. `parent_fitted` ({key: chain-root value}, `parent_fitted_values`) names the keys a parent file of the overlay still
    holds a fitted value for: a key released here (or released by an earlier run) that is on it gets the root value written
    in the region, so the ancestor's value does not come back through the `extends` chain (T-E2ESRC, defect 2). A key the
    profile holds as an operating point is never restored: the parent's value is the user's. This run's adopted values replace the old ones key by key (the pointer moves with the value). An old key
    this run did not adopt is released only when the experiment that adopted it ran again on the same scenarios and
    did not adopt it (its sentinel then stays, as the report says); every other old key keeps value and pointer. A kept
    key bound to the evidence report this run rewrites cannot keep it, so that refuses the run. `operating` ({key: what
    the profile records}, T-CANDKEYS) lists keys that hold a value the user chose: an old fitted value for one is always
    released, whatever ran, because the overlay sits over its parent and would shadow the user's value. `calibrators`
    ({artifact name: SHA-256} this run writes, `artifacts.planned_artifact_hashes`) releases an old cut on the scale of an
    artifact (`owned.SCALE_BOUND`) that this run replaces, so a cut never outlives the head it was fitted on (RR1). Two
    results adopting one key in one run are refused: which one wins would depend on their order (RR2)."""
    held = operating or {}
    fresh = calibrators or {}
    for key in held:
        reason = ineligible_reason(key)
        if reason is not None:
            raise FitError(f"overlay merge: {reason}")
    if len(evidence) > 1:
        raise FitError("one run writes one evidence report")
    rel = evidence[0] if evidence else None
    adopted: dict[str, Any] = {}
    adopter: dict[str, str] = {}
    for r in results:
        if r.adopted:
            for key in r.values:
                if key in OWNED_KEYS and r.name != OWNED_KEYS[key]:
                    raise FitError(
                        f"overlay merge: {key} is adopted only by `{OWNED_KEYS[key]}` (decisions 253 and 256), not by `{r.name}`"
                    )
                if key in adopter:
                    raise FitError(
                        f"overlay merge: {key} is adopted by both `{adopter[key]}` and `{r.name}` in one run; "
                        "one key has one adopting result"
                    )
                adopter[key] = r.name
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
        if key in held:
            released[key] = f"the profile holds the user's {held[key]}; a fitted value never stands over it"
            continue
        old = previous.source[key]
        owner = previous.owner.get(key)
        if key in OWNED_KEYS and owner != OWNED_KEYS[key]:
            released[key] = (
                f"only `{OWNED_KEYS[key]}` adopts it (decisions 253 and 256); the held value was adopted by "
                f"{owner or 'an unknown experiment'}, so a stale gold-only value never stands"
            )
        elif key in SCALE_BOUND and (why := _replaced_scale(key, previous, adopted, fresh)) is not None:
            released[key] = why
        elif owner is not None and owner in ran and here is not None and previous.scope.get(old) == here:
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
    restored: dict[str, Any] = {}
    for key in sorted({*released, *previous.restored}):
        if key in values or key in held or key not in (parent_fitted or {}):
            continue
        restored[key] = (parent_fitted or {})[key]
        if key in released:
            released[key] += (
                f"; a parent file still holds a fitted value for it, so the overlay writes the chain-root value "
                f"{restored[key]!r} (it never comes back)"
            )
    return Merged(values, source, released, adopted, restored)


def generated_block(merged: Merged, origin: str = ORIGIN) -> str:
    """The YAML text below the marker; empty when no value is left."""
    if not merged.values and not merged.restored:
        return ""
    tree: dict[str, Any] = {}
    for key in sorted(merged.values):
        _set(tree, key, merged.values[key])
    for key in sorted(merged.restored):
        _set(tree, key, merged.restored[key])
    bound: dict[str, list[str]] = {}
    for key in sorted(merged.values):
        bound.setdefault(merged.source[key], []).append(key)
    records = [{"evidence": rel, "keys": keys} for rel, keys in sorted(bound.items())]
    tree["fitted"] = {
        "origin": origin,
        "evidence": [r["evidence"] for r in records],
        "keys": sorted(merged.values),
        "records": records,  # empty when the block only releases: it replaces the parent's records, never merges with them
        **({"released": sorted(merged.restored)} if merged.restored else {}),
    }
    text: str = yaml.dump(
        tree, Dumper=_NoAliasDumper, sort_keys=True, default_flow_style=False, allow_unicode=True
    )
    return text


def _extends_root(path: Path) -> Path:
    """The profile file at the end of the `extends` chain of `path` (the main example)."""
    current = path
    for _ in range(EXTENDS_DEPTH):
        try:
            data = yaml.safe_load(current.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise FitError(
                f"cannot read {current} while looking for the sections a fit writes: {exc}"
            ) from exc
        parent = data.get("extends") if isinstance(data, dict) else None
        if not isinstance(parent, str):
            return current
        current = (current.parent / parent).resolve()
    raise FitError(f"the `extends` chain of {path.name} is deeper than {EXTENDS_DEPTH}")


def _plain(value: Any) -> Any:
    """A value as the region writes it: a sentinel becomes its name (the loader reads the name back as the sentinel)."""
    return value.name if isinstance(value, Sentinel) else value


def parent_fitted_values(path: Path, project_root: Path) -> dict[str, Any]:
    """{key: chain-root value} for each key whose fitted value an ancestor holder of `fitted` would bring back (T-E2ESRC): the
    key is listed in `fitted.keys` of a parent file that sets `fitted` (every holder of the parent chain is read, nearest
    first, and a key is taken from the nearest holder that lists it), the parent chain still gives it the value that file
    wrote (no file between them replaced it, so a value a middle file states on purpose BELOW the holder stays the user's),
    and the root of the `extends` chain holds another one (its sentinel for a fit-written key). A user value stated ABOVE the
    holder (between it and the root) is not restored: on release the overlay writes the root value instead (decision 374 (2):
    the overlay writes its sentinel, it never inherits an ancestor value). Empty when no parent sets `fitted`."""
    chain = [path]
    for _ in range(EXTENDS_DEPTH):
        data = yaml.safe_load(chain[-1].read_text(encoding="utf-8"))
        parent = data.get("extends") if isinstance(data, dict) else None
        if not isinstance(parent, str):
            break
        chain.append((chain[-1].parent / parent).resolve())
    else:
        raise FitError(f"the `extends` chain of {path.name} is deeper than {EXTENDS_DEPTH}")
    holders: list[dict[str, Any]] = []
    for parent_file in chain[1:]:
        data = yaml.safe_load(parent_file.read_text(encoding="utf-8")) or {}
        if isinstance(data.get("fitted"), dict):
            holders.append(data)
    # each key belongs to the nearest holder that lists it; a farther holder never brings it back past a nearer one
    owner_of: dict[str, dict[str, Any]] = {}
    for holder in holders:
        listed = holder["fitted"].get("keys")
        for key in listed if isinstance(listed, list) else []:
            owner_of.setdefault(key, holder)
    if not owner_of:
        return {}
    try:
        below = thaw(load_profile(chain[1], project_root=project_root).values)
        root = thaw(load_profile(chain[-1], project_root=project_root).values)
    except ProfileError as exc:
        raise FitError(
            f"the parent chain of {path.name} does not load, so a released key cannot be resolved: {exc}"
        ) from exc
    out: dict[str, Any] = {}
    for key, holder in owner_of.items():
        try:
            wrote, held, base = _get(holder, key), _get(below, key), _get(root, key)
        except (KeyError, TypeError):
            continue
        if (
            held == wrote and held != base
        ):  # `wrote` is a concrete fitted value, so a sentinel never equals it
            out[key] = _plain(base)
    return out


def fit_written_sections(path: Path, project_root: Path) -> frozenset[str]:
    """Top-level sections that hold a key the fit mode produces: a key that is a `fit_from_gt` or `fit_from_audit` sentinel
    in the profile at the root of the `extends` chain. Derived from that profile, never listed here, so a new fitted key
    adds its section without an edit."""
    root = load_profile(_extends_root(path), project_root=project_root)
    sections = {s.path.split(".")[0] for s in root.sentinels if s.name in FIT_WRITTEN_SENTINELS}
    return frozenset(sections)


def _dotted(node: Any, prefix: str) -> list[str]:
    if isinstance(node, dict) and node:
        return [k for key, value in node.items() for k in _dotted(value, f"{prefix}.{key}")]
    return [prefix]


def _refuse_header_in_written_section(
    path: Path, project_root: Path, header: Mapping[str, Any], merged: Merged
) -> None:
    """The header may hold no key under a section a fit writes: the generated region sits in the same file, and a YAML
    mapping cannot hold one top-level key twice, so the writer cannot add `router:` below a header that has `router:`. The
    refusal comes before anything is written, whatever this run adopts, and names the keys and the file to move them to
    (T-FITHDR). Sections already holding a fitted value count too."""
    sections = fit_written_sections(path, project_root) | {k.split(".")[0] for k in merged.values}
    keys = [k for s in sorted(sections & set(header)) for k in _dotted(header[s], s)]
    if keys:
        parent = header.get("extends")
        raise FitError(
            f"the hand-written part of {path.name} sets {keys}, under sections the fit mode writes below the marker "
            f"(one file cannot hold a top-level key twice): move them to its parent {parent if parent else 'profile'}"
        )


def _plan(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None,
    previous: Previous | None,
    operating: Mapping[str, str] | None = None,
    calibrators: Mapping[str, str] | None = None,
    origin: str = ORIGIN,
) -> tuple[bytes, str, Merged]:
    """(old bytes, new text, merge) of a rewrite; refuses a hand-written header that sets a generated key. Pure:
    nothing is written."""
    old = path.read_bytes()
    text = old.decode("utf-8")
    head = text.split(MARKER, 1)[0].rstrip("\n")
    merged = merge(
        read_previous(path, project_root) if previous is None else previous,
        results,
        evidence,
        scenarios,
        operating,
        calibrators,
        parent_fitted_values(path, project_root),
    )
    body = generated_block(merged, origin)
    header = yaml.safe_load(head) or {}
    _refuse_header_in_written_section(path, project_root, header, merged)
    return old, f"{head}\n\n{MARKER}\n{body}", merged


def check_overlay(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    scenarios: Sequence[str] | None = None,
    operating: Mapping[str, str] | None = None,
    calibrators: Mapping[str, str] | None = None,
    origin: str = ORIGIN,
) -> tuple[Previous, Merged]:
    """Refuse a rewrite that `write_overlay` would refuse before it looks at the profile, so the caller can do it
    before it touches the evidence record the overlay will cite (T-FUP-C, review N2). Returns the region as it stands
    and the merge: the caller hands the region back to `write_overlay`, because the record it was read against is
    rewritten in between, and prints the merge's `released` keys."""
    previous = read_previous(path, project_root)
    _, new, merged = _plan(
        path, project_root, results, evidence, scenarios, previous, operating, calibrators, origin
    )
    if not merged.adopted:
        # T-REFITFIX: nothing is adopted, so the block cites only records that exist already: load the plan now and refuse
        # a loader problem before the report and the artifacts are written. With an adopted value the block cites the new
        # record, which does not exist yet; the reload after the write (and its restore) stays the net for that case.
        _dry_run(path, project_root, new)
    return previous, merged


def _dry_run(path: Path, project_root: Path, text: str) -> None:
    """Load the planned text as `<overlay>.plan` (beside the overlay: its `extends` is relative to the file). The file is
    created exclusively: one that exists already is never overwritten or deleted, the run is refused and names it (a
    previous run killed mid-load leaves one; remove it by hand). The file this call creates is removed on every exit it
    can handle, an interrupt included."""
    plan = path.with_name(path.name + ".plan")
    try:
        handle = plan.open("xb")
    except FileExistsError:
        raise FitError(
            f"{plan.name} exists beside {path.name}: the dry run of the overlay will not overwrite or delete a file it did "
            "not create; remove it if a killed fit left it, then run again"
        ) from None
    try:
        with handle:
            handle.write(text.encode("utf-8"))
        load_profile(plan, project_root=project_root)
    except ProfileError as exc:
        raise FitError(f"the planned {path.name} does not load (nothing was written): {exc}") from exc
    finally:
        plan.unlink(missing_ok=True)


def write_overlay(
    path: Path,
    project_root: Path,
    results: Sequence[FitResult],
    evidence: Sequence[str],
    *,
    scenarios: Sequence[str] | None = None,
    previous: Previous | None = None,
    operating: Mapping[str, str] | None = None,
    calibrators: Mapping[str, str] | None = None,
    origin: str = ORIGIN,
) -> dict[str, Any]:
    """Merge this run into the generated region of `path`; returns {dotted key: value} this run adopted. A caller that
    wants the released keys takes them from `check_overlay`, which it runs first."""
    old, new, merged = _plan(
        path, project_root, results, evidence, scenarios, previous, operating, calibrators, origin
    )
    tmp = path.with_name(path.name + ".part")
    try:
        tmp.write_bytes(new.encode("utf-8"))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        loaded = thaw(load_profile(path, project_root=project_root).values)
        for key, value in merged.values.items():
            if _get(loaded, key) != value:
                raise FitError(f"{key} reloads as {_get(loaded, key)!r}, not {value!r}")
        for key, value in merged.restored.items():
            if _plain(_get(loaded, key)) != value:
                raise FitError(f"{key} reloads as {_get(loaded, key)!r}, not the chain-root value {value!r}")
    except BaseException as exc:
        # whatever interrupts the reload (an interrupt, memory exhaustion included) leaves the old overlay in place,
        # so it keeps matching the record `run_fit` restores (T-FUP-C fix 1, R1). Restore failures attach as notes
        # without masking `exc` (RV1-06).
        from .evidence import restore_files

        before_notes = len(getattr(exc, "__notes__", ()))
        restore_files([(path, old)], exc)
        if isinstance(exc, (ProfileError, FitError, KeyError)):
            restore_notes = getattr(exc, "__notes__", ())[before_notes:]
            outcome = "restore failed" if restore_notes else "file restored"
            wrapped = FitError(f"the fitted values do not load back from {path.name} ({outcome}): {exc}")
            for note in restore_notes:
                wrapped.add_note(note)
            raise wrapped from exc
        raise
    return dict(merged.adopted)
