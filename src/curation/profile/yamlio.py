"""Strict YAML reader on top of PyYAML's event parser.

Why not `yaml.safe_load`: it keeps the last of duplicate keys silently and applies YAML 1.1 typing (`010` is the
integer 8, unquoted `off` is False), which would change a keyword or folder name. Here the parser only yields
events; every scalar stays its exact text with a flag for "plain or quoted", and the schema decides the type of
each key (`curation.profile.spec`). Anchors, aliases, explicit tags and several documents are refused, so nothing
beyond plain data can be constructed. Every node carries file, line and column for error messages.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import yaml
from yaml.events import (
    AliasEvent,
    DocumentEndEvent,
    DocumentStartEvent,
    MappingEndEvent,
    MappingStartEvent,
    ScalarEvent,
    SequenceEndEvent,
    SequenceStartEvent,
    StreamEndEvent,
    StreamStartEvent,
)


@dataclass(frozen=True, slots=True)
class Mark:
    file: str
    line: int
    column: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass(frozen=True, slots=True)
class Scalar:
    text: str
    plain: bool
    mark: Mark


@dataclass(frozen=True, slots=True)
class Seq:
    items: tuple[Node, ...]
    mark: Mark


@dataclass(frozen=True, slots=True)
class Entry:
    key_mark: Mark
    value: Node


@dataclass(frozen=True, slots=True)
class MapNode:
    entries: dict[str, Entry] = field(default_factory=dict)
    mark: Mark = Mark("<memory>", 1, 1)


Node = Scalar | Seq | MapNode


class YamlProblem(Exception):
    """A file cannot be read as the supported YAML subset."""

    def __init__(self, message: str, mark: Mark) -> None:
        super().__init__(message)
        self.message = message
        self.mark = mark


# protocol-bound: the scalar grammar of the profile format (JSON-like numbers, `true`/`false`, `null`).
_INT = re.compile(r"[-+]?(0|[1-9][0-9]*)")
_FLOAT = re.compile(r"[-+]?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?")
NULL_TEXTS = ("~", "null")  # the explicit nulls; a bare empty value is not one (spec.py refuses it)
# protocol-bound parser limits: far above any real profile value, below the interpreter's own digit limit, and
# the same on every machine (the interpreter limit is configurable), so a hostile file ends as one refusal.
MAX_NUMBER_CHARS = 100
MAX_DEPTH = 64


def is_int_text(text: str) -> bool:
    return _INT.fullmatch(text) is not None


def is_number_text(text: str) -> bool:
    return _FLOAT.fullmatch(text) is not None


def plain_value(text: str) -> object:
    """Type a plain scalar by the strict grammar (no octal, no sexagesimal, no `yes`/`no`); else the text."""
    if text == "" or text in NULL_TEXTS:
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    if is_int_text(text):
        return int(text)
    if is_number_text(text):
        return float(text)
    return text


class _Builder:
    def __init__(self, events: list[Any], file: str) -> None:
        self._events = events
        self._pos = 0
        self._file = file

    def _mark(self, ev: Any) -> Mark:
        m = ev.start_mark
        return Mark(self._file, m.line + 1, m.column + 1)

    def _next(self) -> Any:
        ev = self._events[self._pos]
        self._pos += 1
        return ev

    def build(self) -> Node:
        ev = self._next()
        if not isinstance(ev, StreamStartEvent):
            raise YamlProblem("not a YAML stream", Mark(self._file, 1, 1))
        ev = self._next()
        if isinstance(ev, StreamEndEvent):
            raise YamlProblem("the file is empty", Mark(self._file, 1, 1))
        if not isinstance(ev, DocumentStartEvent):
            raise YamlProblem("not a YAML document", self._mark(ev))
        node = self._node(1)
        ev = self._next()
        if not isinstance(ev, DocumentEndEvent):
            raise YamlProblem("unexpected content after the document", self._mark(ev))
        ev = self._next()
        if not isinstance(ev, StreamEndEvent):
            raise YamlProblem("several YAML documents in one file are not supported", self._mark(ev))
        return node

    def _scalar(self, ev: ScalarEvent, mark: Mark) -> Scalar:
        text, plain = ev.value, ev.style is None
        if plain and _FLOAT.fullmatch(text):
            # a plain number is bounded and finite once it is read, so `int()` and `float()` are safe everywhere
            if len(text) > MAX_NUMBER_CHARS:
                raise YamlProblem(
                    f"a number longer than {MAX_NUMBER_CHARS} characters is not supported", mark
                )
            if not math.isfinite(float(text)):
                raise YamlProblem(f"the number {text!r} is not finite", mark)
        return Scalar(text=text, plain=plain, mark=mark)

    def _node(self, depth: int) -> Node:
        ev = self._next()
        mark = self._mark(ev)
        if depth > MAX_DEPTH:
            raise YamlProblem(f"nested deeper than {MAX_DEPTH} levels", mark)
        if isinstance(ev, AliasEvent):
            raise YamlProblem("aliases are not supported", mark)
        if getattr(ev, "anchor", None) is not None:
            raise YamlProblem("anchors are not supported", mark)
        if getattr(ev, "tag", None) is not None:
            raise YamlProblem(f"explicit tag {ev.tag!r} is not supported", mark)
        if isinstance(ev, ScalarEvent):
            return self._scalar(ev, mark)
        if isinstance(ev, SequenceStartEvent):
            items: list[Node] = []
            while not isinstance(self._events[self._pos], SequenceEndEvent):
                items.append(self._node(depth + 1))
            self._next()
            return Seq(tuple(items), mark)
        if isinstance(ev, MappingStartEvent):
            entries: dict[str, Entry] = {}
            while not isinstance(self._events[self._pos], MappingEndEvent):
                key_ev = self._events[self._pos]
                if not isinstance(key_ev, ScalarEvent):
                    raise YamlProblem("a mapping key must be a scalar", self._mark(key_ev))
                key = self._node(depth + 1)
                assert isinstance(key, Scalar)
                if key.text in entries:
                    first = entries[key.text].key_mark
                    raise YamlProblem(f"duplicate key {key.text!r} (first at line {first.line})", key.mark)
                entries[key.text] = Entry(key.mark, self._node(depth + 1))
            self._next()
            return MapNode(entries, mark)
        raise YamlProblem("unsupported YAML construct", mark)


def parse_yaml(text: str, file: str) -> Node:
    """Parse one YAML document into nodes; raise `YamlProblem` for anything outside the supported subset."""
    try:
        events = list(yaml.parse(text, Loader=yaml.SafeLoader))
    except yaml.YAMLError as exc:
        pm = getattr(exc, "problem_mark", None)
        mark = Mark(file, pm.line + 1, pm.column + 1) if pm is not None else Mark(file, 1, 1)
        problem = getattr(exc, "problem", None) or str(exc)
        raise YamlProblem(f"invalid YAML: {problem}", mark) from None
    except RecursionError:  # the parser itself, on a hostile nesting
        raise YamlProblem(f"nested deeper than {MAX_DEPTH} levels", Mark(file, 1, 1)) from None
    return _Builder(events, file).build()


def to_plain(node: Node) -> object:
    """Plain Python data of a node tree (plain scalars typed by the strict grammar); for tests and tools."""
    if isinstance(node, Scalar):
        return plain_value(node.text) if node.plain else node.text
    if isinstance(node, Seq):
        return [to_plain(i) for i in node.items]
    return {k: to_plain(e.value) for k, e in node.entries.items()}


def walk(node: Node, path: str = "") -> Iterator[tuple[str, Node]]:
    """Yield every node with its dotted key path (list items as `[i]`)."""
    yield path, node
    if isinstance(node, Seq):
        for i, item in enumerate(node.items):
            yield from walk(item, f"{path}[{i}]")
    elif isinstance(node, MapNode):
        for key, entry in node.entries.items():
            yield from walk(entry.value, f"{path}.{key}" if path else key)
