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
from typing import Any

from . import scoring
from .adapters import get_adapter
from .adapters.base import Adapter, BuildInput, BuiltRequest, named_field
from .errors import (
    BudgetError,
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
    VlmConfigError,
    VlmError,
)
from .images import PreparedImage, prepare_image
from .ledger import CallLedger, LedgerStore, ProbeRecord, StorageLedgerStore
from .secret import Secret, read_key_file, scrub
from .settings import BackendSettings, RoleSettings, VlmSettings
from .transport import HttpResponse, Transport
from .types import (
    MODE_FIRST_TOKEN,
    MODE_GENERATE,
    MODE_STRUCTURED,
    NON_LETTER_FIRST_TOKEN,
    OK,
    PARAM_UNSUPPORTED,
    PROVIDER_REFUSED,
    REFUSED,
    SCHEMA_INVALID,
    SCORING_FALLBACK,
    ClientWarning,
    Outcome,
    VlmRequest,
    VlmResult,
)

log = logging.getLogger("curation.vlm")

# protocol-bound (N127, N129): the HTTP statuses that are worth another attempt. 408 timeout, 429 rate limit,
# 500/502/503/504 server side, 529 Anthropic overload. Every other status is final.
TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504, 529})
ERROR_TEXT_CHARS = 200
# errors raised before anything left the client: the outcome says `sent=False`
NOT_SENT = (VlmConfigError, ImageError, ImageTransportUnsupported, LedgerError, BudgetError)


