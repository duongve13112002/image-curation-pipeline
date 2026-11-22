"""B2 harness (T-030 Part 3, item 6; design D5): compare the committed tables of two finished runs ("arms").

An arm is one data root scored under one profile. The harness reads state files and tables through the pipeline's
own storage layer and stage checks, runs no stage and no model, and writes one JSON report (`--out`). The roots are
opened read-only (`Storage.open_read_only`): no probe object and no run record are written under them.

Rules (tasks/active/T-030.md, D5 of design reviews 1 to 3):
- A comparison across modes joins on the logical key; the physical stage, `stage_hash`, `run_id` and `config_hash`
  are provenance, verified per arm (E5a, E5b) and never compared across arms.
- The deferred signals and their models come from the partition of the arm's CONFIGURED profile
  (`curation.schedule.partition_of`), never from the rows found; the rows are checked against it.
- The image shards come from the decode index (`gpu_pass.plan.plan_jobs`), never from a listing of states.
- No tolerance exists (R-004): values are compared bit for bit, and any difference fails its check.

Checks: P0 decode tables; E0 S2 vectors, S3 `concept_scores`, S4 clusters; E1 the election; E2 flags; E3a the logical
score view on (decode shard id, content id, signal); E3b the effective score per (content id, signal); E5a provenance
per arm; with `--arm-b`: the E4 precondition (routing, VLM calls), E4a decisions, E4b the review queue, E4c the
manifests, E5b run identity. A check that could not read its tables is `fail`, never `pass`.

    python -B tools/bench/compare_runs.py --project-root . --a-profile <yaml> --a <data root> --a-run-id <id> \
        --b-profile <yaml> --b <data root> --b-run-id <id> --out runs/b2/compare-<a>-<b>.json
"""

from __future__ import annotations

import argparse
import json
import numbers
import struct
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import cached_property
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.concepts import ConceptsSettings, open_chain
from curation.dedup import DedupSettings, current_clusters
from curation.dedup.tables import CLUSTERS_FILE, CLUSTERS_STAGE
from curation.flags import FlagsSettings, chain
from curation.flags.filters import filter_signals
from curation.flags.run import eager_s5_current
from curation.flags.settings import FILTER_NAMES, filter_settings
from curation.flags.tables import ALL_SHARD, FLAGS_FILE, FLAGS_STAGE, REP_FILE, REP_STAGE, rep_shard_id
from curation.gpu_pass.plan import LATE_STAGE, STAGE, plan_jobs, plan_late_jobs
from curation.gpu_pass.reader import schedule_verified
from curation.gpu_pass.settings import DETECTOR_SIGNALS
from curation.gpu_pass.tables import DESCRIPTOR_FILE, EMBEDDING_FILE, SCORES_FILE
from curation.profile.config import schedule_mode
from curation.profile.enums import SCHEDULE_EAGER, SCHEDULE_LAZY
from curation.schedule import partition_of
from curation.storage import shard_id_for

LAYOUT = "b2_compare.v1"  # protocol-bound: the layout name of the report
# protocol-bound: stage and file names of the state registry (contracts/README.md), as their writers name them
STATE_PREFIX = "registry/state"
DECODE_STAGE = "decode"
CONCEPT_STAGE, CONCEPT_FILE = "concept_scores", "concept_scores.parquet"
ROUTER_STAGE, ROUTING_FILE = "router", "routing.parquet"
VLM_STAGE, VLM_FILE = "vlm_calls", "vlm_calls.parquet"
DECISION_STAGE, DECISIONS_FILE, QUEUE_FILE = "decisions", "decisions.parquet", "review_queue.parquet"
EXPORTS_PREFIX, MANIFEST_STEM = "exports", "manifest."
# protocol-bound: the columns that name a run, a profile or a stage hash (provenance; design D5, identity rule 2)
PROVENANCE = ("stage_hash", "run_id", "config_hash")
SHARD = "_shard"  # added to a row read from a per-shard table: the decode shard id
SOURCE = "_source"  # added to a manifest row: the source id of its export folder
# protocol-bound: key and payload columns of each check (the check table of design D5)
VECTOR_KEY, VECTOR_PAYLOAD = (SHARD, "content_id"), ("model_id", "vector")
REP_KEY, REP_PAYLOAD = ("occurrence_id",), ("content_id", "cluster_id", "is_rep", "rep_occurrence_id")
FLAG_KEY, FLAG_PAYLOAD = ("content_id", "flag"), ("filter", "level", "action", "signal_value")
SCORE_KEY, SCORE_PAYLOAD = (SHARD, "content_id", "signal"), ("value", "extra", "model_id")
EFFECTIVE_KEY = ("content_id", "signal")
DECISION_KEY = ("occurrence_id",)
DECISION_PAYLOAD = ("content_id", "cluster_id", "outcome", "tags", "reasons", "generated_tags", "model_ids")
QUEUE_PAYLOAD = ("content_id", "cluster_id", "queue_reason", "reasons", "status", "verdict", "warnings")
VLM_KEY = ("cluster_id", "request_kind", "concept_source_id", "concept_ordinal", "keyword_index")
VLM_PAYLOAD = (
    "content_id",
    "status",
    "p_present",
    "verified",
    "model_id",
    "raw_p_present",
    "reason",
    "scoring_mode",
    "provider",
    "p_a",
    "p_b",
    "p_c",
    "p_d",
    "incomplete_letters",
)
MANIFEST_KEY = (SOURCE, "relative_path")
SCORE_CHECKS = ("P0", "E0", "E1", "E2", "E3a", "E3b", "E5a")
ARM_B_CHECKS = ("E4_precondition", "E4a", "E4b", "E4c", "E5b")
PASS, FAIL, NOT_RUN, INCONCLUSIVE = "pass", "fail", "not_run", "inconclusive"
CLAIM = "S2 to S5 tables are equal by the Q2 standard on this corpus"

