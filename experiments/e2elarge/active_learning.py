"""Active-learning SIMULATION over the E2E corpus (decisions 371, 372; R-001, R-004, R-006, R-007, R-030, R-031).

The answer key is the oracle. A round reveals the key labels of the items a rule selects from the calibration side's
`dev` rows that have an S7 answer, refits the VLM calibration and its cuts from exactly the revealed labels
(`curation.fit --vlm-calls --calibration-only`, unchanged), re-runs `route` and `decide` on a scratch copy of the
held-out root from the STORED answers, and scores the manifest against the held-out key. Nothing here decides an image:
every threshold comes from the unchanged fit (R-004), the held-out side is never selected or fitted on, and the
product code is not touched.

How the fit sees only the labelled subset: a filtered key (selected `dev` rows plus every `test` row) is installed into
a scratch copy of the calibration root with the installer's own shard writer; the fit skips an S7 call whose content has
no label. Rules (protocol-bound registry): `uncertainty`, `random`, `monitor_stratified` (today's monitoring sampler,
unchanged). Round 0 is the same seeded random set for every rule. Paid calls: the router stays frozen, so the expected
number is 0; every round is refused when the offline count of new asks would pass the cap, and the scratch ledgers get
`used + allowance` budgets, so a mistake cannot spend more than the allowances (which sum to at most the cap).

Design notes (PM decisions pending user review): the U fallback ranks by the distance of the raw answer to 0.5 when the
previous fit adopted no cut (a RANKING only, never a decision, R-006); arm M feeds `queue:<request kind>` and
`<source id>` strata to the unchanged sampler because the calibration root has no S8 doubt rows; one scratch pair of
roots is shared by the tracks, which run one after the other; each round fits from the base overlay (a fit of exactly
those labels, not of the previous round's values)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from curation.export import LATEST_KEY, ExportSettings, read_manifest
from curation.export.run import SHARD as S9_SHARD
from curation.export.run import STAGE as S9_STAGE
from curation.export.run import expected_latest
from curation.fspath import is_under, resolve
from curation.ground_truth import load_scenario
from curation.ground_truth.build import STAGE
from curation.ground_truth.hooks import load_defect_rows
from curation.ground_truth.rng import Stream
from curation.profile import load_profile
from curation.review.monitor import Candidate, choose_sample, item_key, strata_of
from curation.storage import StorageSettings
from curation.vlm.ledger import count_names

from . import score as scorer
from .install import _write, open_store, profile_storage, read_index
from .split import CALIBRATION, DEV, HELD_OUT, TEST

UNCERTAINTY, RANDOM, MONITOR = "uncertainty", "random", "monitor_stratified"
RULES = (UNCERTAINTY, RANDOM, MONITOR)  # protocol-bound registry of selection rules
KEY_LABEL_FILE = (
    "label_table.parquet"  # artifact-bound: the file name every key build (`build`, `extras`) writes
)
PAID_CALL_CEILING = 6000  # safety-bound: decision 372 (at most 6,000 new calls for the simulation)
FIXED_TEST_LABELS = ("free", "counted")
SPLIT_NAMES = (DEV, TEST)
NO_CALIBRATION = "none"  # state value: the fit wrote no calibration artifact
_LOGIT_EPS = 1e-6  # safety-bound numeric guard of the ranking clamp (a ranking, never a decision)
EXPORT_CALLS, EXPORT_ANSWERS = "vlm_calls.parquet", "answers.parquet"  # protocol-bound `export-run` outputs
OVERLAY_FILE, ARTIFACT_FILE = "overlay.yaml", "calibration_artifact.json"  # protocol-bound state file names
SENT_LINE = re.compile(r"(\d+) request\(s\) sent")  # the route log's own S7 line (docs/run-guide.md)

ItemId = tuple[str, str]  # (source id, relative path in the source) = the key's occurrence id


class AlError(ValueError):
    """A refusal: a bad configuration value, a leak guard, or a spend guard."""


def say(message: str) -> None:
    """The default log line: flushed at once, so a redirected log shows progress while a long run is going."""
    print(message, flush=True)


class PaidCallRefused(AlError):
    """The simulation's paid-call cap would be passed (decision 372): stop and ask."""


# ---- configuration ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RootCfg:
    source: Path
    scratch: Path
    ledger_dir: str
    allowance: int
    paid_backend: str
    other_backends: tuple[str, ...]
    baseline_export: Path | None


@dataclass(frozen=True)
class AlConfig:
    label_tables: tuple[Path, ...]
    s7_exports: tuple[Path, ...]
    side: str
    fit_split: str
    kinds: tuple[str, ...]
    rules: tuple[str, ...]
    initial_size: int
    batch_size: int
    rounds: int
    seeds: tuple[int, ...]
    confidence: float
    fixed_test_labels: str
    paid_call_cap: int
    cal: RootCfg
    held: RootCfg
    key_sources: tuple[Path, ...]
    cal_profile: Path
    held_profile: Path
    base_overlay: Path
    scenarios: tuple[str, ...]
    output_dir: Path
    metrics: tuple[str, ...]
    reference_uncertain_share: float | None
    command_timeout_s: float
    digest: str


def _section(raw: Mapping[str, Any], name: str, keys: Iterable[str]) -> Mapping[str, Any]:
    got = raw.get(name)
    if not isinstance(got, dict):
        raise AlError(f"`{name}` must be a mapping")
    want = set(keys)
    if set(got) != want:
        raise AlError(f"`{name}`: missing {sorted(want - set(got))}, unknown {sorted(set(got) - want)}")
    return got


