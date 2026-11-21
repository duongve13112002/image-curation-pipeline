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
from ..types import TokenUsage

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
class LabelledImage:
    """One image of the ordered `images` form (T-CTXGEN): the text part sent right before it, the prepared bytes and,
    for `file_url`, the absolute path on the server's disk."""

    label: str
    image: PreparedImage
    path: str | None


@dataclass(frozen=True, slots=True)
class BuildInput:
    """One request to build. The `effective_*` values are decided by the client's plan (probe, fallback).

    `image` is the one-image form (image part, then the prompt text); `images` the ordered form (label text part and
    image part for each, then the prompt text). The client never sets both."""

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
    images: tuple[LabelledImage, ...] = ()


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


def count_of(value: Any) -> int | None:
    """A provider's token count as an int, or None: a missing field, a boolean, a float, text or a negative number is
    not a count (the column stays null rather than hold a guess)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def count_at(doc: Any, *path: str) -> int | None:
    """`count_of` of the value at a key path of nested objects; None when any step is not an object or is missing."""
    cur: Any = doc
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return count_of(cur)


@dataclass(frozen=True, slots=True)
class ParsedResponse:
    text: str | None
    refused: bool
    refusal_reason: str | None
    first_token: str | None
    # (token, logprob) of the first generated token, the sampled one included; None: the response has no logprobs
    entries: tuple[tuple[str, float], ...] | None
    usage: dict[str, Any] | None
    tokens: TokenUsage = field(default_factory=TokenUsage)  # the documented usage counts read from `usage`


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
        # body fragments the profile supplies for a required switch (`thinking_off_wire`) and the extra paths they guard
        self.fragments: list[Mapping[str, Any]] = []
        self.extra_guards: dict[tuple[str, ...], str] = {}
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

    def switch(self, name: str, fragment: Mapping[str, Any]) -> None:
        """A required field whose wire form is the profile's own body `fragment` (the thinking-off switch: its value
        depends on the model, so the source types neither the path nor the value). The fragment is merged into the
        body before `extra_body`; every object that directly holds a switch value is protected as a whole."""
        self._accounted.add(name)
        self.required.add(name)
        guards = switch_guards(fragment)
        self.wire[".".join(guards[0])] = name
        self.paths[name] = guards[0]
        for path in guards[1:]:
            self.extra_guards[path] = f"the required field {name}"
        self.fragments.append(fragment)

    def is_accounted(self, name: str) -> bool:
        return name in self._accounted

    def unsupported(self, name: str, reason: str) -> None:
        self._accounted.add(name)
        self.dropped[name] = reason

    def finish(self) -> None:
        missing = [f for f in FIELDS if f not in self._accounted]
        if missing:  # a bug in an adapter, caught by the tests for every adapter and every dialect
            raise AssertionError(f"the adapter did not account for the fields {missing}")


def thinking_off_wire(backend: BackendSettings) -> Mapping[str, Any]:
    """The profile's body fragment that turns thinking off for this backend's model. The value depends on the model
    (N127, N128), so it is a profile value for every provider that has no single documented switch (design choice B,
    generalised in fix round 2: N-3). The settings loader guarantees it is present where the adapter asks."""
    wire = backend.thinking_off_wire
    if not wire:
        raise VlmConfigError(
            f"vlm.backends.{backend.name}.thinking_off_wire: needed while reasoning.mode is off"
        )
    return wire


def switch_guards(fragment: Mapping[str, Any]) -> list[tuple[str, ...]]:
    """The paths a switch fragment protects: the object that directly holds a value (`thinking`, `thinkingConfig`),
    or the value itself when it sits at the top of the body (`reasoning_effort`). Source-independent: it follows the
    shape the profile gives."""
    found: list[tuple[str, ...]] = []

    def walk(node: Mapping[str, Any], at: tuple[str, ...]) -> None:
        for key, value in node.items():
            if isinstance(value, Mapping):
                walk(value, (*at, key))
            else:
                guard = at if at else (key,)
                if guard not in found:
                    found.append(guard)

    walk(fragment, ())
    return found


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


# protocol-bound (JSON Schema 2020-12 structure): where a schema keyword holds sub-schemas. `wire_schema` descends only
# here, so a property that is *named* like a keyword, an `enum` value or a `required` entry is never touched.
_SUBSCHEMA_MAPS = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"})
_SUBSCHEMA_LISTS = frozenset({"allOf", "anyOf", "oneOf", "prefixItems"})
_SUBSCHEMA_ONE = frozenset(
    {
        "items",
        "additionalProperties",
        "not",
        "if",
        "then",
        "else",
        "contains",
        "propertyNames",
        "unevaluatedItems",
        "unevaluatedProperties",
    }
)


def wire_schema(schema: Mapping[str, Any], unsupported: frozenset[str]) -> dict[str, Any]:
    """The copy of `schema` that goes on the wire: every keyword in `unsupported` removed at every schema node.

    The contract file keeps its documentation and ranges, and the client validates every answer against the FULL
    schema (`scoring.validate_against`), so nothing a provider's grammar cannot take is lost locally. The provider's
    list is the adapter's own documented fact; a keyword outside it is never removed."""

    def node(s: Any) -> Any:
        if not isinstance(s, Mapping):
            return copy.deepcopy(s)  # a boolean schema
        out: dict[str, Any] = {}
        for key, value in s.items():
            if key in unsupported:
                continue
            if key in _SUBSCHEMA_MAPS and isinstance(value, Mapping):
                out[key] = {name: node(sub) for name, sub in value.items()}
            elif key in _SUBSCHEMA_LISTS and isinstance(value, list):
                out[key] = [node(sub) for sub in value]
            elif key in _SUBSCHEMA_ONE:
                out[key] = [node(sub) for sub in value] if isinstance(value, list) else node(value)
            else:
                out[key] = copy.deepcopy(value)
        return out

    return dict(node(schema))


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
    warning naming the profile field.

    **Protected paths are protected as a whole (N-2).** A required field (`max_tokens`, the thinking-off switch), the
    object that holds a switch value and the `fixed` paths (the model and the messages, on which the budget ledger and
    the image rules rest) accept no entry from `extra_body`: not an addition inside, not a replacement, not a type
    change, and not the removal of one by replacing an ancestor with a non-map. Each is refused with `VlmConfigError`
    (the dry build at client construction raises it, so no request is built)."""
    overridden: dict[str, str] = {}
    guarded: dict[tuple[str, ...], str] = {path: f"the request's {path[0]}" for path in fixed}
    guarded.update({m.paths[f]: f"the required field {f}" for f in m.required if f in m.paths})
    guarded.update(m.extra_guards)
    for fragment in m.fragments:
        _merge_switch(body, fragment, (), backend)

    def walk(into: dict[str, Any], extra: Mapping[str, Any], at: tuple[str, ...]) -> None:
        for key, value in extra.items():
            here = (*at, key)
            both_maps = key in into and isinstance(into[key], dict) and isinstance(value, Mapping)
            _refuse_guarded(here, guarded, backend, replacing=key in into and not both_maps)
            if both_maps:
                walk(into[key], value, here)
                continue
            if key in into:
                what = _what_it_replaced(here, m)
                overridden[f"vlm.backends.{backend.name}.extra_body.{'.'.join(here)}"] = what
            into[key] = copy.deepcopy(value)

    walk(body, backend.extra_body, ())
    return overridden


def _merge_switch(
    into: dict[str, Any], fragment: Mapping[str, Any], at: tuple[str, ...], backend: BackendSettings
) -> None:
    """Merge the profile's switch fragment into the built body. It may add keys to objects the client built (the
    Gemini `generationConfig`) but never replace a value the client built."""
    for key, value in fragment.items():
        here = (*at, key)
        if isinstance(value, Mapping) and isinstance(into.get(key), dict):
            _merge_switch(into[key], value, here, backend)
        elif key in into:
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.thinking_off_wire: {'.'.join(here)} would replace a value the "
                "client built for the request; the fragment may only add the switch"
            )
        else:
            into[key] = copy.deepcopy(dict(value) if isinstance(value, Mapping) else value)


def _what_it_replaced(path: tuple[str, ...], m: Mapper) -> str:
    fields = sorted(f for f, p in m.paths.items() if p[: len(path)] == path or path[: len(p)] == p)
    return "the value the client built for " + (", ".join(fields) if fields else ".".join(path))


def _refuse_guarded(
    path: tuple[str, ...],
    guarded: Mapping[tuple[str, ...], str],
    backend: BackendSettings,
    *,
    replacing: bool,
) -> None:
    """Refuse an entry at a guarded path or inside a guarded object (an addition or a change of the switch), and a
    replacement of an ancestor by a non-map (it would remove the guarded entry). An ancestor that merges as a map
    is fine: only what lies at or below a guarded path is protected."""
    for guard, why in guarded.items():
        inside = path[: len(guard)] == guard
        removes = replacing and guard[: len(path)] == path
        if inside or removes:
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.extra_body.{'.'.join(path)}: it would add to, replace or remove "
                f"{why} (at {'.'.join(guard)}), which a request cannot do without; remove it from extra_body"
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


# protocol-bound: a whole-token edge of a wire field name in a provider message. `\w` is the Unicode word class of a `str`
# pattern, so a letter of any script next to the name (Vietnamese `ế`, Cyrillic) is part of a longer word, not an edge;
# this is a structural boundary, not a word list
_TOKEN_EDGE = r"(?<!\w)%s(?!\w)"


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
