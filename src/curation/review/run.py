"""The agent review runner (T-013c, R-034, decision 72): give every exported batch that has no verdicts to a configured agent CLI,
validate its answer, write `verdicts-<n>.parquet` where `import_verdicts` reads it, and report what could not run.

Agent completion is the existence of `verdicts-<n>.parquet` beside the batch, so a batch with agent verdicts is never sent
again (R-031) and the export and the runner can never disagree. Besides it the runner keeps small immutable records of every
CLI call under `review/<run_id>/dispatch/`: `attempt-<n>-<k>-started.json` (written before the child starts, counts against the
provider's `call_budget` whatever happens next), `attempt-<n>-<k>-child.json` (PID and creation time) and
`attempt-<n>-<k>-done.json` (outcome). A `started` record without a `done` is an interrupted call: it keeps counting, and on the
next run its recorded child is stopped, but only while the process with that PID still has the recorded creation time.

Dispatch is one queue in profile order: a provider takes the lowest unclaimed batch it may judge, up to its `concurrency` calls
at once, while its budget lasts. It never gets a batch whose `exclude_agents` names its `agent` or one of its aliases (R-007).
A call that fails (non-zero exit, timeout, no JSON, a schema or batch mismatch, a refusal of the import's own checks) is retried
up to the provider's `retries`, then by another eligible provider; the runner never writes a verdict for a batch it could not
get an answer for (a `refused` or `unsure` verdict is final for the export). What stays unanswered is reported, never dropped:
`not_run` (no eligible provider, budget spent) and `failed` (every eligible provider tried and failed). The second judge of the
cross-family check has no storage in the contract yet: such batches are listed under `cross_family_check_pending`.

One runner per run at a time (the shard has one writer, decision 92); two at once would double-send."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import pyarrow as pa

from curation import cancel as stops
from curation import teardown
from curation.agent_family import barred as family_barred
from curation.agent_family import family_key
from curation.decision.inputs import DecisionInputs
from curation.decision.settings import DecisionSettings
from curation.decision.tags import TagBook
from curation.profile.families import warn_unmapped
from curation.review_paths import DISPATCH, VERDICT_STEM
from curation.storage import Storage
from curation.storage.keys import local_path

from .agent_settings import PLACEHOLDERS, AgentSettings, ProviderSettings
from .answer import AnswerError, check_stderr, checked_table, judge_rows, pick, validator_for
from .audit import REP_SUFFIX, is_audit_batch
from .export import (
    BATCH_FILE,
    VERDICT_FILE,
    _put,
    _put_table,
    numbered,
    read_parquet,
    reserved_crosscheck_numbers,
    review_prefix,
)
from .process import CANCELLED, EXIT, ORPHANS, STILL_RUNNING, ChildResult, run_child, stop_recorded

RECORD = re.compile(
    r"attempt-([0-9]+)-([0-9]+)-(started|child|done)\.json"
)  # protocol-bound: the record file names
RECORD_VERSION = (
    2  # protocol-bound: version of the `started` record (2 adds `scratch` and `scratch_token`; absent = 1)
)
SCRATCH_MARKER = (
    ".scratch-owner.json"  # protocol-bound: the file an attempt writes first in the folder it created
)
SCRATCH_TOKEN_BYTES = (
    8  # protocol-bound: random bytes in a scratch folder name (a uniqueness token, not a deployment choice)
)
SCHEMAS = ("contracts", "schemas")  # artifact-bound: where the repository keeps its JSON Schemas
PROMPTS = "prompts"  # artifact-bound: where the repository keeps its runtime prompts
_TOKEN = re.compile(
    r"\{(" + "|".join(re.escape(name) for name in PLACEHOLDERS) + r")\}"
)  # protocol-bound: the placeholder syntax of a command template (the names are `PLACEHOLDERS`)
# protocol-bound: `done.outcome` besides a child outcome or an answer code
ANSWERED, INTERRUPTED = "answered", "interrupted"
NOT_A_FAILURE = (ANSWERED, INTERRUPTED, CANCELLED)  # outcomes that never count as a failed try of a batch
UNSTOPPED = (
    "unstopped"  # protocol-bound: what an attempt reports when its child tree could not be shown to be gone
)
TEARDOWN_FAILED = "teardown_failed"  # `RunReport.failed` code of a batch whose last call could not be stopped
NO_ELIGIBLE_PROVIDER = "no_eligible_provider"
PROVIDER_STOPPED = (
    "provider_stopped"  # `not_run`: the providers left for the batch were stopped by a failed teardown
)
BUDGET_SPENT = "budget_spent"
OUTPUT_TRUNCATED = (
    "output_truncated"  # `done.outcome`: the CLI wrote more than `max_capture_bytes` to standard output
)
UNSAFE_ARGUMENT = "unsafe_argument"  # `done.outcome`: a value for a `.cmd`/`.bat` command line holds a cmd.exe metacharacter
SHEET_CHANGED = (
    "sheet_changed"  # `done.outcome`: the stored contact sheet differs from the hash recorded at export
)
SHELL_SCRIPTS = (
    ".cmd",
    ".bat",
)  # protocol-bound: what Windows runs through `cmd.exe` (its quoting is not Python's)
CMD_METACHARACTERS = '"&|<>^%!\r\n\0'  # protocol-bound: characters `cmd.exe` interprets inside a command line
DATA_PLACEHOLDER = (
    "prompt"  # the placeholder whose value is dataset text (keywords and descriptions, any language)
)
FAILED_AFTER_RETRIES = "failed_after_retries"
CANCELLED_RUN = "cancelled"
CROSS_FAMILY_CHECK_PENDING = "cross_family_check_pending"


class ReviewRunError(Exception):
    """The runner cannot go on and says why (a damaged record, a missing executable, a child that will not stop)."""


class UnsafeArgument(ValueError):
    """A value that goes onto the command line of a `.cmd`/`.bat` script holds a character `cmd.exe` would interpret."""


class SheetChanged(ValueError):
    """The stored contact sheet is not the one the batch recorded at export: nothing is shown to a judge."""


@dataclass(slots=True)
class RunReport:
    answered: list[int] = field(default_factory=list)  # batches answered by this run
    already_answered: list[int] = field(default_factory=list)  # had `verdicts-<n>.parquet` before it started
    not_run: dict[str, list[int]] = field(default_factory=dict)  # reason -> batch numbers, never dropped
    failed: dict[int, str] = field(default_factory=dict)  # batch -> code of its last failed attempt
    calls: dict[str, int] = field(default_factory=dict)  # provider -> CLI calls this run started
    spent: dict[str, int] = field(
        default_factory=dict
    )  # provider -> calls on record for the run (all sessions)
    recovered: list[str] = field(
        default_factory=list
    )  # interrupted calls found at the start and what was done to them
    unstopped: list[str] = field(
        default_factory=list
    )  # calls of this run whose child tree could not be shown to be gone: left open, the next run stops them
    warnings: list[str] = field(default_factory=list)
    skipped_providers: list[str] = field(
        default_factory=list
    )  # providers with `call_budget` 0: never called, their executable was not looked for


@dataclass(slots=True)
class _Batch:
    number: int
    table: pa.Table
    barred: frozenset[str]  # `exclude_agents` of the batch rows


@dataclass(slots=True)
class _Attempt:
    number: int
    k: int
    started: dict[str, Any] | None = None
    child: dict[str, Any] | None = None
    done: dict[str, Any] | None = None


def _family_of_model(model_id: str, families: Mapping[str, str]) -> str:
    mapped = families.get(model_id)
    if not isinstance(mapped, str) or not mapped:
        warn_unmapped(model_id, "a judge or barred-family comparison")
        return model_id
    return mapped


def model_family_barred(model: str, excluded: Iterable[str], families: Mapping[str, str]) -> str | None:
    """Return the matched family name when `model`'s family in `families` is excluded, else None (R-007).

    Resolves model IDs (plain or the 3rd field of `vlm:<provider>:<model_id>`) via `families`, keeping decision 235's
    warned fallback (`warn_unmapped`) for unmapped IDs and never inferring a family from prefixes or file names.
    """
    if not model or not excluded:
        return None
    judge_family = _family_of_model(model, families)
    judge_key = family_key(judge_family)
    if not judge_key:
        return None
    for entry in excluded:
        if entry in families:
            barred_family = families[entry]
        elif entry.startswith("vlm:") and len(parts := entry.split(":", 2)) == 3 and parts[2]:
            barred_family = _family_of_model(parts[2], families)
        else:
            barred_family = entry
        if family_key(barred_family) == judge_key:
            return judge_family
    return None


def _load_json(raw: bytes, key: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ReviewRunError(f"{key}: not readable JSON ({exc})") from exc
    if not isinstance(value, dict):
        raise ReviewRunError(f"{key}: a record is a JSON object")
    return value


def load_attempts(store: Storage, prefix: str, dispatch: str = DISPATCH) -> dict[tuple[int, int], _Attempt]:
    """Every attempt record of the run. A record that cannot be read is an error: it may carry budget that was spent."""
    folder = f"{prefix}/{dispatch}"
    found: dict[tuple[int, int], _Attempt] = {}
    for page in store.list_pages(folder):
        for item in page.items:
            where, _, name = item.key.rpartition("/")
            m = RECORD.fullmatch(name)
            if m is None or where != folder:
                continue
            n, k, kind = int(m.group(1)), int(m.group(2)), m.group(3)
            attempt = found.setdefault((n, k), _Attempt(n, k))
            setattr(attempt, kind, _load_json(store.backend.read(item.key), item.key))
    for (n, k), a in found.items():
        if a.started is None:
            raise ReviewRunError(f"{folder}: attempt {n}-{k} has records but no `started` record")
    return found


def recorded_parts(text: str) -> tuple[str, ...] | None:
    """The components of a recorded project-relative path, or None when the text is not one on EVERY platform. The record is
    written on one machine and may be read on another, and `Path` interprets a string by the platform that runs: a
    `PurePosixPath` check alone accepted `prefix/D:\\x\\run-a\\1-1-<token>` (a plain relative path to POSIX) which Windows
    joins as an absolute path that discards the project root (review round 4, F7). So the text is refused when either
    flavour sees a drive, a root or `..`, and a component is refused when it is empty, `.`, holds a backslash or is a
    drive or rooted form (`D:`, `D:x`, `\\x`)."""
    for flavour in (PurePosixPath, PureWindowsPath):
        path = flavour(text)
        if path.is_absolute() or path.drive or path.root or ".." in path.parts:
            return None
    parts = PurePosixPath(text).parts
    for part in parts:
        windows = PureWindowsPath(part)
        if part in ("", ".") or "\\" in part or windows.drive or windows.root:
            return None
    return parts


def _provider_barred(runner: Any, p: ProviderSettings, barred: AbstractSet[str]) -> bool:
    """Return True when provider `p` is excluded by name, alias, or configured model family (R-007)."""
    if family_barred(p.barred_names(), barred):
        return True
    families = getattr(runner, "families", None)
    if families is None:
        return False
    return model_family_barred(getattr(p, "model", ""), barred, families) is not None


def _now() -> datetime:
    return datetime.now(UTC)


def expand_command(command: Sequence[str], values: Mapping[str, str]) -> list[str]:
    """The command with its placeholders replaced in ONE pass over each original element: a value that is put in (the prompt
    holds the user's keywords and descriptions, in any language) is never searched for further placeholders (review round 1,
    F4: a replacement chain used to rewrite a literal `{model}` inside the inserted prompt)."""
    return [_TOKEN.sub(lambda m: values[m.group(1)], element) for element in command]


def placeholders_of(command: Sequence[str]) -> set[str]:
    """The names of the placeholders a command template uses."""
    return {m.group(1) for element in command for m in _TOKEN.finditer(element)}


class _Runner(ABC):
    """The batch runner every kind of review batch shares (S8 `batch-<n>`, the silver judge `silver-<n>`): the process,
    ownership, budget, record and recovery machinery. A kind says which files are its batches, where its records go, how a
    batch becomes a prompt, how an answer becomes a verdict file and which judges (`_tag`) have answered a batch."""

    dispatch_dir: str = DISPATCH  # the folder of the call records under `review/<run_id>/`
    batch_file: re.Pattern[str] = BATCH_FILE

    def __init__(
        self,
        store: Storage,
        ags: AgentSettings,
        run_id: str,
        project_root: Path,
        now: Callable[[], datetime],
        cancel: threading.Event,
    ) -> None:
        self.store, self.ags, self.run_id, self.now, self.cancel = store, ags, run_id, now, cancel
        self.prefix = review_prefix(run_id)
        self.project_root = project_root
        self.report = RunReport()
        self.exe: dict[str, str] = {}
        schema_name = f"{ags.verdict_schema}.schema.json"
        schema_path = project_root.joinpath(*SCHEMAS, schema_name)
        try:
            self.validator = validator_for(json.loads(schema_path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise ReviewRunError(
                f"review.verdict_schema: cannot read {schema_path.as_posix()} ({exc})"
            ) from exc
        prompt_path = project_root / PROMPTS / f"{ags.prompt_id}.md"
        try:
            self.template = prompt_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ReviewRunError(
                f"review.agents.prompt_id: cannot read {prompt_path.as_posix()} ({exc})"
            ) from exc
        self.prompt_sha = sha256(self.template.encode("utf-8")).hexdigest()
        # state of the dispatch; touched by the scheduling thread only (the attempts in the pool never write it)
        self.batches: dict[int, _Batch] = {}
        self.pending: list[int] = []
        self.answered_by: dict[int, set[str]] = defaultdict(
            set
        )  # batch -> `_tag` of every judge that answered it
        self.spent: dict[str, int] = defaultdict(int)
        self.failures: dict[tuple[int, str], int] = defaultdict(int)
        self.last_failure: dict[int, str] = {}
        self.next_k: dict[int, int] = defaultdict(int)
        self.inflight: set[int] = set()
        self.running: dict[str, int] = defaultdict(int)
        # a call whose tree could not be stopped keeps its provider slot (a child may still run) and its provider gets no
        # further call in this run; its batch is not given to anyone in this run either
        self.blocked: set[str] = set()
        self.stuck: set[int] = set()

    # ---- start ---------------------------------------------------------------------------------------------------
    def resolve_executables(self) -> None:
        """Find the executable of every provider that may be called. A provider with `call_budget` 0 can never be called
        (`_may_take`), so its CLI need not be installed: it is listed under `RunReport.skipped_providers` instead."""
        for p in self.ags.providers:
            if p.call_budget == 0:
                self.report.skipped_providers.append(p.name)
                continue
            found = shutil.which(p.command[0])
            if found is None:
                raise ReviewRunError(
                    f"review.agents.providers.{p.name}.command: executable {p.command[0]!r} is not on PATH"
                )
            if Path(found).suffix.lower() in SHELL_SCRIPTS and DATA_PLACEHOLDER in placeholders_of(p.command):
                # a `.cmd`/`.bat` runs through cmd.exe, which does not read the quoting Python writes: dataset text on the
                # command line would be interpreted as commands (review round 2, S1)
                raise ReviewRunError(
                    f"review.agents.providers.{p.name}.command: {found!r} is a .cmd/.bat script, which Windows runs through "
                    f"cmd.exe, and the command puts {{{DATA_PLACEHOLDER}}} (dataset text) on its command line; give the "
                    "prompt by `stdin: prompt` or by {prompt_file}, or name the real executable instead of the shim"
                )
            self.exe[p.name] = found

    def load(self) -> None:
        batches = numbered(self.store, self.prefix, self.batch_file)
        self.answered_by.update(self._answered_tags())
        for n in sorted(batches):
            table = read_parquet(self.store, batches[n])
            self._seen(n, table)
            barred = frozenset(a for row in table["exclude_agents"].to_pylist() for a in row)
            self.batches[n] = _Batch(n, table, barred)
            if self._complete(n):
                self.report.already_answered.append(n)
                continue
            self.pending.append(n)
        attempts = load_attempts(self.store, self.prefix, self.dispatch_dir)
        for (n, k), a in sorted(attempts.items()):
            assert a.started is not None
            self.next_k[n] = max(self.next_k[n], k)
            self.spent[str(a.started["provider"])] += 1
            if a.done is None:
                self._recover(a)
            elif (
                a.done["outcome"] not in NOT_A_FAILURE
                and a.started.get("config_hash") == self.ags.config_hash
                and n in self.batches
                and a.started.get("prompt_sha256") == self._prompt_sha_of(self.batches[n])
            ):
                self.failures[(n, str(a.started["provider"]))] += 1
                self.last_failure[n] = str(a.done["outcome"])
        self.report.spent = dict(self.spent)

    @abstractmethod
    def _tag(self, p: ProviderSettings) -> str:
        """What names the verdict file of provider `p` for a batch."""

    @abstractmethod
    def _answered_tags(self) -> dict[int, set[str]]:
        """Batch number -> the tags of the verdict files that exist now (the truth of "answered")."""

    def _seen(self, n: int, table: pa.Table) -> None:
        """A hook for a kind that records something of every batch of the run (answered or not)."""
        return None

    def _prompt_sha_of(self, batch: _Batch) -> str:
        """The hash of the prompt template that batch is judged with (a kind with several templates overrides it)."""
        return self.prompt_sha

    def _eligible(self, n: int) -> list[ProviderSettings]:
        """The providers that may judge batch `n` (R-007: none whose agent, alias, or model family is barred)."""
        barred = self.batches[n].barred
        return [p for p in self.ags.providers if not _provider_barred(self, p, barred)]

    @abstractmethod
    def _complete(self, n: int) -> bool:
        """Whether batch `n` needs no further call."""

    def _recover(self, a: _Attempt) -> None:
        """An interrupted call: stop its recorded child if it still runs, then close the record. The call keeps counting
        against the budget (the provider may have spent quota before the run died) but is not a failed try of the batch: the
        provider did not answer wrongly, the run died."""
        assert a.started is not None
        status = "unrecorded"
        if a.child is not None:
            status = stop_recorded(int(a.child["pid"]), a.child.get("created"), self.ags.kill_wait_s)
            if status == STILL_RUNNING:
                raise ReviewRunError(
                    f"attempt {a.number}-{a.k}: child pid {a.child['pid']} may still run or its identity is unproven; "
                    f"inspect the process and record {self._record_key(a.number, a.k, 'child')}, stop the child "
                    "manually if it belongs to this attempt, confirm its process group has exited, then retry; "
                    "the runner will close the record when absence is verified"
                )
            if status == ORPHANS:
                raise ReviewRunError(
                    f"attempt {a.number}-{a.k}: the recorded child (pid {a.child['pid']}) is gone but processes of its "
                    "process group remain; they cannot be shown to be the runner's, so none was touched: stop them by hand"
                )
        self._write_done(
            a.number, a.k, {"outcome": INTERRUPTED, "child": status, "at": self.now().isoformat()}
        )
        # the scratch folder of the dead call (a sheet copy, the prompt, the captured output) was kept for this recovery
        # and nothing else would ever remove it; the child is gone, so it is released now, but only if the record proves it
        leftover = self._release_scratch(a)
        if leftover is not None:
            self.report.warnings.append(f"attempt {a.number}-{a.k}: scratch left in place: {leftover}")
        self.report.recovered.append(f"attempt {a.number}-{a.k}: {status}")

    def _release_scratch(self, a: _Attempt) -> str | None:
        """Delete the scratch tree that the interrupted attempt itself created and recorded; None when it is gone, else the
        reason it was left. Nothing is derived from the current profile: the path is the record's (a changed `work_dir` cannot
        redirect it), it must be a relative path on every platform (`recorded_parts`), the joined and the resolved path must
        both lie inside the project root, it must be the plain folder the record names (no link on the way),
        and carry the marker the attempt wrote when it created the folder. Anything else is left alone and reported."""
        assert a.started is not None
        record = a.started
        if record.get("record_version") != RECORD_VERSION:
            return "its started record predates the scratch record (nothing is deleted on a guess)"
        scratch, token = record.get("scratch"), record.get("scratch_token")
        if not (isinstance(scratch, str) and isinstance(token, str) and token):
            return "its started record holds no valid scratch location"
        parts = recorded_parts(scratch)
        if parts is None or len(parts) < 2:
            return f"the recorded location {scratch!r} is not a project-relative path"
        root = self.project_root.resolve()
        path = root.joinpath(*parts)
        # independent of the grammar above: the join itself must stay inside the project
        if not path.is_relative_to(root):
            return f"the recorded location {scratch!r} leaves the project root"
        if path.name != f"{a.number}-{a.k}-{token}" or path.parent.name != self.run_id:
            return f"the recorded location {scratch!r} does not name this attempt"
        if not os.path.lexists(path):
            return None  # nothing left to release
        if path.is_symlink() or path.resolve() != path or not path.is_dir():
            return f"{scratch!r} is not the plain folder the attempt created (a link or a file)"
        # a link in the way was refused above; this is the boundary itself
        if not path.resolve().is_relative_to(root):
            return f"{scratch!r} resolves outside the project root"
        marker = path / SCRATCH_MARKER
        try:
            found = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"{scratch!r} carries no readable ownership marker"
        if found != {"run_id": self.run_id, "attempt": f"{a.number}-{a.k}", "token": token}:
            return f"the ownership marker of {scratch!r} names another attempt"
        shutil.rmtree(path, ignore_errors=True)
        return f"{scratch!r} could not be removed completely" if os.path.lexists(path) else None

    # ---- records -------------------------------------------------------------------------------------------------
    def _record_key(self, n: int, k: int, kind: str) -> str:
        return f"{self.prefix}/{self.dispatch_dir}/attempt-{n}-{k}-{kind}.json"

    def _put_record(self, n: int, k: int, kind: str, body: Mapping[str, Any]) -> None:
        _put(
            self.store,
            self._record_key(n, k, kind),
            json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8"),
        )

    def _write_done(self, n: int, k: int, body: Mapping[str, Any]) -> None:
        self._put_record(n, k, "done", body)

    # ---- scheduling ----------------------------------------------------------------------------------------------
    def _may_take(self, p: ProviderSettings, b: _Batch) -> bool:
        return (
            b.number not in self.inflight
            and b.number not in self.stuck
            and not _provider_barred(self, p, b.barred)
            and self._tag(p) not in self.answered_by[b.number]
            and self.failures[(b.number, p.name)] < p.retries + 1
            and self.spent[p.name] < p.call_budget
        )

    def dispatch(self) -> None:
        """T-HANG (W4, W5): a job's own bound (`providers.<n>.timeout_s`) starts at its child, after record and
        scratch I/O, so the owner never waits on it alone. A recorded stop sets `self.cancel` (every child stops);
        the jobs are waited for with no cutoff until then and until stop + the published `runtime.teardown_timeout_s`
        after it (decision 467); a failure waits for the running jobs only until the teardown cutoff. Outside a
        command (no clock) both waits are for the jobs, as before."""
        seconds = stops.teardown_seconds()
        total = sum(p.concurrency for p in self.ags.providers)
        futures: dict[Future[tuple[str, str]], tuple[int, ProviderSettings]] = {}
        pool = ThreadPoolExecutor(max_workers=total, thread_name_prefix="review-agent")
        try:
            while True:
                if stops.requested():
                    self.cancel.set()
                if not self.cancel.is_set():
                    self._assign(pool, futures)
                if not futures:
                    break
                pending = list(futures)

                def settled(jobs: list[Future[tuple[str, str]]] = pending) -> bool:
                    # a job ended, or a stop to pass to the children (`self.cancel`) at the top of the loop
                    return any(f.done() for f in jobs) or (stops.requested() and not self.cancel.is_set())

                teardown.await_settled(
                    "review-run", "agent jobs", settled, lambda: stops.stop_cutoff(seconds)
                )
                for future in [f for f in pending if f.done()]:
                    n, p = futures.pop(future)
                    outcome, code = future.result()
                    self.inflight.discard(n)
                    if outcome == UNSTOPPED:
                        # a child may still run: its slot stays taken (`running` is not lowered), its provider is stopped
                        # for this run and the open record is left for the next run to recover
                        self.blocked.add(p.name)
                        self.stuck.add(n)
                        note = f"attempt {n}-{self.next_k[n]}: provider {p.name}, {code}"
                        self.report.unstopped.append(note)
                        self.report.warnings.append(f"{note}: the child tree could not be shown to be gone")
                        continue
                    self.running[p.name] -= 1
                    if outcome == ANSWERED:
                        self.answered_by[n].add(self._tag(p))
                        self.last_failure.pop(n, None)
                        if self._complete(n):
                            self.pending.remove(n)
                            self.report.answered.append(n)
                    elif (
                        code != CANCELLED
                    ):  # a call the runner itself stopped is not a failed try of the provider
                        self.failures[(n, p.name)] += 1
                        self.last_failure[n] = code
        except BaseException as exc:
            self.cancel.set()  # stop every child of the pool before the error leaves
            pool.shutdown(wait=False, cancel_futures=True)
            entered = time.monotonic()
            teardown.exit_settled(
                exc,
                lambda: teardown.await_settled(
                    "review-run",
                    "running agent jobs",
                    lambda: all(f.done() for f in futures),
                    lambda: None if seconds is None else teardown.close_deadline(seconds, entered),
                ),
            )
            raise
        # every job is done: the idle workers are joined at once
        pool.shutdown(wait=True, cancel_futures=True)

    def _assign(
        self, pool: ThreadPoolExecutor, futures: dict[Future[tuple[str, str]], tuple[int, ProviderSettings]]
    ) -> None:
        for p in self.ags.providers:  # profile order is the priority
            if p.name in self.blocked:
                continue
            while self.running[p.name] < p.concurrency:
                batch = next(
                    (self.batches[n] for n in self.pending if self._may_take(p, self.batches[n])), None
                )
                if batch is None:
                    break
                self.spent[p.name] += 1
                self.next_k[batch.number] += 1
                k = self.next_k[batch.number]
                self.inflight.add(batch.number)
                self.running[p.name] += 1
                self.report.calls[p.name] = self.report.calls.get(p.name, 0) + 1
                job = pool.submit(self._attempt, p, batch, k)
                job.add_done_callback(teardown.wake)  # wakes the owner waiting on `cancel.publications`
                futures[job] = (batch.number, p)

    # ---- one call --------------------------------------------------------------------------------------------------
    def _argv(self, p: ProviderSettings, values: Mapping[str, str]) -> list[str]:
        """The provider's command expanded (`expand_command`), its executable resolved on PATH."""
        if (
            p.name not in self.exe
        ):  # a budget-0 provider reached here would be a scheduling defect: refuse, never guess
            raise ReviewRunError(
                f"review.agents.providers.{p.name}: no executable was resolved (call_budget {p.call_budget}); it must not be called"
            )
        if Path(self.exe[p.name]).suffix.lower() in SHELL_SCRIPTS:
            for name in sorted(
                placeholders_of(p.command)
            ):  # cmd.exe would read these as commands, not as text
                bad = sorted({c for c in values[name] if c in CMD_METACHARACTERS})
                if bad:
                    raise UnsafeArgument(
                        f"{{{name}}} holds {bad!r}, which cmd.exe interprets on a .cmd/.bat command line"
                    )
        argv = expand_command(p.command, values)
        argv[0] = self.exe[p.name]
        return argv

    def _attempt(self, p: ProviderSettings, batch: _Batch, k: int) -> tuple[str, str]:
        """One CLI call for one batch: (`answered`, "") or (`failed`, code). Writes its records and leaves no child running."""
        n = batch.number
        token = secrets.token_hex(
            SCRATCH_TOKEN_BYTES
        )  # makes the folder name new: nothing earlier can own it
        job = local_path(self.ags.work_dir, self.run_id) / f"{n}-{k}-{token}"
        started = {
            "record_version": RECORD_VERSION,
            "provider": p.name,
            "agent": p.agent,
            "config_hash": self.ags.config_hash,
            "prompt_sha256": self._prompt_sha_of(batch),
            "started_at": self.now().isoformat(),
            "scratch": job.relative_to(self.project_root.resolve()).as_posix(),
            "scratch_token": token,
        }
        self._put_record(n, k, "started", started)
        keep_job = False
        created = False  # True once THIS call made the folder: only then may it be deleted
        try:
            job.parent.mkdir(parents=True, exist_ok=True)
            job.mkdir()  # exclusive: an existing path is an error, never adopted or emptied
            created = True
            (job / SCRATCH_MARKER).write_text(
                json.dumps({"run_id": self.run_id, "attempt": f"{n}-{k}", "token": token}), encoding="utf-8"
            )
            (job / "tmp").mkdir()
            sheet_key = str(batch.table["sheet_file"][0].as_py())
            sheet = job / f"sheet{Path(sheet_key).suffix}"
            try:
                sheet.write_bytes(self._sheet_bytes(batch, sheet_key))
            except SheetChanged as exc:  # nothing was started: a failed try, deterministic, never a crash
                self._write_done(
                    n, k, {"outcome": SHEET_CHANGED, "detail": str(exc)[:300], "at": self.now().isoformat()}
                )
                return "failed", SHEET_CHANGED
            prompt_file = job / "prompt.txt"
            prompt_file.write_text(self._prompt(batch, sheet), encoding="utf-8")
            try:
                argv = self._argv(
                    p,
                    {
                        "prompt": prompt_file.read_text(encoding="utf-8"),
                        "prompt_file": str(prompt_file),
                        "sheet": str(sheet),
                        "model": p.model,
                        "effort": p.effort or "",
                        "work_dir": str(job),
                    },
                )
            except UnsafeArgument as exc:  # nothing was started: a failed try, deterministic, never a crash
                self._write_done(
                    n, k, {"outcome": UNSAFE_ARGUMENT, "detail": str(exc)[:300], "at": self.now().isoformat()}
                )
                return "failed", UNSAFE_ARGUMENT
            tmp = str(job / "tmp")  # a child cannot fill the global temp folder
            env = {**os.environ, "TMPDIR": tmp, "TEMP": tmp, "TMP": tmp}
            t0 = time.monotonic()
            result = run_child(
                argv,
                cwd=job,
                env=env,
                stdin_file=prompt_file if p.stdin == "prompt" else None,
                stdout_file=job / "stdout.txt",
                stderr_file=job / "stderr.txt",
                timeout_s=p.timeout_s,
                kill_wait_s=self.ags.kill_wait_s,
                max_capture_bytes=self.ags.max_capture_bytes,
                on_start=lambda pid, created: self._put_record(
                    n, k, "child", {"pid": pid, "created": created}
                ),
                cancel=self.cancel,
            )
            if not result.gone:
                # the tree is not shown to be gone: nothing is judged or closed, the records stay open (`started`, `child`,
                # no `done`) so the next run finds the child by its recorded identity and stops it (review round 1, F3)
                keep_job = True
                return UNSTOPPED, f"pid {result.pid}"
            outcome, detail = self._judge(p, batch, result)
            done: dict[str, Any] = {
                "outcome": outcome,
                "returncode": result.returncode,
                "seconds": round(time.monotonic() - t0, 3),
                "tree_stopped": result.tree_stopped,
                "gone": result.gone,
                "stdout_truncated": result.stdout_truncated,
                "stderr_truncated": result.stderr_truncated,
                "detail": detail,
                "stderr": result.stderr.decode(
                    "utf-8", errors="replace"
                ),  # already bounded by `max_capture_bytes`
                "at": self.now().isoformat(),
            }
            if result.error is not None:
                done["error"] = result.error
            self._write_done(n, k, done)
            return (ANSWERED, "") if outcome == ANSWERED else ("failed", outcome)
        finally:
            if created and not keep_job:  # a child that may still run keeps its working folder
                shutil.rmtree(job, ignore_errors=True)

    def _sheet_bytes(self, batch: _Batch, sheet_key: str) -> bytes:
        """The contact sheet shown to the agent. A runner whose batches pin the sheet's hash verifies it here and raises
        `SheetChanged` (the S8 and silver batches carry no hash and keep this read)."""
        return self.store.backend.read(sheet_key)

    @abstractmethod
    def _prompt(self, batch: _Batch, sheet: Path) -> str:
        """The text the agent reads for one batch."""

    @abstractmethod
    def _judge(self, p: ProviderSettings, batch: _Batch, result: ChildResult) -> tuple[str, str]:
        """(outcome, detail): `answered` once the provider's verdict file is written, else the code of what failed."""

    # ---- report ----------------------------------------------------------------------------------------------------
    def finish(self) -> RunReport:
        report = self.report
        for n in self.pending:
            if not self._eligible(n):
                report.not_run.setdefault(NO_ELIGIBLE_PROVIDER, []).append(n)
                continue
            allowed = [p for p in self._eligible(n) if self._tag(p) not in self.answered_by[n]]
            if not allowed:
                report.not_run.setdefault(NO_ELIGIBLE_PROVIDER, []).append(n)
                continue
            tried_out = [p for p in allowed if self.failures[(n, p.name)] >= p.retries + 1]
            if n in self.stuck:
                report.failed[n] = TEARDOWN_FAILED
            elif len(tried_out) == len(allowed):
                report.failed[n] = self.last_failure.get(n, FAILED_AFTER_RETRIES)
            elif self.cancel.is_set():
                report.not_run.setdefault(CANCELLED_RUN, []).append(n)
            elif any(p.name in self.blocked for p in allowed):
                report.not_run.setdefault(PROVIDER_STOPPED, []).append(n)
            else:
                report.not_run.setdefault(BUDGET_SPENT, []).append(n)
        self._finish_note(report)
        report.spent = dict(self.spent)
        return report

    def _finish_note(self, report: RunReport) -> None:
        """A hook for a kind that adds a line to the report."""
        return None