def _int(value: Any, name: str, low: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise AlError(f"`{name}` must be an integer >= {low}, got {value!r}")
    return value


def _names(
    value: Any, name: str, *, allowed: Sequence[str] | None = None, allow_empty: bool = False
) -> tuple[str, ...]:
    if (
        not isinstance(value, list)
        or (not value and not allow_empty)
        or not all(isinstance(v, str) and v for v in value)
    ):
        raise AlError(f"`{name}` must be a {'list' if allow_empty else 'non-empty list'} of strings")
    if len(set(value)) != len(value):
        raise AlError(f"`{name}` holds a duplicate")
    if allowed is not None and not set(value) <= set(allowed):
        raise AlError(f"`{name}`: unknown {sorted(set(value) - set(allowed))}, allowed {list(allowed)}")
    return tuple(value)


def _inside(root: Path, value: Any, name: str, *, exists: bool = False) -> Path:
    if not isinstance(value, str) or not value:
        raise AlError(f"`{name}` must be a path string")
    got = resolve(Path(value) if Path(value).is_absolute() else root / value)
    if not is_under(got, root):
        raise AlError(f"`{name}` {value!r} resolves outside the project root")
    if exists and not got.exists():
        raise AlError(f"`{name}` {value!r} does not exist")
    return got


def _same_location(path: Path, others: Iterable[Path]) -> bool:
    """True when `path`, resolved like every configured path, is one of `others` (themselves resolved by `_inside`)."""
    here = resolve(path)
    return any(is_under(here, o) and is_under(o, here) for o in others)


def _root_cfg(root: Path, raw: Mapping[str, Any], name: str, *, baseline: bool) -> RootCfg:
    keys = ["source", "scratch", "ledger_dir", "allowance", "paid_backend", "other_backends"]
    sec = _section(raw, name, keys + (["baseline_export"] if baseline else []))
    if not isinstance(sec["ledger_dir"], str) or not sec["ledger_dir"]:
        raise AlError(f"`{name}.ledger_dir` must be a folder name")
    if not isinstance(sec["paid_backend"], str) or not sec["paid_backend"]:
        raise AlError(f"`{name}.paid_backend` must be a backend name")
    source = _inside(root, sec["source"], f"{name}.source", exists=True)
    scratch = _inside(root, sec["scratch"], f"{name}.scratch")
    if source == scratch or is_under(scratch, source) or is_under(source, scratch):
        raise AlError(f"`{name}.scratch` must be a different, unnested folder than `{name}.source`")
    return RootCfg(
        source=source,
        scratch=scratch,
        ledger_dir=sec["ledger_dir"],
        allowance=_int(sec["allowance"], f"{name}.allowance", 0),
        paid_backend=sec["paid_backend"],
        other_backends=_names(sec["other_backends"], f"{name}.other_backends", allow_empty=True),
        baseline_export=_inside(root, sec["baseline_export"], f"{name}.baseline_export", exists=True)
        if baseline
        else None,
    )


def load_config(path: Path, project_root: Path) -> AlConfig:
    """Validate the whole file; a missing, unknown or out-of-range key is refused (no hidden default)."""
    root = resolve(project_root)
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise AlError("the configuration must be a mapping")
    top = [
        "schema_version", "pool", "rules", "initial_size", "batch_size", "rounds", "seeds", "confidence",
        "fixed_test_labels", "paid_call_cap", "roots", "key_sources", "cal_profile", "held_profile",
        "base_overlay", "scenarios", "output_dir", "metrics", "reference_uncertain_share", "command_timeout_s",
    ]  # fmt: skip
    if set(raw) != set(top):
        raise AlError(
            f"top level: missing {sorted(set(top) - set(raw))}, unknown {sorted(set(raw) - set(top))}"
        )
    if raw["schema_version"] != 1:
        raise AlError("schema_version must be 1")
    pool = _section(raw, "pool", ["label_tables", "s7_exports", "side", "fit_split", "kinds"])
    if pool["side"] == HELD_OUT:
        raise AlError("`pool.side` is held_out: the held-out side is never selected or fitted on")
    if pool["side"] != CALIBRATION:
        raise AlError(f"`pool.side` must be {CALIBRATION!r}")
    if pool["fit_split"] not in SPLIT_NAMES:
        raise AlError(f"`pool.fit_split` must be one of {list(SPLIT_NAMES)}")
    confidence = raw["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, int | float) or not 0.0 < confidence < 1.0:
        raise AlError("`confidence` must be in (0, 1)")
    if raw["fixed_test_labels"] not in FIXED_TEST_LABELS:
        raise AlError(f"`fixed_test_labels` must be one of {list(FIXED_TEST_LABELS)}")
    cap = _int(raw["paid_call_cap"], "paid_call_cap", 0)
    if cap > PAID_CALL_CEILING:
        raise AlError(f"`paid_call_cap` {cap} is above the ceiling {PAID_CALL_CEILING} (decision 372)")
    roots = raw.get("roots")
    if not isinstance(roots, dict) or set(roots) != {"cal", "held"}:
        raise AlError("`roots` must hold exactly `cal` and `held`")
    cal = _root_cfg(root, roots, "cal", baseline=False)
    held = _root_cfg(root, roots, "held", baseline=True)
    if cal.allowance + held.allowance > cap:
        raise AlError(
            f"the per-root allowances ({cal.allowance} + {held.allowance}) sum above `paid_call_cap` {cap}"
        )
    if (
        cal.scratch == held.scratch
        or is_under(cal.scratch, held.scratch)
        or is_under(held.scratch, cal.scratch)
    ):
        raise AlError("the scratch roots must be different, unnested folders")
    ref = raw["reference_uncertain_share"]
    if ref is not None and (
        isinstance(ref, bool) or not isinstance(ref, int | float) or not 0.0 <= ref <= 1.0
    ):
        raise AlError("`reference_uncertain_share` must be null or in [0, 1]")
    timeout = raw["command_timeout_s"]
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise AlError("`command_timeout_s` must be a positive number")
    seeds = raw["seeds"]
    if (
        not isinstance(seeds, list)
        or not seeds
        or not all(isinstance(s, int) and not isinstance(s, bool) for s in seeds)
    ):
        raise AlError("`seeds` must be a non-empty list of integers")
    if len(set(seeds)) != len(seeds):
        raise AlError("`seeds` holds a duplicate")
    label_tables = tuple(
        _inside(root, p, "pool.label_tables", exists=True)
        for p in _names(pool["label_tables"], "pool.label_tables")
    )
    key_sources = tuple(
        _inside(root, p, "key_sources", exists=True) for p in _names(raw["key_sources"], "key_sources")
    )
    # A key build whose label table is not an oracle input would drop all its answered items as `no_key_row`.
    # Both sides go through `resolve` and `is_under` (links, `..`, case, extended prefix), as `_inside` resolved the listed ones.
    unlisted = [
        k
        for k in key_sources
        if (k / KEY_LABEL_FILE).is_file() and not _same_location(k / KEY_LABEL_FILE, label_tables)
    ]
    if unlisted:
        raise AlError(
            f"`key_sources` {[k.relative_to(root).as_posix() for k in unlisted]} hold a {KEY_LABEL_FILE} that "
            "`pool.label_tables` does not list: its items would have no oracle label; list it there"
        )
    inputs = {
        "cal_profile": _inside(root, raw["cal_profile"], "cal_profile", exists=True),
        "held_profile": _inside(root, raw["held_profile"], "held_profile", exists=True),
        "base_overlay": _inside(root, raw["base_overlay"], "base_overlay", exists=True),
    }
    digest = hashlib.sha256(
        json.dumps(
            {"cfg": raw, "files": {k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in inputs.items()}},
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    return AlConfig(
        label_tables=label_tables,
        s7_exports=tuple(_inside(root, p, "pool.s7_exports", exists=True) for p in _names(pool["s7_exports"], "pool.s7_exports")),
        side=pool["side"],
        fit_split=pool["fit_split"],
        kinds=_names(pool["kinds"], "pool.kinds"),
        rules=_names(raw["rules"], "rules", allowed=RULES),
        initial_size=_int(raw["initial_size"], "initial_size", 1),
        batch_size=_int(raw["batch_size"], "batch_size", 1),
        rounds=_int(raw["rounds"], "rounds", 1),
        seeds=tuple(seeds),
        confidence=float(confidence),
        fixed_test_labels=raw["fixed_test_labels"],
        paid_call_cap=cap,
        cal=cal,
        held=held,
        key_sources=key_sources,
        cal_profile=inputs["cal_profile"],
        held_profile=inputs["held_profile"],
        base_overlay=inputs["base_overlay"],
        scenarios=_names(raw["scenarios"], "scenarios"),
        output_dir=_inside(root, raw["output_dir"], "output_dir"),
        metrics=_names(raw["metrics"], "metrics"),
        reference_uncertain_share=None if ref is None else float(ref),
        command_timeout_s=float(timeout),
        digest=digest,
    )  # fmt: skip


# ---- pool, leak guard, selection (pure) ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PoolItem:
    key: ItemId
    content_id: str
    raws: tuple[float, ...]  # raw answers (`raw_p_present`) of the item's asks
    kinds: tuple[str, ...]


def label_index(tables: Sequence[Path]) -> dict[ItemId, dict[str, Any]]:
    """Label-table rows by occurrence id (source id, path in the source); the oracle and the split of every item."""
    out: dict[ItemId, dict[str, Any]] = {}
    for path in tables:
        cols = [
            "source_id",
            "relative_path_in_source",
            "relative_path",
            "split",
            "fit_split",
            "expected_outcome",
        ]
        for row in pq.read_table(path).to_pylist():
            out[(row["source_id"], row["relative_path_in_source"])] = {c: row.get(c) for c in cols} | {
                "_row": row
            }
    return out


def assert_selectable(
    ids: Iterable[ItemId], labels: Mapping[ItemId, Mapping[str, Any]], side: str, fit_split: str
) -> None:
    """The held-out guard: every id must be a label row of the pool's side and fit split (never `held_out`)."""
    for i in ids:
        row = labels.get(i)
        if row is None:
            raise AlError(f"{i!r} has no key row: it cannot be an oracle label")
        if row["split"] != side or row["fit_split"] != fit_split:
            raise AlError(
                f"{i!r} is outside the pool (split {row['split']!r}, fit_split {row['fit_split']!r})"
            )


def build_pool(
    exports: Sequence[Path],
    labels: Mapping[ItemId, Mapping[str, Any]],
    side: str,
    fit_split: str,
    kinds: Sequence[str],
) -> tuple[list[PoolItem], dict[str, int]]:
    """Items with at least one S7 answer of a configured kind, joined to their key rows. An item of another side or
    fit split is dropped and counted; an item of the held-out side raises (the export is the wrong run's)."""
    raws: dict[ItemId, list[float]] = defaultdict(list)
    ks: dict[ItemId, set[str]] = defaultdict(set)
    content: dict[ItemId, str] = {}
    for path in exports:
        for r in pq.read_table(
            path, columns=["source_id", "relative_path", "content_id", "request_kind", "raw_p_present"]
        ).to_pylist():
            if r["request_kind"] not in kinds or r["raw_p_present"] is None:
                continue
            i = (r["source_id"], r["relative_path"])
            raws[i].append(float(r["raw_p_present"]))
            ks[i].add(r["request_kind"])
            content.setdefault(i, r["content_id"] or "")
    stats = {"items_with_answer": len(raws), "no_key_row": 0, "other_split": 0, "pool": 0}
    pool: list[PoolItem] = []
    for i in sorted(raws):
        row = labels.get(i)
        if row is None:
            stats["no_key_row"] += 1
        elif row["split"] == HELD_OUT:
            raise AlError(f"{i!r} is a held-out key row: this S7 export is not the calibration side's")
        elif row["split"] != side or row["fit_split"] != fit_split:
            stats["other_split"] += 1
        else:
            pool.append(PoolItem(i, content[i], tuple(sorted(raws[i])), tuple(sorted(ks[i]))))
            stats["pool"] += 1
    return pool, stats


def _logit(p: float) -> float:
    p = min(max(p, _LOGIT_EPS), 1.0 - _LOGIT_EPS)
    return math.log(p / (1.0 - p))


def distance(item: PoolItem, cuts: Sequence[float]) -> float:
    """Smallest |logit(raw answer) - logit(cut)| over the item's answers and the cuts (a RANKING value)."""
    return min(abs(_logit(p) - _logit(c)) for p in item.raws for c in cuts)


def _tie(seed: int, label: str, round_no: int, key: ItemId) -> int:
    return Stream(seed, label, str(round_no)).child(*key).u64()


def select_initial(pool: Sequence[PoolItem], seed: int, size: int) -> list[ItemId]:
    """The round-0 set, identical for every rule: a seeded draw without replacement."""
    order = sorted(pool, key=lambda it: (_tie(seed, "al-initial", 0, it.key), it.key))
    return [it.key for it in order[: min(size, len(order))]]


def select(
    rule: str,
    pool: Sequence[PoolItem],
    labelled: frozenset[ItemId],
    k: int,
    seed: int,
    round_no: int,
    cuts: Sequence[float] = (),
) -> list[ItemId]:
    """`min(k, free)` unlabelled pool items by `rule`; a pure function of its arguments (no repeat, no outside item).
    `cuts`: the previous fit's adopted decision cuts; empty means the 0.5 ranking fallback (uncertainty only)."""
    free = [it for it in pool if it.key not in labelled]
    k = min(k, len(free))
    if rule == RANDOM:
        order = sorted(free, key=lambda it: (_tie(seed, "al-random", round_no, it.key), it.key))
        return [it.key for it in order[:k]]
    if rule == UNCERTAINTY:
        use = tuple(cuts) or (0.5,)
        order = sorted(
            free, key=lambda it: (distance(it, use), _tie(seed, "al-uncertainty", round_no, it.key), it.key)
        )
        return [it.key for it in order[:k]]
    if rule == MONITOR:
        # the production monitoring key (decision 394): data-fixed, no run or round in it
        cands = [
            Candidate(
                key=item_key(seed, (it.key[0], it.key[1], it.content_id)),
                item=(it.key[0], it.key[1], it.content_id),
                strata=strata_of(it.kinds[0], [it.key[0]]),
            )
            for it in free
        ]
        by_item = {(it.key[0], it.key[1], it.content_id): it.key for it in free}
        return [by_item[c.item] for c in choose_sample(cands, cap=k)]
    raise AlError(f"unknown rule {rule!r}")


def adopted_cuts(overlay: Path) -> tuple[float, ...]:
    """The numeric `decision.vlm_present_p_min` / `vlm_absent_p_max` of a fitted overlay (a sentinel is no cut)."""
    decision = (yaml.safe_load(overlay.read_text(encoding="utf-8")) or {}).get("decision") or {}
    values = (decision.get("vlm_present_p_min"), decision.get("vlm_absent_p_max"))
    return tuple(float(v) for v in values if isinstance(v, int | float) and not isinstance(v, bool))


def check_spend(spent: int, new_asks: int, cap: int) -> None:
    """Refuse a round whose offline new-ask count would take the simulation's spent total over the cap."""
    if spent + new_asks > cap:
        raise PaidCallRefused(
            f"{new_asks} new ask(s) on top of {spent} spent would pass the cap {cap}: no further route "
            "(decision 372: record it and ask the user)"
        )


def offline_new_asks(export_dir: Path) -> int:
    """Asks the held run queued minus the answers the store holds, from an `export-run` folder (router frozen)."""
    queued = {r["ask_key"] for r in pq.read_table(export_dir / EXPORT_CALLS, columns=["ask_key"]).to_pylist()}
    stored = {
        r["ask_key"] for r in pq.read_table(export_dir / EXPORT_ANSWERS, columns=["ask_key"]).to_pylist()
    }
    return len(queued - stored)


# ---- filtered key install -----------------------------------------------------------------------------------------
def keep_row(row: Mapping[str, Any], labelled: frozenset[ItemId]) -> bool:
    """A key row stays when it is a `test` row (the fixed confirm side) or a `dev` row that was revealed."""
    occ = row["occurrence_id"]
    if row["split"] == TEST:
        return True
    if row["split"] == DEV:
        return (occ["source_id"], occ["relative_path"]) in labelled
    raise AlError(f"key row {occ!r} has split {row['split']!r}: only dev and test belong to a fit")


def install_filtered_key(
    built: Path,
    settings: StorageSettings,
    project_root: Path,
    labelled: frozenset[ItemId],
    scenarios: Sequence[str],
    *,
    run_id: str,
) -> list[dict[str, Any]]:
    """Write the calibration key of `scenarios` (those the build at `built` holds) filtered by `keep_row` into the data
    root of `settings`, as one new `ground_truth` attempt per scenario (the installer's own writer, `--replace` path).
    Returns one row per scenario: id, rows kept, rows total."""
    src_root, kinds = read_index(built, CALIBRATION, project_root)
    wanted = [s for s in scenarios if s in kinds]
    if not wanted:
        return []
    src = open_store(settings, project_root, f"{run_id}-src", data_root=src_root)
    try:
        loaded = {sid: load_scenario(src, sid) for sid in wanted}
        defects = {sid: load_defect_rows(src, sid) for sid in wanted}
        states = {sid: src.read_state(STAGE, _shard(sid)) for sid in wanted}
    finally:
        src.close(f"{run_id}-src")
    dst = open_store(settings, project_root, run_id)
    out: list[dict[str, Any]] = []
    try:
        for sid in wanted:
            sc, state = loaded[sid], states[sid]
            if sc is None or state is None:
                raise AlError(f"the key store at {str(built)!r} lacks the scenario {sid!r}")
            labels = [r for r in sc.labels if keep_row(r, labelled)]
            drop = {
                (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]) for r in sc.labels
            } - {(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]) for r in labels}
            filtered = dataclasses.replace(sc, labels=labels, scenario={**sc.scenario, "n_rows": len(labels)})
            kept_defects = [
                d
                for d in defects[sid]
                if (d["occurrence_id"]["source_id"], d["occurrence_id"]["relative_path"]) not in drop
            ]
            _write(dst, filtered, state.stage_hash, kept_defects)
            out.append({"scenario_id": sid, "kept": len(labels), "total": len(sc.labels)})
    finally:
        dst.close(run_id)
    return out


def _shard(scenario_id: str) -> str:
    from curation.storage import shard_id_for

    return shard_id_for(scenario_id)


# ---- stages (the live commands and the double share this protocol) -----------------------------------------------
@dataclass(frozen=True)
class FitOutput:
    overlay: Path
    calibration_sha256: str


@dataclass(frozen=True)
class Evaluation:
    counts: Mapping[str, tuple[int, int]]
    requests_sent: int
    wrong_rejects: int


class Stages(Protocol):
    def prepare(self) -> None: ...

    def new_asks(self) -> int: ...

    def fit(self, labelled: frozenset[ItemId], round_dir: Path, tag: str) -> FitOutput: ...

    def evaluate(self, fit: FitOutput, round_dir: Path, tag: str) -> Evaluation: ...


Runner = Callable[[Sequence[str], Path, Mapping[str, str], float], "subprocess.CompletedProcess[str]"]


def run_command(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  (own interpreter, fixed module names, no shell)
        list(argv),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def rewrite_extends(text: str, origin_dir: Path) -> str:
    """Make the file's top-level `extends:` line absolute (the copy lives elsewhere); every other line is untouched."""
    out, done = [], False
    for line in text.splitlines():
        if not done and line.startswith("extends:"):
            value = yaml.safe_load(line)["extends"]
            target = Path(value) if Path(value).is_absolute() else origin_dir / value
            line, done = f"extends: {json.dumps(resolve(target).as_posix())}", True
        out.append(line)
    if not done:
        raise AlError("the overlay has no top-level `extends:` line")
    return "\n".join(out) + "\n"


def ledger_used(root: Path, ledger_dir: str) -> int:
    """Units the scratch ledger already holds (`count_names` over its object names); 0 without a ledger."""
    base = root / ledger_dir / "calls"
    return count_names(p.name for p in base.rglob("*") if p.is_file()) if base.is_dir() else 0


class CommandStages:
    """Live stages: copies of the two data roots and the key stores under the project, then the unchanged commands."""

    def __init__(
        self, cfg: AlConfig, project_root: Path, run: Runner = run_command, log: Callable[[str], None] = say
    ) -> None:
        self.cfg, self.root, self._run, self._log = cfg, resolve(project_root), run, log

    # setup ---------------------------------------------------------------------------------------------------------
    def prepare(self) -> None:
        for r in (self.cfg.cal, self.cfg.held):
            marker = r.scratch / ".al-copied"
            if marker.exists():
                continue
            if r.scratch.exists() and any(r.scratch.iterdir()):
                raise AlError(
                    f"{str(r.scratch)!r} exists, is not empty and is not a finished copy: refusing to use it"
                )
            shutil.copytree(r.source, r.scratch, symlinks=True, dirs_exist_ok=True)
            marker.write_text("copy of " + r.source.name + "\n", encoding="utf-8")
        for n, src in enumerate(self.cfg.key_sources):
            dst = self.cfg.output_dir / "key-src" / str(n)
            if not (dst / ".al-copied").exists():
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src / "key_index.json", dst / "key_index.json")
                shutil.copytree(src / "key", dst / "key", symlinks=True, dirs_exist_ok=True)
                (dst / ".al-copied").write_text("copy\n", encoding="utf-8")

    def new_asks(self) -> int:
        base = self.cfg.held.baseline_export
        assert base is not None
        return offline_new_asks(base)

    # commands ------------------------------------------------------------------------------------------------------
    def _env(self) -> dict[str, str]:
        tmp = self.cfg.output_dir / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        return {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "TEMP": str(tmp),
            "TMP": str(tmp),
        }

    def _exec(self, argv: Sequence[str]) -> str:
        done = self._run([sys.executable, "-B", *argv], self.root, self._env(), self.cfg.command_timeout_s)
        if done.returncode != 0:
            raise AlError(
                f"`{' '.join(argv[:3])}` exited {done.returncode}: {(done.stderr or done.stdout)[-600:]}"
            )
        return done.stdout

    def _rel(self, p: Path) -> str:
        return resolve(p).relative_to(self.root).as_posix()

    def _budget(self, r: RootCfg) -> dict[str, int]:
        return {
            **dict.fromkeys(r.other_backends, 0),
            r.paid_backend: ledger_used(r.scratch, r.ledger_dir) + r.allowance,
        }

    def _write_yaml(self, path: Path, data: Mapping[str, Any]) -> Path:
        path.write_text(
            yaml.safe_dump(dict(data), sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
        )
        return path

    def fit_profile(self, round_dir: Path, overlay: Path) -> Path:
        layer = dict(yaml.safe_load(self.cfg.cal_profile.read_text(encoding="utf-8")) or {})
        layer["extends"] = resolve(overlay).as_posix()
        layer["storage"] = {
            "data_root": self._rel(self.cfg.cal.scratch),
            "scratch": {"path": self._rel(round_dir / "scratch")},
        }
        layer["fit"] = {
            "evidence_root": self._rel(round_dir / "evidence"),
            "report_root": self._rel(round_dir / "report"),
        }
        layer.setdefault("vlm", {})["budget_calls"] = self._budget(self.cfg.cal)
        return self._write_yaml(round_dir / "fit-profile.yaml", layer)

    def held_profiles(self, round_dir: Path, overlay: Path) -> Path:
        held = dict(yaml.safe_load(self.cfg.held_profile.read_text(encoding="utf-8")) or {})
        layer_ref = held.get("extends")
        if not isinstance(layer_ref, str):
            raise AlError("the held profile must extend one layer file")
        layer_path = self.cfg.held_profile.parent / layer_ref
        layer = dict(yaml.safe_load(layer_path.read_text(encoding="utf-8")) or {})
        layer["extends"] = resolve(overlay).as_posix()
        held["extends"] = self._write_yaml(round_dir / "held-layer.yaml", layer).as_posix()
        held["storage"] = {
            "data_root": self._rel(self.cfg.held.scratch),
            "scratch": {"path": self._rel(round_dir / "held-scratch")},
        }
        held.setdefault("vlm", {})["budget_calls"] = self._budget(self.cfg.held)
        return self._write_yaml(round_dir / "held-profile.yaml", held)

    # stages --------------------------------------------------------------------------------------------------------
    def fit(self, labelled: frozenset[ItemId], round_dir: Path, tag: str) -> FitOutput:
        round_dir.mkdir(parents=True, exist_ok=True)
        text = rewrite_extends(
            self.cfg.base_overlay.read_text(encoding="utf-8"), self.cfg.base_overlay.parent
        )
        overlay = round_dir / OVERLAY_FILE
        overlay.write_text(text, encoding="utf-8", newline="\n")
        profile = self.fit_profile(round_dir, overlay)
        settings = profile_storage(profile, self.root)
        for n, src in enumerate(self.cfg.key_sources):
            installed = install_filtered_key(
                self.cfg.output_dir / "key-src" / str(n),
                settings,
                self.root,
                labelled,
                self.cfg.scenarios,
                run_id=f"{tag}-key{n}",
            )
            # a listed build that feeds the fit nothing is a configuration error, not a skip
            if not installed:
                raise AlError(f"`key_sources` {str(src)!r} holds none of the configured `scenarios`")
        argv = ["-m", "curation.fit", "--profile", str(profile), "--project-root", str(self.root), "--run-id", f"{tag}-fit",
                "--overlay", str(overlay), "--vlm-calls", "--calibration-only"]  # fmt: skip
        for sid in self.cfg.scenarios:
            argv += ["--scenario", sid]
        self._exec(argv)
        name = (
            ((yaml.safe_load(overlay.read_text(encoding="utf-8")) or {}).get("vlm") or {})
            .get("stage", {})
            .get("calibration_artifact")
        )
        artifact = self.cfg.cal.scratch / str(name) if name else None
        if artifact is None or not artifact.is_file():
            return FitOutput(overlay, NO_CALIBRATION)
        shutil.copy2(artifact, round_dir / ARTIFACT_FILE)
        return FitOutput(overlay, hashlib.sha256(artifact.read_bytes()).hexdigest())

    def _export_view(self, profile: Path, tag: str) -> tuple[Any, str]:
        """(a Storage on the held scratch root, the profile's S9 stage hash); a seam, replaced by a double in tests."""
        config = load_profile(profile, project_root=self.root, mode="decide")
        store = open_store(StorageSettings.from_config(config), self.root, f"{tag}-s9")
        return store, ExportSettings.from_config(config, self.root).stage_hash

    def evaluate(self, fit: FitOutput, round_dir: Path, tag: str) -> Evaluation:
        overlay = yaml.safe_load(fit.overlay.read_text(encoding="utf-8")) or {}
        name = (overlay.get("vlm") or {}).get("stage", {}).get("calibration_artifact")
        if name and (round_dir / ARTIFACT_FILE).is_file():
            shutil.copy2(round_dir / ARTIFACT_FILE, self.cfg.held.scratch / str(name))
        profile = self.held_profiles(round_dir, fit.overlay)
        common = ["--profile", str(profile), "--project-root", str(self.root)]
        route = self._exec(["-m", "curation", "route", *common, "--run-id", f"{tag}-route"])
        sent = SENT_LINE.findall(route)
        if not sent:
            raise AlError(
                "the route output has no S7 `request(s) sent` line: the spend cannot be read, refusing to go on"
            )
        self._exec(["-m", "curation", "decide", *common, "--run-id", f"{tag}-decide"])
        # S9 writes a folder under this run id only when its inputs changed; a resumed `decide` (an unchanged profile,
        # e.g. a fit that adopted nothing) publishes nothing new, so the manifests are read as `latest.json` names them
        store, export_hash = self._export_view(profile, tag)
        try:
            manifest = published_rows(store, export_hash)
        finally:
            store.close(f"{tag}-s9")
        labels = [v["_row"] for v in label_index(self.cfg.label_tables).values()]
        scored, _ = scorer.join(labels, manifest, HELD_OUT)
        return score_counts(scored, self.cfg.metrics, int(sum(int(s) for s in sent)))


def published_rows(store: Any, export_stage_hash: str) -> list[dict[str, Any]]:
    """The manifest rows S9 published (`exports/latest.json`, layout `exports_latest.v1`), proven current for THIS profile:
    the committed `export/all` shard carries the profile's S9 stage hash, `latest.json` equals the document that shard
    derives (attempt, hashes, every file's size and sha256), and each listed manifest has the listed size and sha256.
    Anything else (no commit, another profile's export block, an altered or partial publish) is refused, never read."""
    state = store.read_state(S9_STAGE, S9_SHARD)
    if state is None:
        raise AlError(
            "there is no committed S9 shard in the held scratch root: `decide` did not finish an export"
        )
    if state.stage_hash != export_stage_hash:
        raise AlError(
            f"the committed S9 shard is of another export block (stage hash {state.stage_hash!r}, "
            f"profile {export_stage_hash!r}): its manifests are not this round's"
        )
    if store.stat(LATEST_KEY) is None:
        raise AlError(f"{LATEST_KEY} is missing: S9 published nothing")
    try:
        latest = json.loads(store.backend.read(LATEST_KEY))
    except ValueError as exc:
        raise AlError(f"{LATEST_KEY} is not valid JSON: {exc}") from exc
    if latest != expected_latest(store, state):
        raise AlError(f"{LATEST_KEY} does not name the committed S9 shard exactly: refusing to score it")
    rows: list[dict[str, Any]] = []
    for sid, key in sorted(latest["manifests"].items()):
        entry = latest["files"].get(key)
        if entry is None:
            raise AlError(
                f"{LATEST_KEY} names the manifest {key} of source {sid!r} but lists no file entry for it"
            )
        data = store.backend.read(key) if store.stat(key) is not None else None
        if data is None or len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise AlError(f"the manifest {key} of source {sid!r} is missing or not the published one")
        rows += read_manifest(data, name=key).to_pylist()
    return rows


def score_counts(scored: list[dict[str, Any]], names: Sequence[str], sent: int) -> Evaluation:
    """The configured count metrics (hits, total) of the scorer on the joined held-out rows."""
    got = scorer.metrics(scored)
    counts: dict[str, tuple[int, int]] = {}
    for n in names:
        v = got.get(n)
        if v is None or isinstance(v[0], float):
            raise AlError(f"metric {n!r} is not a (hits, total) count of the scorer on these rows")
        counts[n] = (int(v[0]), int(v[1]))
    return Evaluation(counts, sent, len(scorer.wrong_rejects(scored)))


# ---- the loop -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RoundState:
    key: str
    calibration_sha256: str
    requests_sent: int
    new_asks: int
    wrong_rejects: int


def round_key(
    cfg_digest: str, rule: str, seed: int, round_no: int, prev_sha: str, selected: Sequence[ItemId]
) -> str:
    raw = json.dumps([cfg_digest, rule, seed, round_no, prev_sha, sorted(selected)], sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def write_state(rd: Path, st: RoundState) -> None:
    pq.write_table(pa.Table.from_pylist([dataclasses.asdict(st)]), rd / "state.parquet")


def read_state(rd: Path) -> RoundState | None:
    f = rd / "state.parquet"
    if not f.is_file():
        return None
    return RoundState(**pq.read_table(f).to_pylist()[0])


def metric_rows(
    cfg: AlConfig, rule: str, seed: int, round_no: int, labelled: int, ev: Evaluation, adopted: bool
) -> list[dict[str, Any]]:
    """`adopted` False: the fit adopted no calibration at this label count, so the metric is the uncalibrated one
    (a result of a too-small label set, not an error)."""
    rows = []
    for name, (hits, total) in sorted(ev.counts.items()):
        lo, hi = scorer.wilson(hits, total, cfg.confidence)
        rows.append({"rule": rule, "seed": seed, "round": round_no, "labelled_dev": labelled, "metric": name,
                     "hits": hits, "total": total, "value": hits / total if total else 0.0, "lo": lo, "hi": hi,
                     "wrong_rejects": ev.wrong_rejects, "calibration_adopted": adopted})  # fmt: skip
    return rows


def run_simulation(
    cfg: AlConfig,
    stages: Stages,
    pool: Sequence[PoolItem],
    labels: Mapping[ItemId, Mapping[str, Any]],
    log: Callable[[str], None] = say,
) -> list[dict[str, Any]]:
    """Every (seed, rule) track, round 0 to `rounds`; a finished round whose state key matches is `resumed`."""
    sys.stdout.flush()  # the caller's pool statistics reach a redirected log before the long loop, not at exit
    assert_selectable([p.key for p in pool], labels, cfg.side, cfg.fit_split)
    stages.prepare()
    out = cfg.output_dir
    all_rows: list[dict[str, Any]] = []
    spend: list[dict[str, Any]] = []
    spent = 0
    for seed in cfg.seeds:
        initial = select_initial(pool, seed, cfg.initial_size)
        for rule in cfg.rules:
            labelled: frozenset[ItemId] = frozenset()
            prev: FitOutput | None = None
            for r in range(cfg.rounds + 1):
                new = (
                    initial
                    if prev is None
                    else select(rule, pool, labelled, cfg.batch_size, seed, r, adopted_cuts(prev.overlay))
                )
                assert_selectable(new, labels, cfg.side, cfg.fit_split)
                now = labelled | frozenset(new)
                if len(now) != len(labelled) + len(new):
                    raise AlError(f"round {r} of {rule}/{seed} selected an item twice")
                rd = out / "state" / rule / f"seed-{seed}" / f"round-{r}"
                key = round_key(
                    cfg.digest, rule, seed, r, prev.calibration_sha256 if prev else NO_CALIBRATION, new
                )
                tag = f"al-{rule}-s{seed}-r{r}"
                st = read_state(rd)
                if (
                    st is not None
                    and st.key == key
                    and (rd / "metrics.parquet").is_file()
                    and (rd / OVERLAY_FILE).is_file()
                ):
                    log(f"{tag}: resumed")
                    rows = [
                        {**row, "calibration_adopted": st.calibration_sha256 != NO_CALIBRATION}
                        for row in pq.read_table(rd / "metrics.parquet").to_pylist()
                    ]  # rows written before this column existed get it from the state
                    fit_out = FitOutput(rd / OVERLAY_FILE, st.calibration_sha256)
                else:
                    asks = stages.new_asks()
                    check_spend(spent, asks, cfg.paid_call_cap)
                    rd.mkdir(parents=True, exist_ok=True)
                    fit_out = stages.fit(now, rd, tag)
                    ev = stages.evaluate(fit_out, rd, tag)
                    check_spend(spent + ev.requests_sent, 0, cfg.paid_call_cap)
                    rows = metric_rows(
                        cfg, rule, seed, r, len(now), ev, fit_out.calibration_sha256 != NO_CALIBRATION
                    )
                    pq.write_table(pa.Table.from_pylist(rows), rd / "metrics.parquet")
                    pq.write_table(
                        pa.Table.from_pylist([{"round": r, "source_id": i[0], "relative_path": i[1]} for i in new],
                                             schema=pa.schema([("round", pa.int64()), ("source_id", pa.string()), ("relative_path", pa.string())])),
                        rd / "selected.parquet",
                    )  # fmt: skip
                    st = RoundState(key, fit_out.calibration_sha256, ev.requests_sent, asks, ev.wrong_rejects)
                    write_state(rd, st)  # last: a round is finished only when its state is there
                    log(f"{tag}: done, {len(now)} labels, {ev.requests_sent} request(s) sent")
                spent += st.requests_sent
                spend.append(
                    {
                        "rule": rule,
                        "seed": seed,
                        "round": r,
                        "requests_sent": st.requests_sent,
                        "spent_total": spent,
                    }
                )
                all_rows += rows
                labelled, prev = now, fit_out
    out.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(all_rows), out / "curve.parquet")
    pq.write_table(pa.Table.from_pylist(spend), out / "spend.parquet")
    (out / "report.md").write_text(report_markdown(cfg, all_rows, spent), encoding="utf-8", newline="\n")
    return all_rows


def labels_to_reach(curve: Sequence[Mapping[str, Any]], rule: str, target: float) -> int | None:
    """First labelled count at which the seed-mean uncertain share of `rule` is at or below `target`."""
    by_round: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for r in curve:
        if r["rule"] == rule and r["metric"] == "uncertain_share_of_kept":
            by_round[r["labelled_dev"]].append(r)
    for n in sorted(by_round):
        if sum(x["value"] for x in by_round[n]) / len(by_round[n]) <= target:
            return n
    return None


def report_markdown(cfg: AlConfig, rows: Sequence[Mapping[str, Any]], spent: int) -> str:
    lines = ["# Active-learning simulation report", "",
             f"Paid calls sent in this run: {spent} (cap {cfg.paid_call_cap}). Held-out side scored only; seeds {list(cfg.seeds)}.",
             "The fit's `test` confirm labels are a fixed overhead equal for every rule "
             + ("(not counted as spent)." if cfg.fixed_test_labels == "free" else "(counted by the reader)."), ""]  # fmt: skip
    for metric in cfg.metrics:
        lines += [f"## {metric} (mean, min-max over seeds)", "", "| labelled dev | " + " | ".join(cfg.rules) + " |",
                  "|---|" + "---|" * len(cfg.rules)]  # fmt: skip
        for n in sorted({r["labelled_dev"] for r in rows if r["metric"] == metric}):
            cells = []
            for rule in cfg.rules:
                v = [
                    r["value"]
                    for r in rows
                    if r["metric"] == metric and r["rule"] == rule and r["labelled_dev"] == n
                ]
                cells.append(f"{sum(v) / len(v):.3f} ({min(v):.3f}-{max(v):.3f})" if v else "-")
            lines.append(f"| {n} | " + " | ".join(cells) + " |")
        lines.append("")
    unsafe = sorted({(r["rule"], r["labelled_dev"]) for r in rows if r["wrong_rejects"] > 0})
    lines += [f"Wrong rejects above 0 (unsafe at that budget, R-001): {unsafe if unsafe else 'none'}", ""]
    plain = sorted({(r["rule"], r["labelled_dev"]) for r in rows if not r["calibration_adopted"]})
    lines += [
        "Points where the fit adopted no calibration (the metric is the uncalibrated one, a result of a too-small "
        f"label set, not an error): {plain if plain else 'none'}",
        "",
    ]
    if cfg.reference_uncertain_share is not None:
        reach = {rule: labels_to_reach(rows, rule, cfg.reference_uncertain_share) for rule in cfg.rules}
        lines += [
            f"Labels to reach the reference uncertain share {cfg.reference_uncertain_share}: {reach}",
            "",
        ]
    lines += ["PM proposal (not decided; the user decides): shadow mode is justified when `uncertainty` reaches the "
              "reference share with at most half the labels `random` needs (mean over seeds, 3 consecutive rounds), "
              "with 0 wrong rejects at every adopted round."]  # fmt: skip
    return "\n".join(lines) + "\n"


def start_report(
    pool_stats: Mapping[str, int], pool: Sequence[PoolItem], labels: Mapping[ItemId, Mapping[str, Any]]
) -> str:
    """The step-1 counts: items with an answer, the pool, and the pool's off-topic items (the absent-class proxy)."""
    off_topic = sum(1 for p in pool if labels[p.key]["_row"]["off_topic"])
    return f"pool {dict(pool_stats)}; pool items marked off_topic in the key: {off_topic}"
