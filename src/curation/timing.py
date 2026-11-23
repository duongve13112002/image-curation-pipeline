"""Stage timing evidence (T-030 Part 1, decision 296): where the wall time of a shard goes, so every later speed-up is
measured against the serial path instead of claimed.

Three pieces, all evidence only:
- `Meter`: thread-safe sums of named durations inside one shard. A shard's numbers travel in memory with its result
  (no per-shard timing I/O, so no timing write sits on a dispatch path, fix round 3); once, at the end of a pass, in
  the pass's own `finally` and before its store closes, the pass calls `record_pass`, which writes one Parquet file
  `timings/<run_id>/<stage>/<pass attempt>.parquet` under the data root. No committed shard file carries timing, no
  stage reads a timing file, and none enters a stage hash or an input digest, so timing can never change a result or
  a committed byte. A crash before that write loses the pass's timing: `collect` reports its committed shards as
  missing, never as an error.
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
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import IO, Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from curation.cancel import SWEEP_POLL_S, external_argv
from curation.profile.enums import SCHEDULE_EAGER, SCHEDULE_LAZY
from curation.sampler_limits import MS_PER_S, SAMPLE_MS_MAX, SAMPLE_S_MAX
from curation.storage import Storage
from curation.teardown import (
    Body,
    ProcessEnd,
    Unsettled,
    child_start,
    describe,
    first_terminal,
    raise_hidden,
    rank,
)

TIMING_LAYOUT = "stage_timing.v3"  # protocol-bound: Parquet schema metadata `layout` of a pass timing file
TIMINGS_PREFIX = "timings"  # protocol-bound: data_root/timings/<run_id>/... (evidence, read by no stage)
TIMINGS_FILE = "timings.parquet"  # protocol-bound
UTIL_PREFIX = "gpu_util-"  # protocol-bound: one sampler file per GPU pass invocation
UTIL_FIELDS = "index,utilization.gpu,memory.used"  # protocol-bound: nvidia-smi --query-gpu field names
SAMPLER_STOP_S = 5.0  # safety-bound: wait for the sampler to exit after terminate, then kill
# safety-bound: `stop` calls by the pass's final reap before a still-running sampler is a lifecycle defect
SAMPLER_STOP_TRIES = 2
# protocol-bound: the stages that record timing, in report order
STAGES: tuple[str, ...] = ("decode", "gpu_pass", "concept_scores", "flags", "dedup_rep")
# protocol-bound: the stage of the late pass of `gpu_pass.schedule.mode: lazy` (`gpu_pass.plan.LATE_STAGE`, which
# imports this module's users; a test pins the two equal)
LATE_STAGE = "gpu_pass_late"
PASS_STAGES = ("gpu_pass", LATE_STAGE)  # protocol-bound: the stages whose shards carry model rows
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


def parse_sample(line: str) -> tuple[int, float | None, float | None] | None:
    """One output line of the sampler query (`UTIL_FIELDS`): the device index, then utilization and memory used.
    nvidia-smi answers a field it could not read with a bracketed message in the field's place while the other
    fields of the line stay numeric (measured: docs/note/N207), so a value that is not a number is None and the
    line is still a sample of the other value. None: the line carries no sample (another field count, no device
    index, or no numeric value). Structure only: the message text is never matched."""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != len(UTIL_FIELDS.split(",")):
        return None
    try:
        index = int(parts[0])
    except ValueError:
        return None
    values: list[float | None] = []
    for part in parts[1:]:
        try:
            values.append(float(part))
        except ValueError:
            values.append(None)
    if all(value is None for value in values):
        return None
    return index, values[0], values[1]


# What no stop of a sampler could settle. One record per sampler start owns the child, the reader thread and the
# pipe until all three are done (review 1, R3): a child not seen to exit, a reader still reading, a pipe not closed.
# Owned by the process, like the unsettled VRAM probes (`gpu_pass.devices`), so the record outlives the failed pass
# and its sampler object (R9-1) and the next sampler start tries it again
_CLOSES = Unsettled()


def unsettled() -> list[ProcessEnd]:
    """The samplers not settled (a child not seen to exit, a reader thread still reading, a pipe close not
    confirmed): owned until their record reads settled; the next sampler start tries each of them again."""
    return _CLOSES.snapshot()


@dataclass
class UtilizationSampler:
    """`nvidia-smi` in loop mode for the GPUs of one pass. `start` and `stop` belong to the pass that owns it; `stop` is
    idempotent and ends the process by handle only: terminate, then kill after `SAMPLER_STOP_S`; an interrupt during
    the graceful wait kills and reaps before it propagates. Process, reader thread and pipe stay owned until the
    child has exited **and** the reader has ended (a timed join can return with the reader still reading); only then
    is the pipe closed and the handle released, so a `stop` that could not finish, or was interrupted, can be
    called again."""

    exe: str
    interval_s: float
    devices: Sequence[int]
    popen: Popen = _popen
    clock: Callable[[], float] = time.time
    # (time, device, utilization, memory used); a value nvidia-smi did not report on a kept line is None
    rows: list[tuple[float, int, float | None, float | None]] = field(default_factory=list)
    bad_lines: int = 0  # lines with no sample: skipped
    unavailable: int = 0  # values not reported on a line that was kept (None in `rows`, null in the table)
    pid: int | None = None
    early_exit: int | None = None  # the return code when the child had exited before `stop` (never expected)
    reader_error: str = ""  # why the reader stopped before the end of the stream
    _reader_seen: bool = False  # the reader's recorded error was read (once per start)
    # the one settlement record of a start: the child, the reader thread and the pipe (`ProcessEnd` with `reader`)
    _end: ProcessEnd | None = None
    _proc: SamplerProcess | None = None
    _reader: Body | None = None  # the reader thread's completion record
    # terminate was sent: an exit seen afterwards is this code's doing, not an early one
    _signalled: bool = False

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
        # a child or a pipe close an earlier sampler could not settle: one more bounded attempt before a new child
        # exists (no wait for an exit code, one poll interval for a pipe close)
        _CLOSES.retry(0.0, SWEEP_POLL_S, "ending the GPU utilization sampler")
        self._end = self._reader = None
        # a registered child (`curation.cancel`): announced before its start, adopted when the start returns, so the
        # forced exit of a third Ctrl-C kills it by handle. An external executable has no parent watch: where a hard
        # exit could leave it behind, `external_argv` gives it one or refuses the launch before a child exists.
        with child_start("GPU utilization sampler", argv[0]) as slot:
            self._proc = self.popen(external_argv(argv))
            slot.adopt(self._proc)
        self._reader_seen = False
        self.pid = getattr(self._proc, "pid", None)
        # the reader owns its stream: `stop` may clear the handle before a slow reader thread first runs
        self._reader = Body("gpu-util-sampler", partial(self._read, self._proc.stdout))
        self._record(self._proc)  # before the reader runs: no reader of this start is outside the record
        self._reader.start()

    def _record(self, proc: SamplerProcess) -> ProcessEnd:
        """The settlement record of this start, made once: child, reader thread and pipe under one owner."""
        if self._end is None:
            self._end = ProcessEnd(proc, (proc.stdout,), reader=self._reader)
        return self._end

    @property
    def owned(self) -> bool:
        """True while cleanup is not complete: the child was not seen to exit, its reader still runs, or the pipe
        was not closed (a `stop` that could not finish or was interrupted). The pipe is answered from the close's
        completion record, read now: a close that ended after the last bounded wait is closed, and the handle
        kept for it is released here (R9-2)."""
        end = self._end
        if end is not None and end.settled:
            self._proc = self._end = None
        return self._proc is not None

    @property
    def child_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def reader_alive(self) -> bool:
        return self._reader is not None and not self._reader.settled  # the record, never `is_alive()`

    def _read(self, stream: IO[str] | None) -> None:
        if stream is None:
            self.reader_error = "the sampler process has no stdout"
            return
        try:
            for line in stream:
                sample = parse_sample(line)
                if sample is None:
                    self.bad_lines += 1  # a header, a torn line, no device or no value: never guessed
                    continue
                self.unavailable += sum(value is None for value in sample[1:])
                self.rows.append((self.clock(), *sample))
        except (OSError, ValueError) as exc:  # ValueError: the stream was closed under the reader
            # a terminal exception the stream error replaced goes to the owner, never a note
            raise_hidden(exc)
            self.reader_error = f"{type(exc).__name__}: {exc}"

    def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        outer = sys.exception()  # in flight before the stop (a pass's primary error): never mistaken for ours
        # every error of this stop in the order raised: the graceful part, the kill and reap, the terminal exception
        # the reader's record holds, the pipe close. They are ranked once (`rank`): the first genuine terminal is
        # raised and no later step can replace it (R7-4, R8-4)
        errors: list[BaseException] = []
        try:
            code = proc.poll()
            if code is not None:
                if not self._signalled:
                    self.early_exit = code
            else:
                self._signalled = True
                proc.terminate()
                try:
                    proc.wait(SAMPLER_STOP_S)
                except subprocess.TimeoutExpired:
                    errors.extend(self._kill(proc))
                    if self._record(proc).code is None:
                        # not reaped: one more bounded kill and reap inside the same stop
                        errors.extend(self._kill(proc))
        except BaseException as exc:  # noqa: BLE001 - ranked below, after the child is killed and reaped
            # an interrupt or error in the graceful part: kill and reap all the same; a child that outlives this
            # keeps its handle (below), so a later `stop` can end it
            errors.append(exc)
            errors.extend(self._kill(proc))
        self._finish(proc, SAMPLER_STOP_S, errors, outer)

    def _kill(self, proc: SamplerProcess) -> list[BaseException]:
        """One bounded kill and reap of the child through the start's one settlement record, held by the
        process-scope owner (`_CLOSES`) from before the attempt until child, reader and pipe are all done: a child
        that survives every stop of its pass stays listed after the pass and its sampler object are gone,
        `unsettled` names it, and the next sampler start tries again to end it, like an unsettled VRAM probe
        (N-3). When that later kill takes, the same record still owns the reader and the pipe (review 1, R3): it
        waits for the reader's end and only then closes the stream. Neither is waited for here: `_release` gives
        the reader and the close their bound."""
        return _CLOSES.attempt(self._record(proc), SAMPLER_STOP_S, 0.0)

    def release(self) -> None:
        """Finish the cleanup of a child that has exited without waiting for its reader: after the bounded stops,
        so a reader join that was interrupted does not leave a finished sampler owned. A live child or reader, or
        a pipe that is not closed, stays owned."""
        proc = self._proc
        if proc is not None:
            self._finish(proc, 0.0, [], sys.exception())

    def _finish(
        self, proc: SamplerProcess, wait_s: float, errors: list[BaseException], outer: BaseException | None
    ) -> None:
        """The last part of `stop` and of `release`: when the child has exited, the reader's record and the pipe
        (`_release`); then the one exception of the call (`rank` over `errors`, in the order raised)."""
        try:
            code = proc.poll()
            if code is not None:  # exited: drain the stream, then release
                self._release(proc, code, wait_s, errors)
        except BaseException as exc:  # noqa: BLE001 - ranked with the errors before it; the sampler stays owned
            errors.append(exc)
        if errors:
            raise rank(errors, what="cleaning up the sampler failed", outer=outer)

    def _release(self, proc: SamplerProcess, code: int, wait_s: float, errors: list[BaseException]) -> None:
        """The child exited: wait `wait_s` for the reader; once it has ended, read its record, then close the pipe
        and release the handle. Appended to `errors` (the caller's list, so nothing read here can be lost on the
        way back), for `rank`, in time order: the terminal exception the reader's record is or hides, behind any
        wrapper (`Body.terminal`), then the errors of the pipe close.

        The record is read once, as an exception object, as soon as the reader is settled and whatever the close
        does next: a close that keeps failing never withholds a known terminal (R8-4); only an error that hides
        none becomes the text `reader_error` (R7-4). The pipe is closed through the start's settlement record
        (`ProcessEnd`: on a thread of its own, bounded, one owner, kept across calls); the handle is released
        last and only when that record is settled, so a failed or unfinished close leaves the sampler owned and
        this can run again.

        The record is in the process-scope owner from here on, also while the reader still reads (review 1, R3):
        a reader or a pipe this sampler's pass cannot settle outlives both (R9-1), and the next sampler start
        attempts it again."""
        end = self._record(proc)
        if end.code is None:
            end.code = code  # the exit was seen here, after the kill's own bound or without a kill
        reader = self._reader
        if reader is not None and not reader.settled:
            reader.ended.wait(wait_s)  # the reader's completion record: nothing is taken from a join
        if reader is not None and reader.settled and reader.error is not None and not self._reader_seen:
            self._reader_seen = True
            if reader.terminal is not None:
                errors.append(reader.terminal)
            else:
                self.reader_error = self.reader_error or describe(reader.error)
        # still reading: no pipe close under it (it could block); the record is listed and the owner reports it
        close_s = max(wait_s, SWEEP_POLL_S) if reader is None or reader.settled else 0.0
        errors.extend(_CLOSES.attempt(end, 0.0, close_s))
        if end.settled:
            self._proc = self._end = None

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


def write_table(store: Storage, key: str, table: pa.Table) -> None:
    """Write one evidence file atomically. A failure aborts the writer; a cleanup that fails too never replaces the
    failure it cleans up after (D2): an interrupt stays the exception that propagates, also when the backend's own
    commit cleanup raised over it, and the cleanup error is a note on it. Before the commit publishes, a failure
    leaves no file (the timing is missing); `AtomicWriter.abort` does nothing once a commit began, so a file whose
    commit had completed stays and is read as evidence."""
    sink = io.BytesIO()
    pq.write_table(table, sink)
    # already being handled by the caller (a pass's primary error): never mistaken for ours
    outer = sys.exception()
    writer = store.open_writer(key)
    try:
        writer.write(sink.getvalue())
        writer.commit()
        return
    except BaseException as exc:
        late: BaseException | None = None
        try:
            writer.abort()
        except BaseException as cleanup:  # noqa: BLE001 - ranked below: never allowed to replace an older terminal
            late = cleanup
        # the first terminal of the write, the commit and the abort (direct or hidden) is the one raised (R6-6)
        raised = first_terminal(exc, late, what=f"the abort of {key} failed", outer=outer)
    raise raised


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


def pass_timing_key(run_id: str, stage: str) -> str:
    """One file per (run, stage, pass attempt): a fresh attempt id, so two passes of one run never collide."""
    return f"{TIMINGS_PREFIX}/{run_id}/{stage}/{uuid.uuid4().hex}.parquet"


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


TimingEntry = tuple[str, str | None, Mapping[str, Any] | None]  # (shard id, attempt id, timing doc)


def record_pass(
    store: Storage, stage: str, entries: Iterable[TimingEntry], run_id: str | None = None
) -> tuple[str, str]:
    """Write the timing of every shard a pass committed as one file; returns (key, "") or ("", note), and ("", "")
    when no entry has timing (a skipped shard, a non-scoring task). Call it once, at the end of the pass, in its
    `finally` and before the store closes: never per shard, so no timing I/O delays a dispatch, a deadline check or a
    commit. No `Exception` gets out (a local `OSError`, a `StorageError`, an object-store SDK or transport error, an
    Arrow error): the shards stay committed and the summary reports their timing as missing. `KeyboardInterrupt` and
    `SystemExit` propagate, also when the writer's cleanup failed over them (`write_table`). Synchronous on the
    caller's thread; starts no thread; its duration has no end-to-end bound (an object store's timeouts are per
    request, an `fsync` can block), so the caller runs it last, after every required teardown step. `run_id` is the
    run the shards were committed under (S2 and S3: the pass's; the parent's store may carry another); default the
    store's."""
    rows = [(shard, attempt, doc) for shard, attempt, doc in entries if attempt and doc is not None]
    if not rows:
        return "", ""
    run = run_id if run_id is not None else store.run_id
    if run is None:
        return "", f"timing not recorded for {len(rows)} shard(s): the store was opened without a run id"
    key = pass_timing_key(run, stage)
    outer = sys.exception()  # already being handled by the caller (a pass's primary error): never ours
    try:
        table = pa.concat_tables([timing_table(stage, shard, attempt, doc) for shard, attempt, doc in rows])
        write_table(store, key, table)
    except Exception as exc:  # noqa: BLE001 - evidence only: reported, never allowed to fail a committed shard
        raise_hidden(exc, outer)  # a terminal exception an ordinary error replaced is never a note (H4)
        return "", f"timing not recorded for {len(rows)} shard(s): {exc!r}"
    return key, ""


