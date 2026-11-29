"""Validated settings of the S7 VLM client, read from a loaded profile (`curation.profile.Config`).

Every operational value comes from the profile; a missing, mistyped, sentinel or out-of-range value is refused with
its dotted key (AGENTS.md section 5). Only the roles asked for, and the backends they bind to, are validated: a
profile may still hold sentinels in a role this run does not use (`teacher`, `relation_labeler`)."""

from __future__ import annotations

import ipaddress
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PIL import Image

from curation.profile.enums import IMAGE_FORMAT_NAMES, SAMPLING_NAMES
from curation.profile.reads import DEFAULT_ROLE_BACKEND
from curation.profile.sentinels import SENTINEL_HINTS, Sentinel
from curation.profile.waits import sleep_limit_s, wait_problem

from .errors import VlmConfigError
from .transport import READ_BACKSTOP_FACTOR

PROVIDERS = ("openai_compatible", "anthropic", "gemini")
DIALECTS = ("llama_server", "vllm", "openai_generic")
MODES = ("score_first_token", "structured_answer", "generate")
# protocol-bound: headers that carry a credential; a key never sits in the profile (AGENTS.md section 6)
SECRET_HEADER_NAMES = frozenset(
    {"authorization", "proxy-authorization", "x-api-key", "x-goog-api-key", "api-key", "cookie"}
)
FALLBACK_POLICY = "structured_answer"  # protocol-bound: the only fallback the client implements (decision 53)
# Protocol-bound: the weight field of a ledger object name holds at most 18 digits (`ledger._OBJECT_NAME`); the
# profile schema carries the same maximum (`profile/model.py`, `admission.block_calls`).
MAX_BLOCK_CALLS = 10**18 - 1
PARAM_POLICY = "warn"  # protocol-bound: the only unsupported-field policy (decision 54)
LOOPBACK_NAMES = frozenset({"localhost"})
BACKOFF_SHAPES = ("linear", "exponential")  # protocol-bound: the shapes `retry_backoff` implements (T-012b)
# protocol-bound: the three states of `vlm.backends.<n>.logprobs` (T-LOGPROBFB). Whether the model behind a backend
# returns token logprobs is a provider fact per model: `supported` (first-token scoring, a response without logprobs is
# refused), `unsupported` (the structured answer from the first request, no call spent to find out), `probe` (the first
# real request finds out and the finding is stored).
LOGPROBS_SUPPORT = ("supported", "unsupported", "probe")
# protocol-bound (user decision 327): the backend a role binds when its `backend` key is absent or null, defined once
# with the profile rules. The default is reported (`VlmSettings.role_backends`); a profile without it is refused.
DEFAULT_BACKEND = DEFAULT_ROLE_BACKEND


@dataclass(frozen=True, slots=True)
class ImageSettings:
    format: str
    jpeg_quality: int
    transport: str