class _S8Runner(_Runner):
    """The S8 batches: `batch-<n>.parquet` answered by `verdicts-<n>.parquet`, one agent per batch (a provider that fails
    hands the batch to the next eligible one)."""

    def __init__(
        self,
        store: Storage,
        dsettings: DecisionSettings,
        ags: AgentSettings,
        inputs: DecisionInputs,
        run_id: str,
        project_root: Path,
        now: Callable[[], datetime],
        cancel: threading.Event,
    ) -> None:
        super().__init__(store, ags, run_id, project_root, now, cancel)
        self.book = TagBook(inputs.concept_keywords(), dsettings.compare)
        self.cross_family: list[
            int
        ] = []  # every batch of the run whose second judge (another family) is not run
        self.audit_batches: set[int] = (
            set()
        )  # T-024: batches of removed occurrences, judged with the audit prompt
        self.audit_template: str | None = None
        self.audit_sha = ""

    def load(self) -> None:
        # Finish reserved clone publications before the generic loader reads numbered batches.
        folder = f"{self.prefix}/{self.dispatch_dir}"
        held = numbered(self.store, self.prefix, BATCH_FILE)
        for page in self.store.list_pages(folder):
            for item in page.items:
                parent, _, name = item.key.rpartition("/")
                match = re.fullmatch(r"crosscheck-([0-9]+)\.json", name)
                if parent != folder or match is None:
                    continue
                n = int(match.group(1))
                if n not in held:
                    raise ReviewRunError(f"{item.key}: original batch is missing")
                table = read_parquet(self.store, held[n])
                self.batches[n] = _Batch(n, table, frozenset())
                self._cross_clone(n)
        self.batches.clear()
        super().load()

    def _load_audit_prompt(self) -> None:
        """Read `prompts/<review.audit.prompt_id>.md` once, when the first audit batch is met (a run with no audit batch
        never needs it)."""
        if self.audit_template is not None:
            return
        name = self.ags.audit_prompt_id
        if name is None:
            raise ReviewRunError(
                "the run has an audit batch but the settings carry no review.audit.prompt_id"
            )
        path = self.project_root / PROMPTS / f"{name}.md"
        try:
            self.audit_template = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ReviewRunError(f"review.audit.prompt_id: cannot read {path.as_posix()} ({exc})") from exc
        self.audit_sha = sha256(self.audit_template.encode("utf-8")).hexdigest()

    def _prompt_sha_of(self, batch: _Batch) -> str:
        return self.audit_sha if batch.number in self.audit_batches else self.prompt_sha

    def _tag(self, p: ProviderSettings) -> str:
        return ""  # one verdict file per batch, whoever wrote it

    def _answered_tags(self) -> dict[int, set[str]]:
        return {n: {""} for n in numbered(self.store, self.prefix, VERDICT_FILE)}

    def _seen(self, n: int, table: pa.Table) -> None:
        if any(table["cross_family_check"].to_pylist()):
            self.cross_family.append(n)
        if is_audit_batch(table):
            self.audit_batches.add(n)
            if not self.answered_by[n]:
                self._load_audit_prompt()  # only a batch still to judge needs its template

    def _complete(self, n: int) -> bool:
        return bool(self.answered_by[n])

    def _cross_key(self, n: int) -> str:
        return f"{self.prefix}/{self.dispatch_dir}/crosscheck-{n}.json"

    def _cross_clone(self, n: int) -> int | None:
        marker = self._cross_key(n)
        original_key = f"{self.prefix}/{VERDICT_STEM}-{n}.parquet"
        if self.store.stat(original_key) is None:
            return None
        original = self.batches[n].table
        verdict = read_parquet(self.store, original_key)
        agents = {a for a in verdict["agent"].to_pylist() if a}
        occurrences = verdict["occurrence_id"].to_pylist()

        def keys(items: list[dict[str, str]]) -> set[tuple[str, str]]:
            return {(item["source_id"], item["relative_path"]) for item in items}

        if (
            len(agents) != 1
            or len(occurrences) != len(original)
            or keys(occurrences) != keys(original["occurrence_id"].to_pylist())
        ):
            return None
        agent = next(iter(agents))
        if self.store.stat(marker) is None:
            existing = numbered(self.store, self.prefix, BATCH_FILE)
            reserved = reserved_crosscheck_numbers(self.store, self.prefix)
            number = max({*existing, *reserved}, default=0) + 1
            barred = {agent}
            for provider in self.ags.providers:
                if family_key(provider.agent) == family_key(agent):
                    barred.update(provider.barred_names())
            _put(
                self.store,
                marker,
                json.dumps({"batch": number, "agent": agent, "barred": sorted(barred)}).encode(),
            )
        record = _load_json(self.store.backend.read(marker), marker)
        recorded = record.get("batch")
        barred_names = record.get("barred")
        if (
            not isinstance(recorded, int)
            or isinstance(recorded, bool)
            or recorded <= n
            or record.get("agent") != agent
            or not isinstance(barred_names, list)
            or not all(isinstance(name, str) for name in barred_names)
            or agent not in barred_names
        ):
            raise ReviewRunError(f"{marker}: invalid crosscheck identity")
        number = recorded
        rows = original.to_pylist()
        for row in rows:
            row["batch_id"] = str(number)
            row["cross_family_check"] = False
            row["exclude_agents"] = sorted(set(row["exclude_agents"]) | set(barred_names))
        expected = pa.Table.from_pylist(rows, schema=original.schema)
        key = f"{self.prefix}/batch-{number}.parquet"
        if self.store.stat(key) is None:
            _put_table(self.store, key, expected)
        else:
            try:
                found = read_parquet(self.store, key)
            except (pa.ArrowInvalid, OSError) as exc:
                if self.store.stat(f"{self.prefix}/{VERDICT_STEM}-{number}.parquet") is not None:
                    raise ReviewRunError(f"{key}: damaged batch has verdict evidence") from exc
                _put_table(self.store, key, expected)
            else:
                if not found.equals(expected):
                    raise ReviewRunError(f"{key}: crosscheck batch identity was reused")
        return number

    def dispatch(self) -> None:
        super().dispatch()
        for n in self.cross_family:
            clone = self._cross_clone(n)
            if clone is None or clone in self.batches:
                continue
            table = read_parquet(self.store, f"{self.prefix}/batch-{clone}.parquet")
            barred = frozenset(a for row in table["exclude_agents"].to_pylist() for a in row)
            self.batches[clone] = _Batch(clone, table, barred)
            self.pending.append(clone)
        if self.pending and not self.cancel.is_set():
            super().dispatch()

    def _finish_note(self, report: RunReport) -> None:
        pending = []
        for n in self.cross_family:
            clone = self._cross_clone(n)
            if clone is None or not self._complete(clone):
                pending.append(n)
        if pending:
            report.not_run[CROSS_FAMILY_CHECK_PENDING] = sorted(pending)

    def _prompt(self, batch: _Batch, sheet: Path) -> str:
        if batch.number in self.audit_batches:
            return self._audit_prompt(batch, sheet)
        items = []
        for row in batch.table.to_pylist():
            items.append(
                {
                    "sheet_index": row["sheet_index"],
                    "queue_reason": row["queue_reason"],
                    "reasons": row["reasons"],
                    "flags": row["flags"],
                    "concepts": [
                        {k: c[k] for k in ("role", "keywords", "description", "p_present")}
                        for c in row["concepts"]
                    ],
                }
            )
        body = {
            "batch_id": str(batch.table["batch_id"][0].as_py()),
            "sheet_image": sheet.as_posix(),
            "items": items,
        }
        return (
            self.template.rstrip("\n")
            + "\n\nBatch:\n"
            + json.dumps(body, ensure_ascii=False, indent=1)
            + "\n"
        )

    def _audit_prompt(self, batch: _Batch, sheet: Path) -> str:
        """T-024: the same sheet protocol, but every item is an image the pipeline REMOVED: the reason codes, the outcome and
        the cell of its representative (a removed duplicate) are data; the template asks whether the removal is correct."""
        self._load_audit_prompt()
        assert self.audit_template is not None
        items = []
        for row in batch.table.to_pylist():
            audit = row["audit"]
            items.append(
                {
                    "sheet_index": row["sheet_index"],
                    "outcome": audit["outcome"],
                    "removal_reasons": audit["strata"],
                    "codes": row["reasons"],
                    "flags": row["flags"],
                    "representative_cell": (
                        None if audit["rep_content_id"] is None else f"{row['sheet_index']}{REP_SUFFIX}"
                    ),
                    "concepts": [
                        {k: c[k] for k in ("role", "keywords", "description", "p_present")}
                        for c in row["concepts"]
                    ],
                }
            )
        body = {
            "batch_id": str(batch.table["batch_id"][0].as_py()),
            "sheet_image": sheet.as_posix(),
            "items": items,
        }
        return (
            self.audit_template.rstrip("\n")
            + "\n\nBatch:\n"
            + json.dumps(body, ensure_ascii=False, indent=1)
            + "\n"
        )

    def _judge(self, p: ProviderSettings, batch: _Batch, result: ChildResult) -> tuple[str, str]:
        """(outcome, detail): `answered` once the verdict file is written, else the code of what failed."""
        if result.outcome != EXIT:
            return result.outcome, "" if result.error is None else result.error
        if result.returncode != 0:
            return "nonzero_exit", f"exit code {result.returncode}"
        if result.stdout_truncated:
            # more than `max_capture_bytes` of output: what was kept may be a complete-looking prefix of a longer, conflicting
            # text, so nothing is read from it (review round 2, F2)
            return OUTPUT_TRUNCATED, f"standard output is longer than {self.ags.max_capture_bytes} bytes"
        n = batch.number
        try:
            check_stderr(p, result.stderr, result.stderr_truncated)
            answer = pick(result.stdout, p.answer_key, self.validator, p.envelope)
            prompt_id = (
                self.ags.audit_prompt_id
                if n in self.audit_batches and self.ags.audit_prompt_id
                else self.ags.prompt_id
            )
            rows = judge_rows(answer, batch.table, p, prompt_id=prompt_id, reviewed_at=self.now())
            key = f"{self.prefix}/{VERDICT_STEM}-{n}.parquet"
            table = checked_table(rows, batch.table, name=key, book=self.book, run_id=self.run_id)
        except AnswerError as exc:
            return exc.code, str(exc)[:300]
        _put_table(self.store, key, table)  # written last: its existence answers the batch
        return ANSWERED, ""


def run_review(
    store: Storage,
    dsettings: DecisionSettings,
    ags: AgentSettings,
    inputs: DecisionInputs,
    run_id: str,
    *,
    project_root: Path,
    now: Callable[[], datetime] | None = None,
    cancel: threading.Event | None = None,
) -> RunReport:
    """Send every batch of the run that has no verdicts to the configured agent CLIs and write their verdict files.
    `cancel` (set by the caller, for example on Ctrl-C) stops every running child and leaves the rest as not run."""
    runner = _S8Runner(
        store, dsettings, ags, inputs, run_id, project_root, now or _now, cancel or threading.Event()
    )
    runner.resolve_executables()
    runner.load()
    runner.dispatch()
    return runner.finish()
