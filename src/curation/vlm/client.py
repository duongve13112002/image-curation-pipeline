"""The S7 VLM client: concurrent verifier requests to the configured providers, with a capability probe, the
structured-answer fallback, warn-and-continue for unsupported fields, image preparation and a hard call budget.

It routes nothing, calibrates nothing and decides nothing (S6, T-022 and S8 own those): it returns, for each
request, a first-token score, a structured answer (never mixed up with a probability) or a named non-answer, plus
the scrubbed response record. Every request that leaves the client is counted durably first (`ledger.py`)."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, NoReturn

from curation import cancel, teardown
from curation.storage.pool import converted_text

from . import scoring
from .adapters import get_adapter
from .adapters.base import Adapter, BuildInput, BuiltRequest, LabelledImage, named_field
from .answer_modes import expected_modes_of
from .errors import (
    BudgetExhausted,
    CapabilityMismatch,
    ImageError,
    ImageTransportUnsupported,
    LedgerError,
    MalformedResponse,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    RequestTooLarge,
    TransportError,
    UnexpectedFailure,
    VlmConfigError,
    VlmError,
)
from .images import MIME_BY_NAME, PreparedImage, PreparedMemo, prepare_image
from .ledger import CallLedger, Lease, LedgerStore, ProbeRecord, StorageLedgerStore
from .secret import Secret, read_key_file, redact_cut, scrub
from .settings import BackendSettings, RoleSettings, VlmSettings
from .transport import HttpResponse, Transport
from .types import (
    MODE_FIRST_TOKEN,
    MODE_GENERATE,
    MODE_STRUCTURED,
    NON_LETTER_FIRST_TOKEN,
    OK,
    PARAM_OVERRIDDEN,
    PARAM_UNSUPPORTED,
    PROVIDER_REFUSED,
    REFUSED,
    SCHEMA_INVALID,
    SCORING_FALLBACK,
    ClientWarning,
    Outcome,
    SentImage,
    VlmRequest,
    VlmResult,
)

log = logging.getLogger("curation.vlm")

# protocol-bound (N127, N129): the HTTP statuses that are worth another attempt. 408 timeout, 429 rate limit,
# 500/502/503/504 server side, 529 Anthropic overload. Every other status is final.
TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504, 529})
# protocol-bound (HTTP): the statuses that say the key, the account or the project is refused (401 unauthorised, 402
# payment required, 403 forbidden). Retrying cannot help, so one of them stops the backend for the client's life.
BACKEND_STOP_STATUSES = frozenset({401, 402, 403})


class _NoLogprobs(Exception):
    """Internal: the probe request came back without logprobs; the run switches to the structured fallback."""


class _Stopped(Exception):
    """Internal: the backend was stopped by an earlier request (budget, quota, refused key); `error` is why."""

    def __init__(self, error: VlmError) -> None:
        super().__init__(str(error))
        self.error = error


@dataclass(slots=True)
class _Tally:
    """How many attempts of one request reached the transport (the source of `Outcome.attempts_sent`)."""

    sent: int = 0


@dataclass(slots=True)
class Plan:
    """What a role does in this run, decided once (static table, stored probe record, or the probe request)."""

    mode: str
    fallback: bool
    logprobs: bool
    dropped: dict[str, str] = field(default_factory=dict)
    shape: str = ""
    probed: bool = False


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


Schemas = dict[str, tuple[dict[str, Any], str]]  # schema id -> (schema, its hash)


def check_requests(settings: VlmSettings) -> None:
    """Every construction check of a client that needs no storage, transport or credential: the adapter of every
    backend, the output schema of every role and the exact dry build of every role's first request (`_dry_build`).
    Raises the client's own `VlmError` (`VlmConfigError`, `ImageTransportUnsupported`, a schema error). A run mode
    calls it at composition, so a refused wire setting precedes `Storage.open`; `VlmClient` runs the same checks."""
    _checked(settings)


def _checked(settings: VlmSettings) -> tuple[dict[str, Adapter], Schemas]:
    adapters = {b.name: get_adapter(b.provider) for b in settings.backends.values()}
    schemas: Schemas = {}
    for role in settings.roles.values():
        _check_role(settings, adapters, schemas, role)
    return adapters, schemas


def _check_role(
    settings: VlmSettings, adapters: Mapping[str, Adapter], schemas: Schemas, role: RoleSettings
) -> None:
    backend = settings.backends[role.backend]
    if (
        role.image is not None
        and role.image.transport == "file_url"
        and backend.provider != "openai_compatible"
    ):
        raise ImageTransportUnsupported(
            f"vlm.roles.{role.name}.image.transport: file_url names a path on the server's own disk, which "
            f"the {backend.provider} cloud API cannot read; use data_uri"
        )
    adapter_types = adapters[backend.name].media_types
    if role.image is not None and adapter_types is not None:
        if backend.accepted_image_formats is None:
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.accepted_image_formats: missing from the profile"
            )
        for name in backend.accepted_image_formats:
            if MIME_BY_NAME[name] not in adapter_types:
                raise VlmConfigError(
                    f"vlm.backends.{backend.name}.accepted_image_formats: the {backend.provider} API does not "
                    f"take {MIME_BY_NAME[name]} (it takes {', '.join(sorted(adapter_types))})"
                )
    needs_schema = (
        role.mode in ("score_first_token", "structured_answer") or role.output.get("format") != "none"
    )
    if needs_schema:
        schema_id = role.output["schema_id"]
        if schema_id not in schemas:
            schemas[schema_id] = scoring.load_schema(
                settings.project_root,
                schema_id,
                profile_path=f"vlm.roles.{role.name}.output.schema_id",
            )
    _dry_build(adapters[backend.name], schemas, role, backend, needs_schema)


def _dry_build(
    adapter: Adapter, schemas: Schemas, role: RoleSettings, backend: BackendSettings, needs_schema: bool
) -> None:
    """Build the role's request once with no image and no text. Nothing is sent: the adapter raises
    `VlmConfigError` here when the profile's `extra_body` would replace a field the request cannot do without
    (the thinking-off switch, `max_tokens`, the model, the messages), so the profile is refused at construction
    and not after a counted call. It builds the form the role will send first: a first-token role on a backend
    that is `unsupported` (or whose API has no logprobs) starts on the structured answer, so that is the request
    checked (T-LOGPROBFB)."""
    schema_id = role.output["schema_id"]
    schema = schemas[schema_id][0] if needs_schema else None
    plan = _initial_plan(role, backend, "")
    if plan.mode == MODE_FIRST_TOKEN:
        output_format, schema_use = "none", None
    elif plan.mode == MODE_STRUCTURED:
        output_format, schema_use = "json_schema", schema
    else:
        output_format = str(role.output["format"])
        schema_use = schema if output_format == "json_schema" else None
    adapter.build(
        BuildInput(
            backend=backend,
            role=role,
            image=None,
            image_path=None,
            prompt_text="",
            effective_mode=plan.mode,
            max_tokens=backend.structured_max_tokens if plan.mode == MODE_STRUCTURED else role.max_tokens,
            logprobs_requested=plan.logprobs,
            output_format=output_format,
            schema=schema_use,
            schema_name=schema_id,
            dropped={},
        )
    )


def _initial_plan(role: RoleSettings, backend: BackendSettings, shape: str) -> Plan:
    # the mode the answers carry comes from the one rule shared with the S7 start check (`answer_modes`)
    mode = expected_modes_of(role, backend)[0]
    if mode == MODE_GENERATE:
        return Plan(MODE_GENERATE, False, bool(role.logprobs["enabled"]), {}, shape)
    if mode == MODE_STRUCTURED:
        # a structured role, or a first-token role on a provider whose API has no token logprobs (static, N127) or a
        # model the profile says returns none (`unsupported`, T-LOGPROBFB): no call is spent to find out
        return Plan(MODE_STRUCTURED, role.mode == MODE_FIRST_TOKEN, False, {}, shape)
    return Plan(MODE_FIRST_TOKEN, False, True, {}, shape)


class VlmClient:
    def __init__(
        self,
        settings: VlmSettings,
        store: Any,
        *,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        serialize_local_admission: bool = True,
    ) -> None:
        """`store` is the storage layer (`curation.storage.Storage`) or any `LedgerStore`; the ledger lives there."""
        self.settings = settings
        self._sleep = sleep
        self._clock = clock
        ledger_store: LedgerStore = store if hasattr(store, "write_new") else StorageLedgerStore(store)
        self._ledger = CallLedger(
            ledger_store, settings.ledger_folder, serialize_local=serialize_local_admission, sleep=sleep
        )
        # the pure request checks first (`check_requests`): a refused profile reads no key file
        self._adapters, self._schemas = _checked(settings)
        self._secrets: dict[str, Secret | None] = {}
        for backend in settings.backends.values():
            self._secrets[backend.name] = (
                None
                if backend.api_key_file is None
                else read_key_file(
                    settings.project_root,
                    backend.api_key_file,
                    profile_path=f"vlm.backends.{backend.name}.api_key_file",
                )
            )
        total = sum(b.max_concurrency for b in settings.backends.values())
        self._transport = transport or Transport(max_connections=total)
        self._owns_transport = transport is None
        self._slots = {
            b.name: threading.BoundedSemaphore(b.max_concurrency) for b in settings.backends.values()
        }
        self._rotor = {b.name: itertools.count() for b in settings.backends.values()}
        self._lock = threading.Lock()
        self._role_locks = {name: threading.Lock() for name in settings.roles}
        self._plans: dict[str, Plan] = {}
        self._learned: dict[
            str, dict[str, str]
        ] = {}  # per role: fields a 400 dropped, whether or not a plan was stored
        # circuit breaker, per backend, for the client's life: why no further request is sent to it
        self._stopped: dict[str, VlmError] = {}
        self._warned: set[tuple[str, str, str]] = set()
        self._run_warnings: list[tuple[str, ClientWarning]] = []
        # T-RESOPT-VLM: block leases (admission.block_calls > 1), the prepared-image memo, one long-lived pool per
        # backend of `max_concurrency` workers (made on first use, shut down by `close`), and the count of runs and
        # calls in progress: the leases return their unused units when the last one ends
        self._leases = {
            b.name: Lease(self._ledger, b) for b in settings.backends.values() if b.admission_block_calls > 1
        }
        self.memo = PreparedMemo(0 if settings.image_memo_bytes is None else settings.image_memo_bytes)
        self._pools: dict[str, ThreadPoolExecutor] = {}
        self._users = 0
        self._closed = False
        # T-HANG F4a: the requests submitted and not finished, and those a dispatch gave up on at a stop's teardown
        # cutoff (still running on their worker, recorded by `teardown.await_settled`, never waited for again)
        self._live: set[Future[Outcome]] = set()
        self._abandoned: set[Future[Outcome]] = set()

    # ---- public ---------------------------------------------------------------------------------------------
    def close(self) -> None:
        """Return the leases' unused units, stop the pools and the transport. A task still running is waited for with
        no cutoff until a stop is recorded, then until stop + the published `runtime.teardown_timeout_s` (decision
        467); a request a dispatch abandoned is never waited for, and its pool is not joined (T-HANG F4a)."""
        with self._lock:
            self._closed = True
            pools, self._pools = dict(self._pools), {}
            running = [f for f in self._live if f not in self._abandoned]
            held = bool(self._abandoned)
        try:
            for pool in pools.values():
                pool.shutdown(wait=False, cancel_futures=True)
            seconds = cancel.teardown_seconds()
            teardown.await_settled(
                "VLM client",
                "requests at close",
                lambda: all(f.done() for f in running),
                lambda: cancel.stop_cutoff(seconds),
            )
            if not held:  # every task is done: joining the idle workers returns at once, as before
                for pool in pools.values():
                    pool.shutdown(wait=True)
        finally:
            self._release_leases()
            if self._owns_transport:
                self._transport.close()

    def _track(self, future: Future[Outcome]) -> None:
        with self._lock:
            self._live.add(future)
        future.add_done_callback(self._settled)

    def _settled(self, future: Future[Outcome]) -> None:
        """A request future's done callback: forget it, then wake the owners waiting on `cancel.publications`."""
        with self._lock:
            self._live.discard(future)
            self._abandoned.discard(future)
        teardown.wake(future)

    def _abandon(self, futures: Iterable[Future[Outcome]]) -> None:
        with self._lock:
            self._abandoned.update(f for f in futures if not f.done())

    def _release_leases(self) -> None:
        for lease in self._leases.values():
            lease.release("release")

    @contextmanager
    def _using(self) -> Iterator[None]:
        """One run or call in progress; the leases return their unused units when the last one ends."""
        with self._lock:
            self._users += 1
        try:
            yield
        finally:
            with self._lock:
                self._users -= 1
                last = self._users == 0
            if last:
                self._release_leases()

    def _pool(self, backend_name: str) -> ThreadPoolExecutor:
        with self._lock:
            if self._closed:
                raise VlmConfigError("the VLM client is closed")
            pool = self._pools.get(backend_name)
            if pool is None:
                pool = ThreadPoolExecutor(
                    max_workers=self.settings.backends[backend_name].max_concurrency,
                    thread_name_prefix=f"vlm-client-{backend_name}",
                )
                self._pools[backend_name] = pool
            return pool

    def _draw(self, backend: BackendSettings, request_id: str, kind: str) -> int:
        """Count one attempt in the ledger (a block lease, or one object), before the send slot is taken."""
        lease = self._leases.get(backend.name)
        if lease is None:
            return self._ledger.admit(backend, request_id, kind).count
        if backend.budget is None or backend.budget == 0:
            return self._ledger.admit(backend, request_id, kind).count  # raises the named budget error
        return lease.draw(request_id, kind)

    def __enter__(self) -> VlmClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def run_warnings(self) -> list[tuple[str, ClientWarning]]:
        """Every distinct warning of this client's life, once each, as (backend, warning)."""
        with self._lock:
            return list(self._run_warnings)

    def call(self, request: VlmRequest) -> VlmResult:
        """One request; every error is raised as its named exception."""
        role = self._role(request.role)
        tally = _Tally()
        with self._using():
            try:
                if self._needs_probe(role.name):
                    return self._probe(request, tally)[1]
                return self._execute(request, self._plan_for(role.name), tally)
            except _Stopped as stopped:
                raise stopped.error from None

    def run(self, requests: Sequence[VlmRequest]) -> list[Outcome]:
        """All requests, concurrently, in input order. A named error stops only its request.

        **Circuit breaker.** A spent budget, a final rate-limit (429) answer or a refused key (401, 402, 403) stops
        the backend for the client's life: its remaining requests are not sent and come back with that error and
        `attempts_sent` 0 (P2-1); every counted call is paid with budget, so none is spent on what cannot succeed.
        The breaker is read right before every count (so a request that starts after a trip is neither counted nor
        sent) and again before the send, after admission: a request that was admitted when another one
        tripped it for a *provider* reason (429, 401, 402, 403) stays counted (no refunds, decision 121) but is not
        sent (N-4). A trip by the *budget* does not withhold it: an admitted attempt is inside the budget, so it is
        sent (R-C). Only an attempt that has already passed that last check before the trip can still leave: at
        most one per backend slot.
        A role whose probe failed does not send its other requests: they come back with the probe's error.
        An exception nobody planned for is that request's `UnexpectedFailure`, never an abort of the run.

        It is `dispatch` over the whole list: an interrupt drains what is in flight (paid) and sends nothing else."""
        outcomes: list[Outcome | None] = [None] * len(requests)
        with self.dispatch(requests, buffer=max(1, len(requests))) as d:
            for pos, out in d:
                outcomes[pos] = out
        return [o for o in outcomes if o is not None]

    @contextmanager
    def dispatch(self, requests: Iterable[VlmRequest], *, buffer: int) -> Iterator[Dispatch]:
        """A sliding window over `requests` (T-RESOPT-VLM, decision 296): see `Dispatch`. On leaving the block, by
        any path, nothing more is sent and every request in flight is waited for (`Dispatch.drain`; a caller that
        must keep those outcomes calls `drain` itself first). A teardown cutoff a drain met is raised here, or named
        on the error already leaving the block (T-HANG F4a)."""
        d = Dispatch(self, requests, buffer)
        with self._using():
            try:
                yield d
            except BaseException as exc:
                teardown.exit_settled(exc, d.settle)
                raise
            d.settle()

    # ---- one request, errors caught ----------------------------------------------------------------------------
    def _guard(self, request: VlmRequest, *, probe: bool) -> Outcome:
        backend_name = ""
        tally = _Tally()
        try:
            role = self._role(request.role)
            backend_name = role.backend
            self._raise_if_stopped(backend_name)
            if probe:
                result = self._probe(request, tally)[1]
            else:
                result = self._execute(request, self._plan_for(role.name), tally)
            return Outcome(request.request_id, result, None, tally.sent)
        except _Stopped as stopped:
            return Outcome(request.request_id, None, stopped.error, tally.sent)
        except VlmError as exc:
            self._maybe_stop(backend_name, exc)
            return Outcome(request.request_id, None, exc, tally.sent)
        except Exception as exc:  # one request's bug must not abort the run or waste the others (P2-2)
            return Outcome(request.request_id, None, self._unexpected(exc, backend_name), tally.sent)

    def _unexpected(self, exc: Exception, backend_name: str | None) -> UnexpectedFailure:
        secret = self._secrets.get(backend_name) if backend_name else None
        # the one total conversion (decision 523): an exact `str`, so a `str` subclass cannot slip past the scrub
        return UnexpectedFailure(redact_cut(converted_text(exc), secret))

    def _raise_if_stopped(self, backend_name: str, *, admitted: bool = False) -> None:
        """Raise `_Stopped` when the breaker has tripped for this backend.

        `admitted` is the check made after the ledger counted the attempt. A spent budget does not withhold such an
        attempt: by the ledger's proof it was admitted inside the budget (it may be the very call that used the last
        unit), and the trip came from another request that found none left (R-C). A refusing provider (quota, key)
        still withholds it: sending would only waste the counted call."""
        with self._lock:
            why = self._stopped.get(backend_name)
        if why is not None and not (admitted and isinstance(why, BudgetExhausted)):
            raise _Stopped(why)

    def _maybe_stop(self, backend_name: str, exc: VlmError) -> None:
        """The circuit breaker: errors after which another send to this backend can only waste budget.

        The first reason is kept, except that a provider stop (quota, refused key) replaces a stored `BudgetExhausted`,
        never the other way round: the reason decides whether an admitted attempt is still sent
        (`_raise_if_stopped(admitted=True)`), and a budget trip must not hide a provider that refuses us."""
        final = isinstance(exc, BudgetExhausted | QuotaExhausted) or (
            isinstance(exc, ProviderRejected) and exc.status in BACKEND_STOP_STATUSES
        )
        if final and backend_name:
            with self._lock:
                held = self._stopped.get(backend_name)
                if held is None or (
                    isinstance(held, BudgetExhausted) and not isinstance(exc, BudgetExhausted)
                ):
                    self._stopped[backend_name] = exc

    def _role(self, name: str) -> RoleSettings:
        try:
            return self.settings.roles[name]
        except KeyError:
            raise VlmConfigError(
                f"request role {name!r} is not one of the roles this client was built for"
            ) from None

    # ---- plans and the probe --------------------------------------------------------------------------------------
    def _needs_probe(self, role_name: str) -> bool:
        with self._lock:
            known = role_name in self._plans
        if known:
            return False
        role = self.settings.roles[role_name]
        backend = self.settings.backends[role.backend]
        if not backend.capability_probe:
            return False
        shape = self._shape(role, backend)
        record = self._ledger.load_probe(backend, shape)  # a stored probe is reused, no call is spent
        if record is not None:
            with self._lock:
                self._plans[role_name] = self._plan_from_record(role, record)
            return False
        return True

    def _initial_plan(self, role: RoleSettings, backend: BackendSettings, shape: str) -> Plan:
        return _initial_plan(role, backend, shape)

    def _plan_from_record(self, role: RoleSettings, rec: ProbeRecord) -> Plan:
        allowed = {
            MODE_FIRST_TOKEN: {MODE_FIRST_TOKEN, MODE_STRUCTURED},
            MODE_STRUCTURED: {MODE_STRUCTURED},
            MODE_GENERATE: {MODE_GENERATE},
        }[role.mode]
        if rec.mode not in allowed:
            raise LedgerError(
                f"the stored probe record of role {role.name!r} has the mode {rec.mode!r}, which this role cannot use"
            )
        fallback = role.mode == MODE_FIRST_TOKEN and rec.mode == MODE_STRUCTURED
        return Plan(rec.mode, fallback, rec.logprobs, dict(rec.dropped), rec.shape, probed=True)

    def _plan_for(self, role_name: str) -> Plan:
        role = self._role(role_name)
        backend = self.settings.backends[role.backend]
        with self._lock:
            plan = self._plans.get(role_name)
            if plan is None:
                if backend.capability_probe:
                    raise VlmConfigError(
                        f"role {role_name!r} has no probe result yet: send its first request through run() "
                        "(the probe is that first request)"
                    )
                plan = self._initial_plan(role, backend, self._shape(role, backend))
                self._plans[role_name] = plan
            return plan

    def _probe(self, request: VlmRequest, tally: _Tally) -> tuple[Plan, VlmResult]:
        """The first real request of a role, run with capability inspection. Returns the plan and its result."""
        role = self._role(request.role)
        backend = self.settings.backends[role.backend]
        with self._role_locks[role.name]:
            with self._lock:
                existing = self._plans.get(role.name)
            if existing is not None:  # another thread finished the probe
                return existing, self._execute(request, existing, tally)
            plan = self._initial_plan(role, backend, self._shape(role, backend))
            with self._lock:
                plan.dropped.update(self._learned.get(role.name, {}))  # a failed earlier probe's drops
            try:
                result = self._execute(request, plan, tally, probe=True)
            except _NoLogprobs:
                plan.mode, plan.fallback, plan.logprobs = MODE_STRUCTURED, True, False
                result = self._execute(request, plan, tally, probe=True)
            plan.probed = True
            self._save_probe(backend, plan)
            with self._lock:
                self._plans[role.name] = plan
            return plan, result

    def _save_probe(self, backend: BackendSettings, plan: Plan) -> None:
        if not backend.capability_probe:
            return
        self._ledger.save_probe(
            backend,
            ProbeRecord(
                shape=plan.shape,
                backend=backend.name,
                provider=backend.provider,
                model_id=backend.model_id,
                mode=plan.mode,
                logprobs=plan.logprobs,
                dropped=dict(plan.dropped),
            ),
        )

    def _shape(self, role: RoleSettings, backend: BackendSettings) -> str:
        """The configured request, before any field is dropped: the key of a stored probe record."""
        return hashlib.sha256(
            _canonical(self._hash_doc(role, backend, role.mode, role.max_tokens, {}))
        ).hexdigest()[:32]

    def _hash_doc(
        self,
        role: RoleSettings,
        backend: BackendSettings,
        mode: str,
        max_tokens: int,
        dropped: Mapping[str, str],
    ) -> dict[str, Any]:
        image = (
            None
            if role.image is None
            else {
                "max_side": self.settings.image_max_side,
                "resample": self.settings.image_resample,
                "format": role.image.format,
                "jpeg_quality": role.image.jpeg_quality,
                "transport": role.image.transport,
            }
        )
        backend_doc: dict[str, Any] = {
            "provider": backend.provider,
            "dialect": backend.dialect,
            "model_id": backend.model_id,
            "revision": backend.model_revision,
            # T-LOGPROBFB: what the backend says about logprobs decides the mode, so a stored probe record of one
            # value is never read under another; the structured limit changes what a structured request asks for
            "logprobs": backend.logprobs,
            "structured_max_tokens": backend.structured_max_tokens,
            "thinking_off_wire": backend.thinking_off_wire,
            "sampling_fields": sorted(backend.sampling_fields),
        }
        if role.image is not None:
            backend_doc["accepted_image_formats"] = sorted(backend.accepted_image_formats or ())
        return {
            "role": role.name,
            "prompt_id": role.prompt_id,
            "mode": mode,
            "max_tokens": max_tokens,
            "image": image,
            "sampling": dict(role.sampling),
            "logprobs": dict(role.logprobs),
            "reasoning": dict(role.reasoning),
            "output": dict(role.output),
            "backend": backend_doc,
            "extra_body": dict(backend.extra_body),
            "extra_header_names": sorted(backend.extra_headers),
            "dropped": sorted(dropped),
        }

    # ---- one request: prepare, build, admit, send, retry, parse ---------------------------------------------------
    def _check_images(self, request: VlmRequest, role: RoleSettings) -> None:
        """The ordered `images` form (T-CTXGEN): only for a `generate` role that sends images, never together with
        `image`, one non-empty label per image and no or one path per image. A scoring request keeps the one-image
        form, so a calibrated `request_hash` never depends on the images (contracts/vlm-request.md rule 5)."""
        rid = request.request_id
        if not request.images:
            if request.image_labels or request.image_paths:
                raise VlmConfigError(f"request {rid!r}: image_labels and image_paths need the images form")
            return
        if role.image is None:
            raise VlmConfigError(f"role {role.name!r} is text only; the request carries images")
        if role.mode != MODE_GENERATE:
            raise VlmConfigError(
                f"request {rid!r}: several images go only in a generate request; role {role.name!r} is "
                f"{role.mode}, whose calibration is bound to the one-image request"
            )
        if request.image is not None or request.image_path is not None:
            raise VlmConfigError(f"request {rid!r}: carries both image and images; use one form")
        n = len(request.images)
        if len(request.image_labels) != n or not all(
            isinstance(label, str) and label.strip() for label in request.image_labels
        ):
            raise VlmConfigError(f"request {rid!r}: needs one non-empty label per image ({n} image(s))")
        if request.image_paths and len(request.image_paths) != n:
            raise VlmConfigError(
                f"request {rid!r}: image_paths needs one entry per image ({n} image(s)) or none"
            )

    def _prepare_many(
        self, request: VlmRequest, role: RoleSettings, adapter: Adapter
    ) -> tuple[LabelledImage, ...]:
        paths = request.image_paths or (None,) * len(request.images)
        return tuple(
            LabelledImage(label, self._prepare_data(data, role, adapter), path)
            for data, label, path in zip(request.images, request.image_labels, paths, strict=True)
        )

    @staticmethod
    def _check_size(request: VlmRequest, backend: BackendSettings, prepared: Sequence[PreparedImage]) -> None:
        """Refuse, before anything is counted or sent, a request whose prepared images sum to more bytes than the
        backend takes (N198: the providers' limits are request sizes; the bytes are counted before base64)."""
        if not prepared:
            return
        if backend.max_request_image_bytes is None:
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.max_request_image_bytes: missing from the profile"
            )
        total = sum(len(p.data) for p in prepared)
        if total > backend.max_request_image_bytes:
            raise RequestTooLarge(
                f"request {request.request_id!r}: {len(prepared)} image(s) of {total} bytes exceed "
                f"vlm.backends.{backend.name}.max_request_image_bytes ({backend.max_request_image_bytes})"
            )

    def _prepare(self, request: VlmRequest, role: RoleSettings, adapter: Adapter) -> PreparedImage | None:
        if role.image is None:
            if request.image is not None:
                raise VlmConfigError(f"role {role.name!r} is text only; the request carries an image")
            return None
        if request.image is None:
            if request.images:  # the ordered form, prepared by `_prepare_many`
                return None
            raise VlmConfigError(f"role {role.name!r} sends an image; the request carries none")
        return self._prepare_data(request.image, role, adapter)

    def _prepare_data(self, data: bytes, role: RoleSettings, adapter: Adapter) -> PreparedImage:
        image = role.image
        assert image is not None
        s = self.settings
        raw_accepted = s.backends[role.backend].accepted_image_formats
        if s.image_resample is None or s.max_image_pixels is None or raw_accepted is None:
            raise VlmConfigError(
                f"role {role.name!r} sends images, which needs vlm.image_resample, "
                f"integrity.max_image_pixels and vlm.backends.{role.backend}.accepted_image_formats"
            )
        accepted = tuple(sorted(raw_accepted))
        resample = s.image_resample
        max_pixels = s.max_image_pixels
        # the memo key holds every argument below, so a hit is what this call would build (T-RESOPT-VLM)
        prepared = self.memo.get(
            data,
            (
                s.image_max_side,
                resample,
                max_pixels,
                image.format,
                image.jpeg_quality,
                accepted,
            ),
            lambda: prepare_image(
                data,
                max_side=s.image_max_side,
                resample=resample,
                max_image_pixels=max_pixels,
                fmt=image.format,
                jpeg_quality=image.jpeg_quality,
                accepted=frozenset(accepted),
            ),
        )
        if adapter.media_types is not None and prepared.mime not in adapter.media_types:
            raise ImageError(f"{prepared.mime} is not an image type the {adapter.provider} API accepts")
        return prepared

    def _execute(self, request: VlmRequest, plan: Plan, tally: _Tally, *, probe: bool = False) -> VlmResult:
        role = self._role(request.role)
        backend = self.settings.backends[role.backend]
        adapter = self._adapters[backend.name]
        if plan.mode != MODE_GENERATE and not request.answer_letters:
            raise VlmConfigError(
                f"request {request.request_id!r}: answer_letters are needed for the {plan.mode} mode"
            )
        self._check_images(request, role)
        image = self._prepare(request, role, adapter)
        many = self._prepare_many(request, role, adapter)
        self._check_size(request, backend, [image] if image is not None else [m.image for m in many])
        schema, schema_hash = self._schemas.get(role.output["schema_id"], ({}, ""))
        if plan.mode == MODE_FIRST_TOKEN:
            output_format, max_tokens, want_logprobs, schema_use = "none", role.max_tokens, True, None
            prompt = request.prompt_text
        elif plan.mode == MODE_STRUCTURED:
            fallback = plan.fallback
            output_format = "json_schema"
            max_tokens = backend.structured_max_tokens  # one limit for every structured request (T-LOGPROBFB)
            want_logprobs, schema_use = False, schema
            prompt = (
                (request.fallback_prompt_text or request.prompt_text) if fallback else request.prompt_text
            )
        else:
            output_format = str(role.output["format"])
            max_tokens, want_logprobs = role.max_tokens, bool(role.logprobs["enabled"])
            schema_use = schema if output_format == "json_schema" else None
            prompt = request.prompt_text
        started = self._clock()
        attempts = transient = rejected_fields = 0
        first_fields: int | None = None
        built: BuiltRequest
        while True:
            self._raise_if_stopped(
                backend.name
            )  # another request may have found the budget spent or the key refused
            with self._lock:
                dropped_now = dict(plan.dropped)
            inp = BuildInput(
                backend=backend,
                role=role,
                image=image,
                image_path=request.image_path,
                prompt_text=prompt,
                effective_mode=plan.mode,
                max_tokens=max_tokens,
                logprobs_requested=want_logprobs,
                output_format=output_format,
                schema=schema_use,
                schema_name=role.output["schema_id"],
                dropped=dropped_now,
                images=many,
            )
            built = adapter.build(inp)
            if first_fields is None:
                first_fields = len(built.wire_to_field)
            if want_logprobs and "logprobs.enabled" in built.dropped:
                self._no_logprobs(probe, backend, "the provider rejected the logprobs field")
            index, base = self._next_base(backend)
            url = adapter.endpoint(backend, base)
            kind = "probe" if probe else ("retry" if attempts else "request")
            # T-RESOPT-VLM: the ledger counts the attempt BEFORE the send slot is taken, so its storage I/O never holds
            # a slot (a block lease draws with no I/O at all; `admission.block_calls`). The breaker is read right before
            # the count (PM 2026-11-17): a request that reached this point after a provider or budget trip, e.g. one
            # that waited for a pool worker behind the tripping request, is neither counted nor sent.
            self._raise_if_stopped(backend.name)
            budget_used = self._draw(backend, request.request_id, kind)
            attempts += 1
            with self._slots[backend.name]:
                payload = json.dumps(built.body, ensure_ascii=False, allow_nan=False).encode("utf-8")
                # Admission takes time (storage I/O), and a request may wait for the slot: a request in another slot
                # may have tripped the breaker in the meantime. After a provider trip the attempt is counted (no
                # refunds, decision 121) but not sent: it comes back unsent with the breaker's error (N-4). After a
                # budget trip it is sent (R-C).
                self._raise_if_stopped(backend.name, admitted=True)
                tally.sent += 1  # counted by the ledger above; from here the attempt leaves the client
                try:
                    resp = self._transport.post(
                        url,
                        built.headers,
                        payload,
                        timeout_s=backend.timeout_s,
                        secret=self._secrets[backend.name],
                        auth=built.auth,
                    )
                except TransportError as exc:
                    resp = None
                    transport_error: TransportError | None = exc
                else:
                    transport_error = None
                wait = 0.0
                if resp is not None and not 200 <= resp.status < 300:
                    # A final answer trips the breaker while this request still holds the slot: the request that
                    # takes the slot next sees it stopped (tripping after the release would let it send once more).
                    doc = self._json_or_none(resp)
                    message = self._short(error_text(doc, resp), self._secrets[backend.name])
                    try:
                        if resp.status in TRANSIENT_STATUSES:
                            wait = self._retry_wait(
                                backend, request.request_id, transient + 1, resp, message, attempts
                            )
                        elif resp.status in BACKEND_STOP_STATUSES:
                            raise ProviderRejected(
                                f"{backend.name}: HTTP {resp.status}: {message}", status=resp.status
                            )
                    except VlmError as exc:
                        self._maybe_stop(backend.name, exc)
                        raise
            if transport_error is not None:
                if transient < backend.retries_max:
                    transient += 1
                    self._sleep_for(self._delay(backend, request.request_id, transient, 0.0))
                    continue
                raise ProviderUnavailable(
                    f"{backend.name}: {transport_error} after {attempts} attempt(s)",
                    status=None,
                    attempts=attempts,
                ) from None
            assert resp is not None
            if 200 <= resp.status < 300:
                break
            if resp.status in TRANSIENT_STATUSES:
                transient += 1
                self._sleep_for(wait)  # computed above, inside the slot
                continue
            # The bound is the field count of the FIRST build: `wire_to_field` shrinks with every drop, and testing it
            # against the shrinking map ended a request after a few drops with the last 400 unread (row8b-route-2).
            if resp.status == 400 and rejected_fields < first_fields:
                wire = named_field(
                    doc, [w for w, f in built.wire_to_field.items() if f not in built.required_fields]
                )
                if wire is not None:
                    profile_field = built.wire_to_field[wire]
                    self._learn_drop(
                        backend, role.name, plan, profile_field, f"the provider rejected it: {message}"
                    )
                    rejected_fields += 1
                    continue
            raise ProviderRejected(
                f"{backend.name}: HTTP {resp.status}: {message}", status=resp.status, detail=message
            )
        latency_ms = (self._clock() - started) * 1000.0
        return self._result(
            request,
            role,
            backend,
            adapter,
            plan,
            built,
            resp,
            image,
            budget_used,
            attempts,
            index,
            latency_ms,
            probe,
            schema_hash=schema_hash,
            many=many,
        )

    # ---- result -------------------------------------------------------------------------------------------------
    def _result(
        self,
        request: VlmRequest,
        role: RoleSettings,
        backend: BackendSettings,
        adapter: Adapter,
        plan: Plan,
        built: BuiltRequest,
        resp: HttpResponse,
        image: PreparedImage | None,
        budget_used: int,
        attempts: int,
        index: int,
        latency_ms: float,
        probe: bool,
        *,
        schema_hash: str,
        many: tuple[LabelledImage, ...] = (),
    ) -> VlmResult:
        secret = self._secrets[backend.name]
        doc = self._json_or_none(resp)
        if doc is None:
            raise MalformedResponse(f"{backend.name}: the answer is not JSON")
        try:
            parsed = adapter.parse(doc)
        except MalformedResponse as exc:
            raise MalformedResponse(f"{backend.name}: {exc}") from None
        except (
            Exception
        ) as exc:  # a body shape no parser expected: this request's outcome, never an escape (P2-2)
            raise MalformedResponse(
                f"{backend.name}: the answer could not be read ({type(exc).__name__})"
            ) from None
        warnings: list[ClientWarning] = [
            ClientWarning(PARAM_UNSUPPORTED, f, reason) for f, reason in sorted(built.dropped.items())
        ]
        warnings.extend(
            ClientWarning(PARAM_OVERRIDDEN, path, f"replaces {what}")
            for path, what in sorted(built.overridden.items())
        )
        if image is not None:
            warnings.extend(image.warnings)
        for item in many:
            warnings.extend(item.image.warnings)
        if plan.fallback:
            warnings.append(
                ClientWarning(
                    SCORING_FALLBACK,
                    None,
                    "no token logprobs from this provider and model: the structured answer is used and needs its own calibration",
                )
            )
        status, first, structured, text, parsed_json = OK, None, None, parsed.text, None
        if parsed.refused:
            status = REFUSED
            warnings.append(
                ClientWarning(
                    PROVIDER_REFUSED,
                    None,
                    f"the provider declined to answer ({self._short(parsed.refusal_reason or '', secret)})",
                )
            )
        elif plan.mode == MODE_FIRST_TOKEN:
            if parsed.entries is None:
                self._no_logprobs(probe, backend, "the response carries no token logprobs")
            assert parsed.entries is not None and parsed.first_token is not None
            first = scoring.score_letters(
                scrub(parsed.first_token, secret),
                [(scrub(token, secret), lp) for token, lp in parsed.entries],
                request.answer_letters,
            )
            if first is None:
                status = NON_LETTER_FIRST_TOKEN  # counted, not retried
        elif plan.mode == MODE_STRUCTURED:
            schema, _ = self._schemas[role.output["schema_id"]]
            try:
                structured = scoring.structured_answer(text or "", schema, request.answer_letters)
            except scoring.SchemaInvalid:
                status = SCHEMA_INVALID  # recorded, never repaired
        else:
            if role.output["format"] != "none" and role.output["validate_response"]:
                schema, _ = self._schemas[role.output["schema_id"]]
                try:
                    parsed_json = scoring.parse_json(text or "")
                    if role.output["format"] == "json_schema":
                        scoring.validate_against(parsed_json, schema)
                except scoring.SchemaInvalid:
                    status, parsed_json = SCHEMA_INVALID, None
        for w in warnings:
            self._warn_once(backend.name, w)
        effective_max = backend.structured_max_tokens if plan.mode == MODE_STRUCTURED else role.max_tokens
        hash_doc = self._hash_doc(role, backend, plan.mode, effective_max, built.dropped)
        # the ordered form only (a generate request, never calibrated): the one-image hash is unchanged
        if many:
            hash_doc["images"] = [
                {"label": m.label, "sha256": hashlib.sha256(m.image.data).hexdigest()} for m in many
            ]
        request_hash = hashlib.sha256(_canonical(hash_doc)).hexdigest()
        try:
            raw = scrub(doc, secret)
            parsed_clean = scrub(parsed_json, secret)
        except RecursionError:  # parsed, but nested too deeply to copy: the record cannot be made safely
            raise MalformedResponse(f"{backend.name}: the answer is nested too deeply") from None
        return VlmResult(
            request_id=request.request_id,
            role=role.name,
            backend=backend.name,
            provider=backend.provider,
            model_id=backend.model_id,
            scoring_mode=plan.mode,
            status=status,
            first_token=first,
            structured=structured,
            text=scrub(text, secret),
            parsed=parsed_clean,
            warnings=tuple(warnings),
            request_hash=request_hash,
            latency_ms=latency_ms,
            attempts=attempts,
            endpoint_index=index,
            usage=scrub(parsed.usage, secret),
            tokens=parsed.tokens,  # integers only: nothing to scrub
            budget_used=budget_used,
            probe=probe,
            raw={"body": raw, "schema_hash": schema_hash} if schema_hash else {"body": raw},
            image_sent=None
            if image is None
            else SentImage(image.mime, image.width, image.height, len(image.data), image.resized),
            images_sent=tuple(
                SentImage(p.mime, p.width, p.height, len(p.data), p.resized) for p in (m.image for m in many)
            ),
        )

    def _no_logprobs(self, probe: bool, backend: BackendSettings, why: str) -> None:
        # Only a backend the profile marks `probe` may switch to the structured answer, and only at its probe request:
        # `supported` is a statement of the user that this model returns logprobs, so a response without them is refused
        if probe and backend.logprobs == "probe":
            raise _NoLogprobs(why)
        raise CapabilityMismatch(
            f"{why}, but this run decided on first-token scoring: the mode is never switched silently "
            "(two modes must not mix in one calibration). Set vlm.backends.<n>.logprobs to probe or unsupported, "
            "or set the role to structured_answer."
        )

    # ---- helpers --------------------------------------------------------------------------------------------------
    def _next_base(self, backend: BackendSettings) -> tuple[int, str | None]:
        if not backend.base_urls:
            return 0, None
        i = next(self._rotor[backend.name]) % len(backend.base_urls)
        return i, backend.base_urls[i]

    def _retry_wait(
        self,
        backend: BackendSettings,
        request_id: str,
        retry_no: int,
        resp: HttpResponse,
        message: str,
        attempts: int,
    ) -> float:
        """The wait before retry number `retry_no` of a transient status, or the error that ends the request.

        Ends without another send (and so without another counted call) when: the answer is a 429 with no
        `Retry-After` and the profile says such a 429 is final (N127: an Anthropic spend-cap 429 has none and keeps
        failing); the `Retry-After` is longer than `retries.max_retry_after_s` (waiting less would just spend a call
        on an answer the server said to hold back); or the retries are used up. A 429 ends as `QuotaExhausted`,
        which also stops the backend (`_maybe_stop`)."""
        hint = resp.headers.get("retry-after")
        seconds = _retry_after_seconds(hint)
        err_cls = QuotaExhausted if resp.status == 429 else ProviderUnavailable
        head = f"{backend.name}: HTTP {resp.status}"

        def give_up(why: str) -> NoReturn:
            raise err_cls(f"{head} {why}: {message}", status=resp.status, attempts=attempts)

        if resp.status == 429 and hint is None and not backend.retry_429_without_retry_after:
            give_up("with no Retry-After is final (retries.retry_429_without_retry_after is false)")
        if seconds is not None and seconds > backend.max_retry_after_s:
            give_up(
                f"asks to wait {seconds:g} s, longer than retries.max_retry_after_s ({backend.max_retry_after_s:g} s)"
            )
        if retry_no > backend.retries_max:
            give_up(f"after {attempts} attempt(s)")
        return self._delay(backend, request_id, retry_no, seconds or 0.0)

    @staticmethod
    def _delay(backend: BackendSettings, request_id: str, retry_no: int, floor: float) -> float:
        """The wait before a retry: the backoff of the profile's `retries.backoff_shape` (`BackendSettings.retry_backoff`:
        linear `backoff_s * retry_no` or exponential `backoff_s * 2 ** (retry_no - 1)`), or the server's `Retry-After`
        when that is longer, spread by the profile's jitter. The spread is a hash of (request id, retry number): the
        same request always waits the same, different requests and processes wait differently (no random source)."""
        base = max(backend.retry_backoff(retry_no), floor)
        digest = hashlib.sha256(f"{request_id}\x00{retry_no}".encode()).digest()
        spread = int.from_bytes(digest[:8], "big") / 2**64
        return base * (1.0 + backend.jitter * spread)

    def _sleep_for(self, delay: float) -> None:
        if delay > 0:
            self._sleep(delay)

    def _learn_drop(
        self, backend: BackendSettings, role_name: str, plan: Plan, profile_field: str, reason: str
    ) -> None:
        with self._lock:
            plan.dropped[profile_field] = reason
            # kept for the client's life even when the plan is never stored (a failed first request): the next
            # probe of the role starts from these drops and does not pay for the same 400 again
            self._learned.setdefault(role_name, {})[profile_field] = reason
        self._warn_once(backend.name, ClientWarning(PARAM_UNSUPPORTED, profile_field, reason))
        if plan.probed:
            self._save_probe(backend, plan)

    def _warn_once(self, backend_name: str, w: ClientWarning) -> None:
        key = (backend_name, w.code, w.field or "")
        with self._lock:
            if key in self._warned:
                return
            self._warned.add(key)
            self._run_warnings.append((backend_name, w))
        log.warning("%s %s %s: %s", backend_name, w.code, w.field or "-", w.message)

    @staticmethod
    def _json_or_none(resp: HttpResponse) -> Any:
        try:
            return json.loads(resp.body.decode("utf-8"), parse_constant=_reject_constant)
        except (
            ValueError,
            UnicodeDecodeError,
            RecursionError,
        ):  # not JSON, or nested deeper than the parser allows
            return None

    @staticmethod
    def _short(text: str, secret: Secret | None) -> str:
        """Provider text for an error or a record: scrubbed whole first, then cut, then no key start at the end."""
        return redact_cut(text, secret)