def _states(store: Storage, stage: str) -> Iterator[str]:
    for page in store.list_pages(f"registry/state/{stage}", shallow=True):
        for entry in page.items:
            name = entry.key.rpartition("/")[2]
            if name.endswith(".json"):
                yield name[: -len(".json")]


Unreadable = list[tuple[str, str]]  # (key of a timing file that could not be used, why)


@dataclass(frozen=True)
class Schedule:
    """The schedule of the command's validated profile (`gpu_pass.schedule.mode`) and whether the stored early S2
    shards were made under it (`gpu_pass.reader.schedule_verified`). The report takes its stage set and its lines from
    this, never from which rows exist (T-030 Part 3, N3 and N5: a resumed pass has no row for the new run id)."""

    mode: str
    verified: bool
    why: str = ""  # why the stored shards are not this profile's (empty when verified)


def stages_of(mode: str) -> tuple[str, ...]:
    """The timed stages of a schedule mode, in report order: the late pass follows the early one under `lazy`; under
    `eager` it is not a stage, so `gpu_pass_late` states an earlier lazy run left on the root are ignored."""
    if mode == SCHEDULE_EAGER:
        return STAGES
    if mode == SCHEDULE_LAZY:
        at = STAGES.index(PASS_STAGES[0]) + 1
        return (*STAGES[:at], LATE_STAGE, *STAGES[at:])
    raise ValueError(f"unknown schedule mode {mode!r}")


