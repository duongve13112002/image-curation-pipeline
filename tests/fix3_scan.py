"""Fix round 3 structural scan (T-030PP), shared by `tests/cli/test_fix3_structure.py`.

Class a: every wait-shaped call (`wait`, `sleep`, `join`, or `get`/`put` with `timeout=`) in the stop and teardown
modules, keyed by (module, enclosing function). Class c: every `raise` or `set_exception` of a stored attribute or
subscript in `src/curation`, keyed the same way. Nothing here imports the scanned modules.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "curation"

# the modules on the stop, teardown and owner-settlement paths (design B01-B07, D01-D16)
STOP_MODULES = (
    "cancel.py",
    "teardown.py",
    "external.py",
    "timing.py",
    "cli/compose.py",
    "cli/main.py",
    "gpu_pass/run.py",
    "gpu_pass/channel.py",
    "gpu_pass/custody.py",
    "gpu_pass/devices.py",
    "gpu_pass/launch.py",
    "gpu_pass/stdio.py",
    "decode/pool.py",
    "decode/run.py",
    "decode/generation.py",
    "decode/shard.py",
    "concepts/schedule.py",
    "storage/layer.py",
    "storage/pool.py",
    "storage/completion.py",
    "storage/authority.py",
    "flags/inputs.py",
    "dedup/vram.py",
)


def source(rel: str) -> str:
    """The text of `src/curation/<rel>`; test-only `FIX3_OVERRIDE=<rel>=<path>` substitutes a scratch mutant."""
    override = os.environ.get("FIX3_OVERRIDE", "")
    if override.partition("=")[0] == rel:
        return Path(override.partition("=")[2]).read_text(encoding="utf-8")
    return (SRC / rel).read_text(encoding="utf-8")


def _functions(tree: ast.AST) -> dict[ast.AST, str]:
    owner: dict[ast.AST, str] = {}

    def visit(node: ast.AST, name: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = name
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = f"{name}.{child.name}" if name else child.name
            owner[child] = inner
            visit(child, inner)

    visit(tree, "")
    return owner


WAITS = ("wait", "sleep", "join")


def wait_calls() -> set[tuple[str, str, str]]:
    """(module, function, call text) for every wait-shaped call in STOP_MODULES.

    A wait reached through an alias is a row too (extra round 1, RR3-5): a wait method read as a value instead of
    called (`unbounded = cancel.publications.wait`, `target=x.join`, `partial(x.wait)`), reported as `alias <text>`;
    a wait name imported from a module (`from time import sleep`), reported as `import <module>.<name>`; and a
    `getattr` that names a wait, reported as `getattr <text>`. Each is rejected unless reviewed, like a direct call."""
    found: set[tuple[str, str, str]] = set()
    for rel in STOP_MODULES:
        tree = ast.parse(source(rel))
        owner = _functions(tree)
        called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for node in ast.walk(tree):
            where = owner.get(node, "")
            if isinstance(node, ast.Attribute) and node.attr in WAITS and id(node) not in called:
                found.add((rel, where, f"alias {ast.unparse(node)}"))
            elif isinstance(node, ast.ImportFrom):
                for name in node.names:
                    if name.name in WAITS:
                        found.add((rel, where, f"import {node.module}.{name.name}"))
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in WAITS:
                # a wait called through a bare name: an injected parameter (`sleep(...)`) or an imported function
                found.add((rel, where, f"call {node.func.id}"))
            if isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2:
                named = node.args[1]
                if not isinstance(named, ast.Constant) or named.value in WAITS:
                    found.add((rel, where, f"getattr {ast.unparse(node)}"))
            if not isinstance(node.func, ast.Attribute):
                continue
            attr = node.func.attr
            timed = any(k.arg == "timeout" for k in node.keywords)
            if attr in WAITS or (attr in ("get", "put") and timed):
                found.add((rel, where, ast.unparse(node.func)))
    return found


def stored_raises() -> set[tuple[str, str, str]]:
    """(module, function, expression) for every raise / set_exception of an attribute or subscript under src."""
    found: set[tuple[str, str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        tree = ast.parse(source(rel))
        owner = _functions(tree)
        for node in ast.walk(tree):
            value: ast.expr | None = None
            if isinstance(node, ast.Raise):
                value = node.exc
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "set_exception" and node.args:
                    value = node.args[0]
            if isinstance(value, (ast.Attribute, ast.Subscript)):
                found.add((rel, owner.get(node, ""), ast.unparse(value)))
    return found


if __name__ == "__main__":
    for row in sorted(wait_calls()):
        print("A", *row, sep=" | ")
    for row in sorted(stored_raises()):
        print("C", *row, sep=" | ")
