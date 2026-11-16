"""Keep committed shards of a listed stage when only its config changed (T-ADOPTSTALE, decision 265).

A stage that takes part records `hash_parts` in each shard's state: named component hashes of its stage hash. The
component `config` is the only one that may differ for a shard to be kept; every other component (a model's identity
and revision, library versions, the stage code version, a format key that defines a stored column) is identity, and a
difference there is refused. The stage hash itself is unchanged, so a shard keeps the hash it was made with and a stage
that does not list itself behaves exactly as before.

Nothing here reads a profile: the caller passes `StageAdoption` only for a stage the profile lists
(`runtime.adopt_stale_config`), and `None` otherwise.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .errors import StateFileError, StorageError
from .state import ShardState, check_hash_parts

if TYPE_CHECKING:
    from .layer import Storage

CONFIG = "config"  # the one component whose difference is adopted
MODEL_PREFIX = "model."  # `model.<slot>`: a model's identity and revision
FORMAT_PREFIX = "format."  # `format.<profile key>`: a key that defines a stored column
LIBRARIES = "libraries"
CODE = "code"

# classification kinds (a stable code: the run report and the resume reason use them)
CURRENT = "current"
ADOPT = "adopt"
IDENTITY = "identity_changed"
NO_PARTS = "adopt_no_parts"
DIGEST = "input_digest_mismatch"
ABSENT = "no_state_file"
ADOPTED_REASON = "adopted_stale_config"


def part_hash(value: Any) -> str:
    """`sha256:` of the canonical JSON of one component (the same canonical form the stage hashes use)."""
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return "sha256:" + hashlib.sha256(body).hexdigest()


def build_parts(*, config: Any, identity: Mapping[str, Any], libraries: Any, code: Any) -> dict[str, str]:
    """The components of a stage hash: `config` (the only adoptable one), the named identity components (`model.<slot>`,
    `format.<key>`), `libraries` and `code`. A stage builds `identity` so that every value of its hash view that is not
    declared config lands here: a key added to a view is identity until someone classifies it as config."""
    out = {CONFIG: part_hash(config), LIBRARIES: part_hash(libraries), CODE: part_hash(code)}
    for name, value in identity.items():
        if name in out or not name.startswith((MODEL_PREFIX, FORMAT_PREFIX)):
            raise StorageError(
                f"identity component {name!r} must start with {MODEL_PREFIX!r} or {FORMAT_PREFIX!r}"
            )
        out[name] = part_hash(value)
    return out


class AdoptRefused(StorageError):
    """A listed stage has committed shards whose identity differs; nothing was kept and nothing was written."""


@dataclass(frozen=True, slots=True)
class StageAdoption:
    """The current component hashes of a stage the profile lists in `runtime.adopt_stale_config`."""

    parts: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        names = {n for n, _ in self.parts}
        if CONFIG not in names:
            raise StorageError(f"stage adoption needs the component {CONFIG!r}")
        if len(names) != len(self.parts):
            raise StorageError("stage adoption lists one component twice")

    @classmethod
    def of(cls, parts: Mapping[str, str]) -> StageAdoption:
        try:
            return cls(check_hash_parts(dict(parts)))
        except StateFileError as exc:  # a stage built wrong parts: a defect, reported as a storage error
            raise StorageError(f"invalid hash parts: {exc}") from None

    def as_dict(self) -> dict[str, str]:
        return dict(self.parts)


def identity_changes(state_parts: Mapping[str, str], current: Mapping[str, str]) -> tuple[str, ...]:
    """Names of the non-config components that differ or exist on one side only, sorted."""
    names = (set(state_parts) | set(current)) - {CONFIG}
    return tuple(sorted(n for n in names if state_parts.get(n) != current.get(n)))


def describe(component: str) -> str:
    """The refusal text of one changed identity component."""
    if component.startswith(MODEL_PREFIX):
        return f"model identity or revision changed: {component[len(MODEL_PREFIX) :]}"
    if component.startswith(FORMAT_PREFIX):
        return f"format key changed: {component[len(FORMAT_PREFIX) :]}"
    if component == LIBRARIES:
        return "library versions changed"
    if component == CODE:
        return "stage code version changed"
    return f"identity component changed: {component}"


@dataclass(frozen=True, slots=True)
class Classification:
    kind: str
    detail: str = ""  # for IDENTITY: the changed components' descriptions

    @property
    def reason(self) -> str:
        return f"{self.kind}: {self.detail}" if self.detail else self.kind


def classify(
    state: ShardState | None, stage_hash: str, input_digest: str, adoption: StageAdoption | None
) -> Classification:
    """What a resume does with a committed shard of a listed stage (the file check is the caller's)."""
    if state is None:
        return Classification(ABSENT)
    if state.input_digest != input_digest:
        return Classification(DIGEST)
    if state.stage_hash == stage_hash:
        return Classification(CURRENT)
    if adoption is None:
        return Classification("stage_hash_mismatch")
    old = state.parts()
    if old is None:
        return Classification(NO_PARTS)
    changed = identity_changes(old, adoption.as_dict())
    if changed:
        return Classification(IDENTITY, "; ".join(describe(c) for c in changed))
    if old.get(CONFIG) == adoption.as_dict()[CONFIG]:
        # the parts agree but the hash does not: the hash covers something no component names, so it is unproven
        return Classification(IDENTITY, "the stage hash differs from its components (unclassified change)")
    return Classification(ADOPT)


def is_current(state: ShardState, stage_hash: str, adoption: StageAdoption | None) -> bool:
    """A reader's test that a committed shard belongs to the current result: the same hash, or (for a listed stage)
    a config-only difference. The reader still checks the input digest itself."""
    if state.stage_hash == stage_hash:
        return True
    if adoption is None:
        return False
    old = state.parts()
    if old is None:
        return False
    return not identity_changes(old, adoption.as_dict()) and old.get(CONFIG) != adoption.as_dict()[CONFIG]


@dataclass(frozen=True, slots=True)
class PreflightSummary:
    """Counts of the committed shards of a listed stage, by what the resume will do with them."""

    current: int = 0
    adopt: int = 0  # kept: committed under another config hash
    no_parts: int = 0  # committed before storage_state.v2: cannot be classified, redone
    redo: int = 0  # no state or another input digest: redone as always

    def as_dict(self) -> dict[str, int]:
        return {
            "current": self.current,
            "kept_stale": self.adopt,
            "no_parts": self.no_parts,
            "redo": self.redo,
        }


def adopt_preflight(
    store: Storage,
    stage: str,
    items: Sequence[tuple[str, str]],
    stage_hash: str,
    adoption: StageAdoption | None,
) -> PreflightSummary:
    """Run before a listed stage writes anything. `items` are (shard id, input digest) of every shard the pass will
    visit. A shard whose digest still matches but whose identity differs refuses the whole stage (`AdoptRefused`),
    so a corpus is never half adopted. With `runtime.resume: false` nothing is kept and nothing is refused."""
    if adoption is None or not store.settings.resume:
        return PreflightSummary()

    def look(item: tuple[str, str]) -> tuple[str, Classification]:
        shard, digest = item
        try:
            state = store.read_state(stage, shard)
        except StateFileError:
            return shard, Classification(ABSENT)  # an unreadable state is redone, as resume_check does
        return shard, classify(state, stage_hash, digest, adoption)

    results = store.map_reads(look, list(items))
    counts = {CURRENT: 0, ADOPT: 0, NO_PARTS: 0, "redo": 0}
    refused: list[tuple[str, Classification]] = []
    for shard, c in results:
        if c.kind == IDENTITY:
            refused.append((shard, c))
        elif c.kind in counts:
            counts[c.kind] += 1
        else:
            counts["redo"] += 1
    if refused:
        shard, first = refused[0]
        raise AdoptRefused(
            f"runtime.adopt_stale_config refused for stage {stage!r}: {len(refused)} committed shard(s) were made "
            f"under another identity, nothing is kept and nothing was written; first {shard}: {first.detail}. "
            f"Remove {stage!r} from runtime.adopt_stale_config to redo the stage."
        )
    return PreflightSummary(counts[CURRENT], counts[ADOPT], counts[NO_PARTS], counts["redo"])
