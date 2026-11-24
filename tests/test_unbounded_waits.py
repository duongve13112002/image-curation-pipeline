"""T-HANG structural gate (decision 464): every blocking wait in `src/` without a timeout is on the allowlist.

The scan is structural (`ast`, no word list over source text): a call of a blocking method (`get`, `result`,
`acquire`, `wait`, `join`, `join_thread`) with no positional argument and no `timeout`, `block=False` or
`blocking=False` keyword; a `shutdown` that waits (no `wait=False`); a `with` over an executor (its exit is
`shutdown(wait=True)`). Each finding is keyed by file, enclosing function and the call's callee text. An
unlisted finding fails, and so does a stale allowlist row, so a fixed site leaves the list."""

from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ALLOWLIST = Path(__file__).with_name("unbounded_waits.json")
BLOCKING = {"get", "result", "acquire", "wait", "join", "join_thread"}
NONBLOCKING = {("block", False), ("blocking", False), ("wait", False)}
CLASSES = {"protocol-bound", "safety-bound", "configurable", "test-only", "defect"}


def _constant(node: ast.expr) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def _no_deadline(call: ast.Call) -> bool:
    """`await_settled(stage, operation, done, lambda: None)`: the project helper told to wait with no cutoff."""
    deadline = call.args[3] if len(call.args) > 3 else None
    deadline = next((k.value for k in call.keywords if k.arg == "deadline"), deadline)
    return (
        isinstance(deadline, ast.Lambda)
        and isinstance(deadline.body, ast.Constant)
        and deadline.body.value is None
    )


def _unbounded(call: ast.Call) -> bool:
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    if name == "await_settled":
        return _no_deadline(call)
    if not isinstance(call.func, ast.Attribute):
        return False
    keywords = {k.arg: _constant(k.value) for k in call.keywords}
    if any((name, keywords.get(name, True)) in NONBLOCKING for name in ("block", "blocking", "wait")):
        return False
    if call.func.attr == "shutdown":
        return not call.args  # `shutdown(False)` is the positional `wait=False`
    if call.func.attr not in BLOCKING:
        return False
    return not call.args and "timeout" not in keywords


def _executor_with(item: ast.withitem) -> bool:
    expr = item.context_expr
    if not isinstance(expr, ast.Call):
        return False
    name = expr.func.attr if isinstance(expr.func, ast.Attribute) else getattr(expr.func, "id", "")
    return name.endswith("Executor")


def _context_vars(tree: ast.Module) -> set[str]:
    """Module names bound to `ContextVar(...)`: their `.get()` reads a context, it never waits."""
    names: set[str] = set()
    for node in tree.body:
        target: ast.expr | None = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        value = node.value if isinstance(node, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(target, ast.Name) and isinstance(value, ast.Call):
            func = value.func
            if (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")) == "ContextVar":
                names.add(target.id)
    return names


def _visit(
    node: ast.AST, function: str, rel: str, contexts: set[str], found: set[tuple[str, str, str]]
) -> None:
    for child in ast.iter_child_nodes(node):
        scope = (
            child.name
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            else function
        )
        if isinstance(child, ast.Call) and _unbounded(child):
            receiver = ast.unparse(child.func.value) if isinstance(child.func, ast.Attribute) else ""
            if receiver not in contexts:
                found.add((rel, scope, ast.unparse(child.func)))
        if isinstance(child, (ast.With, ast.AsyncWith)):
            for item in child.items:
                expr = item.context_expr
                if _executor_with(item) and isinstance(expr, ast.Call):
                    found.add((rel, scope, f"with {ast.unparse(expr.func)}"))
        _visit(child, scope, rel, contexts, found)


def scan(root: Path = SRC) -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        _visit(tree, "<module>", rel, _context_vars(tree), found)
    return found


def _allowlist() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    return rows


def test_allowlist_rows_are_complete() -> None:
    for row in _allowlist():
        assert set(row) == {"file", "function", "call", "why", "class"}, row
        assert row["class"] in CLASSES and row["why"].strip(), row


def test_every_unbounded_wait_is_classified() -> None:
    listed = {(r["file"], r["function"], r["call"]) for r in _allowlist()}
    found = scan()
    assert sorted(found - listed) == [], "an unbounded wait is not on tests/unbounded_waits.json"
    assert sorted(listed - found) == [], "a row of tests/unbounded_waits.json matches no site: remove it"


def test_the_scan_sees_each_shape(tmp_path: Path) -> None:
    """The gate's own control: each shape is found, each bounded form is not."""
    probe = tmp_path / "src" / "probe.py"
    probe.parent.mkdir()
    probe.write_text(
        "var = contextvars.ContextVar('v')\n"
        "def f(q, fut, t, pool, ev):\n"
        "    q.get(); fut.result(); t.join(); ev.wait(); pool.shutdown(); pool.shutdown(wait=True)\n"
        "    q.get(timeout=1); fut.result(2); t.join(3); ev.wait(timeout=4); pool.shutdown(wait=False)\n"
        "    q.get(block=False); d = {}.get('k'); var.get()\n"
        "    await_settled('s', 'o', done, lambda: None); await_settled('s', 'o', done, lambda: 1.0)\n"
        "    with ThreadPoolExecutor(2) as p:\n"
        "        pass\n",
        encoding="utf-8",
    )
    global ROOT
    saved, ROOT = ROOT, tmp_path
    try:
        found = {call for _, _, call in scan(tmp_path / "src")}
    finally:
        ROOT = saved
    assert found == {
        "q.get",
        "fut.result",
        "t.join",
        "ev.wait",
        "pool.shutdown",
        "with ThreadPoolExecutor",
        "await_settled",
    }