@dataclass(frozen=True, slots=True)
class RoleSettings:
    name: str
    backend: str
    mode: str
    prompt_id: str
    image: ImageSettings | None
    max_tokens: int
    sampling: Mapping[str, Any]
    logprobs: Mapping[str, Any]
    reasoning: Mapping[str, Any]
    output: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class BackendSettings:
    name: str
    provider: str
    base_urls: tuple[str, ...]  # empty: the cloud adapter's own endpoint
    dialect: str | None
    api_key_file: str | None
    model_id: str
    model_revision: str | None
    extra_headers: Mapping[str, str]
    extra_body: Mapping[str, Any]
    max_concurrency: int
    timeout_s: float
    retries_max: int
    backoff_s: float
    retry_429_without_retry_after: (
        bool  # a rate-limit answer with no Retry-After: retried (True) or final (False)
    )
    max_retry_after_s: float  # the longest Retry-After waited for; a longer one gives up without another send
    jitter: float  # fraction 0..1 added to every wait, derived from the request id (no random source)
    backoff_shape: (
        str  # `linear` (backoff_s * n) or `exponential` (backoff_s * 2 ** (n - 1)): see `retry_backoff`
    )
    admission_max_tries: int  # the ledger's tries per request when contenders refuse each other (R-A, R-B)
    admission_pause_s: (
        float  # upper bound of the random pause between two admission tries, times the try number
    )
    admission_block_calls: (
        int  # ledger units reserved per admission; 1 = one object per attempt (T-RESOPT-VLM)
    )
    thinking_off_wire: (
        Mapping[str, Any] | None
    )  # the body fragment that turns thinking off (anthropic, gemini, openai_generic); None for the template dialects
    structured_max_tokens: int  # the token limit of every structured-answer request (direct or fallback)
    sampling_fields: tuple[str, ...]  # the `sampling.*` keys this backend's API takes; a role sets only these
    capability_probe: bool
    logprobs: str  # one of `LOGPROBS_SUPPORT`: does the model behind this backend return token logprobs
    accepted_image_formats: (
        tuple[str, ...] | None
    )  # sorted names the backend takes unchanged (None for text-only backends); any other format is re-encoded
    budget: int | None  # None: the profile holds a sentinel, every request is refused
    budget_sentinel: str | None
    # T-CTXGEN: the largest sum of prepared image bytes one request may carry (a provider's request-size limit, N198);
    # None for text-only backends (decision 606). A limit, not what an answer means: not in any hash.
    max_request_image_bytes: int | None

    def retry_backoff(self, retry_no: int) -> float:
        """The base wait before retry number `retry_no` (1, 2, ...), before `Retry-After` and the jitter.
        `ldexp` is exact and never builds the huge integer `2 ** n`; `_backend` has refused a profile whose longest
        wait does not fit a sleep, so this does not overflow."""
        if self.backoff_shape == "exponential":
            return math.ldexp(self.backoff_s, retry_no - 1)
        if self.backoff_shape == "linear":
            return self.backoff_s * retry_no
        raise VlmConfigError(
            f"vlm.backends.{self.name}.retries.backoff_shape: unknown shape {self.backoff_shape!r}"
        )


@dataclass(frozen=True, slots=True)
class VlmSettings:
    backends: Mapping[str, BackendSettings]
    roles: Mapping[str, RoleSettings]
    image_max_side: int | None
    image_resample: str | None  # the name of a PIL.Image.Resampling member, or None for text-only roles
    max_image_pixels: int | None  # `integrity.max_image_pixels`, applied per call; None for text-only roles
    ledger_folder: str
    project_root: Path
    image_memo_bytes: (
        int | None
    )  # bound of the prepared-image memo (sum of prepared byte lengths); 0 = off, None for text-only roles
    # decision 327: the roles whose `backend` key was absent or null, so they bind `DEFAULT_BACKEND`. Kept here and not
    # on `RoleSettings`: the S7 stage hash and answer key walk every role field, and a defaulted `main` asks the same
    # thing as a written `main`.
    defaulted_roles: frozenset[str]

    def role_backends(self) -> list[dict[str, Any]]:
        """One report line per role: the backend it used and whether that was the decision-327 default."""
        return [
            {
                "role": name,
                "backend": role.backend,
                "backend_defaulted": name in self.defaulted_roles,
            }
            for name, role in sorted(self.roles.items())
        ]

    @staticmethod
    def role_backend_line(entry: Mapping[str, Any]) -> str:
        """The one wording of a `role_backends()` entry in every run report (S7, tree, concept_context)."""
        return f"role {entry['role']}: backend {entry['backend']}" + (
            " (no backend set: vlm.backends.main, decision 327)" if entry["backend_defaulted"] else ""
        )

    @classmethod
    def from_config(cls, config: Any, project_root: Path, roles: Sequence[str]) -> VlmSettings:
        """Validate `vlm.*` for the named roles. `config` is a `curation.profile.Config` (or anything with `.get`)."""
        if not roles:
            raise VlmConfigError("vlm.roles: name at least one role to build the client for")
        role_settings: dict[str, RoleSettings] = {}
        defaulted: set[str] = set()
        for name in roles:
            role_settings[name], was_defaulted = _role(config, name)
            if was_defaulted:
                defaulted.add(name)
                if not _has(config, f"vlm.backends.{DEFAULT_BACKEND}"):
                    raise VlmConfigError(
                        f"vlm.roles.{name}.backend: absent or null binds vlm.backends.{DEFAULT_BACKEND} "
                        f"(decision 327), which the profile does not define; name a backend or add "
                        f"vlm.backends.{DEFAULT_BACKEND}"
                    )
        needs_images = any(role.image is not None for role in role_settings.values())
        backends: dict[str, BackendSettings] = {}
        for role in role_settings.values():
            if role.backend not in backends:
                backend_images = any(
                    r.image is not None for r in role_settings.values() if r.backend == role.backend
                )
                backends[role.backend] = _backend(config, role.backend, needs_images=backend_images)
        _same_model_same_budget(backends)
        _role_formats_accepted(role_settings, backends)
        _role_sampling_allowed(role_settings, backends)
        _role_generate_logprobs_allowed(role_settings, backends)
        side: int | None = None
        resample: str | None = None
        max_pixels: int | None = None
        memo_bytes: int | None = None
        if needs_images:
            side = _get(config, "vlm.image_max_side")
            if side is not None and (isinstance(side, bool) or not isinstance(side, int) or side < 1):
                raise VlmConfigError(f"vlm.image_max_side: expected null or a positive integer, got {side!r}")
            resample = _resample(_get(config, "vlm.image_resample"))
            max_pixels = _int(config, "integrity.max_image_pixels", 1)
            memo_bytes = _int(config, "vlm.image_memo_bytes", 0)
        folder = _text(config, "vlm.budget_ledger")
        return cls(
            backends=backends,
            roles=role_settings,
            image_max_side=side,
            image_resample=resample,
            max_image_pixels=max_pixels,
            ledger_folder=folder,
            project_root=Path(project_root),
            image_memo_bytes=memo_bytes,
            defaulted_roles=frozenset(defaulted),
        )


