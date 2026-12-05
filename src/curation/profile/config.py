"""The validated profile as one immutable object with a canonical form and per-stage views.

No process-local state: the object holds only values read from the profile files plus where each came from.
It stores no absolute path, no working directory, no host name and no lock, so two processes on two machines
that load the same files obtain byte-identical `canonical_json()` and `stage_hash_input()` (decision 92).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from . import families, reads
from .enums import SCHEDULE_EAGER, SCHEDULE_LAZY
from .paths import schema_dir
from .problems import Problem
from .sentinels import SENTINEL_HINTS, Sentinel
from .yamlio import Mark


class FrozenDict(Mapping[str, Any]):
    """A read-only mapping; nested maps are frozen too and lists are tuples."""

    __slots__ = ("_d",)

    def __init__(self, items: Mapping[str, Any]) -> None:
        self._d = {k: freeze(v) for k, v in items.items()}

    def __getitem__(self, key: str) -> Any:
        return self._d[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._d)

    def __len__(self) -> int:
        return len(self._d)

    def __repr__(self) -> str:
        return f"FrozenDict({self._d!r})"


def freeze(value: Any) -> Any:
    if isinstance(value, FrozenDict):
        return value
    if isinstance(value, Mapping):
        return FrozenDict(value)
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(v) for v in value]
    return value


def to_json_data(value: Any) -> Any:
    """JSON-ready data of a value tree: a sentinel becomes {"$sentinel": name}, so it never equals a string."""
    if isinstance(value, Sentinel):
        return {"$sentinel": value.name}
    if isinstance(value, Mapping):
        return {str(k): to_json_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_data(v) for v in value]
    return value


def canonical_bytes(value: Any) -> bytes:
    """Sorted keys, no whitespace, UTF-8, shortest round-trip floats; text values verbatim (no normalisation)."""
    return json.dumps(
        to_json_data(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


SCHEDULE_PATH = "gpu_pass.schedule.mode"  # protocol-bound: the profile key path
REQUEST_KINDS_PATH = ("vlm", "stage", "request_kinds")  # protocol-bound: T-KWHOLD's S7 kind filter
ALL_REQUEST_KINDS = frozenset(("own", "candidate", "keyword"))  # protocol-bound: `vlm_calls.request_kind`
FIT_MODE = "fit"  # protocol-bound: the run mode name in `reads.MODES`


def schedule_mode(values: Mapping[str, Any]) -> Any:
    """`gpu_pass.schedule.mode` of a profile mapping, or None when the block is absent or malformed."""
    gp = values.get("gpu_pass")
    block = gp.get("schedule") if isinstance(gp, Mapping) else None
    return block.get("mode") if isinstance(block, Mapping) else None


def hashed_values(values: Mapping[str, Any]) -> Mapping[str, Any]:
    """The values every profile-derived hash covers (T-030 Part 3, design D4).

    artifact-bound: `gpu_pass.schedule.mode: eager` is the behaviour every root had before the key existed, so the block
    is left out and an eager profile keeps its `config_hash`, stage views and stage hash inputs byte for byte (no stage
    of an existing root reruns, no paid call is repeated). Any other mode is hashed like every key."""
    values = _without_all(
        values,
        [
            ("concepts", "probe", "population_cache_max_bytes"),
            ("decision", "run", "cluster_index_max_bytes"),
        ],
    )
    values = _probe_hashed(values)
    kinds = _at(values, REQUEST_KINDS_PATH)
    if (
        isinstance(kinds, list | tuple)
        and len(kinds) == len(ALL_REQUEST_KINDS)
        and set(kinds) == ALL_REQUEST_KINDS
    ):
        # artifact-bound (T-KWHOLD): every kind is what S7 asked before the key existed, so it leaves every hash
        values = _without(values, REQUEST_KINDS_PATH)
    if schedule_mode(values) != SCHEDULE_EAGER:
        return values
    gp = values["gpu_pass"]
    return {**values, "gpu_pass": {k: v for k, v in gp.items() if k != "schedule"}}


# artifact-bound (T-032, RV2-2): the probe blocks and where they sit; while the probe is off, or a use's block holds only
# sentinels, no stage behaves differently from a profile without the block, so it is left out of every hash
PROBE_SWITCH = ("concepts", "probe", "enabled")
PROBE_STAGE_BLOCK = ("concepts", "probe")
PROBE_USE_BLOCKS = (("router", "probe"), ("decision", "probe"))
PROBE_FIT_KEY = ("fit", "false_flag_budget", "probe_doubt")
# artifact-bound (T-032X, decision 473): options whose inert value behaves exactly as before they existed (no hard
# negative; today's S7 order), so an enabled probe at those values keeps its T-032 hashes byte for byte
PROBE_INERT_OPTIONS: tuple[tuple[tuple[str, ...], Callable[[Any], bool]], ...] = (
    # count 0 draws no hard negative, whatever `neighbors` holds
    (("concepts", "probe", "hard_negatives"), lambda b: isinstance(b, Mapping) and b.get("count") == 0),
    (("router", "probe", "priority"), lambda v: v == "p_own"),
)
# artifact-bound (T-032 Part 3, F4): the C estimator keys. `rule: precision` is the fit as it was before the keys
# existed, so both leave every hash then (and always while the probe is off); `false_clear` hashes both (FIT view)
PROBE_CONFIRM_RULE = ("fit", "probe_confirm", "rule")
PROBE_CONFIRM_FIT_KEYS = (("fit", "probe_confirm"), ("fit", "false_clear_budget"))


def _probe_hashed(values: Mapping[str, Any]) -> Mapping[str, Any]:
    """`values` without the inert probe keys: all four while `concepts.probe.enabled` is not true (the fit refuses a
    disabled probe and S3, S6 and S8 skip it), and a use block (`router.probe`, `decision.probe`) whose leaves are all
    sentinels (the use never fires). So an off probe hashes like `e1300ca5`, before the keys existed, in every view and
    in `config_hash`; an enabled probe keeps its stage block, so it moves `config_hash` even while every use is inert
    (the S8 view and stage hash stay equal then: S8 reads only `decision.probe`, `profile/reads.py`)."""
    drop: list[tuple[str, ...]]
    if _at(values, PROBE_SWITCH) is True:
        # T-032X: an option at its inert value acts as if it were absent, so it leaves the hash like a sentinel does
        drop = [p for p, inert in PROBE_INERT_OPTIONS if inert(_at(values, p))]
        if _at(values, PROBE_CONFIRM_RULE) == "precision":
            drop.extend(PROBE_CONFIRM_FIT_KEYS)
        values = _without_all(values, drop)
        drop = [b for b in PROBE_USE_BLOCKS if _all_sentinels(_at(values, b))]
    else:
        drop = [PROBE_STAGE_BLOCK, *PROBE_USE_BLOCKS, PROBE_FIT_KEY, *PROBE_CONFIRM_FIT_KEYS]
    return _without_all(values, drop)


def _without_all(values: Mapping[str, Any], paths: list[tuple[str, ...]]) -> Mapping[str, Any]:
    out: Mapping[str, Any] = values
    for path in paths:
        out = _without(out, path)
    return out


def _at(values: Mapping[str, Any], path: tuple[str, ...]) -> Any:
    cur: Any = values
    for part in path:
        cur = cur.get(part) if isinstance(cur, Mapping) else None
    return cur


def _all_sentinels(node: Any) -> bool:
    if isinstance(node, Mapping):
        return all(_all_sentinels(v) for v in node.values())
    return isinstance(node, Sentinel)


def _without(values: Mapping[str, Any], path: tuple[str, ...]) -> Mapping[str, Any]:
    """A shallow copy of `values` without the key at `path`; unchanged when the path is absent."""
    head, *rest = path
    if not isinstance(values, Mapping) or head not in values:
        return values
    if not rest:
        return {k: v for k, v in values.items() if k != head}
    return {**values, head: _without(values[head], tuple(rest))}


@dataclass(frozen=True, slots=True)
class SentinelUse:
    path: str
    name: str
    origin: str


@dataclass(frozen=True, slots=True)
class SourceFile:
    name: str  # project-relative with forward slashes when inside the project, else the given text
    sha256: str


@dataclass(frozen=True)
class Config:
    values: FrozenDict
    origins: FrozenDict  # key path -> "file:line" of the value that set it
    files: tuple[SourceFile, ...]  # the chain, root-most first

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def get(self, dotted: str) -> Any:
        """The value at a dotted key path. A path that does not exist raises `KeyError` (a mistyped key in stage
        code must fail loudly); there is no default parameter on purpose. A key whose value is `null` returns
        None, and an unfitted key returns its `Sentinel`."""
        cur: Any = self.values
        for part in dotted.split("."):
            if not isinstance(cur, Mapping) or part not in cur:
                raise KeyError(f"the profile has no key {dotted!r} (nothing at {part!r})")
            cur = cur[part]
        return cur

    @property
    def sentinels(self) -> tuple[SentinelUse, ...]:
        return tuple(
            SentinelUse(path, leaf.name, self.origins.get(path, "<unknown>"))
            for path, leaf in reads.iter_leaves(self.values)
            if isinstance(leaf, Sentinel)
        )

    def canonical_json(self) -> bytes:
        return canonical_bytes(hashed_values(self.values))

    def config_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.canonical_json()).hexdigest()

    def stage_view(self, stage: str) -> dict[str, Any]:
        """The keys `stage` reads ({path: value}); what docs/execution.md#stage-hash hashes."""
        return reads.stage_view(hashed_values(self.values), stage)

    def stage_hash_input(self, stage: str) -> bytes:
        return canonical_bytes({"stage": stage, "keys": self.stage_view(stage)})

    def stage_hash_inputs(self) -> dict[str, bytes]:
        """`stage_hash_input` of every stage, from one pass over the keys."""
        return {
            s: canonical_bytes({"stage": s, "keys": view})
            for s, view in reads.stage_views(hashed_values(self.values)).items()
        }

    def check_mode(self, mode: str, project_root: Path) -> list[Problem]:
        """Problems that stop a run in `mode`; empty when the profile can run it."""
        if mode not in reads.MODES:
            raise ValueError(f"unknown run mode {mode!r}; known: {', '.join(reads.MODES)}")
        problems: list[Problem] = []
        if self.values["status"] == "template":
            problems.append(
                Problem(
                    "status",
                    "status",
                    f"a profile with status 'template' cannot run mode '{mode}': copy it, replace each sentinel "
                    "listed below with a value for this machine (an experiment value comes from the `fit` mode, "
                    "never typed by hand: R-004), then set `status: ready`",
                    _mark(self.origins.get("status")),
                )
            )
        if mode == FIT_MODE and schedule_mode(self.values) == SCHEDULE_LAZY:
            # the fit readers take every content's scores (fit/soft_inputs.py); lazy scores the late heads on
            # representatives only, so a fit on that root would be fitted on a biased subset (design Q-A)
            problems.append(
                Problem(
                    "schedule",
                    SCHEDULE_PATH,
                    f"{SCHEDULE_PATH} is '{SCHEDULE_LAZY}' and mode '{mode}' reads the scores of every content: "
                    f"run '{mode}' with {SCHEDULE_PATH}: {SCHEDULE_EAGER}",
                    _mark(self.origins.get(SCHEDULE_PATH)),
                )
            )
        fitted = self.values.get("fitted")
        if isinstance(fitted, Mapping) and fitted.get("origin") == "production":
            from .rules import _evidence_problems

            values = thaw(self.values)
            block = values["fitted"]
            keys = block.get("keys", [])
            for index, record in enumerate(block.get("records", [])):
                for message in _evidence_problems(
                    values,
                    "production",
                    record.get("keys", []),
                    project_root,
                    record.get("evidence"),
                    keys,
                    require_profile_binding=True,
                ):
                    if "profile hash" in message:
                        problems.append(Problem("cross", f"fitted.records[{index}].evidence", message))
        for ref in reads.refusals(self.values, mode):
            hint = SENTINEL_HINTS[ref.sentinel]
            note = f" [{ref.pending}]" if ref.pending else ""
            problems.append(
                Problem(
                    "sentinel",
                    ref.path,
                    f"sentinel {ref.sentinel!r} is read by {', '.join(ref.stages)} in mode '{mode}': {hint}{note}",
                    _mark(self.origins.get(ref.path)),
                )
            )
        problems.extend(self._schema_ref_problems(mode, project_root))
        families.warn_unmapped_model_ids(self.values, mode)  # decision 235: a warning, never a problem
        return problems

    def _schema_ref_problems(self, mode: str, project_root: Path) -> list[Problem]:
        """A schema id read by this mode must name an existing, valid draft 2020-12 file in contracts/schemas."""
        stages = set(reads.MODES[mode])
        refs: list[str] = []
        if stages & reads.readers("review.verdict_schema", self.values):
            refs.append("review.verdict_schema")
        roles = self.values["vlm"]["roles"]
        for name in roles:
            body = roles[name]
            out = body.get("output") if isinstance(body, Mapping) else None
            if (
                isinstance(out, Mapping)
                and out.get("format") != "none"
                and (
                    (mode == reads.TREE_MODE and name == reads.get_path(self.values, "concepts.tree.role"))
                    or (
                        mode != reads.TREE_MODE
                        and stages & reads.readers(f"vlm.roles.{name}.output.schema_id", self.values)
                    )
                )
            ):
                refs.append(f"vlm.roles.{name}.output.schema_id")
        problems: list[Problem] = []
        for path in refs:
            ref_id = reads.get_path(self.values, path)
            if isinstance(ref_id, Sentinel):
                continue  # the sentinel refusal reports it
            file = schema_dir(project_root) / f"{ref_id}.schema.json"
            try:
                Draft202012Validator.check_schema(json.loads(file.read_text(encoding="utf-8")))
            except (OSError, ValueError, SchemaError) as exc:
                problems.append(
                    Problem(
                        "schema_ref",
                        path,
                        f"{ref_id!r} must name a valid draft 2020-12 file contracts/schemas/{ref_id}.schema.json "
                        f"for mode '{mode}' ({type(exc).__name__}); its stage task creates it",
                        _mark(self.origins.get(path)),
                    )
                )
        return problems


def _mark(origin: Any) -> Mark | None:
    if not isinstance(origin, str) or ":" not in origin:
        return None
    file, _, line = origin.rpartition(":")
    return Mark(file, int(line), 1) if line.isdigit() else None