Row = dict[str, Any]
Index = dict[tuple[Any, ...], tuple[Any, ...]]


class CompareError(Exception):
    """An arm cannot be read or does not fit its profile: the check that needed it fails."""


def _canon(value: Any) -> Any:
    """A hashable form that is equal exactly when the stored values are: floats by their bits (NaN equals NaN)."""
    if isinstance(value, Mapping):
        return tuple((k, _canon(value[k])) for k in sorted(value))
    if isinstance(value, list | tuple):
        if value and all(_is_float(x) for x in value):
            return struct.pack(f"<{len(value)}d", *(float(x) for x in value))
        return tuple(_canon(x) for x in value)
    return float(value).hex() if _is_float(value) else value


def _is_float(value: Any) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool | int)


def _cells(row: Row, columns: Sequence[str], what: str) -> tuple[Any, ...]:
    try:
        return tuple(_canon(row[c]) for c in columns)
    except KeyError as exc:
        raise CompareError(f"{what}: no column {exc.args[0]!r}") from exc


def _index(rows: Sequence[Row], key: Sequence[str], payload: Sequence[str], what: str) -> tuple[Index, int]:
    """(key -> the payloads of its rows, sorted; the number of keys held by more than one row)."""
    found: dict[tuple[Any, ...], list[Any]] = {}
    for row in rows:
        found.setdefault(_cells(row, key, what), []).append(_cells(row, payload, what))
    index = {k: tuple(sorted(v, key=repr)) for k, v in found.items()}
    return index, sum(1 for v in index.values() if len(v) > 1)


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 300 else text[:300] + "..."  # report-size bound of one example


def _diff(a: Index, b: Index, limit: int) -> dict[str, Any]:
    only_a = [k for k in a if k not in b]
    only_b = [k for k in b if k not in a]
    unequal = [k for k in a if k in b and a[k] != b[k]]
    examples = {
        "only_a": [_short(k) for k in sorted(only_a, key=repr)[:limit]],
        "only_b": [_short(k) for k in sorted(only_b, key=repr)[:limit]],
        "unequal": [_short((k, a[k], b[k])) for k in sorted(unequal, key=repr)[:limit]],
    }
    return {
        "a_keys": len(a),
        "b_keys": len(b),
        "only_a": len(only_a),
        "only_b": len(only_b),
        "unequal": len(unequal),
        "examples": {k: v for k, v in examples.items() if v},
    }


def _whole_rows(rows_a: Sequence[Row], rows_b: Sequence[Row], limit: int) -> dict[str, Any]:
    """Two tables as multisets of rows, every column but the provenance ones."""

    def counted(rows: Sequence[Row]) -> Counter[Any]:
        return Counter(_canon({k: v for k, v in r.items() if k not in PROVENANCE}) for r in rows)

    ca, cb = counted(rows_a), counted(rows_b)
    only_a, only_b = ca - cb, cb - ca
    examples = {
        "only_a": [_short(k) for k in sorted(only_a, key=repr)[:limit]],
        "only_b": [_short(k) for k in sorted(only_b, key=repr)[:limit]],
    }
    return {
        "a_keys": len(rows_a),
        "b_keys": len(rows_b),
        "only_a": sum(only_a.values()),
        "only_b": sum(only_b.values()),
        "unequal": 0,
        "examples": {k: v for k, v in examples.items() if v},
    }


