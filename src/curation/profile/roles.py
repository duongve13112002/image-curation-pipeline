"""VLM roles: validated against contracts/schemas/vlm_role.v0.schema.json, the one definition (no second copy).

The role is a JSON-Schema-typed object, but a template profile carries sentinels in it. The sentinels are taken
out before the schema runs (and `required` errors for exactly those keys are dropped), so an inspect-level load
of a template validates everything that is already known. Scalars are typed by the schema itself (a key the
schema declares as a string keeps its exact text), never by YAML 1.1 rules.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .problems import Ctx
from .sentinels import SENTINEL_NAMES, Sentinel
from .spec import INVALID, Spec
from .yamlio import MapNode, Node, Scalar, Seq, plain_value, walk

_DROP: Any = object()
# The keys of a role that may carry a sentinel are listed in vlm_role.v0 itself (annotation on the property);
# the exporter derives the template form of the role for profile.v0 from the same annotations.
SENTINEL_KEY = "x-curation-sentinels"
ROLE_TEMPLATE_DEF = "role_template"  # name of the derived definition inside profile.v0 ($defs)


def _dotted(path: str, jpath: tuple[str | int, ...]) -> str:
    out = path
    for part in jpath:
        out = f"{out}[{part}]" if isinstance(part, int) else (f"{out}.{part}" if out else str(part))
    return out


def _json_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    return "object" if isinstance(value, dict) else "array"


def _types(sub: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    t = sub.get("type")
    if isinstance(t, str):
        out.add(t)
    elif isinstance(t, list):
        out.update(t)
    for v in sub.get("enum", []):
        out.add(_json_type(v))
    if "const" in sub:
        out.add(_json_type(sub["const"]))
    for key in ("anyOf", "oneOf"):
        for branch in sub.get(key, []):
            out |= _types(branch)
    return out


def _branch(sub: dict[str, Any], kind: str) -> dict[str, Any]:
    if (
        sub.get("type") == kind
        or (kind == "object" and "properties" in sub)
        or (kind == "array" and "items" in sub)
    ):
        return sub
    for key in ("anyOf", "oneOf"):
        for b in sub.get(key, []):
            found = _branch(b, kind)
            if found:
                return found
    return {}


@dataclass
class _State:
    path: str
    ctx: Ctx
    sentinels: dict[tuple[str | int, ...], str]
    failed: bool = False


def _coerce(node: Node, sub: dict[str, Any], jpath: tuple[str | int, ...], st: _State) -> Any:
    if isinstance(node, MapNode):
        props = _branch(sub, "object").get("properties", {})
        out: dict[str, Any] = {}
        for key, entry in node.entries.items():
            val = _coerce(entry.value, props.get(key, {}), (*jpath, key), st)
            if val is not _DROP:
                out[key] = val
        return out
    if isinstance(node, Seq):
        items = _branch(sub, "array").get("items", {})
        return [_coerce(n, items, (*jpath, i), st) for i, n in enumerate(node.items)]
    text = node.text
    allowed: list[str] = sub.get(SENTINEL_KEY, [])
    if text in SENTINEL_NAMES and (node.plain or allowed):
        # Only a key that lists the sentinel in the role schema may carry it. A quoted reserved word is text,
        # except on a key that lists sentinels (there it would stand in for a real value, as in the profile).
        if node.plain and text in allowed:
            st.sentinels[jpath] = text
        else:
            hint = f"; allowed here: {', '.join(allowed)}" if allowed else ""
            quoted = "" if node.plain else " in any quoting"
            st.ctx.error(
                "sentinel_not_allowed",
                _dotted(st.path, jpath),
                node.mark,
                f"the reserved word {text!r} is not allowed in this role key{quoted}{hint}",
            )
            st.failed = True
        return _DROP
    if not node.plain:
        return text
    if text == "":
        st.ctx.error(
            "type",
            _dotted(st.path, jpath),
            node.mark,
            "the value is empty; an empty value is not read as null, write `null` explicitly",
        )
        st.failed = True
        return text
    typed = plain_value(text)
    want = _types(sub)
    got = _json_type(typed)
    if got == "integer" and "number" in want and "integer" not in want:
        return float(typed)  # type: ignore[arg-type]
    if got in want or (got == "integer" and "number" in want):
        return typed
    if got == "number" and "integer" in want and "string" not in want:
        return text  # 1.0 is not the value of an integer key: hand the schema text so it refuses it
    # null, booleans and numbers are never read as text: on a string key the schema refuses the typed value
    # (handing it the text of 0.0 or 1.5 would turn a number into a string the schema then accepts)
    return typed


@lru_cache(maxsize=8)
def _load_schema(path: str, mtime_ns: int, size: int) -> tuple[dict[str, Any], Draft202012Validator]:
    schema = json.loads(Path(path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema, Draft202012Validator(schema)


def _set(data: Any, jpath: tuple[str | int, ...], value: object) -> None:
    cur = data
    for part in jpath[:-1]:
        cur = cur[part]
    cur[jpath[-1]] = value


def _find_mark(node: Node, jpath: tuple[str | int, ...]) -> Node:
    cur = node
    for part in jpath:
        if isinstance(cur, MapNode) and isinstance(part, str) and part in cur.entries:
            cur = cur.entries[part].value
        elif isinstance(cur, Seq) and isinstance(part, int) and part < len(cur.items):
            cur = cur.items[part]
        else:
            break
    return cur


@dataclass(frozen=True, kw_only=True)
class RoleSpec(Spec):
    """`vlm.roles.<name>`: an object validated by the schema file named `schema_name`."""

    schema_name: str = "vlm_role.v0"

    def describe(self) -> str:
        return f"a role object ({self.schema_name})"

    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        if not isinstance(node, MapNode):
            return self.type_error(node, path, ctx)
        for sub_path, sub_node in walk(node, path):
            ctx.marks[sub_path] = sub_node.mark
        if ctx.schema_dir is None:
            ctx.error("schema", path, node.mark, "no schema directory was given to the loader")
            return INVALID
        file = Path(ctx.schema_dir) / f"{self.schema_name}.schema.json"
        try:
            stat = file.stat()
            schema, validator = _load_schema(str(file), stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError) as exc:
            ctx.error("schema", path, node.mark, f"cannot load {file.name}: {exc}")
            return INVALID
        st = _State(path, ctx, {})
        data = _coerce(node, schema, (), st)
        bad = st.failed
        for err in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]):
            jpath = tuple(err.absolute_path)
            if err.validator == "required" and isinstance(err.instance, dict):
                missing = [p for p in err.validator_value if p not in err.instance]
                if missing and all((*jpath, p) in st.sentinels for p in missing):
                    continue
            ctx.error(
                "role_schema",
                _dotted(path, jpath),
                _find_mark(node, jpath).mark,
                f"{err.message} (by {self.schema_name})",
            )
            bad = True
        if bad:
            return data  # partial: the cross-field rules still read `backend`
        for jpath, name in st.sentinels.items():
            _set(data, jpath, Sentinel(name))
            ctx.sentinels.append((_dotted(path, jpath), name, _find_mark(node, jpath).mark))
        return data

    def _json(self) -> dict[str, Any]:
        return {"$ref": f"#/$defs/{ROLE_TEMPLATE_DEF}"}  # derived from the schema file by export.py


def scalar_text(node: Node) -> str | None:
    return node.text if isinstance(node, Scalar) else None
