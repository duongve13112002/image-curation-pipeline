"""What every provider adapter shares: the account of each profile field, the build input, the parsed response.

Every field of `FIELDS` must end up in exactly one state per request: sent (a wire name), dropped with a reason
(`PARAM_UNSUPPORTED`), or not requested (the profile value says "nothing", for example `seed: null`). The `Mapper`
enforces it, so a field can never vanish without a warning (contracts/vlm-request.md rule 2, decision 54)."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..errors import MalformedResponse, VlmConfigError
from ..images import PreparedImage
from ..settings import BackendSettings, RoleSettings
from ..transport import AuthScheme

# The profile fields a provider adapter must account for (the role fields of contracts/vlm-request.md that reach a
# request). `reasoning.template_kwargs_key` is a name, not a value, and `output.transport` is checked at load.
FIELDS: tuple[str, ...] = (
    "max_tokens",
    "sampling.temperature",
    "sampling.top_p",
    "sampling.top_k",
    "sampling.min_p",
    "sampling.presence_penalty",
    "sampling.frequency_penalty",
    "sampling.repetition_penalty",
    "sampling.seed",
    "sampling.stop",
    "logprobs.enabled",
    "logprobs.top_n",
    "logprobs.mode",
    "logprobs.answer_tokens_only",
    "reasoning.mode",
    "reasoning.effort",
    "reasoning.budget_tokens",
    "output.format",
    "output.strict",
)
EFFORT_DEFAULT = "backend_default"  # protocol-bound: the profile word for "send no effort"


@dataclass(frozen=True, slots=True)
class BuildInput:
    """One request to build. The `effective_*` values are decided by the client's plan (probe, fallback)."""

    backend: BackendSettings
    role: RoleSettings
    image: PreparedImage | None
    image_path: str | None
    prompt_text: str
    effective_mode: str
    max_tokens: int
    logprobs_requested: bool
    output_format: str  # none | json_object | json_schema
    schema: Mapping[str, Any] | None
    schema_name: str | None
    dropped: Mapping[str, str]  # fields dropped before (static table of an earlier probe, or a rejected 400)


@dataclass(frozen=True, slots=True)
class BuiltRequest:
    body: dict[str, Any]
    headers: dict[str, str]
    wire_to_field: dict[str, str]  # wire name -> profile field: what a 400 may name
    required_fields: frozenset[str]  # fields that cannot be dropped (a request without them means nothing)
    dropped: dict[str, str]  # profile field -> reason, for every field not sent
    auth: AuthScheme | None
    # profile path of each extra_body / extra_headers entry that replaced a value the client built -> what it replaced
    overridden: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParsedResponse:
    text: str | None
    refused: bool
    refusal_reason: str | None
    first_token: str | None
    # (token, logprob) of the first generated token, the sampled one included; None: the response has no logprobs
    entries: tuple[tuple[str, float], ...] | None
    usage: dict[str, Any] | None


class Adapter(Protocol):
    provider: str
    supports_logprobs: (
        bool  # can this provider's API return token logprobs at all (static, from its documentation)
    )
    media_types: frozenset[str] | None  # media types the provider accepts, None: any

    def endpoint(self, backend: BackendSettings, base_url: str | None) -> str: ...

    def auth(self, backend: BackendSettings) -> AuthScheme | None: ...

    def build(self, inp: BuildInput) -> BuiltRequest: ...

    def parse(self, doc: Any) -> ParsedResponse: ...


class Mapper:
    """Collects, for one request, what was sent and what was dropped, and checks that no field was forgotten."""

    def __init__(self, learned: Mapping[str, str]) -> None:
        self._learned = learned
        self.dropped: dict[str, str] = {}
        self.wire: dict[str, str] = {}
        self.required: set[str] = set()
        self.paths: dict[str, tuple[str, ...]] = {}  # profile field -> its path in the request body
        self._accounted: set[str] = set()

    def skip(self, name: str) -> None:
        """The field is not requested by this request (a profile value of "nothing", or irrelevant here)."""
        self._accounted.add(name)

    def use(
        self, name: str, wire: str, *, required: bool = False, path: tuple[str, ...] | None = None
    ) -> bool:
        """True when the caller must put the field on the wire under `wire` (at `path` in the body, default the
        wire name at the top); False when an earlier 400 dropped it."""
        self._accounted.add(name)
        if name in self._learned and not required:
            self.dropped[name] = self._learned[name]
            return False
        self.wire[wire] = name
        self.paths[name] = path or (wire,)
        if required:
            self.required.add(name)
        return True

    def is_accounted(self, name: str) -> bool:
        return name in self._accounted

    def unsupported(self, name: str, reason: str) -> None:
        self._accounted.add(name)
        self.dropped[name] = reason

    def finish(self) -> None:
        missing = [f for f in FIELDS if f not in self._accounted]
        if missing:  # a bug in an adapter, caught by the tests for every adapter and every dialect
            raise AssertionError(f"the adapter did not account for the fields {missing}")


def map_sampling(
    m: Mapper,
    sampling: Mapping[str, Any],
    target: dict[str, Any],
    wires: Mapping[str, str | None],
    reason: str,
    prefix: tuple[str, ...] = (),
) -> None:
    """Account for every `sampling.*` field: `wires[key]` is its wire name, or None when the provider has none;
    `prefix` is where `target` sits inside the request body."""
    for key, wire in wires.items():
        name = f"sampling.{key}"
        value = sampling[key]
        if value is None or (key == "stop" and not value):
            m.skip(name)
        elif wire is None:
            m.unsupported(name, reason)
        elif m.use(name, wire, path=(*prefix, wire)):
            target[wire] = list(value) if key == "stop" else value


