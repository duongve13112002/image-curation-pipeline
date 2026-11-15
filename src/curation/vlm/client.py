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
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, NoReturn

from . import scoring
from .adapters import get_adapter
from .adapters.base import Adapter, BuildInput, BuiltRequest, named_field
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
    TransportError,
    UnexpectedFailure,
    VlmConfigError,
    VlmError,
)
from .images import MIME_BY_NAME, PreparedImage, prepare_image
from .ledger import CallLedger, LedgerStore, ProbeRecord, StorageLedgerStore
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
        self._adapters: dict[str, Adapter] = {}
        self._secrets: dict[str, Secret | None] = {}
        self._schemas: dict[str, tuple[dict[str, Any], str]] = {}
        for backend in settings.backends.values():
            self._adapters[backend.name] = get_adapter(backend.provider)
            self._secrets[backend.name] = (
                None
                if backend.api_key_file is None
                else read_key_file(
                    settings.project_root,
                    backend.api_key_file,
                    profile_path=f"vlm.backends.{backend.name}.api_key_file",
                )
            )
        for role in settings.roles.values():
            self._check_role(role)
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

    # ---- construction checks --------------------------------------------------------------------------------
    def _check_role(self, role: RoleSettings) -> None:
        backend = self.settings.backends[role.backend]
        if (
            role.image is not None
            and role.image.transport == "file_url"
            and backend.provider != "openai_compatible"
        ):
            raise ImageTransportUnsupported(
                f"vlm.roles.{role.name}.image.transport: file_url names a path on the server's own disk, which "
                f"the {backend.provider} cloud API cannot read; use data_uri"
            )
        adapter_types = self._adapters[backend.name].media_types
        if adapter_types is not None:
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
            if schema_id not in self._schemas:
                self._schemas[schema_id] = scoring.load_schema(
                    self.settings.project_root,
                    schema_id,
                    profile_path=f"vlm.roles.{role.name}.output.schema_id",
                )
        self._dry_build(role, backend, needs_schema)

    def _dry_build(self, role: RoleSettings, backend: BackendSettings, needs_schema: bool) -> None:
        """Build the role's request once with no image and no text. Nothing is sent: the adapter raises
        `VlmConfigError` here when the profile's `extra_body` would replace a field the request cannot do without
        (the thinking-off switch, `max_tokens`, the model, the messages), so the profile is refused at construction
        and not after a counted call. It builds the form the role will send first: a first-token role on a backend
        that is `unsupported` (or whose API has no logprobs) starts on the structured answer, so that is the request
        checked (T-LOGPROBFB)."""
        schema_id = role.output["schema_id"]
        schema = self._schemas[schema_id][0] if needs_schema else None
        plan = self._initial_plan(role, backend, "")
        if plan.mode == MODE_FIRST_TOKEN:
            output_format, schema_use = "none", None
        elif plan.mode == MODE_STRUCTURED:
            output_format, schema_use = "json_schema", schema
        else:
            output_format = str(role.output["format"])
            schema_use = schema if output_format == "json_schema" else None
        self._adapters[backend.name].build(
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

    # ---- public ---------------------------------------------------------------------------------------------
    def close(self) -> None:
        if self._owns_transport:
            self._transport.close()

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
        The breaker is read before every send, after admission too: a request that was admitted when another one
        tripped it for a *provider* reason (429, 401, 402, 403) stays counted (no refunds, decision 121) but is not
        sent (N-4). A trip by the *budget* does not withhold it: an admitted attempt is inside the budget, so it is
        sent (R-C). Only an attempt that has already passed that last check before the trip can still leave: at
        most one per backend slot.
        A role whose probe failed does not send its other requests: they come back with the probe's error.
        An exception nobody planned for is that request's `UnexpectedFailure`, never an abort of the run."""
        outcomes: list[Outcome | None] = [None] * len(requests)
        first: dict[str, int] = {}
        for i, r in enumerate(requests):
            first.setdefault(r.role, i)
        probe_failed: dict[str, Exception] = {}
        for role, i in first.items():  # the probe is the first real request of a role; it runs alone, first
            if role in self.settings.roles:
                try:
                    needs = self._needs_probe(role)
                except Exception as exc:  # a stored probe record that cannot be used, or a bug
                    err = exc if isinstance(exc, VlmError) else self._unexpected(exc, None)
                    outcomes[i] = Outcome(requests[i].request_id, None, err, attempts_sent=0)
                    probe_failed[role] = err
                    continue
                if needs:
                    probe_out = self._guard(requests[i], probe=True)
                    outcomes[i] = probe_out
                    if probe_out.error is not None:
                        probe_failed[role] = probe_out.error
        pending = [i for i in range(len(requests)) if outcomes[i] is None]
        for i in list(pending):
            if requests[i].role in probe_failed:
                outcomes[i] = Outcome(requests[i].request_id, None, probe_failed[requests[i].role], 0)
                pending.remove(i)
        if pending:
            workers = sum(b.max_concurrency for b in self.settings.backends.values())
            pool = ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="vlm-client")
            try:
                futures = [(i, pool.submit(self._guard, requests[i], probe=False)) for i in pending]
                for i, future in futures:
                    outcomes[i] = future.result()
            except BaseException:  # an interrupt: what is still queued is never sent
                pool.shutdown(wait=True, cancel_futures=True)
                raise
            pool.shutdown(wait=True)
        return [o for o in outcomes if o is not None]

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
        return UnexpectedFailure(f"{type(exc).__name__}: {redact_cut(str(exc), secret)}")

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
        adapter = self._adapters[backend.name]
        if role.mode == MODE_GENERATE:
            return Plan(MODE_GENERATE, False, bool(role.logprobs["enabled"]), {}, shape)
        if role.mode == MODE_STRUCTURED:
            return Plan(MODE_STRUCTURED, False, False, {}, shape)
        # the provider's API has no token logprobs (static, N127), or the profile says this model returns none
        # (`vlm.backends.<n>.logprobs: unsupported`, T-LOGPROBFB): the structured answer from the first request, with
        # no call spent to find out
        if not adapter.supports_logprobs or backend.logprobs == "unsupported":
            return Plan(MODE_STRUCTURED, True, False, {}, shape)
        return Plan(MODE_FIRST_TOKEN, False, True, {}, shape)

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
            "backend": {
                "provider": backend.provider,
                "dialect": backend.dialect,
                "model_id": backend.model_id,
                "revision": backend.model_revision,
                "accepted_image_formats": sorted(backend.accepted_image_formats),
                # T-LOGPROBFB: what the backend says about logprobs decides the mode, so a stored probe record of one
                # value is never read under another; the structured limit changes what a structured request asks for
                "logprobs": backend.logprobs,
                "structured_max_tokens": backend.structured_max_tokens,
            },
            "extra_body": dict(backend.extra_body),
            "extra_header_names": sorted(backend.extra_headers),
            "dropped": sorted(dropped),
        }

    # ---- one request: prepare, build, admit, send, retry, parse ---------------------------------------------------
    def _prepare(self, request: VlmRequest, role: RoleSettings, adapter: Adapter) -> PreparedImage | None:
        if role.image is None:
            if request.image is not None:
                raise VlmConfigError(f"role {role.name!r} is text only; the request carries an image")
            return None
        if request.image is None:
            raise VlmConfigError(f"role {role.name!r} sends an image; the request carries none")
        prepared = prepare_image(
            request.image,
            max_side=self.settings.image_max_side,
            resample=self.settings.image_resample,
            max_image_pixels=self.settings.max_image_pixels,
            fmt=role.image.format,
            jpeg_quality=role.image.jpeg_quality,
            accepted=frozenset(self.settings.backends[role.backend].accepted_image_formats),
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
        image = self._prepare(request, role, adapter)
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
            )
            built = adapter.build(inp)
            if first_fields is None:
                first_fields = len(built.wire_to_field)
            if want_logprobs and "logprobs.enabled" in built.dropped:
                self._no_logprobs(probe, backend, "the provider rejected the logprobs field")
            index, base = self._next_base(backend)
            url = adapter.endpoint(backend, base)
            kind = "probe" if probe else ("retry" if attempts else "request")
            with self._slots[backend.name]:
                # checked again here: a request that waited for a slot while another one tripped the breaker must
                # not send (the check above ran before the wait)
                self._raise_if_stopped(backend.name)
                admission = self._ledger.admit(backend, request.request_id, kind)
                attempts += 1
                payload = json.dumps(built.body, ensure_ascii=False, allow_nan=False).encode("utf-8")
                # Admission takes time (storage I/O) and a request in another slot may have tripped the breaker in
                # the meantime. After a provider trip the attempt is counted (no refunds, decision 121) but not sent: it
                # comes back unsent with the breaker's error (N-4). After a budget trip it is sent (R-C).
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
            admission.count,
            attempts,
            index,
            latency_ms,
            probe,
            schema_hash=schema_hash,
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
        request_hash = hashlib.sha256(
            _canonical(self._hash_doc(role, backend, plan.mode, effective_max, built.dropped))
        ).hexdigest()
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