def _current(store: Storage, stages: Sequence[str] = STAGES) -> dict[tuple[str, str], str]:
    """(stage, shard) -> the attempt id of its committed state, for every timed stage. The registry is the truth:
    a state that cannot be read fails the summary."""
    current: dict[tuple[str, str], str] = {}
    for stage in stages:
        for shard in sorted(_states(store, stage)):
            state = store.read_state(stage, shard)
            if state is not None:
                current[(stage, shard)] = state.attempt_id
    return current


def _timing_rows(
    store: Storage, current: Mapping[tuple[str, str], str], stages: Sequence[str] = STAGES
) -> tuple[dict[tuple[str, str, str], tuple[str, pa.Table]], Unreadable]:
    """(stage, shard, attempt) -> (run id, its rows) over the timing files `timings/<run>/<stage>/*.parquet` (one per
    pass), and the files that could not be used. Each file is read, parsed and cast on its own: one bad file is
    reported by key and never stops the others (F3). Never opened: a key of another shape or stage, and an old
    per-shard file `<shard>-<attempt>.parquet` whose attempt is not the shard's current one (a pass file's name, a
    `uuid4().hex`, holds no `-`): historical evidence the summary has no use for."""
    found: dict[tuple[str, str, str], tuple[str, pa.Table]] = {}
    unreadable: Unreadable = []
    for page in store.list_pages(TIMINGS_PREFIX):
        for entry in page.items:
            parts = entry.key.split("/")
            if len(parts) != 4 or not parts[3].endswith(".parquet") or parts[2] not in stages:
                continue  # the run summary and the sampler files sit one level up
            shard, dash, attempt = parts[3][: -len(".parquet")].rpartition("-")
            if dash and current.get((parts[2], shard)) != attempt:
                continue
            try:
                table = pq.read_table(io.BytesIO(store.backend.read(entry.key)))
                table = table.select(SUMMARY_SCHEMA.names).cast(SUMMARY_SCHEMA)
                cols = [table.column(c).to_pylist() for c in ("stage", "shard_id", "attempt_id")]
            except Exception as exc:  # noqa: BLE001 - evidence only: storage, Parquet or schema error, reported by key
                raise_hidden(exc)  # a terminal exception an ordinary error replaced is never a note
                unreadable.append((entry.key, describe(exc)))
                continue
            groups: dict[tuple[str, str, str], list[int]] = {}
            for i, (stage, shard_id, attempt_id) in enumerate(zip(*cols, strict=True)):
                groups.setdefault((stage, shard_id, attempt_id), []).append(i)
            for ident, rows in groups.items():
                found[ident] = (parts[1], table.take(rows))
    return found, unreadable