def _retry_after_seconds(value: str | None) -> float | None:
    """`Retry-After` as seconds when it is the delta-seconds form; None when absent, an HTTP-date (not read: it needs
    the server's clock, so the backoff applies) or unusable (assumption: header semantics, contracts/vlm-request.md)."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return None if seconds != seconds else max(seconds, 0.0)


def _reject_constant(name: str) -> Any:
    raise ValueError(f"the JSON constant {name} is not allowed")


def error_text(doc: Any, resp: HttpResponse) -> str:
    """The provider's own message when the body has one; else the raw body as text. The WHOLE text is returned: the
    caller scrubs it and only then cuts it (a cut made first could split the key so that no scrub matches: P1-1)."""
    if isinstance(doc, dict):
        err = doc.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return str(err["message"])
        if isinstance(err, str):
            return err
    return resp.body.decode("utf-8", errors="replace")


_PROBE_RUNNING, _PROBE_DONE = "running", "done"


class Dispatch:
    """A sliding window over a lazy iterable of requests (T-RESOPT-VLM, decision 296).

    Iterating yields `(position, Outcome)` in completion order, position = the request's index in the iterable. Each
    backend runs its requests on the client's long-lived pool of `max_concurrency` workers: the moment one finishes,
    the next buffered request of that backend starts (no wave, no barrier; one backend's full slots never hold up
    another's). At most `buffer` requests are pulled ahead of those in flight (a profile bound, `vlm.stage.
    prefetch_requests` for S7). The first request of a role that needs a probe runs alone for that role (the role's
    other requests wait in the buffer, the other roles go on); a failed probe ends its role's requests unsent with
    the probe's error, as `run` always did.

    `stop()` pulls nothing more and drops the buffered requests (never admitted, never sent: `dropped` lists their
    positions); `drain()` also waits for every request in flight and returns the outcomes not yet yielded, so a
    caller can store every paid answer on any exit path. `peak` (per backend) and `idle_waits` (waits with a free slot
    while the iterable still had requests and no probe gated them) are the in-flight log of decision 296.

    T-HANG F4a: a request's own bound (`vlm.backends.<n>.timeout_s`) starts only at its send, after ledger admission
    (storage I/O), so the owner never waits on it alone. Every wait for requests in flight has no cutoff until a stop
    is recorded, then ends at stop + the published `runtime.teardown_timeout_s` (decision 467): the requests finished
    by then are kept (yielded, or returned by `drain` for the caller to store), the others are abandoned (an
    `Abandoned` row; their positions in `abandoned`) and `Cancelled` is raised. No clock or no stop: as before."""

    def __init__(self, client: VlmClient, requests: Iterable[VlmRequest], buffer: int) -> None:
        if isinstance(buffer, bool) or not isinstance(buffer, int) or buffer < 1:
            raise VlmConfigError(f"the dispatch buffer must be an integer >= 1, got {buffer!r}")
        self._c = client
        self._src = iter(requests)
        self._buffer = buffer
        self._next_pos = 0
        self._exhausted = False
        self._stopped = False
        self._pending: dict[str, deque[tuple[int, VlmRequest, bool]]] = {
            name: deque() for name in client.settings.backends
        }
        self._buffered = 0
        self._ready: deque[tuple[int, Outcome]] = deque()
        self._inflight: dict[Future[Outcome], tuple[int, str, str, bool]] = {}
        self._count = dict.fromkeys(client.settings.backends, 0)
        self._probe: dict[str, str] = {}
        self._probe_error: dict[str, Exception] = {}
        self.peak = dict.fromkeys(client.settings.backends, 0)
        self._seen: set[str] = set()  # the backends this iterable has sent work to so far
        self.idle_waits = 0
        self.dropped: list[int] = []
        self.abandoned: list[int] = []  # positions given up on at a teardown cutoff (never yielded)
        self._seconds = cancel.teardown_seconds()  # the published command clock; None outside a command
        self._cutoff: BaseException | None = None  # the teardown cutoff a drain met, raised by `settle`

    @property
    def buffered(self) -> int:
        """Requests pulled from the iterable and not started yet (a caller's read-ahead shares the buffer bound)."""
        return self._buffered

    @property
    def in_flight(self) -> int:
        """Requests started and not finished yet."""
        return len(self._inflight)

    def __iter__(self) -> Dispatch:
        return self

    def __next__(self) -> tuple[int, Outcome]:
        while True:
            if self._ready:
                return self._ready.popleft()
            self._fill()
            if self._ready:
                return self._ready.popleft()
            if not self._inflight:
                if self._exhausted or self._stopped:
                    raise StopIteration
                continue
            if self._idle():
                self.idle_waits += 1
            self._await(every=False)
            for future in [f for f in self._inflight if f.done()]:
                self._finish(future)

    def stop(self) -> None:
        self._stopped = True
        for q in self._pending.values():
            self.dropped.extend(pos for pos, _, _ in q)
            q.clear()
        self._buffered = 0

    def drain(self) -> list[tuple[int, Outcome]]:
        self.stop()
        if self._inflight:
            try:
                self._await(every=True)
            except (cancel.Cancelled, teardown.OperationCutoff) as cutoff:
                # the settled outcomes are still returned (a caller stores every paid answer); `settle` raises it
                self._cutoff = self._cutoff or cutoff
            for future in list(self._inflight):
                self._finish(future)
        out = list(self._ready)
        self._ready.clear()
        return out

    def settle(self) -> None:
        """`drain` (its outcomes are dropped: a caller that keeps them drains first), then raise the teardown cutoff
        a drain met."""
        self.drain()
        if self._cutoff is not None:
            raise teardown.copy_diagnostic(self._cutoff)  # each caller raises its own copy (custody rule)

    # ---- internals ----------------------------------------------------------------------------------------------
    def _await(self, *, every: bool) -> None:
        """Wait for one (`every` False) or every request in flight. At the teardown cutoff the finished requests are
        recorded (`_ready`) and the others abandoned, then the cutoff is raised."""
        pending = list(self._inflight)
        settled = all if every else any
        try:
            teardown.await_settled(
                "VLM client",
                "requests in flight",
                lambda: settled(f.done() for f in pending),
                lambda: cancel.stop_cutoff(self._seconds),
            )
        except (cancel.Cancelled, teardown.OperationCutoff):
            for future in pending:
                if future.done():
                    self._finish(future)
                else:
                    pos, name, _, _ = self._inflight.pop(future)
                    self._count[name] -= 1
                    self.abandoned.append(pos)
            self._c._abandon(pending)
            raise

    def _fill(self) -> None:
        self._submit()
        while not self._stopped and not self._exhausted and self._buffered < self._buffer:
            try:
                request = next(self._src)
            except StopIteration:
                self._exhausted = True
                break
            pos, self._next_pos = self._next_pos, self._next_pos + 1
            self._take(pos, request)
            self._submit()

    def _take(self, pos: int, request: VlmRequest) -> None:
        c = self._c
        role = c.settings.roles.get(request.role)
        if role is None:  # `_guard` names the error; nothing is sent
            self._ready.append((pos, c._guard(request, probe=False)))
            return
        failed = self._probe_error.get(role.name)
        if failed is not None:
            self._ready.append((pos, Outcome(request.request_id, None, failed, 0)))
            return
        probe = False
        if role.name not in self._probe:
            try:
                probe = c._needs_probe(role.name)
            except Exception as exc:  # a stored probe record that cannot be used, or a bug
                err = exc if isinstance(exc, VlmError) else c._unexpected(exc, None)
                self._probe_error[role.name] = err
                self._ready.append((pos, Outcome(request.request_id, None, err, attempts_sent=0)))
                return
            self._probe[role.name] = _PROBE_RUNNING if probe else _PROBE_DONE
        self._seen.add(role.backend)
        q = self._pending[role.backend]
        if probe:
            q.appendleft((pos, request, True))
        else:
            q.append((pos, request, False))
        self._buffered += 1

    def _submit(self) -> None:
        for name, q in self._pending.items():
            width = self._c.settings.backends[name].max_concurrency
            while self._count[name] < width and q:
                k = next(
                    (
                        k
                        for k, (_, r, probe) in enumerate(q)
                        if probe or self._probe.get(r.role) == _PROBE_DONE
                    ),
                    None,
                )
                if k is None:  # every buffered request of this backend waits for its role's probe
                    break
                pos, request, probe = q[k]
                del q[k]
                self._buffered -= 1
                future = self._c._pool(name).submit(self._c._guard, request, probe=probe)
                self._c._track(future)  # its completion wakes the owner waiting on `cancel.publications`
                self._inflight[future] = (pos, name, request.role, probe)
                self._count[name] += 1
                self.peak[name] = max(self.peak[name], self._count[name])

    def _idle(self) -> bool:
        if self._stopped or self._exhausted or _PROBE_RUNNING in self._probe.values():
            return False
        settings = self._c.settings.backends
        return any(self._count[n] < settings[n].max_concurrency for n in self._seen)

    def _finish(self, future: Future[Outcome]) -> None:
        pos, name, role, probe = self._inflight.pop(future)
        self._count[name] -= 1
        out = future.result()  # `_guard` turns every Exception into the request's outcome
        # the request's own outcome comes first: a failed probe is yielded before the unsent outcomes it causes, so a
        # caller that stops on it (S7) can tell what was sent from what never was
        self._ready.append((pos, out))
        if probe:
            if out.error is None:
                self._probe[role] = _PROBE_DONE
            else:
                self._probe[role] = "failed"
                self._probe_error[role] = out.error
                for q in self._pending.values():
                    for item in [it for it in q if it[1].role == role]:
                        q.remove(item)
                        self._buffered -= 1
                        self._ready.append((item[0], Outcome(item[1].request_id, None, out.error, 0)))