# ---- helpers ------------------------------------------------------------------------------------------------------


def _get(config: Any, path: str) -> Any:
    try:
        value = config.get(path)
    except KeyError as exc:
        raise VlmConfigError(f"{path}: missing from the profile ({exc})") from None
    if isinstance(value, Sentinel):
        raise VlmConfigError(f"{path}: holds the sentinel {value.name!r} ({SENTINEL_HINTS[value.name]})")
    return value


def _text(config: Any, path: str, *, nullable: bool = False) -> Any:
    value = _get(config, path)
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip():
        raise VlmConfigError(f"{path}: expected a non-empty string, got {value!r}")
    return value


def _int(config: Any, path: str, low: int, *, high: int | None = None) -> int:
    value = _get(config, path)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < low
        or (high is not None and value > high)
    ):
        bound = f">= {low}" if high is None else f"in [{low}, {high}]"
        raise VlmConfigError(f"{path}: expected an integer {bound}, got {value!r}")
    return value


def _number(config: Any, path: str, low: float, *, open_low: bool = False) -> float:
    value = _get(config, path)
    ok = isinstance(value, int | float) and not isinstance(value, bool) and value == value  # NaN is refused
    if not ok or (value <= low if open_low else value < low) or value == float("inf"):
        raise VlmConfigError(
            f"{path}: expected a finite number {'>' if open_low else '>='} {low}, got {value!r}"
        )
    return float(value)


def _bool(config: Any, path: str) -> bool:
    value = _get(config, path)
    if not isinstance(value, bool):
        raise VlmConfigError(f"{path}: expected true or false, got {value!r}")
    return value


def _choice(config: Any, path: str, allowed: Sequence[str]) -> str:
    value = _get(config, path)
    if not isinstance(value, str) or value not in allowed:
        raise VlmConfigError(f"{path}: expected one of {', '.join(allowed)}, got {value!r}")
    return value


def _fraction(config: Any, path: str) -> float:
    value = _number(config, path, 0)
    if value > 1:
        raise VlmConfigError(f"{path}: expected a fraction between 0 and 1, got {value!r}")
    return value


MAX_WIRE_DEPTH = 6  # bounded parser limit: a thinking-off fragment is a few levels deep