def read_evidence(store: Storage, run_id: str, stages: Sequence[str] = STAGES) -> tuple[pa.Table, Unreadable]:
    """The rows of every current committed shard whose timing is in a readable file under `timings/<run_id>/`, one
    `missing` row per current committed shard with timing in no readable file of any run (a crash before the pass's
    end-of-pass write, a write that failed or was interrupted before it published, an unreadable file, or a
    pre-T-030 shard), and the unreadable files. `stages`: the timed stages (`stages_of(mode)`)."""
    table, unreadable, _ = _evidence(store, run_id, stages)
    return table, unreadable


def _evidence(
    store: Storage, run_id: str, stages: Sequence[str]
) -> tuple[pa.Table, Unreadable, dict[str, int]]:
    """`read_evidence`, plus per stage the current committed shards timed by ANOTHER run: a pass that resumed them
    wrote no row for this run id, so they are counted from the registry, never inferred from absent rows (N5)."""
    current = _current(store, stages)
    files, unreadable = _timing_rows(store, current, stages)
    parts: list[pa.Table] = []
    elsewhere = dict.fromkeys(stages, 0)
    for (stage, shard), attempt in current.items():
        hit = files.get((stage, shard, attempt))
        if hit is None:
            row = {"stage": stage, "shard_id": shard, "attempt_id": attempt, "timing": STATUS_MISSING}
            parts.append(pa.Table.from_pylist([row], schema=SUMMARY_SCHEMA))
        elif hit[0] == run_id:
            parts.append(hit[1])
        else:
            elsewhere[stage] += 1
    return (pa.concat_tables(parts) if parts else SUMMARY_SCHEMA.empty_table()), unreadable, elsewhere


