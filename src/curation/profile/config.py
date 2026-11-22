"""The validated profile as one immutable object with a canonical form and per-stage views.

No process-local state: the object holds only values read from the profile files plus where each came from.
It stores no absolute path, no working directory, no host name and no lock, so two processes on two machines
that load the same files obtain byte-identical `canonical_json()` and `stage_hash_input()` (decision 92).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping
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
    if schedule_mode(values) != SCHEDULE_EAGER:
        return values
    gp = values["gpu_pass"]
    return {**values, "gpu_pass": {k: v for k, v in gp.items() if k != "schedule"}}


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
        elif schedule_mode(self.values) == SCHEDULE_LAZY:
            # UNFINISHED (T-030 Part 3 code turn, reported in tasks/active/T-030.md): the key, the partition and the lazy
            # early hashes exist; the late pass, the S5 split and the freshness chain do not. A lazy run would skip the
            # late heads, so it is refused here and in `gpu_pass.run.run_pass`, never run as eager.
            problems.append(
                Problem(
                    "schedule",
                    SCHEDULE_PATH,
                    f"{SCHEDULE_PATH}: '{SCHEDULE_LAZY}' cannot run mode '{mode}' in this version: the late pass is not "
                    f"built yet (T-030 Part 3); use {SCHEDULE_EAGER}",
                    _mark(self.origins.get(SCHEDULE_PATH)),
                )
            )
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
                and stages & reads.readers(f"vlm.roles.{name}.output.schema_id", self.values)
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
