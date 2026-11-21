"""Stage timing evidence (T-030 Part 1, decision 296): where the wall time of a shard goes, so every later speed-up is
measured against the serial path instead of claimed.

Three pieces, all evidence only:
- `Meter`: thread-safe sums of named durations inside one shard. After a shard commits, its stage calls `record`,
  which writes one small Parquet file `timings/<run_id>/<stage>/<shard_id>-<attempt_id>.parquet` under the data root
  (PM ruling 2026-11-22). No committed shard file carries timing, no stage reads a timing file, and none enters a
  stage hash or an input digest, so timing can never change a result or a committed byte. A crash between the commit
  and `record` leaves the shard committed and its timing absent: `collect` reports it as missing, never as an error.
- `UtilizationSampler`: one `nvidia-smi --query-gpu ... -lms` subprocess owned by the GPU pass parent while
  `gpu_pass.profiling.sample_s` is set (null: never started); stopped by handle on every outcome.
- `summarize`: the read-only `python -m curation timings` summary: one Parquet table of every current committed shard
  the run wrote (plus the committed shards with a timing file in no run), images/s, the decode-bound share and the
  lazy-scoring bound of T-030 F7.
"""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import IO, Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from curation.sampler_limits import MS_PER_S, SAMPLE_MS_MAX, SAMPLE_S_MAX
from curation.storage import Storage, StorageError

TIMING_LAYOUT = "stage_timing.v2"  # protocol-bound: Parquet schema metadata `layout` of a timing file
TIMINGS_PREFIX = "timings"  # protocol-bound: data_root/timings/<run_id>/... (evidence, read by no stage)
TIMINGS_FILE = "timings.parquet"  # protocol-bound
UTIL_PREFIX = "gpu_util-"  # protocol-bound: one sampler file per GPU pass invocation
UTIL_FIELDS = "index,utilization.gpu,memory.used"  # protocol-bound: nvidia-smi --query-gpu field names
SAMPLER_STOP_S = 5.0  # safety-bound: wait for the sampler to exit after terminate, then kill
# protocol-bound: the stages that record timing, in report order
STAGES: tuple[str, ...] = ("decode", "gpu_pass", "concept_scores", "flags", "dedup_rep")
PHASES = ("read_s", "read_wait_s", "decode_s", "decode_wait_s", "compute_s", "write_s")  # protocol-bound
MODEL_FIELDS = ("load_s", "forward_s", "batches", "items", "peak_vram_mb")  # protocol-bound
STATUS_RECORDED = "recorded"  # protocol-bound: summary `timing` column
STATUS_MISSING = "missing"  # protocol-bound: a current committed shard with a timing file in no run