def collect(store: Storage, run_id: str) -> pa.Table:
    """The table of `read_evidence`."""
    return read_evidence(store, run_id)[0]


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


# protocol-bound: the bound of a root that was not made under the profile
NOT_VERIFIED = "n/a (schedule mode not verified)"
LAZY_RUN = "n/a (lazy run)"  # protocol-bound: a lazy run has no lazy bound, it is the lazy run


def report_lines(
    table: pa.Table,
    share: float | None,
    unreadable: Sequence[tuple[str, str]] = (),
    *,
    schedule: Schedule,
    resumed: Mapping[str, int] | None = None,
) -> list[str]:
    """The schedule line first (the profile's mode; `verified` when the stored early shards were made under it). Then
    images/s per stage (items over summed shard wall: per worker, not end to end), the S2 decode-bound share and the
    model lines. Eager: per S2 model, the lazy bound = non-representative share x the model's share of S2 wall (no
    bound when the mode is not verified). Lazy: each pass on its own (`gpu_pass`, `gpu_pass_late`), each model's
    share over the wall of ITS pass, no bound, and per pass the count of current committed shards timed by an earlier
    run (`resumed`, from the registry). The timing files that could not be used and the committed shards with no
    timing follow the schedule line."""
    stages = stages_of(schedule.mode)
    lazy = schedule.mode == SCHEDULE_LAZY
    why = schedule.why or "the early S2 shards were not checked"
    state = "verified" if schedule.verified else f"not verified: {why}"
    lines = [f"schedule mode: {schedule.mode} (profile), {state}"]
    data = [r for r in table.to_pylist() if r["stage"] in stages]  # a stage of the other mode is not reported
    lines += [f"warning: timing file unreadable, skipped: {key}: {why}" for key, why in unreadable]
    missing = [f"{r['stage']}/{r['shard_id']}" for r in data if r["timing"] == STATUS_MISSING]
    if missing:
        lines.append(f"timing missing for {len(missing)} committed shard(s): {', '.join(missing)}")
    recorded = [r for r in data if r["timing"] == STATUS_RECORDED]
    walls = dict.fromkeys(PASS_STAGES, 0.0)
    for stage in stages:
        shard_rows = [r for r in recorded if r["stage"] == stage and r["model_id"] is None]
        if shard_rows:
            wall = _sum([r["wall_s"] for r in shard_rows])
            items = int(_sum([r["items"] for r in shard_rows]))
            rate = f"{items / wall:.1f}" if wall > 0 else "n/a"
            lines.append(
                f"{stage}: {len(shard_rows)} shard(s), {items} item(s), {wall:.1f} s, {rate} items/s per worker"
            )
            if stage in walls:
                walls[stage] = wall
            if stage == PASS_STAGES[0]:
                wait = _sum([r["decode_wait_s"] for r in shard_rows])
                if wall > 0:
                    lines.append(f"gpu_pass decode-bound share (decode_wait_s / wall_s): {wait / wall:.3f}")
            if stage == LATE_STAGE:
                models = [r for r in recorded if r["stage"] == stage and r["model_id"] is not None]
                load = _sum([r["load_s"] for r in models])
                read = _sum([r["read_s"] for r in shard_rows])
                decode = _sum([r["decode_s"] for r in shard_rows])
                lines.append(f"{stage} phases: load {load:.1f} s, read {read:.1f} s, decode {decode:.1f} s")
        if lazy and stage in walls:
            count = 0 if resumed is None else resumed.get(stage, 0)
            lines.append(f"{stage}: resumed from an earlier run: {count}")
    if lazy:
        bound = LAZY_RUN if schedule.verified else NOT_VERIFIED
        for stage in PASS_STAGES:
            rows = [r for r in recorded if r["stage"] == stage and r["model_id"] is not None]
            for model_id in sorted({r["model_id"] for r in rows}):
                fwd = _sum([r["forward_s"] for r in rows if r["model_id"] == model_id])
                load = _sum([r["load_s"] for r in rows if r["model_id"] == model_id])
                part_text = f"{fwd / walls[stage]:.3f}" if walls[stage] > 0 else "n/a"
                lines.append(
                    f"model {model_id} ({stage}): forward {fwd:.1f} s ({part_text} of {stage} wall), "
                    f"load {load:.1f} s, lazy bound {bound}"
                )
    else:
        s2_wall = walls[PASS_STAGES[0]]
        for model_id in sorted({r["model_id"] for r in recorded if r["model_id"] is not None}):
            fwd = _sum([r["forward_s"] for r in recorded if r["model_id"] == model_id])
            load = _sum([r["load_s"] for r in recorded if r["model_id"] == model_id])
            part = fwd / s2_wall if s2_wall > 0 else None
            bound = "n/a (no dedup_rep)" if share is None or part is None else f"{share * part:.3f}"
            if not schedule.verified:
                bound = NOT_VERIFIED
            part_text = "n/a" if part is None else f"{part:.3f}"
            lines.append(
                f"model {model_id}: forward {fwd:.1f} s ({part_text} of S2 wall), load {load:.1f} s, lazy bound {bound}"
            )
    if share is not None:
        lines.append(f"non-representative content share: {share:.3f}")
    return lines


def summarize(store: Storage, run_id: str, schedule: Schedule) -> tuple[str, list[str]]:
    """Write `timings/<run_id>/timings.parquet` and return its key and the printed lines. `schedule` comes from the
    validated profile of the command (the stage set and the lines follow it). An unreadable timing file or
    `dedup_rep` table is a line, never the end of the summary (F3); the registry and the summary's own write are not
    evidence: their failure fails the command."""
    table, unreadable, resumed = _evidence(store, run_id, stages_of(schedule.mode))
    key = f"{TIMINGS_PREFIX}/{run_id}/{TIMINGS_FILE}"
    write_table(store, key, table)
    try:
        share = non_rep_share(store)
    except Exception as exc:  # noqa: BLE001 - evidence only: storage, Parquet or schema error, reported
        raise_hidden(exc)  # a terminal exception an ordinary error replaced is never a note
        lines = report_lines(table, None, unreadable, schedule=schedule, resumed=resumed)
        return key, [*lines, f"non-representative share not read: {exc!r}"]
    return key, report_lines(table, share, unreadable, schedule=schedule, resumed=resumed)
