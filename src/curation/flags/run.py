"""The two stages of this package, each one global shard with its own state file (decision 92: one writer per shard,
no process-local lock; two nodes that race commit two attempts and the state file decides which one is current).

* `flags` (S5, docs/stages/S5-soft-flags.md): stored signals -> `flags.parquet`. A filter whose fitted value is still a
  `fit_from_*` sentinel, or whose model does not exist, is reported `not_run` with the reason and writes nothing
  (R-004); the stage commits what can run.
* `dedup_rep` (after S5): the representative of every cluster -> `clusters_rep.parquet`, in its own table so S4's
  `clusters` is never rewritten. Its input digest binds the committed `clusters` and `flags` states, so a changed
  flag that changes the representative makes this stage, and every stage that binds it, stale (R-031).

Both resume: a stage whose committed state matches the stage hash and the input digest is `resumed`, not recomputed."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa

from curation.dedup.stagehash import canonical, library_versions
from curation.storage import ShardState, Storage, shard_id_for
from curation.teardown import safe_point
from curation.timing import Meter, record_pass, timing_doc

from .errors import FlagsInputError, FlagsStale
from .filters import FilterOutcome, FlagsResult, compute_flags
from .inputs import InputProvider, StorageFlagInputs
from .rep import elect
from .settings import FilterSettings, FlagsSettings
from .tables import (
    ALL_SHARD,
    FLAGS_FILE,
    FLAGS_REPORT_FILE,
    FLAGS_SCHEMA,
    FLAGS_STAGE,
    REP_FILE,
    REP_REPORT_FILE,
    REP_STAGE,
    rep_shard_id,
)

# v3: per-mark metadata flags change the S5 output; v4 (T-ROOTFREE, decision 307): a root file of a folder-mode source
# ranks as free-style in `folder_mode_first`, which can change the elected representative
CODE_VERSION = "flags.v4"


@dataclass(frozen=True, slots=True)
class PhaseResult:
    name: str
    status: str  # `done` (written now), `resumed` (committed earlier, still valid) or `not_run`
    detail: str = ""  # why a stage was not run
    lines: tuple[str, ...] = ()  # one line per filter of the flags stage
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class S5Summary:
    phases: list[PhaseResult]

    @property
    def not_run(self) -> list[PhaseResult]:
        return [p for p in self.phases if p.status == "not_run"]

    def text(self) -> str:
        """The run summary: one line per stage and per filter; `not_run` says why (it is not a failure)."""
        out: list[str] = []
        for p in self.phases:
            out.append(f"S5 {p.name}: {p.status}" + (f" ({p.detail})" if p.detail else ""))
            out.extend(f"  {line}" for line in p.lines)
        return "\n".join(out)


def _hash(stage: str, keys: dict[str, Any]) -> str:
    body = canonical(
        {
            "stage": stage,
            "keys": keys,
            "libraries": library_versions("numpy", "pyarrow"),
            "code_version": CODE_VERSION,
        }
    )
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _filter_keys(f: FilterSettings) -> dict[str, Any]:
    return {
        "enabled": f.enabled,
        "thresholds": {k: list(v) if isinstance(v, tuple) else v for k, v in f.thresholds.items()},
        "actions": f.actions,
        "signals": list(f.signals),
        "uncertain": f.uncertain,
        "reject_requires_two_models": f.reject_requires_two_models,
    }


def flags_hash(s: FlagsSettings) -> str:
    """Stage hash of `flags`: the values of the keys it reads (a changed cut point, action or band changes it)."""
    band = (
        None
        if s.possible_band is None
        else [s.possible_band.phash_hamming_max, s.possible_band.sscd_cosine_min]
    )
    keys = {
        "filters": {name: _filter_keys(f) for name, f in s.filters.items()},
        "possible_dup_band": band,
        "possible_dup_action": s.possible_action,
        "phash_bits": s.phash_bits,  # bounds the band's hash distance (`flags/settings.py` `_band`)
    }
    return _hash(FLAGS_STAGE, keys)


def rep_hash(s: FlagsSettings) -> str:
    keys = {"representative_order": list(s.representative_order), "source_modes": s.source_modes}
    return _hash(REP_STAGE, keys)


def digest_of(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def _key(state: ShardState, name: str) -> str:
    return next(f.key for f in state.files if f.key.rpartition("/")[2] == name)


def _json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, indent=1).encode("ascii")


def _record(
    store: Storage, stage: str, state: ShardState, meter: Meter, started: float, items: int
) -> tuple[str, ...]:
    """T-030: write the timing of the phase's one committed shard (evidence only), at the end of the phase as every
    pass does (`timing.record_pass`); () or the one-line reason it was not."""
    phases = {p: meter.get(p) for p in ("read_s", "compute_s", "write_s")}
    doc = timing_doc(meter.now() - started, items, phases)
    _, note = record_pass(store, stage, [(state.shard, state.attempt_id, doc)])
    return (note,) if note else ()


def run_flags(
    store: Storage, settings: FlagsSettings, *, provider: InputProvider | None = None
) -> PhaseResult:
    """S5: compute the `flags` table, or report it `resumed` when the committed one is still valid."""
    src = provider or StorageFlagInputs(store, settings)
    digest = src.digest()
    stage_hash = flags_hash(settings)
    shard = shard_id_for(FLAGS_STAGE, ALL_SHARD)
    verdict = store.resume_check(FLAGS_STAGE, shard, stage_hash, digest)
    if verdict.done and verdict.state is not None:
        report = json.loads(store.read_listed(verdict.state, _key(verdict.state, FLAGS_REPORT_FILE)))
        return PhaseResult("flags", "resumed", lines=_lines(report, resumed=True), counts=report["counts"])
    meter = Meter()  # T-030: evidence only, a timing file after the commit, read by no stage
    started = meter.now()
    with meter.span("read_s"):
        x = src.load()
    with meter.span("compute_s"):
        result = compute_flags(settings, x)
        report = _flags_report(result, len(x.content_ids), x.content_ids)
        table = _flags_table(result, x.content_ids)
    safe_point(SAFE_POINT)  # immediately before the writer opens; never inside the compute or the writer (J5)
    with meter.span("write_s"), store.shard_writer(FLAGS_STAGE, shard, stage_hash, digest) as w:
        w.write_parquet(FLAGS_FILE, table)
        w.write_bytes(FLAGS_REPORT_FILE, _json(report))
    note = _record(store, FLAGS_STAGE, w.result, meter, started, len(x.content_ids))
    return PhaseResult("flags", "done", lines=(*_lines(report), *note), counts=report["counts"])


def _flags_table(result: FlagsResult, content_ids: list[str]) -> pa.Table:
    rows = result.rows
    return pa.table(
        {
            "content_id": pa.array([content_ids[r.node] for r in rows], type=pa.string()),
            "flag": pa.array([r.flag for r in rows], type=pa.string()),
            "filter": pa.array([r.filter for r in rows], type=pa.string()),
            "level": pa.array([r.level for r in rows], type=pa.string()),
            "action": pa.array([r.action for r in rows], type=pa.string()),
            "signal_value": pa.array([r.signal_value for r in rows], type=pa.float64()),
        },
        schema=FLAGS_SCHEMA,
    )


def _flags_report(result: FlagsResult, images: int, content_ids: list[str]) -> dict[str, Any]:
    outcomes: dict[str, Any] = {}
    for o in result.outcomes:
        outcomes[o.name] = {"status": o.status, "reason": o.reason, "flags": o.rows, "notes": o.notes}
    return {
        "filters": outcomes,
        "counts": {
            "images": images,
            "flags": len(result.rows),
            "ran": sum(o.status == "ran" for o in result.outcomes),
            "not_run": sum(o.status == "not_run" for o in result.outcomes),
        },
        "by_flag_action": dict(sorted(Counter(f"{r.flag}:{r.action}" for r in result.rows).items())),
    }


def _lines(report: dict[str, Any], *, resumed: bool = False) -> tuple[str, ...]:
    """One line per filter. The stored report says `ran` (what happened when the table was computed); on a resume
    nothing ran now, so a filter that ran then is shown `resumed` (R-031). `not_run` and `disabled` stay as stored."""
    return tuple(
        FilterOutcome(
            name, "resumed" if resumed and o["status"] == "ran" else o["status"], o["reason"], o["flags"]
        ).text()
        for name, o in report["filters"].items()
    )


def _committed_flags(store: Storage, settings: FlagsSettings, digest: str) -> ShardState | None:
    state = store.read_state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD))
    if state is None:
        return None
    if state.stage_hash != flags_hash(settings) or state.input_digest != digest:
        raise FlagsStale(
            "the committed `flags` table was made from other inputs or another profile; run S5 flags first"
        )
    return state


def run_dedup_rep(
    store: Storage, settings: FlagsSettings, *, provider: InputProvider | None = None
) -> PhaseResult:
    """The representative stage: one occurrence per S4 cluster in `clusters_rep.parquet`."""
    src = provider or StorageFlagInputs(store, settings)
    inputs_digest = src.digest()
    flags_state = _committed_flags(store, settings, inputs_digest)
    if flags_state is None:
        return PhaseResult("dedup_rep", "not_run", "the `flags` stage has not committed")
    clusters_attempt = src.clusters_attempt()
    if clusters_attempt is None:
        return PhaseResult(
            "dedup_rep", "not_run", "the S4 clusters phase has not committed (its thresholds are not fitted)"
        )
    digest = digest_of("dedup_rep.input.v1", clusters_attempt, flags_state.attempt_id)
    stage_hash = rep_hash(settings)
    shard = rep_shard_id()
    verdict = store.resume_check(REP_STAGE, shard, stage_hash, digest)
    if verdict.done and verdict.state is not None:
        report = json.loads(store.read_listed(verdict.state, _key(verdict.state, REP_REPORT_FILE)))
        return PhaseResult("dedup_rep", "resumed", counts=report["counts"])
    meter = Meter()  # T-030: evidence only, a timing file after the commit, read by no stage
    started = meter.now()
    with meter.span("read_s"):
        x = src.load()
        flags = store.read_table(flags_state, _key(flags_state, FLAGS_FILE))
    compute_started = meter.now()
    node_of = {cid: i for i, cid in enumerate(x.content_ids)}
    rejected = np.zeros(len(x.content_ids), dtype=bool)
    for cid, action in zip(
        flags.column("content_id").to_pylist(), flags.column("action").to_pylist(), strict=True
    ):
        if action == "reject":
            if cid not in node_of:
                raise FlagsInputError(f"a flag names {cid}, which has no features row; run S5 flags again")
            rejected[node_of[cid]] = True
    result = elect(settings, x, rejected)
    counts = {
        "clusters": result.clusters,
        "occurrences": result.occurrences,
        "rejected_representatives": result.rejected_representatives,
    }
    report = {"counts": counts, "representative_order": list(settings.representative_order)}
    meter.add("compute_s", meter.now() - compute_started)
    safe_point(SAFE_POINT)  # immediately before the writer opens (J5)
    with meter.span("write_s"), store.shard_writer(REP_STAGE, shard, stage_hash, digest) as w:
        w.write_parquet(REP_FILE, result.table)
        w.write_bytes(REP_REPORT_FILE, _json(report))
    note = _record(store, REP_STAGE, w.result, meter, started, result.occurrences)
    return PhaseResult("dedup_rep", "done", lines=note, counts=counts)


def run_s5(store: Storage, settings: FlagsSettings, *, provider: InputProvider | None = None) -> S5Summary:
    """S5 `flags`, then the representative stage on its result."""
    src = provider or StorageFlagInputs(store, settings)
    safe_point(SAFE_POINT)  # before the first phase
    flags = run_flags(store, settings, provider=src)
    safe_point(SAFE_POINT)  # between the phases: `flags` is committed, a rerun resumes it
    return S5Summary([flags, run_dedup_rep(store, settings, provider=src)])


SAFE_POINT = "S5 flags"  # protocol-bound: the stage named by a cooperative stop
