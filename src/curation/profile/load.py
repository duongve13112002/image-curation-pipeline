"""Profile loading: file chain (`extends`, `overlay_of`), merge with provenance, validation, optional run mode.

Merge rule: maps merge by key, scalars and lists replace (a child list is the whole list). A parent path is
relative to the file that names it. `extends` and `overlay_of` are mutually exclusive; an overlay may only
carry the blocks the contract allows. The project root is always an argument: nothing here reads the current
directory, so the same files give the same configuration anywhere.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import fspath
from . import paths as P
from .config import Config, FrozenDict, SourceFile, canonical_bytes
from .enums import FIT_WRITTEN_SENTINELS
from .model import PROFILE_SPEC
from .paths import schema_dir
from .problems import ChainFile, Ctx, Problem, ProfileError
from .reads import UNHASHED_CLOCKS
from .rules import run_rules
from .spec import INVALID, Enum, ListOf, MapOf, Obj, Spec, Tagged, Union
from .yamlio import Entry, MapNode, Mark, Node, Scalar, YamlProblem, parse_yaml

LOG = logging.getLogger(
    "curation.profile.load"
)  # the project's warning path: a `curation.*` logger, as `curation.profile.families` and `curation.vlm`

# protocol-bound: contracts/README.md#profile-contract (overlays may override only these blocks).
OVERLAY_BLOCKS: frozenset[str] = frozenset({"deployment", "storage", "runtime", "paths", "pvc"})
OVERLAY_META: frozenset[str] = frozenset({"schema_version", "overlay_of", "status"})
PARENT_KEYS: tuple[str, str] = ("extends", "overlay_of")


@dataclass(frozen=True)
class _File:
    name: str
    node: MapNode
    sha256: str


def merge_nodes(base: Node, over: Node) -> Node:
    """Maps merge by key; anything else in `over` replaces `base` (lists are replaced whole)."""
    if isinstance(base, MapNode) and isinstance(over, MapNode):
        entries = dict(base.entries)
        for key, entry in over.entries.items():
            if key in entries:
                entries[key] = Entry(entry.key_mark, merge_nodes(entries[key].value, entry.value))
            else:
                entries[key] = entry
        return MapNode(entries, over.mark)
    return over


def _display(path: Path, root: Path) -> str:
    try:
        return fspath.resolve(path).relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _read_chain(start: Path, root: Path, problems: list[Problem]) -> list[_File]:
    """The files of the chain, root-most first. Stops at the first unreadable file."""
    chain: list[_File] = []
    seen: set[Path] = set()
    current: Path | None = start
    while current is not None:
        resolved = fspath.resolve(current)
        name = _display(current, root)
        if not P.is_under(resolved, root):
            problems.append(
                Problem("parent", "", "profile resolves outside the project root", Mark(name, 1, 1))
            )
            break
        if resolved in seen:
            problems.append(
                Problem("parent_cycle", "", f"the parent chain loops back to {name}", Mark(name, 1, 1))
            )
            break
        seen.add(resolved)
        try:
            raw = current.read_bytes()
            text = raw.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(Problem("file", "", f"cannot read the profile file: {exc}", Mark(name, 1, 1)))
            break
        try:
            node = parse_yaml(text, name)
        except YamlProblem as exc:
            problems.append(Problem("yaml", "", exc.message, exc.mark))
            break
        if not isinstance(node, MapNode):
            problems.append(
                Problem("yaml", "", "a profile file must be a mapping at the top level", node.mark)
            )
            break
        node, parent_key, parent_text = _split_parent(node, name, problems)
        chain.append(_File(name, node, hashlib.sha256(raw).hexdigest()))
        if parent_text is None:
            break
        parent = Path(parent_text)
        outside = P.check_parent_profile(parent_text)
        current = parent if parent.is_absolute() else current.parent / parent
        if outside is None and not P.is_under(fspath.resolve(current), root):
            outside = f"parent profile {parent_text!r} resolves (links included) to a location outside the project root"
        if outside is not None:
            problems.append(Problem("parent", parent_key or "", outside, node.mark))
            break
        if not current.is_file():
            entry_mark = node.mark
            problems.append(
                Problem(
                    "parent_missing",
                    parent_key or "",
                    f"parent profile {parent_text!r} does not exist",
                    entry_mark,
                )
            )
            break
    chain.reverse()
    return chain


def _split_parent(
    node: MapNode, name: str, problems: list[Problem]
) -> tuple[MapNode, str | None, str | None]:
    entries = dict(node.entries)
    present = [k for k in PARENT_KEYS if k in entries]
    if len(present) == 2:
        problems.append(
            Problem(
                "parent",
                "",
                "`extends` and `overlay_of` are mutually exclusive",
                entries[present[1]].key_mark,
            )
        )
    parent_key: str | None = present[0] if present else None
    parent_text: str | None = None
    if parent_key is not None:
        value = entries[parent_key].value
        if isinstance(value, Scalar) and value.text:
            parent_text = value.text
        else:
            problems.append(
                Problem(
                    "parent",
                    parent_key,
                    f"`{parent_key}` must name one profile file",
                    entries[parent_key].value.mark,
                )
            )
    for key in present:
        del entries[key]
    if "overlay_of" in present:
        for key, entry in entries.items():
            if key not in OVERLAY_BLOCKS | OVERLAY_META:
                problems.append(
                    Problem(
                        "overlay",
                        key,
                        f"an overlay may only carry {', '.join(sorted(OVERLAY_BLOCKS))}, never a model, "
                        "threshold or prompt block",
                        entry.key_mark,
                    )
                )
    return MapNode(entries, node.mark), parent_key, parent_text


def flat_values(values: Any, prefix: str = "") -> dict[str, Any]:
    """{dotted path: value} of the mapping leaves of a validated profile (a list is one value, an invalid leaf is left out)."""
    if isinstance(values, dict) and values:
        out: dict[str, Any] = {}
        for key, value in values.items():
            out.update(flat_values(value, f"{prefix}.{key}" if prefix else str(key)))
        return out
    return {} if values is INVALID or not prefix else {prefix: values}


def shadowed_operating_points(values: Mapping[str, Any], inherited: Mapping[str, Any] | None) -> list[str]:
    """One text per key of `fit.operating_points` that the fit record also lists in `fitted.keys` (T-CANDKEYS fix 1, F5):
    the user's operating point sits in a parent file, the overlay's fitted value is the effective one until the next fit
    releases it. `inherited` (the parents' values) gives the operating point; without it only the effective value is known."""
    fit, fitted = values.get("fit"), values.get("fitted")
    points = fit.get("operating_points") if isinstance(fit, Mapping) else None
    fitted_keys = fitted.get("keys") if isinstance(fitted, Mapping) else None
    if not isinstance(points, list) or not isinstance(fitted_keys, list):
        return []
    out: list[str] = []
    for entry in points:
        for key in entry.get("keys", ()) if isinstance(entry, Mapping) else ():
            if key not in fitted_keys:
                continue
            node: Any = values
            for part in str(key).split("."):
                node = node.get(part) if isinstance(node, Mapping) else None
            held = inherited.get(key, "unknown") if inherited is not None else "unknown"
            out.append(
                f"{key}: operating point {held!r} (decision {entry.get('decision')}), effective fitted value {node!r}"
            )
    return out


def inherited_values(chain: list[_File], root: Path) -> dict[str, Any] | None:
    """The values the parent files of the file holding `fitted` give each key (T-REFITFIX), or None when there is no such file
    (a one-file profile, or `fitted` in the root file): the fit record rule then stays strict. The parents are merged and
    validated alone, only to read their values (their problems are the loader's own, reported for the whole chain). A
    sentinel stays a `Sentinel`, so a fit-written key, a sentinel in the root or in a middle file, never equals its fitted
    value; a key with a concrete default equals it only while the profile still holds that default."""
    holder = max((i for i, f in enumerate(chain) if "fitted" in f.node.entries), default=0)
    if holder == 0:
        return None
    parents: Node = chain[0].node
    for later in chain[1:holder]:
        parents = merge_nodes(parents, later.node)
    checked: Any = PROFILE_SPEC.check(parents, "", Ctx(schema_dir=schema_dir(root)))
    return flat_values(checked) if isinstance(checked, dict) else None


def fit_capable_fields(values: Any) -> tuple[dict[str, str], dict[str, Any]]:
    """Profile fields whose schema accepts a fit sentinel, including caller-named entries."""
    found: dict[str, str] = {}
    actual: dict[str, Any] = {}

    def visit(spec: Spec, values: Any, path: str) -> None:
        if isinstance(spec, Union) and any(
            isinstance(option, Enum) and option.fit_input and values in option.values
            for option in spec.options
        ):
            return
        if (
            not spec.fit_input
            and values is not None
            and (names := set(spec.sentinels) & set(FIT_WRITTEN_SENTINELS))
        ):
            found.setdefault(path, sorted(names)[0])
            actual.setdefault(path, values)
            return
        if isinstance(spec, Obj) and isinstance(values, Mapping):
            for key, child in spec.fields.items():
                if key in values:
                    visit(child, values[key], f"{path}.{key}" if path else key)
        elif isinstance(spec, MapOf) and isinstance(values, Mapping):
            for key, value in values.items():
                visit(spec.value, value, f"{path}.{key}" if path else key)
        elif isinstance(spec, ListOf) and isinstance(values, list | tuple):
            for i, value in enumerate(values):
                visit(spec.item, value, f"{path}[{i}]")
        elif isinstance(spec, Tagged) and isinstance(values, Mapping):
            tag = values.get(spec.tag)
            # variant keys are strings, so a non-string tag never matched; the isinstance check only types it
            variant = spec.variants.get(tag) if isinstance(tag, str) else None
            if variant is not None:
                visit(variant, values, path)
        elif isinstance(spec, Union):
            for option in spec.options:
                visit(option, values, path)

    visit(PROFILE_SPEC, values, "")
    return found, actual


PRODUCTION_FIT_OPERATIONAL_KEYS = frozenset(
    (
        *UNHASHED_CLOCKS,
        "runtime.cpu_workers",
        "decision.run.workers",
        "integrity.worker_start_timeout_s",
        "runtime.vram_check.poll_s",
        "storage.scratch.claim_poll_s",
        "storage.read.parallel_reads",
        "storage.read.prefetch_shards",
        "gpu_pass.cpu_processes",
        "gpu_pass.decode_threads",
        "gpu_pass.prefetch_batches",
        "gpu_pass.cpu_head_workers",
        "gpu_pass.worker_stop_s",
        "concepts.run.cpu_processes",
        "concepts.run.parent_threads",
        "concepts.run.overlap",
        "concepts.run.worker_stop_s",
        "concepts.probe.cpu_processes",
        "concepts.probe.population_cache_max_bytes",
        "decision.run.cluster_index_max_bytes",
        "vlm.stage.prefetch_requests",
        "review.run.workers",
        "review.run.read_ahead_batches",
    )
)


def production_fit_key_class(path: str) -> str:
    """Classify every input leaf; unproved execution choices remain result-bound."""
    if path in PRODUCTION_FIT_OPERATIONAL_KEYS:
        return "operational"
    return "result"


def production_fit_profile_hash(values: Mapping[str, Any]) -> str:
    """Bind a fit to profile inputs while excluding fitted outputs and their evidence metadata."""
    names, _ = fit_capable_fields(values)

    def inputs(node: Any, path: str) -> Any:
        if path in names:
            return {"$fit_output": True}  # protocol-bound marker, independent of its fitted value
        if isinstance(node, Mapping):
            return {
                key: inputs(value, f"{path}.{key}" if path else str(key))
                for key, value in node.items()
                if (path or key != "fitted")
                and production_fit_key_class(f"{path}.{key}" if path else str(key)) != "operational"
            }
        if isinstance(node, (list, tuple)):
            return [inputs(value, f"{path}[{index}]") for index, value in enumerate(node)]
        return node

    return "sha256:" + hashlib.sha256(canonical_bytes(inputs(values, ""))).hexdigest()


def chain_facts(chain: list[_File]) -> tuple[ChainFile, ...]:
    """T-DEVPROV: per file of the chain, its own `purpose`, whether it sets `fitted` and whether that block declares
    `production_use`. Read from the parsed nodes before merging, because a merge hides which file wrote what."""
    out: list[ChainFile] = []
    for f in chain:
        purpose = f.node.entries.get("purpose")
        fitted = f.node.entries.get("fitted")
        declares = (
            isinstance(fitted.value, MapNode) and "production_use" in fitted.value.entries
            if fitted
            else False
        )
        text = purpose.value.text if purpose is not None and isinstance(purpose.value, Scalar) else None
        out.append(ChainFile(f.name, text, fitted is not None, declares))
    return tuple(out)


def load_profile(path: str | Path, *, project_root: str | Path, mode: str | None = None) -> Config:
    """Load `path` (relative paths are relative to `project_root`) into one validated, immutable `Config`.

    `mode=None` is the inspect level: structure, types, ranges, cross-field rules and paths are checked and
    sentinels are only listed (`Config.sentinels`). With a run mode, sentinels in keys that mode reads, a
    `template` status and missing schema files refuse the load as well. Every problem is reported together.
    """
    root_in = Path(project_root)
    if not root_in.is_dir():
        raise ProfileError([Problem("root", "", f"project root {str(root_in)!r} is not a directory")])
    root = fspath.resolve(root_in)
    start = Path(path)
    if not start.is_absolute():
        start = root / start
    problems: list[Problem] = []
    chain = _read_chain(start, root, problems)
    if problems or not chain:
        raise ProfileError(problems or [Problem("file", "", "no profile file was read")])
    merged: Node = chain[0].node
    for later in chain[1:]:
        merged = merge_nodes(merged, later.node)
    ctx = Ctx(
        schema_dir=schema_dir(root),
        profile_mode=mode,
        inherited=inherited_values(chain, root),
        fitted_chain=chain_facts(chain),
    )
    values: Any = PROFILE_SPEC.check(merged, "", ctx)
    if isinstance(values, dict):
        ctx.fit_capable_names, ctx.fit_capable_values = fit_capable_fields(values)
        run_rules(values, ctx, root)
    if ctx.problems:
        raise ProfileError(ctx.problems)
    if isinstance(values, dict):
        shadowed = shadowed_operating_points(values, ctx.inherited)
        if shadowed:
            LOG.warning(
                "%s", "a fitted overlay value shadows a recorded operating point: " + "; ".join(shadowed)
            )
    origins = {p: str(m) for p, m in ctx.marks.items() if p}
    config = Config(
        values=FrozenDict(values),
        origins=FrozenDict(origins),
        files=tuple(SourceFile(f.name, f.sha256) for f in chain),
    )
    if mode is not None:
        run_problems = config.check_mode(mode, root)
        if run_problems:
            raise ProfileError(run_problems)
    return config