def _equal(diff: Mapping[str, Any]) -> bool:
    return not (diff["only_a"] or diff["only_b"] or diff["unequal"])


def _verdict(out: dict[str, Any], ok: bool) -> dict[str, Any]:
    out["result"] = PASS if ok else FAIL
    return out


def _file_rows(store: Any, state: Any, name: str) -> list[Row] | None:
    key = next((f.key for f in state.files if f.key.rpartition("/")[2] == name), None)
    return None if key is None else list(store.read_table(state, key).to_pylist())


def _shards(store: Any, stage: str) -> list[str]:
    found: list[str] = []
    for page in store.list_pages(f"{STATE_PREFIX}/{stage}", shallow=True):
        for entry in page.items:
            name = entry.key.rpartition("/")[2]
            if name.endswith(".json"):
                found.append(name[: -len(".json")])
    return sorted(found)


class Arm:
    """One data root and the profile mapping it was scored under. `s4` is the S4 currency check of the arm (default:
    `dedup.current_clusters`); `concepts` the S3 settings its S3 reader runs under (default: those of `values`);
    `run_id` and `config_hash` are what E5b expects in the rows of `decide`."""

    def __init__(
        self,
        name: str,
        store: Any,
        values: Mapping[str, Any],
        *,
        run_id: str | None = None,
        config_hash: str | None = None,
        s4: Callable[[], Any] | None = None,
        concepts: Any = None,
    ) -> None:
        self.name, self.store, self.values = name, store, values
        self.run_id, self.config_hash = run_id, config_hash
        self._concepts = concepts
        self.mode = schedule_mode(values)
        if self.mode not in (SCHEDULE_EAGER, SCHEDULE_LAZY):
            raise CompareError(f"arm {name}: gpu_pass.schedule.mode is {self.mode!r}")
        self.flags_settings = FlagsSettings.from_values(values)
        self.gpu = self.flags_settings.gpu_pass
        if s4 is None:
            dedup = DedupSettings.from_values(values)
            s4 = lambda: current_clusters(store, dedup)  # noqa: E731
        self.s4 = s4

    @property
    def lazy(self) -> bool:
        return bool(self.mode == SCHEDULE_LAZY)

    @cached_property
    def jobs(self) -> list[Any]:
        """The image jobs, in source and listing order, from the decode index."""
        return list(plan_jobs(self.store, self.gpu))

    @cached_property
    def _late_slots(self) -> list[Any]:
        if not self.lazy:
            return []
        slots = {s.slot: s for s in (*self.gpu.slots, *self.gpu.late)}
        return [slots[name] for name in partition_of(self.values, list(slots.values())).late]

    @cached_property
    def deferred(self) -> frozenset[str]:
        """The `scores.signal` values the configured partition defers to the late pass (empty under eager)."""
        out: set[str] = set()
        for slot in self._late_slots:
            out |= set(DETECTOR_SIGNALS.values()) if slot.detector is not None else {slot.slot}
        return frozenset(out)

    @cached_property
    def late_models(self) -> frozenset[str]:
        """The `model_id` values the late slots of the configured partition write."""
        return frozenset(slot.model.model_ref for slot in self._late_slots)

    @cached_property
    def late_filters(self) -> frozenset[str]:
        """The enabled filters that read a deferred signal: their flag rows exist on representatives only."""
        block = self.values.get("filters")
        if not isinstance(block, Mapping):
            raise CompareError(f"arm {self.name}: the profile has no `filters` block")
        parsed = [filter_settings(block, name) for name in FILTER_NAMES]
        return frozenset(f.name for f in parsed if f.enabled and set(filter_signals(f)) & self.deferred)

    def _state(self, stage: str, shard: str) -> Any:
        state = self.store.read_state(stage, shard)
        if state is None:
            raise CompareError(f"arm {self.name}: stage {stage} has no committed state for shard {shard}")
        return state

    @cached_property
    def decode(self) -> dict[str, list[Row]]:
        """File name -> the rows of every Parquet table the decode shards list (`files`, `features`)."""
        tables: dict[str, list[Row]] = {}
        for job in self.jobs:
            state = self._state(DECODE_STAGE, job.shard_id)
            for entry in state.files:
                name = entry.key.rpartition("/")[2]
                if name.endswith(".parquet"):
                    for row in self.store.read_table(state, entry.key).to_pylist():
                        tables.setdefault(name, []).append({**row, SHARD: job.shard_id})
        return tables

    @cached_property
    def _late_shards(self) -> frozenset[str]:
        if not self.lazy:
            return frozenset()
        wanted = chain.late_wanted(self.store, self.flags_settings, self.s4)
        return frozenset(j.shard_id for j in plan_late_jobs(self.store, self.gpu, wanted))

    def _pass_rows(self, name: str) -> list[tuple[str, str, Row]]:
        """(physical stage, stage hash of the listing state, row) of file `name` over the planned S2 shards."""
        out: list[tuple[str, str, Row]] = []
        for job in self.jobs:
            stages = [STAGE, LATE_STAGE] if job.shard_id in self._late_shards else [STAGE]
            for stage in stages:
                state = self._state(stage, job.shard_id)
                for row in _file_rows(self.store, state, name) or []:
                    out.append((stage, state.stage_hash, {**row, SHARD: job.shard_id}))
        return out

    @cached_property
    def scores(self) -> list[tuple[str, str, Row]]:
        return self._pass_rows(SCORES_FILE)

    @cached_property
    def vectors(self) -> dict[str, list[tuple[str, str, Row]]]:
        return {name: self._pass_rows(name) for name in (EMBEDDING_FILE, DESCRIPTOR_FILE)}

    @cached_property
    def rep_rows(self) -> list[Row]:
        state = self._state(REP_STAGE, rep_shard_id())
        return _file_rows(self.store, state, REP_FILE) or []

    @cached_property
    def reps(self) -> frozenset[str]:
        """The contents with a representative occurrence."""
        return frozenset(r["content_id"] for r in self.rep_rows if r["is_rep"])

    @cached_property
    def flag_rows(self) -> list[Row]:
        state = self._state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD))
        return _file_rows(self.store, state, FLAGS_FILE) or []

    @cached_property
    def s3(self) -> list[tuple[str, str, list[Row]]]:
        """(source id, stage hash of the state, its `concept_scores` rows) per S3 score shard of every folder-mode
        source, in listing order. The states are the ones the production S3 reader pins (`concepts.open_chain`: it
        refuses a shard of another stage hash or input digest), never a listing of what the root holds."""
        settings = self._concepts if self._concepts is not None else ConceptsSettings.from_values(self.values)
        out: list[tuple[str, str, list[Row]]] = []
        for source in settings.sources:
            for state in open_chain(self.store, settings, source.id).scores:
                out.append((source.id, state.stage_hash, _file_rows(self.store, state, CONCEPT_FILE) or []))
        return out

    @property
    def concept_rows(self) -> list[Row]:
        return [row for _, _, rows in self.s3 for row in rows]

    def stage_rows(self, stage: str, name: str) -> list[Row]:
        """The rows of file `name` over every committed state of `stage` (a stage whose shard ids the harness cannot
        plan: S4, S6, S7, S8; a B2 root is fresh, so every state it holds belongs to the run)."""
        rows: list[Row] = []
        for shard in _shards(self.store, stage):
            state = self.store.read_state(stage, shard)
            if state is not None:
                rows += _file_rows(self.store, state, name) or []
        return rows

    @cached_property
    def manifests(self) -> list[Row]:
        if self.run_id is None:
            raise CompareError(f"arm {self.name}: the manifests need the run id of its `decide`")
        rows: list[Row] = []
        for page in self.store.list_pages(f"{EXPORTS_PREFIX}/{self.run_id}"):
            for entry in page.items:
                parts = entry.key.split("/")
                if len(parts) < 2 or not parts[-1].startswith(MANIFEST_STEM):
                    continue
                data = pa.BufferReader(self.store.backend.read(entry.key))
                parquet = parts[-1].endswith(".parquet")
                table = pq.read_table(data) if parquet else pa.ipc.open_file(data).read_all()
                rows += [{**r, SOURCE: parts[-2]} for r in table.to_pylist()]
        return rows

    def describe(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "run_id": self.run_id,
            "config_hash": self.config_hash,
            "deferred_signals": sorted(self.deferred),
            "late_models": sorted(self.late_models),
        }