class Meter:
    """Sums of named durations in seconds, safe to add from several threads."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._sums: dict[str, float] = {}

    def now(self) -> float:
        return self._clock()

    def add(self, name: str, seconds: float) -> None:
        with self._lock:
            self._sums[name] = self._sums.get(name, 0.0) + seconds

    @contextmanager
    def span(self, name: str) -> Iterator[None]:
        start = self._clock()
        try:
            yield
        finally:
            self.add(name, self._clock() - start)

    def get(self, name: str) -> float:
        with self._lock:
            return self._sums.get(name, 0.0)


def timing_doc(
    wall_s: float,
    items: int,
    phases: Mapping[str, float | None],
    models: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """The timing of one shard. A phase a stage does not have is absent; `None` = not measured there."""
    unknown = set(phases) - set(PHASES)
    if unknown:
        raise ValueError(f"unknown timing phases {sorted(unknown)}")
    doc: dict[str, Any] = {"wall_s": wall_s, "items": items, **phases}
    if models is not None:
        doc["models"] = {k: dict(v) for k, v in models.items()}
    return doc


def meta_bytes(doc: Mapping[str, Any]) -> bytes:
    """The canonical bytes of a JSON meta file (sorted keys, no spaces)."""
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ---- GPU utilization sampler ----------------------------------------------------------------------------------------
class SamplerProcess(Protocol):
    stdout: IO[str] | None

    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def wait(self, timeout: float | None = None) -> int: ...


Popen = Callable[[list[str]], SamplerProcess]


def _popen(argv: list[str]) -> SamplerProcess:
    return subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True
    )


@dataclass
class UtilizationSampler:
    """`nvidia-smi` in loop mode for the GPUs of one pass. `start` and `stop` belong to the pass that owns it; `stop` is
    idempotent and ends the process by handle only: terminate, then kill after `SAMPLER_STOP_S`; an interrupt during
    the graceful wait kills and reaps before it propagates. The handle is kept until the child has exited, so a
    `stop` that could not reap it can be called again."""

    exe: str
    interval_s: float
    devices: Sequence[int]
    popen: Popen = _popen
    clock: Callable[[], float] = time.time
    rows: list[tuple[float, int, float, float]] = field(default_factory=list)
    bad_lines: int = 0
    pid: int | None = None
    early_exit: int | None = None  # the return code when the child had exited before `stop` (never expected)
    reader_error: str = ""  # why the reader stopped before the end of the stream
    _proc: SamplerProcess | None = None
    _reader: threading.Thread | None = None

    def argv(self) -> list[str]:
        # refused at load; a hand-built setting fails here, before any process exists. The seconds are checked
        # before rounding (an infinite product cannot round) and the milliseconds after it.
        if not self.interval_s <= SAMPLE_S_MAX:
            raise ValueError(f"sampling interval {self.interval_s:g} s is above {SAMPLE_S_MAX:g} s")
        ms = max(1, round(self.interval_s * MS_PER_S))
        if ms > SAMPLE_MS_MAX:
            raise ValueError(f"sampling interval {self.interval_s:g} s is above {SAMPLE_S_MAX:g} s")
        ids = ",".join(str(d) for d in self.devices)
        return [
            self.exe,
            f"--query-gpu={UTIL_FIELDS}",
            "--format=csv,noheader,nounits",
            f"--id={ids}",
            f"-lms={ms}",
        ]

    def start(self) -> None:
        if self._proc is not None:
            raise RuntimeError("the sampler is already started")
        argv = self.argv()
        self._proc = self.popen(argv)
        self.pid = getattr(self._proc, "pid", None)
        # the reader owns its stream: `stop` may clear the handle before a slow reader thread first runs
        self._reader = threading.Thread(
            target=self._read, args=(self._proc.stdout,), name="gpu-util-sampler", daemon=True
        )
        self._reader.start()

    def _read(self, stream: IO[str] | None) -> None:
        if stream is None:
            self.reader_error = "the sampler process has no stdout"
            return
        try:
            for line in stream:
                parts = [p.strip() for p in line.split(",")]
                try:
                    index, util, mem = int(parts[0]), float(parts[1]), float(parts[2])
                except (IndexError, ValueError):
                    self.bad_lines += 1  # a header, a `[N/A]` or a torn line is counted, never guessed
                    continue
                self.rows.append((self.clock(), index, util, mem))
        except (OSError, ValueError) as exc:  # ValueError: the stream was closed under the reader
            self.reader_error = f"{type(exc).__name__}: {exc}"

    def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            code = proc.poll()
            if code is not None:
                self.early_exit = code
            else:
                proc.terminate()
                try:
                    proc.wait(SAMPLER_STOP_S)
                except subprocess.TimeoutExpired:
                    _kill_and_reap(proc)
        except BaseException:
            # an interrupt or error in the graceful wait: kill and reap, then propagate the original; a child that
            # outlives this keeps its handle (below), so a later `stop` can end it
            try:
                _kill_and_reap(proc)
            except Exception:  # noqa: BLE001, S110 - the original exception is the one that propagates
                pass
            raise
        finally:
            if proc.poll() is not None:  # exited: the handle is released and the stream drained
                self._proc = None
                if self._reader is not None:
                    self._reader.join(SAMPLER_STOP_S)
                if proc.stdout is not None:
                    proc.stdout.close()

    def table(self) -> pa.Table:
        """The samples; the schema metadata names the process (`pid`) and the interval."""
        cols: list[tuple[Any, ...]] = list(zip(*self.rows, strict=True)) if self.rows else [(), (), (), ()]
        return pa.table(
            {
                "time_s": pa.array(cols[0], pa.float64()),
                "device": pa.array(cols[1], pa.int32()),
                "utilization_pct": pa.array(cols[2], pa.float64()),
                "memory_used_mb": pa.array(cols[3], pa.float64()),
            },
            metadata={"pid": str(self.pid), "interval_s": repr(self.interval_s)},
        )


def _kill_and_reap(proc: SamplerProcess) -> None:
    """Kill by handle and wait `SAMPLER_STOP_S` for the exit. A child already gone is not an error."""
    try:
        proc.kill()
    except OSError:
        pass  # it exited between the check and the kill
    proc.wait(SAMPLER_STOP_S)


def write_table(store: Storage, key: str, table: pa.Table) -> None:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    writer = store.open_writer(key)
    try:
        writer.write(sink.getvalue())
        writer.commit()
    except BaseException:
        writer.abort()
        raise


def utilization_key(run_id: str, stage: str) -> str:
    return f"{TIMINGS_PREFIX}/{run_id}/{UTIL_PREFIX}{stage}-{uuid.uuid4().hex}.parquet"


# ---- per-shard timing files and the summary ------------------------------------------------------------------------
SUMMARY_SCHEMA = pa.schema(
    [
        ("stage", pa.string()),
        ("shard_id", pa.string()),
        ("attempt_id", pa.string()),
        ("timing", pa.string()),  # `recorded`, or `missing`: committed, with a timing file in no run
        ("model_id", pa.string()),  # null: the shard row; set: one model of an S2 shard
        ("slots", pa.list_(pa.string())),
        ("wall_s", pa.float64()),
        *[(p, pa.float64()) for p in PHASES],
        ("load_s", pa.float64()),
        ("forward_s", pa.float64()),
        ("batches", pa.int64()),
        ("items", pa.int64()),
        ("peak_vram_mb", pa.float64()),
    ],
    metadata={"layout": TIMING_LAYOUT},
)


def timing_key(run_id: str, stage: str, shard: str, attempt_id: str) -> str:
    return f"{TIMINGS_PREFIX}/{run_id}/{stage}/{shard}-{attempt_id}.parquet"


def timing_table(stage: str, shard: str, attempt_id: str, doc: Mapping[str, Any]) -> pa.Table:
    """The shard row, then one row per model of an S2 shard (sorted by model id)."""
    base = {"stage": stage, "shard_id": shard, "attempt_id": attempt_id, "timing": STATUS_RECORDED}
    rows: list[dict[str, Any]] = [
        {**base, "wall_s": doc.get("wall_s"), "items": doc.get("items"), **{p: doc.get(p) for p in PHASES}}
    ]
    for model_id, m in sorted((doc.get("models") or {}).items()):
        model_row = {k: m.get(k) for k in MODEL_FIELDS}
        rows.append({**base, "model_id": model_id, "slots": list(m.get("slots", [])), **model_row})
    return pa.Table.from_pylist(rows, schema=SUMMARY_SCHEMA)


def record(store: Storage, stage: str, shard: str, attempt_id: str, doc: Mapping[str, Any]) -> str:
    """Write a committed shard's timing file; call it only after the commit. Returns "" or a note. No `Exception` gets
    out (a local `OSError`, a `StorageError`, an object-store SDK or transport error, an Arrow error): the shard stays
    committed and the summary reports its timing as missing. `KeyboardInterrupt` and `SystemExit` propagate."""
    if store.run_id is None:
        return "timing not recorded: the store was opened without a run id"
    key = timing_key(store.run_id, stage, shard, attempt_id)
    try:
        write_table(store, key, timing_table(stage, shard, attempt_id, doc))
    except Exception as exc:  # noqa: BLE001 - evidence only: reported, never allowed to fail a committed shard
        return f"timing not recorded: {exc!r}"
    return ""


def record_within(
    bound_s: float, store: Storage, stage: str, shard: str, attempt_id: str, doc: Mapping[str, Any]
) -> str:
    """`record` on its own daemon thread, waited for at most `bound_s` (the stage's shard timeout: the timing write
    gets the same budget as a shard, counted apart from it). A write still running then goes on in the background
    and the note says so; the caller carries on with its next shard."""
    notes: list[str] = []
    thread = threading.Thread(
        target=lambda: notes.append(record(store, stage, shard, attempt_id, doc)),
        name="timing-record",
        daemon=True,
    )
    thread.start()
    thread.join(bound_s)
    if thread.is_alive():
        return f"timing not recorded within {bound_s:g} s (the shard timeout); the write goes on in the background"
    return notes[0] if notes else "timing not recorded: the writer thread ended without an answer"


def _states(store: Storage, stage: str) -> Iterator[str]:
    for page in store.list_pages(f"registry/state/{stage}", shallow=True):
        for entry in page.items:
            name = entry.key.rpartition("/")[2]
            if name.endswith(".json"):
                yield name[: -len(".json")]


def _timing_files(store: Storage) -> dict[tuple[str, str, str], tuple[str, str]]:
    """(stage, shard, attempt) -> (run id, key) of every per-shard timing file under `timings/`."""
    found: dict[tuple[str, str, str], tuple[str, str]] = {}
    for page in store.list_pages(TIMINGS_PREFIX):
        for entry in page.items:
            parts = entry.key.split("/")
            if len(parts) != 4 or not parts[3].endswith(".parquet"):
                continue  # the run summary and the sampler files sit one level up
            shard, _, attempt = parts[3][: -len(".parquet")].rpartition("-")
            if shard and attempt:
                found[(parts[2], shard, attempt)] = (parts[1], entry.key)
    return found


def collect(store: Storage, run_id: str) -> pa.Table:
    """The rows of every current committed shard whose timing file is in `timings/<run_id>/`, and one `missing` row
    per current committed shard with a timing file in no run (a crash after the commit, or a pre-T-030 shard)."""
    files = _timing_files(store)
    parts: list[pa.Table] = []
    for stage in STAGES:
        for shard in sorted(_states(store, stage)):
            state = store.read_state(stage, shard)
            if state is None:
                continue
            hit = files.get((stage, shard, state.attempt_id))
            if hit is None:
                row = {
                    "stage": stage,
                    "shard_id": shard,
                    "attempt_id": state.attempt_id,
                    "timing": STATUS_MISSING,
                }
                parts.append(pa.Table.from_pylist([row], schema=SUMMARY_SCHEMA))
            elif hit[0] == run_id:
                read = pq.read_table(io.BytesIO(store.backend.read(hit[1])))
                parts.append(read.select(SUMMARY_SCHEMA.names).cast(SUMMARY_SCHEMA))
    return pa.concat_tables(parts) if parts else SUMMARY_SCHEMA.empty_table()


def non_rep_share(store: Storage) -> float | None:
    """Share of distinct contents that are not a representative's content (T-030 F7); None without `dedup_rep`."""
    from curation.flags.tables import REP_FILE, REP_STAGE, rep_shard_id

    state = store.read_state(REP_STAGE, rep_shard_id())
    if state is None:
        return None
    key = next((f.key for f in state.files if f.key.rpartition("/")[2] == REP_FILE), None)
    if key is None:
        return None
    table = store.read_table(state, key)
    cids, is_rep = table["content_id"].to_pylist(), table["is_rep"].to_pylist()
    contents = {c for c in cids if c is not None}
    if not contents:
        return None
    reps = {c for c, r in zip(cids, is_rep, strict=True) if r and c is not None}
    return 1.0 - len(reps) / len(contents)


