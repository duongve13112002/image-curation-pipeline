"""The profile schema language: one definition that validates, types sentinels and exports JSON Schema.

Every node class has `check` (YAML node -> typed value, reporting all problems into the context) and `json`
(the JSON Schema of the same rule). `curation.profile.model` assembles the profile out of these nodes, so key
names, types, ranges, enums and sentinel permissions live in exactly one place.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .problems import Ctx, PathUse
from .sentinels import FIT_SENTINELS, SENTINEL_NAMES, Sentinel
from .yamlio import (
    NULL_TEXTS,
    MapNode,
    Node,
    Scalar,
    Seq,
    is_int_text,
    is_number_text,
    plain_value,
    to_plain,
    walk,
)

INVALID: Any = object()  # marks a value that failed validation (its problem is already recorded)

# protocol-bound: file-name safety shared by Windows and Linux (names that become folders or files).
_BAD_NAME_CHARS = set('<>:"/\\|?*')
# protocol-bound: names of map entries appear in dotted key paths, so they cannot contain `.` or brackets.
_KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")


def json_pattern(pattern: str) -> str:
    """The exported JSON Schema form of a loader pattern. The loader matches the whole text (`re.fullmatch`), but a JSON
    Schema `pattern` is a search, so it is anchored here; otherwise an outside validator would accept `a/b` (T-VLMFITID F4)."""
    return "^(?:" + pattern + ")$"


_MODEL_ID_KEY = re.compile(
    r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
)  # protocol-bound: a model id as the backends record it
URL_SCHEMES = ("http", "https")  # protocol-bound: HTTP endpoints of VLM backends and object stores

PATH_KINDS = frozenset(
    {"location_data", "location_input", "project_dir", "data_path", "secret_path", "relative"}
)
TEXT_KINDS = frozenset({"text", "filename", "url", "any_path"})


def join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _got(node: Node) -> str:
    if isinstance(node, MapNode):
        return "a mapping"
    if isinstance(node, Seq):
        return "a list"
    return f"the text {node.text!r}" + ("" if node.plain else " (quoted)")


@dataclass(frozen=True, kw_only=True)
class Spec:
    """Base of every schema node. `sentinels` lists the sentinels this key may carry before it is fitted."""

    sentinels: tuple[str, ...] = ()
    nullable: bool = False
    doc: str = ""
    fit_input: bool = False

    def __post_init__(self) -> None:
        unknown = set(self.sentinels) - set(SENTINEL_NAMES)
        if unknown:
            raise ValueError(f"unknown sentinel names {sorted(unknown)}")
        if self.fit_input and not set(self.sentinels) & FIT_SENTINELS and not isinstance(self, Enum):
            raise ValueError("a fit input must permit a fit sentinel")

    # -- validation -------------------------------------------------------------------------------
    def check(self, node: Node, path: str, ctx: Ctx) -> Any:
        ctx.marks[path] = node.mark
        if isinstance(node, Scalar):
            text = node.text
            if text in SENTINEL_NAMES:
                if not node.plain:
                    # A quoted reserved word is ordinary text, except on a key that lists sentinels: there it
                    # would stand in for a real value (a revision, a data root) and pass every run mode.
                    if self.sentinels:
                        ctx.error(
                            "sentinel_not_allowed",
                            path,
                            node.mark,
                            f"the reserved word {text!r} is refused as a value of this key in any quoting; "
                            f"write it unquoted to leave the key unfitted ({', '.join(self.sentinels)}), "
                            "or give a real value",
                        )
                        return INVALID
                elif text in self.sentinels:
                    ctx.sentinels.append((path, text, node.mark))
                    return Sentinel(text)
                else:
                    allowed = f"; allowed here: {', '.join(self.sentinels)}" if self.sentinels else ""
                    ctx.error(
                        "sentinel_not_allowed",
                        path,
                        node.mark,
                        f"the sentinel {text!r} is not allowed in this key{allowed} "
                        "(quote the word to use it as text)",
                    )
                    return INVALID
            if node.plain and self.nullable:
                if text in NULL_TEXTS:
                    return None
                if text == "":
                    ctx.error(
                        "type",
                        path,
                        node.mark,
                        "the value is empty; an empty value is not read as null, write `null` explicitly",
                    )
                    return INVALID
        return self._check(node, path, ctx)

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError

    def describe(self) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def type_error(self, node: Node, path: str, ctx: Ctx) -> Any:
        ctx.error("type", path, node.mark, f"expected {self.describe()}, got {_got(node)}")
        return INVALID

    # -- JSON Schema ------------------------------------------------------------------------------
    def _json(self) -> dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    def json(self) -> dict[str, Any]:
        body = self._json()
        alts: list[dict[str, Any]] = [body]
        if self.nullable:
            alts.append({"type": "null"})
        if self.sentinels:
            alts.append({"enum": list(self.sentinels)})
        result: dict[str, Any] = body if len(alts) == 1 else {"anyOf": alts}
        if self.fit_input:
            result["x-fit-input"] = True
        return result


@dataclass(frozen=True, kw_only=True)
class Str(Spec):
    kind: str = "text"
    min_len: int = 1
    pattern: str | None = None
    writable: bool = False
    data_rooted: bool = False
    component_root: str | None = None
    model_file: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.kind not in PATH_KINDS | TEXT_KINDS:
            raise ValueError(f"unknown string kind {self.kind!r}")
        if self.writable and self.kind not in {"project_dir", "relative", "filename"}:
            raise ValueError("writable marker requires a project directory or relative path")
        if self.data_rooted and (self.kind not in {"relative", "filename"} or not self.writable):
            raise ValueError("data-rooted marker requires a writable relative path")
        if self.component_root and (self.kind != "filename" or not self.writable or self.data_rooted):
            raise ValueError("component root requires a writable filename without a data-rooted marker")
        if self.model_file and (self.kind != "any_path" or self.writable or self.component_root):
            raise ValueError("model file marker requires an any_path without other write markers")
        if self.kind == "filename" and self.writable and not (self.data_rooted or self.component_root):
            raise ValueError("writable filename requires a root")

    def describe(self) -> str:
        return {"filename": "a plain file or folder name", "url": "an http(s) URL"}.get(self.kind, "a string")

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, Scalar):
            return self.type_error(node, path, ctx)
        text = node.text
        if node.plain and not (text == "" and self.min_len == 0):
            typed = plain_value(text)
            if not isinstance(typed, str):  # null, true/false and numbers are never read as text unasked
                kind = (
                    "null or empty"
                    if typed is None
                    else "a boolean"
                    if isinstance(typed, bool)
                    else "a number"
                )
                ctx.error(
                    "type", path, node.mark, f"the value reads as {kind}; quote it to use the text {text!r}"
                )
                return INVALID
        if len(text) < self.min_len:
            ctx.error("range", path, node.mark, f"the text is shorter than {self.min_len} character(s)")
            return INVALID
        if "\x00" in text:
            ctx.error("type", path, node.mark, "the text contains a NUL character")
            return INVALID
        if self.pattern is not None and re.fullmatch(self.pattern, text) is None:
            ctx.error("pattern", path, node.mark, f"the text does not match the pattern {self.pattern!r}")
            return INVALID
        if self.kind == "filename" and not _is_plain_name(text):
            ctx.error(
                "name",
                path,
                node.mark,
                f"{text!r} is not a plain file or folder name (no separators, no characters "
                "invalid on Windows or Linux, not '.' or '..')",
            )
            return INVALID
        if self.kind == "url" and not _is_http_url(text):
            ctx.error(
                "url", path, node.mark, f"{text!r} is not an http(s) URL with a host and a numeric port"
            )
            return INVALID
        if self.kind in PATH_KINDS or self.data_rooted or self.component_root or self.model_file:
            kind = (
                "component_write:" + self.component_root
                if self.component_root
                else "model_file"
                if self.model_file
                else "data_relative_write"
                if self.data_rooted
                else self.kind + "_write"
                if self.writable
                else self.kind
            )
            ctx.path_uses.append(PathUse(path, kind, text, node.mark))
        return text

    def _json(self) -> dict[str, Any]:
        body: dict[str, Any] = {"type": "string", "minLength": self.min_len}
        if self.pattern is not None:
            body["pattern"] = json_pattern(self.pattern)
        if self.kind != "text":
            body["x-curation-kind"] = self.kind
        return body


def _is_plain_name(text: str) -> bool:
    if text in (".", "..") or text != text.strip():
        return False
    return not any(c in _BAD_NAME_CHARS or ord(c) < 32 for c in text)


def _is_http_url(text: str) -> bool:
    try:
        parts = urlsplit(text)
        _ = parts.port
    except ValueError:
        return False
    return parts.scheme in URL_SCHEMES and bool(parts.hostname)


@dataclass(frozen=True, kw_only=True)
class Int(Spec):
    min: int | None = None
    max: int | None = None

    def describe(self) -> str:
        bounds = ""
        if self.min is not None:
            bounds += f" >= {self.min}"
        if self.max is not None:
            bounds += f" <= {self.max}"
        return f"an integer{bounds}"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, Scalar) or not node.plain or not is_int_text(node.text):
            return self.type_error(node, path, ctx)
        value = int(node.text)
        if (self.min is not None and value < self.min) or (self.max is not None and value > self.max):
            ctx.error("range", path, node.mark, f"{value} is outside the allowed range ({self.describe()})")
            return INVALID
        return value

    def _json(self) -> dict[str, Any]:
        body: dict[str, Any] = {"type": "integer"}
        if self.min is not None:
            body["minimum"] = self.min
        if self.max is not None:
            body["maximum"] = self.max
        return body


@dataclass(frozen=True, kw_only=True)
class Num(Spec):
    min: float | None = None
    max: float | None = None
    min_open: bool = False
    max_open: bool = False

    def describe(self) -> str:
        lo = "" if self.min is None else (f" > {self.min}" if self.min_open else f" >= {self.min}")
        hi = "" if self.max is None else (f" < {self.max}" if self.max_open else f" <= {self.max}")
        return f"a number{lo}{hi}"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, Scalar) or not node.plain or not is_number_text(node.text):
            return self.type_error(node, path, ctx)
        value = float(node.text)
        if not math.isfinite(value):
            ctx.error("range", path, node.mark, "the number is not finite")
            return INVALID
        below = self.min is not None and (value <= self.min if self.min_open else value < self.min)
        above = self.max is not None and (value >= self.max if self.max_open else value > self.max)
        if below or above:
            ctx.error(
                "range", path, node.mark, f"{node.text} is outside the allowed range ({self.describe()})"
            )
            return INVALID
        return value  # numbers are always floats, so `1` and `1.0` are one value in the canonical form

    def _json(self) -> dict[str, Any]:
        body: dict[str, Any] = {"type": "number"}
        if self.min is not None:
            body["exclusiveMinimum" if self.min_open else "minimum"] = self.min
        if self.max is not None:
            body["exclusiveMaximum" if self.max_open else "maximum"] = self.max
        return body


@dataclass(frozen=True, kw_only=True)
class Bool(Spec):
    def describe(self) -> str:
        return "true or false"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if isinstance(node, Scalar) and node.plain and node.text in ("true", "false"):
            return node.text == "true"
        return self.type_error(node, path, ctx)

    def _json(self) -> dict[str, Any]:
        return {"type": "boolean"}


@dataclass(frozen=True, kw_only=True)
class Enum(Spec):
    values: tuple[str, ...]
    # (value, reason) pairs of values a decision removed: refused with the reason, never in the JSON Schema
    retired: tuple[tuple[str, str], ...] = ()

    def describe(self) -> str:
        return "one of " + ", ".join(self.values)

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if isinstance(node, Scalar) and node.text in self.values:
            return node.text
        for value, reason in self.retired:
            if isinstance(node, Scalar) and node.text == value:
                ctx.error("type", path, node.mark, f"{value!r} is retired: {reason}")
                return INVALID
        return self.type_error(node, path, ctx)

    def _json(self) -> dict[str, Any]:
        return {"enum": list(self.values)}


@dataclass(frozen=True, kw_only=True)
class Const(Spec):
    """A fixed integer: the schema version, an artifact identity."""

    value: int

    def describe(self) -> str:
        return f"the integer {self.value}"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if (
            isinstance(node, Scalar)
            and node.plain
            and is_int_text(node.text)
            and int(node.text) == self.value
        ):
            return self.value
        return self.type_error(node, path, ctx)

    def _json(self) -> dict[str, Any]:
        return {"const": self.value}


@dataclass(frozen=True, kw_only=True)
class ListOf(Spec):
    item: Spec
    min_items: int = 0
    unique: bool = False

    def describe(self) -> str:
        return f"a list of {self.item.describe()}"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, Seq):
            return self.type_error(node, path, ctx)
        # Containers return what could be read (failed leaves are INVALID) so cross-field rules still run.
        values = [self.item.check(item, f"{path}[{i}]", ctx) for i, item in enumerate(node.items)]
        if len(values) < self.min_items:
            ctx.error("range", path, node.mark, f"the list needs at least {self.min_items} item(s)")
        good = [v for v in values if v is not INVALID]
        if self.unique and len({repr(v) for v in good}) != len(good):
            ctx.error("unique", path, node.mark, "the list has a repeated item")
        return values

    def _json(self) -> dict[str, Any]:
        body: dict[str, Any] = {"type": "array", "items": self.item.json()}
        if self.min_items:
            body["minItems"] = self.min_items
        if self.unique:
            body["uniqueItems"] = True
        return body


@dataclass(frozen=True, kw_only=True)
class Obj(Spec):
    fields: dict[str, Spec]
    optional: frozenset[str] = frozenset()
    # Keys that existed once: still refused as unknown, but the message says why they went (a user decision).
    retired: dict[str, str] = field(default_factory=dict)
    # Required keys added after profiles existed: the missing-key message says what to write (an upgrade hint).
    added: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        # a dead entry would pass unnoticed: a retired name that is also a live field is never reported as retired, an
        # optional name that is not a field never relaxes anything
        both = sorted(set(self.retired) & set(self.fields))
        if both:
            raise ValueError(f"retired keys {both} are also live fields")
        unknown = sorted(set(self.added) - set(self.fields))
        if unknown:
            raise ValueError(f"upgrade hints {unknown} name no field")
        stray = sorted(self.optional - set(self.fields))
        if stray:
            raise ValueError(f"optional keys {stray} are not fields")

    def describe(self) -> str:
        return "a mapping"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, MapNode):
            return self.type_error(node, path, ctx)
        out: dict[str, Any] = {}
        for key, entry in node.entries.items():
            sub = join(path, key)
            spec = self.fields.get(key)
            if spec is None:
                why = self.retired.get(key)
                ctx.error(
                    "unknown_key",
                    sub,
                    entry.key_mark,
                    f"unknown key {key!r}" + (f" (removed: {why})" if why else ""),
                )
                continue
            out[key] = spec.check(entry.value, sub, ctx)
        for key in self.fields:
            if key not in node.entries and key not in self.optional:
                hint = self.added.get(key)
                ctx.error(
                    "missing_key",
                    join(path, key),
                    node.mark,
                    f"missing key {key!r}" + (f" ({hint})" if hint else ""),
                )
        if not path:
            _text_only_image_omissions(out, ctx)
        return out

    def _json(self) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": [k for k in self.fields if k not in self.optional],
            "properties": {k: v.json() for k, v in self.fields.items()},
        }


def _text_only_image_omissions(values: dict[str, Any], ctx: Ctx) -> None:
    """Keep missing-image refusals unless every configured VLM role is explicitly text-only."""
    vlm = values.get("vlm")
    roles = vlm.get("roles") if isinstance(vlm, dict) else None
    if (
        not isinstance(roles, dict)
        or not roles
        or not all(
            isinstance(role, dict) and "image" in role and role["image"] is None for role in roles.values()
        )
    ):
        return
    from .reads import MODES

    mode = ctx.profile_mode
    decode = mode is not None and mode in MODES and "S0" in MODES[mode]
    image_keys = {"vlm.image_max_side", "vlm.image_resample", "vlm.image_memo_bytes"}
    if not decode:
        image_keys.add("integrity.max_image_pixels")
    ctx.problems[:] = [
        problem
        for problem in ctx.problems
        if not (
            problem.code == "missing_key"
            and (
                problem.path in image_keys
                or (
                    len(parts := problem.path.split(".")) == 4
                    and parts[:2] == ["vlm", "backends"]
                    and parts[3] in {"accepted_image_formats", "max_request_image_bytes"}
                )
            )
        )
    ]


@dataclass(frozen=True, kw_only=True)
class MapOf(Spec):
    """A map with caller-chosen names (for example backends); names are restricted to plain identifiers. `model_ids` widens the
    names to model ids as the backends record them: a '.' is allowed inside the name (`Qwen3.5-4B`, `gpt-6.1-sol`)."""

    value: Spec
    min_items: int = 0
    model_ids: bool = False

    @property
    def _pattern(self) -> re.Pattern[str]:
        return _MODEL_ID_KEY if self.model_ids else _KEY

    def describe(self) -> str:
        return "a mapping"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, MapNode):
            return self.type_error(node, path, ctx)
        out: dict[str, Any] = {}
        for key, entry in node.entries.items():
            if self._pattern.fullmatch(key) is None or key in SENTINEL_NAMES:
                dot = " and '.'" if self.model_ids else ", no '.'"
                ctx.error(
                    "name",
                    join(path, key),
                    entry.key_mark,
                    f"{key!r} is not a valid name (letters, digits, '_' and '-'{dot})",
                )
                continue
            out[key] = self.value.check(entry.value, join(path, key), ctx)
        if len(node.entries) < self.min_items:
            ctx.error("range", path, node.mark, f"needs at least {self.min_items} entr(y/ies)")
        return out

    def _json(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": "object",
            "propertyNames": {"pattern": json_pattern(self._pattern.pattern)},
            "additionalProperties": self.value.json(),
        }
        if self.min_items:
            body["minProperties"] = self.min_items
        return body


@dataclass(frozen=True, kw_only=True)
class Union(Spec):
    options: tuple[Spec, ...]

    def describe(self) -> str:
        return " or ".join(o.describe() for o in self.options)

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        for option in self.options:
            sub = ctx.fork()
            value = option.check(node, path, sub)
            if not sub.problems:
                ctx.absorb(sub)
                return value
        return self.type_error(node, path, ctx)

    def _json(self) -> dict[str, Any]:
        return {"anyOf": [o.json() for o in self.options]}


@dataclass(frozen=True, kw_only=True)
class Tagged(Spec):
    """An object whose `tag` key selects one of several object shapes."""

    tag: str
    variants: dict[str, Obj]

    def describe(self) -> str:
        return f"a mapping whose {self.tag!r} is one of " + ", ".join(self.variants)

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, MapNode):
            return self.type_error(node, path, ctx)
        entry = node.entries.get(self.tag)
        if entry is None or not isinstance(entry.value, Scalar) or entry.value.text not in self.variants:
            ctx.error(
                "enum",
                join(path, self.tag),
                node.mark,
                f"{self.tag!r} must be one of {', '.join(self.variants)}",
            )
            return INVALID
        return self.variants[entry.value.text].check(node, path, ctx)

    def _json(self) -> dict[str, Any]:
        return {"oneOf": [v.json() for v in self.variants.values()]}


@dataclass(frozen=True, kw_only=True)
class Opaque(Spec):
    """A key whose shape no document states yet: plain data is accepted (recorded as a gap in the task).

    No reserved word (plain or quoted, as a value or as a map key) and no bare empty value may appear anywhere
    inside: nothing says that text is data, and a word that still means "not known yet" must never reach a
    stage as a string. A top-level `null` is refused too (no document allows an unset opaque key).
    """

    def describe(self) -> str:
        return "a value"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        clean = True
        for sub_path, sub in walk(node, path):
            if isinstance(sub, Scalar):
                if sub.text in SENTINEL_NAMES:
                    ctx.error(
                        "sentinel_not_allowed",
                        sub_path,
                        sub.mark,
                        f"the reserved word {sub.text!r} is not allowed inside a value whose shape no document "
                        "states (plain or quoted)",
                    )
                    clean = False
                elif sub.plain and (sub.text == "" or (sub_path == path and sub.text in NULL_TEXTS)):
                    ctx.error("type", sub_path, sub.mark, "an empty or null value is not allowed here")
                    clean = False
            elif isinstance(sub, MapNode):
                for key, entry in sub.entries.items():
                    if key in SENTINEL_NAMES:
                        ctx.error(
                            "sentinel_not_allowed",
                            join(sub_path, key),
                            entry.key_mark,
                            f"the reserved word {key!r} cannot be a key here",
                        )
                        clean = False
        return to_plain(node) if clean else INVALID

    def _json(self) -> dict[str, Any]:
        return {}