def merged_headers(
    base: Mapping[str, str], backend: BackendSettings, overridden: dict[str, str]
) -> dict[str, str]:
    """`base` plus the profile's `extra_headers`. Header names are case-insensitive: an extra header that names a
    default one replaces it, with a `PARAM_OVERRIDDEN` entry (never two headers of one name, never silently)."""
    out = dict(base)
    lower = {k.lower(): k for k in out}
    for name, value in backend.extra_headers.items():
        existing = lower.get(name.lower())
        if existing is not None:
            del out[existing]
            overridden[f"vlm.backends.{backend.name}.extra_headers.{name}"] = (
                f"the default header {existing!r}"
            )
        out[name] = value
        lower[name.lower()] = name
    return out


def merge_extra_body(
    body: dict[str, Any], backend: BackendSettings, m: Mapper, fixed: Sequence[tuple[str, ...]]
) -> dict[str, str]:
    """Deep-merge the profile's `extra_body` into the built `body`; return `{profile path: what it replaced}`.

    A shallow `update` replaced whole adapter-built objects (the thinking switch, `generationConfig`) without a word
    (P2-3). Here maps merge key by key, so an extra key next to the built ones changes nothing that was built. A
    value the profile puts where the client already put one replaces it and is returned for a `PARAM_OVERRIDDEN`
    warning naming the profile field. An override that touches a required field (`max_tokens`, the thinking-off
    switch) or one of the `fixed` paths (the model and the messages, on which the budget ledger and the image rules
    rest) is refused with `VlmConfigError`: the dry build at client construction raises it, so no request is built."""
    overridden: dict[str, str] = {}
    guarded: dict[tuple[str, ...], str] = {path: f"the request's {path[0]}" for path in fixed}
    guarded.update({m.paths[f]: f"the required field {f}" for f in m.required if f in m.paths})

    def walk(into: dict[str, Any], extra: Mapping[str, Any], at: tuple[str, ...]) -> None:
        for key, value in extra.items():
            here = (*at, key)
            if key in into and isinstance(into[key], dict) and isinstance(value, Mapping):
                walk(into[key], value, here)
                continue
            if key in into:
                _refuse_guarded(here, guarded, backend)
                what = _what_it_replaced(here, m)
                overridden[f"vlm.backends.{backend.name}.extra_body.{'.'.join(here)}"] = what
            into[key] = copy.deepcopy(value)

    walk(body, backend.extra_body, ())
    return overridden


def _what_it_replaced(path: tuple[str, ...], m: Mapper) -> str:
    fields = sorted(f for f, p in m.paths.items() if p[: len(path)] == path or path[: len(p)] == p)
    return "the value the client built for " + (", ".join(fields) if fields else ".".join(path))


def _refuse_guarded(
    path: tuple[str, ...], guarded: Mapping[tuple[str, ...], str], backend: BackendSettings
) -> None:
    """Refuse a replacement at a guarded path, at an ancestor of one (it would remove the guarded entry) or inside
    a guarded object (it would change the switch)."""
    for guard, why in guarded.items():
        if guard[: len(path)] == path or path[: len(guard)] == guard:
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.extra_body.{'.'.join(path)}: it would replace {why} "
                f"(at {'.'.join(guard)}), which a request cannot do without; remove it from extra_body"
            )


def json_text_parts(content: Any) -> str | None:
    """The text of an OpenAI-style `content`: a string, or a list of `{type: text, text}` parts."""
    if content is None:
        return None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces = [
            part["text"]
            for part in content
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
        ]
        return "".join(pieces)
    raise MalformedResponse("the message content is neither text nor a list of parts")


def schema_wire_name(schema_id: str) -> str:
    """A name the OpenAI `json_schema.name` field accepts (letters, digits, underscore, dash) from a schema id."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", schema_id)[:64] or "schema"


_TOKEN_EDGE = r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"


def _norm(text: str) -> str:
    return text.replace("_", "").lower()


def named_field(doc: Any, wire_names: Sequence[str]) -> str | None:
    """The one wire field a 400 body names, or None. Looks at `error.param`, at `error.details[].fieldViolations`
    and, last, at the message for a whole-token occurrence of exactly one of the field names this client sent.
    Several names, or none, give None: nothing is guessed."""
    if not isinstance(doc, dict):
        return None
    err = doc.get("error")
    if not isinstance(err, dict):
        return None
    candidates: dict[str, str] = {}
    for w in wire_names:
        candidates[_norm(w)] = w
    for w in wire_names:  # a bare last segment names the field too ("output_config.format" as "format")
        candidates.setdefault(_norm(w.split(".")[-1]), w)
    named: list[str] = []
    param = err.get("param")
    if isinstance(param, str):
        named.append(param)
    details = err.get("details")
    if isinstance(details, list):
        for item in details:
            violations = item.get("fieldViolations") if isinstance(item, dict) else None
            if isinstance(violations, list):
                named.extend(
                    v["field"] for v in violations if isinstance(v, dict) and isinstance(v.get("field"), str)
                )
    found = {
        candidates[key]
        for key in (_norm(n) if _norm(n) in candidates else _norm(n.split(".")[-1]) for n in named)
        if key in candidates
    }
    if len(found) == 1:
        return next(iter(found))
    if found:
        return None
    message = err.get("message")
    if isinstance(message, str):
        hits = {w for w in wire_names if re.search(_TOKEN_EDGE % re.escape(w), message)}
        if len(hits) == 1:
            return next(iter(hits))
    return None


def error_message(doc: Any) -> str:
    """The provider's short error text (`error.message`), or an empty string; the caller scrubs and truncates."""
    if isinstance(doc, dict):
        err = doc.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return str(err["message"])
    return ""