def _sum(values: Sequence[Any]) -> float:
    return float(sum(v for v in values if v is not None))


def report_lines(table: pa.Table, share: float | None) -> list[str]:
    """Images/s per stage (items over summed shard wall: per worker, not end to end), the S2 decode-bound share and,
    per S2 model, the lazy bound = non-representative share x the model's share of S2 wall. Committed shards with no
    timing are listed first."""
    data = table.to_pylist()
    lines: list[str] = []
    missing = [f"{r['stage']}/{r['shard_id']}" for r in data if r["timing"] == STATUS_MISSING]
    if missing:
        lines.append(f"timing missing for {len(missing)} committed shard(s): {', '.join(missing)}")
    recorded = [r for r in data if r["timing"] == STATUS_RECORDED]
    s2_wall = 0.0
    for stage in STAGES:
        shard_rows = [r for r in recorded if r["stage"] == stage and r["model_id"] is None]
        if not shard_rows:
            continue
        wall = _sum([r["wall_s"] for r in shard_rows])
        items = int(_sum([r["items"] for r in shard_rows]))
        rate = f"{items / wall:.1f}" if wall > 0 else "n/a"
        lines.append(
            f"{stage}: {len(shard_rows)} shard(s), {items} item(s), {wall:.1f} s, {rate} items/s per worker"
        )
        if stage == "gpu_pass":
            s2_wall = wall
            wait = _sum([r["decode_wait_s"] for r in shard_rows])
            if wall > 0:
                lines.append(f"gpu_pass decode-bound share (decode_wait_s / wall_s): {wait / wall:.3f}")
    for model_id in sorted({r["model_id"] for r in recorded if r["model_id"] is not None}):
        fwd = _sum([r["forward_s"] for r in recorded if r["model_id"] == model_id])
        load = _sum([r["load_s"] for r in recorded if r["model_id"] == model_id])
        part = fwd / s2_wall if s2_wall > 0 else None
        bound = "n/a (no dedup_rep)" if share is None or part is None else f"{share * part:.3f}"
        part_text = "n/a" if part is None else f"{part:.3f}"
        lines.append(
            f"model {model_id}: forward {fwd:.1f} s ({part_text} of S2 wall), load {load:.1f} s, lazy bound {bound}"
        )
    if share is not None:
        lines.append(f"non-representative content share: {share:.3f}")
    return lines


def summarize(store: Storage, run_id: str) -> tuple[str, list[str]]:
    """Write `timings/<run_id>/timings.parquet` and return its key and the printed lines."""
    table = collect(store, run_id)
    key = f"{TIMINGS_PREFIX}/{run_id}/{TIMINGS_FILE}"
    write_table(store, key, table)
    try:
        share = non_rep_share(store)
    except (StorageError, KeyError, OSError) as exc:
        return key, [*report_lines(table, None), f"non-representative share not read: {exc!r}"]
    return key, report_lines(table, share)