def p0(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    names = sorted(set(a.decode) | set(b.decode))
    parts = {n: _whole_rows(a.decode.get(n, []), b.decode.get(n, []), limit) for n in names}
    out = {"image_shards": [len(a.jobs), len(b.jobs)], "tables": parts}
    return _verdict(out, bool(parts) and all(_equal(d) for d in parts.values()))


def e0(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    parts: dict[str, Any] = {}
    for name in (EMBEDDING_FILE, DESCRIPTOR_FILE):
        ia, dup_a = _index([r for _, _, r in a.vectors[name]], VECTOR_KEY, VECTOR_PAYLOAD, f"{a.name} {name}")
        ib, dup_b = _index([r for _, _, r in b.vectors[name]], VECTOR_KEY, VECTOR_PAYLOAD, f"{b.name} {name}")
        parts[name] = {**_diff(ia, ib, limit), "duplicate_keys": [dup_a, dup_b]}
    parts[CONCEPT_FILE] = {**_whole_rows(a.concept_rows, b.concept_rows, limit)}
    clusters = [arm.stage_rows(CLUSTERS_STAGE, CLUSTERS_FILE) for arm in (a, b)]
    parts[CLUSTERS_FILE] = {**_whole_rows(clusters[0], clusters[1], limit)}
    ok = all(_equal(d) and not any(d.get("duplicate_keys", ())) for d in parts.values())
    return _verdict({"tables": parts}, ok)


def e1(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    ia, dup_a = _index(a.rep_rows, REP_KEY, REP_PAYLOAD, f"{a.name} {REP_FILE}")
    ib, dup_b = _index(b.rep_rows, REP_KEY, REP_PAYLOAD, f"{b.name} {REP_FILE}")
    out = {**_diff(ia, ib, limit), "duplicate_keys": [dup_a, dup_b]}
    out["representative_contents"] = [len(a.reps), len(b.reps)]
    return _verdict(out, _equal(out) and not (dup_a or dup_b))


def e2(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    """Flags on (content id, flag). Between an eager and a lazy arm the rows of a late filter on a content with no
    representative occurrence exist under eager only: counted, not compared; such a row under lazy fails."""
    late_filters = a.late_filters | b.late_filters
    mixed = a.mode != b.mode
    out: dict[str, Any] = {"late_filters": sorted(late_filters)}
    indexes: list[Index] = []
    bad = 0
    for arm, side in ((a, "a"), (b, "b")):
        rows = arm.flag_rows
        outside = [
            r
            for r in rows
            if r["content_id"] not in arm.reps and set(str(r["filter"]).split("+")) & late_filters
        ]
        if arm.lazy:
            out[f"{side}_late_filter_rows_outside_representatives"] = len(outside)
            bad += len(outside)
        elif mixed:
            out[f"{side}_late_filter_rows_not_compared"] = len(outside)
            skip = {id(r) for r in outside}
            rows = [r for r in rows if id(r) not in skip]
        index, dup = _index(rows, FLAG_KEY, FLAG_PAYLOAD, f"{arm.name} {FLAGS_FILE}")
        bad += dup
        out[f"{side}_duplicate_keys"] = dup
        indexes.append(index)
    out.update(_diff(indexes[0], indexes[1], limit))
    return _verdict(out, _equal(out) and not bad)


def _score_views(a: Arm, b: Arm, out: dict[str, Any]) -> tuple[list[list[Row]], int]:
    """Per arm the rows of the logical score view. A deferred signal's row on a content with no representative
    occurrence is the work lazy skips: dropped and counted under eager, a failure under lazy."""
    deferred = a.deferred | b.deferred
    out["deferred_signals"] = sorted(deferred)
    views: list[list[Row]] = []
    bad = 0
    for arm, side in ((a, "a"), (b, "b")):
        rows: list[Row] = []
        outside = 0
        for _, _, row in arm.scores:
            if row["signal"] in deferred and row["content_id"] not in arm.reps:
                outside += 1
                if not arm.lazy:
                    continue
            rows.append(row)
        if arm.lazy:
            out[f"{side}_deferred_rows_outside_representatives"] = outside
            bad += outside
        else:
            out[f"{side}_deferred_rows_not_compared"] = outside
        views.append(rows)
    return views, bad


def e3a(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    views, bad = _score_views(a, b, out)
    ia, dup_a = _index(views[0], SCORE_KEY, SCORE_PAYLOAD, f"{a.name} scores")
    ib, dup_b = _index(views[1], SCORE_KEY, SCORE_PAYLOAD, f"{b.name} scores")
    out.update(_diff(ia, ib, limit))
    out["duplicate_keys"] = [dup_a, dup_b]  # two passes wrote one signal of one content in one shard
    return _verdict(out, _equal(out) and not (bad or dup_a or dup_b))


def e3b(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    """The effective score: the first row of a (content id, signal) in source and listing order, as S5 reads it."""
    out: dict[str, Any] = {}
    views, bad = _score_views(a, b, out)
    indexes: list[Index] = []
    for rows, arm in zip(views, (a, b), strict=True):
        first: dict[tuple[Any, ...], Row] = {}
        for row in rows:
            first.setdefault(_cells(row, EFFECTIVE_KEY, f"{arm.name} scores"), row)
        indexes.append(_index(list(first.values()), EFFECTIVE_KEY, SCORE_PAYLOAD, f"{arm.name} scores")[0])
    out.update(_diff(indexes[0], indexes[1], limit))
    return _verdict(out, _equal(out) and not bad)


def _provenance(arm: Arm) -> dict[str, Any]:
    """E5a for one arm: every S2-S5 state passes its own stage's check under the arm's profile, each row carries the
    stage hash of the state that lists its file, and each signal sits in the pass the configured partition names."""
    problems: list[str] = []
    out: dict[str, Any] = {"mode": arm.mode, "problems": problems}
    fs = arm.flags_settings
    if arm.lazy:
        try:
            chain.validate(arm.store, fs, arm.s4, chain.L5)
        except Exception as exc:  # noqa: BLE001 - any refusal of the chain is this check's verdict
            problems.append(f"freshness chain: {exc}")
    else:
        verified, why = schedule_verified(arm.store, arm.gpu)
        if not verified:
            problems.append(f"{STAGE}: {why}")
        try:
            arm.s4()
        except Exception as exc:  # noqa: BLE001 - any refusal of the S4 check is this check's verdict
            problems.append(f"{CLUSTERS_STAGE}: {exc}")
        try:
            eager_s5_current(arm.store, fs)
        except Exception as exc:  # noqa: BLE001 - any refusal of the S5 check is this check's verdict
            problems.append(f"{FLAGS_STAGE}, {REP_STAGE}: {exc}")
        out["s5_check"] = (
            "stage hash and input digest of `flags` and the election, as the runners derive them"
        )
    s3: list[tuple[str, str, Row]] = []
    try:
        s3 = [(CONCEPT_STAGE, shash, row) for _, shash, rows in arm.s3 for row in rows]
        out["s3_score_shards"] = len(arm.s3)
    except Exception as exc:  # noqa: BLE001 - any refusal of the S3 reader is this check's verdict
        problems.append(f"{CONCEPT_STAGE}: {exc}")
    tables = {SCORES_FILE: arm.scores, **arm.vectors, CONCEPT_FILE: s3}
    wrong = {n: sum(1 for _, h, r in rows if r["stage_hash"] != h) for n, rows in tables.items()}
    out["rows_with_another_stage_hash"] = wrong
    problems += [
        f"{n}: {count} row(s) carry another stage hash than their state"
        for n, count in wrong.items()
        if count
    ]
    early = {r["signal"] for stage, _, r in arm.scores if stage == STAGE}
    late = {r["signal"] for stage, _, r in arm.scores if stage == LATE_STAGE}
    models = {r["model_id"] for stage, _, r in arm.scores if stage == LATE_STAGE}
    out["late_signals_in_rows"], out["late_models_in_rows"] = sorted(late), sorted(models)
    out["deferred_signals_without_rows"] = sorted(arm.deferred - late)
    if early & arm.deferred:
        problems.append(f"deferred signal(s) in {STAGE}: {sorted(early & arm.deferred)}")
    if late - arm.deferred:
        problems.append(f"signal(s) in {LATE_STAGE} the partition keeps early: {sorted(late - arm.deferred)}")
    if models - arm.late_models:
        problems.append(f"model(s) in {LATE_STAGE} of no late slot: {sorted(models - arm.late_models)}")
    return _verdict(out, not problems)


def e5a(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    out = {"a": _provenance(a), "b": _provenance(b)}
    return _verdict(out, all(v["result"] == PASS for v in out.values()))


def _precondition(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    routing = _whole_rows(
        a.stage_rows(ROUTER_STAGE, ROUTING_FILE), b.stage_rows(ROUTER_STAGE, ROUTING_FILE), limit
    )
    ia, dup_a = _index(a.stage_rows(VLM_STAGE, VLM_FILE), VLM_KEY, VLM_PAYLOAD, f"{a.name} {VLM_FILE}")
    ib, dup_b = _index(b.stage_rows(VLM_STAGE, VLM_FILE), VLM_KEY, VLM_PAYLOAD, f"{b.name} {VLM_FILE}")
    # every row of a repeated key is compared
    calls = {**_diff(ia, ib, limit), "repeated_keys": [dup_a, dup_b]}
    return _verdict({"routing": routing, "vlm_calls": calls}, _equal(routing) and _equal(calls))


def e4a(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    """Decisions on the occurrence id. `flags` are compared as sets; between an eager and a lazy arm, on a content
    with no representative occurrence, the lazy set may lack flags the eager one holds (the subset rule)."""
    rows = [arm.stage_rows(DECISION_STAGE, DECISIONS_FILE) for arm in (a, b)]
    ia, dup_a = _index(rows[0], DECISION_KEY, DECISION_PAYLOAD, f"{a.name} {DECISIONS_FILE}")
    ib, dup_b = _index(rows[1], DECISION_KEY, DECISION_PAYLOAD, f"{b.name} {DECISIONS_FILE}")
    out = {**_diff(ia, ib, limit), "duplicate_keys": [dup_a, dup_b]}
    flags = [{_cells(r, DECISION_KEY, DECISIONS_FILE): r for r in side} for side in rows]
    reps = b.reps if b.lazy else a.reps
    unequal, subset = [], 0
    for key, row in flags[0].items():
        other = flags[1].get(key)
        if other is None:
            continue
        fa, fb = set(row["flags"]), set(other["flags"])
        if fa == fb:
            continue
        lazy_set, eager_set = (fb, fa) if b.lazy else (fa, fb)
        if a.mode != b.mode and row["content_id"] not in reps and lazy_set < eager_set:
            subset += 1
        else:
            unequal.append(_short((key, sorted(fa), sorted(fb))))
    out["flags_unequal"], out["flags_subset_rows"] = len(unequal), subset
    if unequal:
        out["flags_examples"] = unequal[:limit]
    return _verdict(out, _equal(out) and not (unequal or dup_a or dup_b) and bool(ia))


def e4b(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    ia, dup_a = _index(
        a.stage_rows(DECISION_STAGE, QUEUE_FILE), DECISION_KEY, QUEUE_PAYLOAD, f"{a.name} {QUEUE_FILE}"
    )
    ib, dup_b = _index(
        b.stage_rows(DECISION_STAGE, QUEUE_FILE), DECISION_KEY, QUEUE_PAYLOAD, f"{b.name} {QUEUE_FILE}"
    )
    out = {**_diff(ia, ib, limit), "repeated_keys": [dup_a, dup_b]}
    return _verdict(out, _equal(out))


def e4c(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    indexes: list[Index] = []
    dups: list[int] = []
    for arm in (a, b):
        rows = arm.manifests
        columns = sorted({c for r in rows for c in r} - set(MANIFEST_KEY) - set(PROVENANCE))
        index, dup = _index(rows, MANIFEST_KEY, columns, f"{arm.name} manifest")
        indexes.append({k: ((tuple(columns), *v),) for k, v in index.items()})
        dups.append(dup)
    out = {**_diff(indexes[0], indexes[1], limit), "duplicate_keys": dups}
    return _verdict(out, _equal(out) and not any(dups) and bool(indexes[0]))


def e5b(a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    """`run_id` and `config_hash` of the decision and manifest rows equal the arm's command and profile."""
    out: dict[str, Any] = {}
    bad = 0
    for arm, side in ((a, "a"), (b, "b")):
        expected = {"run_id": arm.run_id, "config_hash": arm.config_hash}
        tables = {DECISIONS_FILE: arm.stage_rows(DECISION_STAGE, DECISIONS_FILE), "manifest": arm.manifests}
        for table, rows in tables.items():
            for column, value in expected.items():
                name = f"{side}_{table}_{column}"
                if value is None:
                    out[name] = NOT_RUN  # the arm was built without that value
                    bad += 1
                elif not any(column in r for r in rows):
                    out[name] = "column absent (not configured for this table)"
                else:
                    out[name] = sum(1 for r in rows if r.get(column) != value)
                    bad += out[name]
    return _verdict(out, not bad)


Check = Callable[[Arm, Arm, int], dict[str, Any]]


def _run(check: Check, a: Arm, b: Arm, limit: int) -> dict[str, Any]:
    try:
        return check(a, b, limit)
    except Exception as exc:  # noqa: BLE001 - an unreadable or refused input fails the check and is reported
        return {"result": FAIL, "error": f"{type(exc).__name__}: {exc}"}


def compare(a: Arm, b: Arm, *, arm_b: bool, examples: int) -> dict[str, Any]:
    """Every check of the pair (a, b); `arm_b` adds the checks of `route` and `decide`. `examples` bounds the keys
    listed per difference kind."""
    checks: dict[str, dict[str, Any]] = {}
    for name, check in zip(SCORE_CHECKS, (p0, e0, e1, e2, e3a, e3b, e5a), strict=True):
        checks[name] = _run(check, a, b, examples)
    score = PASS if all(checks[n]["result"] == PASS for n in SCORE_CHECKS) else FAIL
    if not arm_b:
        why = "arm B (route, decide) was not requested: decision and manifest equality is not measured"
        for name in ARM_B_CHECKS:
            checks[name] = {"result": NOT_RUN, "why": why}
        decisions = NOT_RUN
    else:
        for name, check in zip(ARM_B_CHECKS, (_precondition, e4a, e4b, e4c, e5b), strict=True):
            checks[name] = _run(check, a, b, examples)
        if checks["E4_precondition"]["result"] != PASS:
            # unequal S6 or S7 inputs: a difference proves nothing about S8
            for name in ("E4a", "E4b", "E4c"):
                checks[name]["measured"] = checks[name]["result"]
                checks[name]["result"] = INCONCLUSIVE
            decisions = INCONCLUSIVE
        else:
            decisions = PASS if all(checks[n]["result"] == PASS for n in ARM_B_CHECKS) else FAIL
    arms = {}
    for arm in (a, b):
        try:
            arms[arm.name] = arm.describe()
        except Exception as exc:  # noqa: BLE001 - reported next to the failed checks
            arms[arm.name] = {"mode": arm.mode, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "layout": LAYOUT,
        "arms": arms,
        "checks": checks,
        "verdict": {"score_tables": score, "decisions": decisions},
        "claim_if_score_tables_pass": CLAIM,
        "tolerance": "none: values are compared bit for bit (R-004)",
    }


def write_report(report: Mapping[str, Any], out: Path) -> None:
    """Write the report; an existing file is evidence and is never replaced."""
    if out.exists():
        raise CompareError(f"{out} exists: choose another --out (an evidence file is never overwritten)")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _same_root(name: str, given: str, configured: str, project_root: Path) -> None:
    if given == configured:
        return
    want = Path(configured) if Path(configured).is_absolute() else project_root / configured
    # both sides against the project root, as the storage layer resolves the profile's value (never the cwd)
    got = Path(given) if Path(given).is_absolute() else project_root / given
    if want.resolve() != got.resolve():
        raise CompareError(
            f"arm {name}: --{name} is {given!r} but its profile's storage.data_root is {configured!r}"
        )


def open_arm(name: str, profile: Path, root: str, run_id: str, project_root: Path) -> Arm:
    """The arm of `profile`, opened read-only through the pipeline's storage layer: no capability probe and no run
    record are written under the compared root, and a missing root is refused, never created."""
    from curation.profile import load_profile, thaw
    from curation.storage import Storage, StorageSettings

    config = load_profile(
        profile if profile.is_absolute() else Path.cwd() / profile, project_root=project_root
    )
    settings = StorageSettings.from_config(config)
    _same_root(name, root, settings.data_root, project_root)
    store = Storage.open_read_only(settings, project_root)
    return Arm(name, store, thaw(config.values), run_id=run_id, config_hash=config.config_hash())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare the tables of two finished runs (B2 harness, read-only)."
    )
    parser.add_argument("--project-root", type=Path, required=True)
    for side in ("a", "b"):
        parser.add_argument(f"--{side}", required=True, help=f"data root of arm {side}")
        parser.add_argument(
            f"--{side}-profile", type=Path, required=True, help="the profile the arm was run under"
        )
        parser.add_argument(f"--{side}-run-id", required=True, help="the run id of the arm's commands")
    parser.add_argument(
        "--arm-b", action="store_true", help="also compare routing, VLM calls, decisions, manifests"
    )
    parser.add_argument("--examples", type=int, default=5, help="keys listed per difference kind (default 5)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    arms: list[Arm] = []
    try:
        if args.examples < 0:
            raise CompareError("--examples must be 0 or more")
        if args.out.exists():
            raise CompareError(
                f"{args.out} exists: choose another --out (an evidence file is never overwritten)"
            )
        arms.append(open_arm("a", args.a_profile, args.a, args.a_run_id, root))
        arms.append(open_arm("b", args.b_profile, args.b, args.b_run_id, root))
        report = compare(arms[0], arms[1], arm_b=args.arm_b, examples=args.examples)
        write_report(report, args.out)
    except Exception as exc:  # noqa: BLE001 - a refusal: printed, exit 2, nothing compared
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        for arm in arms:
            arm.store.close()  # no run id: a read-only layer stores no run record
    for name, check in report["checks"].items():
        print(f"{name}: {check['result']}")
    print(f"verdict: {json.dumps(report['verdict'], sort_keys=True)}")
    print(f"report: {args.out}")
    verdict = report["verdict"]
    return 0 if verdict["score_tables"] == PASS and verdict["decisions"] in (PASS, NOT_RUN) else 1


if __name__ == "__main__":
    sys.exit(main())