def _thinking_off_wire(
    config: Any, base: str, provider: str, dialect: str | None
) -> Mapping[str, Any] | None:
    """The body fragment that turns thinking off (design choice B, generalised in fix round 2).

    Required where the switch depends on the model: `anthropic` (N127), `gemini` (N128) and the `openai_generic`
    dialect (N129). Refused (`null`) for the dialects whose switch is the template key of `reasoning.template_kwargs_key`
    (`llama_server`, `vllm`): they have one documented form and nothing to configure."""
    path = f"{base}.thinking_off_wire"
    value = _get(config, path)
    needed = provider in ("anthropic", "gemini") or dialect == "openai_generic"
    if not needed:
        if value is not None:
            raise VlmConfigError(
                f"{path}: the {dialect or provider} provider has one documented switch (the template key of "
                "reasoning.template_kwargs_key); use null"
            )
        return None
    plain = _plain(value)
    problem = _wire_problem(plain, 1)
    if problem is not None:
        raise VlmConfigError(
            f"{path}: the {dialect or provider} backend needs the request-body fragment that turns thinking off "
            f"for its model (a non-empty map whose leaves are text, numbers or booleans): {problem}, got {plain!r}"
        )
    wire: Mapping[str, Any] = plain
    return wire


def _wire_problem(node: Any, depth: int) -> str | None:
    if not isinstance(node, dict) or not node:
        return "every level must be a non-empty map" if depth > 1 else "it must be a non-empty map"
    if depth > MAX_WIRE_DEPTH:
        return f"it is nested deeper than {MAX_WIRE_DEPTH} levels"
    for key, value in node.items():
        if not isinstance(key, str) or not key:
            return "every key must be non-empty text"
        if isinstance(value, dict):
            inner = _wire_problem(value, depth + 1)
            if inner is not None:
                return inner
        elif isinstance(value, bool | str):
            if value == "":
                return "a text leaf must not be empty"
        elif isinstance(value, int | float):
            if value != value or value in (float("inf"), float("-inf")):
                return "a number leaf must be finite"
        else:
            return "a leaf must be text, a number or a boolean"
    return None


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _resample(value: Any) -> str:
    if isinstance(value, Sentinel):
        raise VlmConfigError(f"vlm.image_resample: holds the sentinel {value.name!r}")
    members = {m.upper(): m for m in Image.Resampling.__members__}
    if not isinstance(value, str) or value.upper() not in members:
        raise VlmConfigError(
            f"vlm.image_resample: {value!r} is not a resampling filter of the installed image library "
            f"({', '.join(sorted(members))})"
        )
    return members[value.upper()]


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_endpoint(url: str, path: str) -> None:
    """A base URL: http(s) with a host, no credentials inside, HTTPS unless the host is loopback (rule 1 of
    docs/rules/VLM_VERIFIER_RULES.md: a key must not travel in clear text)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018  (raises ValueError on a bad port)
    except ValueError as exc:
        raise VlmConfigError(f"{path}: not a valid URL ({exc})") from None
    if parts.scheme not in ("http", "https") or not host:
        raise VlmConfigError(f"{path}: expected an http(s) URL with a host")
    if parts.username is not None or parts.password is not None:
        raise VlmConfigError(f"{path}: credentials inside a URL are refused; use api_key_file")
    if parts.query or parts.fragment:
        raise VlmConfigError(f"{path}: a base URL carries no query or fragment")
    if parts.scheme == "http" and not is_loopback_host(host):
        raise VlmConfigError(
            f"{path}: a non-loopback endpoint must use https (a key would travel in clear text)"
        )


def _backend(config: Any, name: str, *, needs_images: bool = True) -> BackendSettings:
    base = f"vlm.backends.{name}"
    provider = _text(config, f"{base}.provider")
    if provider not in PROVIDERS:
        raise VlmConfigError(f"{base}.provider: {provider!r} is not one of {', '.join(PROVIDERS)}")
    urls_raw = _get(config, f"{base}.base_urls") if _has(config, f"{base}.base_urls") else ()
    if not isinstance(urls_raw, list | tuple):
        raise VlmConfigError(f"{base}.base_urls: expected a list of URLs")
    urls: list[str] = []
    for i, item in enumerate(urls_raw):
        if isinstance(item, Sentinel):
            raise VlmConfigError(f"{base}.base_urls[{i}]: holds the sentinel {item.name!r}")
        if not isinstance(item, str):
            raise VlmConfigError(f"{base}.base_urls[{i}]: expected a URL")
        check_endpoint(item, f"{base}.base_urls[{i}]")
        urls.append(item)
    if provider == "openai_compatible" and not urls:
        raise VlmConfigError(f"{base}.base_urls: an openai_compatible backend needs at least one endpoint")
    dialect = _get(config, f"{base}.dialect")
    if provider == "openai_compatible":
        if dialect not in DIALECTS:
            raise VlmConfigError(f"{base}.dialect: expected one of {', '.join(DIALECTS)}, got {dialect!r}")
    elif dialect is not None:
        raise VlmConfigError(f"{base}.dialect: the {provider} provider has no dialect; use null")
    key_file = _text(config, f"{base}.api_key_file", nullable=True)
    if provider != "openai_compatible" and key_file is None:
        raise VlmConfigError(f"{base}.api_key_file: the {provider} provider needs a key file under .secrets/")
    revision = _text(config, f"{base}.model.revision", nullable=True)
    headers = _plain(_get(config, f"{base}.extra_headers"))
    if not isinstance(headers, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in headers.items()
    ):
        raise VlmConfigError(f"{base}.extra_headers: expected a map of text to text")
    for key in headers:
        if key.lower() in SECRET_HEADER_NAMES:
            raise VlmConfigError(
                f"{base}.extra_headers: {key!r} carries a credential; keys come only from api_key_file"
            )
    body = _plain(_get(config, f"{base}.extra_body"))
    if not isinstance(body, dict):
        raise VlmConfigError(f"{base}.extra_body: expected a map")
    if _text(config, f"{base}.scoring_fallback") != FALLBACK_POLICY:
        raise VlmConfigError(
            f"{base}.scoring_fallback: only {FALLBACK_POLICY!r} is implemented (decision 53)"
        )
    if _text(config, f"{base}.unsupported_param_policy") != PARAM_POLICY:
        raise VlmConfigError(
            f"{base}.unsupported_param_policy: only {PARAM_POLICY!r} is implemented (decision 54)"
        )
    logprobs = _choice(config, f"{base}.logprobs", LOGPROBS_SUPPORT)
    capability_probe = _bool(config, f"{base}.capability_probe")
    if provider == "anthropic" and logprobs != "unsupported":
        # the Messages API has no logprobs field (N127): a first-token request would be sent for nothing
        raise VlmConfigError(
            f"{base}.logprobs: the anthropic provider has no token logprobs; use unsupported"
        )
    if logprobs == "probe" and not capability_probe:
        raise VlmConfigError(
            f"{base}.logprobs: probe needs {base}.capability_probe true (the probe is where the finding is made and stored)"
        )
    budget_path = f"vlm.budget_calls.{name}"
    if not _has(config, budget_path):
        raise VlmConfigError(
            f"{budget_path}: missing from the profile (every backend has a call budget, decision 88)"
        )
    raw_budget = config.get(budget_path)
    budget: int | None
    sentinel: str | None = None
    if isinstance(raw_budget, Sentinel):
        budget, sentinel = None, raw_budget.name
    else:
        budget = _int(config, budget_path, 0)
    backend = BackendSettings(
        name=name,
        provider=provider,
        base_urls=tuple(urls),
        dialect=dialect,
        api_key_file=key_file,
        model_id=_text(config, f"{base}.model.id"),
        model_revision=revision,
        extra_headers=headers,
        extra_body=body,
        max_concurrency=_int(config, f"{base}.max_concurrency", 1),
        timeout_s=_number(config, f"{base}.timeout_s", 0, open_low=True),
        retries_max=_int(config, f"{base}.retries.max", 0),
        backoff_s=_number(config, f"{base}.retries.backoff_s", 0),
        retry_429_without_retry_after=_bool(config, f"{base}.retries.retry_429_without_retry_after"),
        max_retry_after_s=_number(config, f"{base}.retries.max_retry_after_s", 0),
        jitter=_fraction(config, f"{base}.retries.jitter"),
        backoff_shape=_choice(config, f"{base}.retries.backoff_shape", BACKOFF_SHAPES),
        admission_max_tries=_int(config, f"{base}.admission.max_tries", 1),
        admission_pause_s=_number(config, f"{base}.admission.pause_s", 0, open_low=True),
        admission_block_calls=_int(config, f"{base}.admission.block_calls", 1, high=MAX_BLOCK_CALLS),
        thinking_off_wire=_thinking_off_wire(config, base, provider, dialect),
        structured_max_tokens=_int(config, f"{base}.structured_max_tokens", 1),
        sampling_fields=_sampling_fields(config, f"{base}.sampling_fields"),
        capability_probe=capability_probe,
        logprobs=logprobs,
        accepted_image_formats=(
            _image_formats(config, f"{base}.accepted_image_formats")
            if needs_images
            or (
                _has(config, f"{base}.accepted_image_formats")
                and isinstance(config.get(f"{base}.accepted_image_formats"), list | tuple)
            )
            else None
        ),
        budget=budget,
        budget_sentinel=sentinel,
        max_request_image_bytes=(
            _int(config, f"{base}.max_request_image_bytes", 1) if needs_images else None
        ),
    )
    _check_longest_wait(backend, f"{base}.retries")
    _check_settle_wait(backend, f"{base}.admission")
    _check_request_timeout(backend, f"{base}.timeout_s")
    return backend


def _image_formats(config: Any, path: str) -> tuple[str, ...]:
    """The format names a backend takes unchanged: a non-empty list, no repeat, each one of `IMAGE_FORMAT_NAMES`.
    A missing key, a sentinel or an empty list is refused (no silent default: a deployment fact)."""
    value = _get(config, path)
    if not isinstance(value, list | tuple) or not value:
        raise VlmConfigError(
            f"{path}: expected a non-empty list of image formats ({', '.join(IMAGE_FORMAT_NAMES)}), got {value!r}"
        )
    for i, item in enumerate(value):
        if isinstance(item, Sentinel):
            raise VlmConfigError(f"{path}[{i}]: holds the sentinel {item.name!r}")
        if item not in IMAGE_FORMAT_NAMES:
            raise VlmConfigError(f"{path}[{i}]: {item!r} is not one of {', '.join(IMAGE_FORMAT_NAMES)}")
    if len(set(value)) != len(value):
        raise VlmConfigError(f"{path}: repeats a format: {list(value)!r}")
    return tuple(sorted(value))


def _sampling_fields(config: Any, path: str) -> tuple[str, ...]:
    """The `sampling.*` keys a backend takes: a list (empty allowed: the API takes none), each one of
    `SAMPLING_NAMES`, no repeat. A missing key or a sentinel is refused (a provider fact, no silent default)."""
    value = _get(config, path)
    if not isinstance(value, list | tuple):
        raise VlmConfigError(
            f"{path}: expected a list of sampling keys ({', '.join(SAMPLING_NAMES)}), got {value!r}"
        )
    for i, item in enumerate(value):
        if isinstance(item, Sentinel):
            raise VlmConfigError(f"{path}[{i}]: holds the sentinel {item.name!r}")
        if item not in SAMPLING_NAMES:
            raise VlmConfigError(f"{path}[{i}]: {item!r} is not one of {', '.join(SAMPLING_NAMES)}")
    if len(set(value)) != len(value):
        raise VlmConfigError(f"{path}: repeats a key: {list(value)!r}")
    return tuple(value)


def _role_sampling_allowed(
    roles: Mapping[str, RoleSettings], backends: Mapping[str, BackendSettings]
) -> None:
    """A role sets a `sampling.*` key only when its backend lists it: the request is built from documented fields,
    never from a 400 learned at run time (a sampling value for a Claude API 2026-10-21 backend is a 400)."""
    for role in roles.values():
        allowed = backends[role.backend].sampling_fields
        for key in SAMPLING_NAMES:
            value = role.sampling[key]
            if value is None or value == [] or key in allowed:
                continue
            raise VlmConfigError(
                f"vlm.roles.{role.name}.sampling.{key}: backend {role.backend!r} does not take {key} "
                f"(vlm.backends.{role.backend}.sampling_fields lists {list(allowed)!r}): set it to null"
            )


def _role_generate_logprobs_allowed(
    roles: Mapping[str, RoleSettings], backends: Mapping[str, BackendSettings]
) -> None:
    """A `generate` role asks for logprobs only on a backend whose model returns them: on `unsupported` the request
    would carry a field the model rejects (a paid, final 400 on `gemini-3.1-flash-lite`, N128). A first-token role is
    exempt: it falls back to the structured answer, which asks for none (T-LOGPROBFB)."""
    for role in roles.values():
        if role.mode == "generate" and role.logprobs["enabled"] is True:
            if backends[role.backend].logprobs == "unsupported":
                raise VlmConfigError(
                    f"vlm.roles.{role.name}.logprobs.enabled: backend {role.backend!r} says "
                    f"vlm.backends.{role.backend}.logprobs is unsupported, so a generate role cannot ask for "
                    "logprobs: set it to false"
                )


def _role_formats_accepted(
    roles: Mapping[str, RoleSettings], backends: Mapping[str, BackendSettings]
) -> None:
    """A role encodes its copies in `image.format`; that format must be one its backend takes (else every re-encoded
    copy would be refused by the server). A configuration check, not a per-image failure."""
    for role in roles.values():
        if role.image is None:
            continue
        accepted = backends[role.backend].accepted_image_formats
        if accepted is None or role.image.format not in accepted:
            raise VlmConfigError(
                f"vlm.roles.{role.name}.image.format: {role.image.format!r} is not in "
                f"vlm.backends.{role.backend}.accepted_image_formats {list(accepted or ())!r}"
            )


def _check_request_timeout(backend: BackendSettings, path: str) -> None:
    """`timeout_s` reaches three platform calls (`Transport.post`): `threading.Timer(timeout_s)`, urllib3's connect
    timeout (`timeout_s`) and its read backstop (`READ_BACKSTOP_FACTOR * timeout_s`), the last two through
    `socket.settimeout`. A value any of them refuses must not load: a `Timer` that overflows dies silently, so the
    request would have no total deadline. The same validator checks every other key of the profile
    (`profile/waits.py`, N137)."""
    problem = wait_problem(backend.timeout_s, socket_factor=READ_BACKSTOP_FACTOR)
    if problem is not None:
        raise VlmConfigError(f"{path}: {problem}")


def _check_settle_wait(backend: BackendSettings, path: str) -> None:
    """The ledger's settle wait is `pause_s * (max_tries + 1)` (`CallLedger._settle`); like a retry wait it must be
    one a sleep can take, or the first contended admission would fail with an `OverflowError`."""
    try:
        settle = backend.admission_pause_s * (backend.admission_max_tries + 1)
    except OverflowError:  # a huge integer `max_tries`
        settle = math.inf
    if wait_problem(settle, sleep=True) is not None:
        raise VlmConfigError(
            f"{path}: pause_s {backend.admission_pause_s:g} with max_tries {backend.admission_max_tries} gives a "
            f"settle wait no sleep can take (limit {sleep_limit_s():g} s on this platform now)"
        )


def _check_longest_wait(backend: BackendSettings, path: str) -> None:
    """Refuse a profile whose longest retry wait is more than a sleep can start (`waits.sleep_limit_s`), so it fails
    at load and not as an `OverflowError` or an `OSError` after the first provider error. The longest wait is the
    larger of the last retry's backoff and the `Retry-After` floor (`max_retry_after_s`, the longest server hint that
    is waited for), with the jitter at most doubling it. The exponential shape reaches it with a large `max`.

    The limit is the platform's (4294967 s on Windows; on Linux about half of what `INT64_MAX` nanoseconds leave after
    the machine's uptime, N139), so one profile can load on one platform and be refused on the other: the refusal is
    truthful for the machine that loads it."""
    try:
        backoff = backend.retry_backoff(max(backend.retries_max, 1))
    except OverflowError:
        backoff = math.inf
    longest = max(backoff, backend.max_retry_after_s) * 2
    if wait_problem(longest, sleep=True) is not None:
        raise VlmConfigError(
            f"{path}: backoff_s {backend.backoff_s:g} with backoff_shape {backend.backoff_shape!r}, max "
            f"{backend.retries_max} and max_retry_after_s {backend.max_retry_after_s:g} give a wait no sleep can "
            f"take (limit {sleep_limit_s():g} s on this platform now)"
        )


def _has(config: Any, path: str) -> bool:
    try:
        config.get(path)
    except KeyError:
        return False
    return True


def _role_backend(config: Any, base: str) -> tuple[str, bool]:
    """The backend a role binds and whether it is the decision-327 default (the key absent, or null)."""
    path = f"{base}.backend"
    if not _has(config, path) or _get(config, path) is None:
        return DEFAULT_BACKEND, True
    return _text(config, path), False


def _role(config: Any, name: str) -> tuple[RoleSettings, bool]:
    base = f"vlm.roles.{name}"
    backend, defaulted = _role_backend(config, base)
    mode = _text(config, f"{base}.mode")
    if mode not in MODES:
        raise VlmConfigError(f"{base}.mode: expected one of {', '.join(MODES)}, got {mode!r}")
    image_raw = _get(config, f"{base}.image")
    image: ImageSettings | None = None
    if image_raw is not None:
        image = ImageSettings(
            format=_text(config, f"{base}.image.format"),
            jpeg_quality=_int(config, f"{base}.image.jpeg_quality", 1),
            transport=_text(config, f"{base}.image.transport"),
        )
        if image.format not in ("jpeg", "png", "webp"):
            raise VlmConfigError(f"{base}.image.format: expected jpeg, png or webp, got {image.format!r}")
        if image.transport not in ("data_uri", "file_url"):
            raise VlmConfigError(
                f"{base}.image.transport: expected data_uri or file_url, got {image.transport!r}"
            )
    blocks: dict[str, Mapping[str, Any]] = {}
    for block in ("sampling", "logprobs", "reasoning", "output"):
        value = _plain(_get(config, f"{base}.{block}"))
        if not isinstance(value, dict):
            raise VlmConfigError(f"{base}.{block}: expected a map")
        for key, leaf in value.items():
            if isinstance(leaf, Sentinel):
                raise VlmConfigError(f"{base}.{block}.{key}: holds the sentinel {leaf.name!r}")
        blocks[block] = value
    output = blocks["output"]
    if output.get("transport") == "engine_native" and output.get("format") != "none":
        # Not a provider limit but an adapter gap: no engine-native structured field is verified (contracts
        # table, status A), so a silent switch to `response_format` would change what is sent. Refused instead.
        raise VlmConfigError(
            f"{base}.output.transport: engine_native is not implemented by any adapter; use response_format, "
            "or put the engine's own field in vlm.backends.<name>.extra_body"
        )
    max_tokens = _int(config, f"{base}.max_tokens", 1)
    if mode == "structured_answer" and max_tokens != 1:
        # every structured request takes `vlm.backends.<backend>.structured_max_tokens`, so a larger role limit would
        # be a value that is silently ignored (T-LOGPROBFB); 1 is the neutral value the first-token roles use as well
        raise VlmConfigError(
            f"{base}.max_tokens: a structured_answer role takes its limit from the backend's structured_max_tokens; "
            f"use 1 here, got {max_tokens!r}"
        )
    role = RoleSettings(
        name=name,
        backend=backend,
        mode=mode,
        prompt_id=_text(config, f"{base}.prompt_id"),
        image=image,
        max_tokens=max_tokens,
        sampling=blocks["sampling"],
        logprobs=blocks["logprobs"],
        reasoning=blocks["reasoning"],
        output=output,
    )
    return role, defaulted


def _same_model_same_budget(backends: Mapping[str, BackendSettings]) -> None:
    """Two backends on the same provider and model share one ledger (decision 88: a total per model), so their
    budgets must agree; a different number would let one of them spend the other's share."""
    seen: dict[tuple[str, str], BackendSettings] = {}
    for b in backends.values():
        key = (b.provider, b.model_id)
        other = seen.get(key)
        if other is not None and other.budget != b.budget:
            raise VlmConfigError(
                f"vlm.budget_calls: backends {other.name!r} and {b.name!r} use the same provider and model, so they "
                "share one ledger and must have the same budget"
            )
        seen[key] = b