class _NoLogprobs(Exception):
    """Internal: the probe request came back without logprobs; the run switches to the structured fallback."""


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
            ledger_store, settings.ledger_folder, serialize_local=serialize_local_admission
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
        self._exhausted: dict[str, BudgetExhausted] = {}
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
        if self._needs_probe(role.name):
            return self._probe(request)[1]
        return self._execute(request, self._plan_for(role.name))

    def run(self, requests: Sequence[VlmRequest]) -> list[Outcome]:
        """All requests, concurrently, in input order. A named error stops only its request; once a backend's
        budget is spent its remaining requests are not sent and come back as `BudgetExhausted` with `sent=False`.
        A role whose probe failed does not send its other requests: they come back with the probe's error."""
        outcomes: list[Outcome | None] = [None] * len(requests)
        first: dict[str, int] = {}
        for i, r in enumerate(requests):
            first.setdefault(r.role, i)
        probe_failed: dict[str, Exception] = {}
        for role, i in first.items():  # the probe is the first real request of a role; it runs alone, first
            if role in self.settings.roles:
                try:
                    needs = self._needs_probe(role)
                except VlmError as exc:  # a stored probe record that cannot be used
                    outcomes[i] = Outcome(requests[i].request_id, None, exc, sent=False)
                    probe_failed[role] = exc
                    continue
                if needs:
                    outcomes[i] = self._guard(requests[i], probe=True)
                    err = outcomes[i].error  # type: ignore[union-attr]
                    if err is not None:
                        probe_failed[role] = err
        pending = [i for i in range(len(requests)) if outcomes[i] is None]
        for i in list(pending):
            if requests[i].role in probe_failed:
                outcomes[i] = Outcome(
                    requests[i].request_id, None, probe_failed[requests[i].role], sent=False
                )
                pending.remove(i)
        if pending:
            workers = sum(b.max_concurrency for b in self.settings.backends.values())
            with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="vlm-client") as pool:
                results = pool.map(lambda j: self._guard(requests[j], probe=False), pending)
                for i, out in zip(pending, results, strict=True):
                    outcomes[i] = out
        return [o for o in outcomes if o is not None]

    # ---- one request, errors caught ----------------------------------------------------------------------------
    def _guard(self, request: VlmRequest, *, probe: bool) -> Outcome:
        backend_name = ""
        try:
            role = self._role(request.role)
            backend_name = role.backend
            with self._lock:
                spent = self._exhausted.get(backend_name)
            if spent is not None:
                return Outcome(request.request_id, None, spent, sent=False)
            if probe:
                result = self._probe(request)[1]
            else:
                result = self._execute(request, self._plan_for(role.name))
            return Outcome(request.request_id, result, None, sent=True)
        except BudgetExhausted as exc:
            with self._lock:
                self._exhausted[backend_name] = exc
            return Outcome(request.request_id, None, exc, sent=False)
        except VlmError as exc:
            return Outcome(request.request_id, None, exc, sent=not isinstance(exc, NOT_SENT))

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
        if not adapter.supports_logprobs:  # static: the provider's API has no token logprobs (N127)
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

    def _probe(self, request: VlmRequest) -> tuple[Plan, VlmResult]:
        """The first real request of a role, run with capability inspection. Returns the plan and its result."""
        role = self._role(request.role)
        backend = self.settings.backends[role.backend]
        with self._role_locks[role.name]:
            with self._lock:
                existing = self._plans.get(role.name)
            if existing is not None:  # another thread finished the probe
                return existing, self._execute(request, existing)
            plan = self._initial_plan(role, backend, self._shape(role, backend))
            try:
                result = self._execute(request, plan, probe=True)
            except _NoLogprobs:
                plan.mode, plan.fallback, plan.logprobs = MODE_STRUCTURED, True, False
                result = self._execute(request, plan, probe=True)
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
            fmt=role.image.format,
            jpeg_quality=role.image.jpeg_quality,
        )
        if adapter.media_types is not None and prepared.mime not in adapter.media_types:
            raise ImageError(f"{prepared.mime} is not an image type the {adapter.provider} API accepts")
        return prepared

    def _execute(self, request: VlmRequest, plan: Plan, *, probe: bool = False) -> VlmResult:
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
            max_tokens = backend.structured_max_tokens if fallback else role.max_tokens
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
        built: BuiltRequest
        while True:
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
            if want_logprobs and "logprobs.enabled" in built.dropped:
                self._no_logprobs(probe, "the provider rejected the logprobs field")
            index, base = self._next_base(backend)
            url = adapter.endpoint(backend, base)
            kind = "probe" if probe else ("retry" if attempts else "request")
            with self._slots[backend.name]:
                admission = self._ledger.admit(backend, request.request_id, kind)
                attempts += 1
                try:
                    resp = self._transport.post(
                        url,
                        built.headers,
                        json.dumps(built.body, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                        timeout_s=backend.timeout_s,
                        secret=self._secrets[backend.name],
                        auth=built.auth,
                    )
                except TransportError as exc:
                    resp = None
                    transport_error: TransportError | None = exc
                else:
                    transport_error = None
            if transport_error is not None:
                if transient < backend.retries_max:
                    transient += 1
                    self._backoff(backend, transient, None)
                    continue
                raise ProviderUnavailable(
                    f"{backend.name}: {transport_error} after {attempts} attempt(s)",
                    status=None,
                    attempts=attempts,
                ) from None
            assert resp is not None
            if 200 <= resp.status < 300:
                break
            doc = self._json_or_none(resp)
            message = self._short(error_text(doc, resp), self._secrets[backend.name])
            if resp.status in TRANSIENT_STATUSES:
                if transient < backend.retries_max:
                    transient += 1
                    self._backoff(backend, transient, resp.headers.get("retry-after"))
                    continue
                err_cls = QuotaExhausted if resp.status == 429 else ProviderUnavailable
                raise err_cls(
                    f"{backend.name}: HTTP {resp.status} after {attempts} attempt(s): {message}",
                    status=resp.status,
                    attempts=attempts,
                )
            if resp.status == 400 and rejected_fields < len(built.wire_to_field):
                wire = named_field(
                    doc, [w for w, f in built.wire_to_field.items() if f not in built.required_fields]
                )
                if wire is not None:
                    profile_field = built.wire_to_field[wire]
                    self._learn_drop(backend, plan, profile_field, f"the provider rejected it: {message}")
                    rejected_fields += 1
                    continue
            raise ProviderRejected(f"{backend.name}: HTTP {resp.status}: {message}", status=resp.status)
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
        warnings: list[ClientWarning] = [
            ClientWarning(PARAM_UNSUPPORTED, f, reason) for f, reason in sorted(built.dropped.items())
        ]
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
                    PROVIDER_REFUSED, None, f"the provider declined to answer ({parsed.refusal_reason})"
                )
            )
        elif plan.mode == MODE_FIRST_TOKEN:
            if parsed.entries is None:
                self._no_logprobs(probe, "the response carries no token logprobs")
            assert parsed.entries is not None and parsed.first_token is not None
            first = scoring.score_letters(parsed.first_token, parsed.entries, request.answer_letters)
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
        effective_max = backend.structured_max_tokens if plan.fallback else role.max_tokens
        request_hash = hashlib.sha256(
            _canonical(self._hash_doc(role, backend, plan.mode, effective_max, built.dropped))
        ).hexdigest()
        raw = scrub(doc, secret)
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
            parsed=scrub(parsed_json, secret),
            warnings=tuple(warnings),
            request_hash=request_hash,
            latency_ms=latency_ms,
            attempts=attempts,
            endpoint_index=index,
            usage=parsed.usage,
            budget_used=budget_used,
            probe=probe,
            raw={"body": raw, "schema_hash": schema_hash} if schema_hash else {"body": raw},
        )

    def _no_logprobs(self, probe: bool, why: str) -> None:
        if probe:
            raise _NoLogprobs(why)
        raise CapabilityMismatch(
            f"{why}, but this run decided on first-token scoring: the mode is never switched silently "
            "(two modes must not mix in one calibration). Probe again, or set the role to structured_answer."
        )

    # ---- helpers --------------------------------------------------------------------------------------------------
    def _next_base(self, backend: BackendSettings) -> tuple[int, str | None]:
        if not backend.base_urls:
            return 0, None
        i = next(self._rotor[backend.name]) % len(backend.base_urls)
        return i, backend.base_urls[i]

    def _backoff(self, backend: BackendSettings, attempt: int, retry_after: str | None) -> None:
        delay = backend.backoff_s * attempt
        if retry_after is not None:
            try:
                wanted = float(retry_after)
            except ValueError:
                wanted = 0.0  # an HTTP-date form is ignored
            if wanted == wanted and wanted > delay:
                delay = min(wanted, backend.timeout_s)  # never wait longer than one request may take
        if delay > 0:
            self._sleep(delay)

    def _learn_drop(self, backend: BackendSettings, plan: Plan, profile_field: str, reason: str) -> None:
        with self._lock:
            plan.dropped[profile_field] = reason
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
        except (ValueError, UnicodeDecodeError):
            return None

    @staticmethod
    def _short(text: str, secret: Secret | None) -> str:
        return str(scrub(text, secret))[:ERROR_TEXT_CHARS]


def _reject_constant(name: str) -> Any:
    raise ValueError(f"the JSON constant {name} is not allowed")


def error_text(doc: Any, resp: HttpResponse) -> str:
    """The provider's own message when the body has one; else a short piece of the raw body (scrubbed by the caller)."""
    if isinstance(doc, dict):
        err = doc.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return str(err["message"])
        if isinstance(err, str):
            return err
    return resp.body[:ERROR_TEXT_CHARS].decode("utf-8", errors="replace")
