"""T-HANG structural gate (decision 464): every blocking wait in `src/` without a timeout is on the allowlist.

The scan is structural (`ast`, no word list over source text): a call of a blocking method (`get`, `result`,
`acquire`, `wait`, `join`, `join_thread`) whose bound is not provable from the call (no timeout, a literal `None`
timeout or `-1` for `acquire`, `block=True` / `blocking=True` without one, a `*args` or `**kwargs` spread); a
`shutdown` that waits (no literal `wait=False`); a `with` over an executor (its exit is `shutdown(wait=True)`); the
same calls through a simple local or module alias of the bound method (`g = fut.result; g()`, T-HANG F4); a
`concurrent.futures` `wait` / `as_completed` without a provable `timeout`, imported under any name or called through
the module (T-HANG F4a). Each finding is keyed by file, enclosing function and the waited-on callee text. An unlisted
finding fails, and so does a stale allowlist row, so a fixed site leaves the list. Structural limits (not seen):
`functools.partial`, `getattr`, the unbound form `Future.result(fut)`, a timeout variable that is None at run time,
attribute aliases (`self._get = q.get`, `w = concurrent.futures.wait`), waits inside library code."""

from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ALLOWLIST = Path(__file__).with_name("unbounded_waits.json")
BLOCKING = {"get", "result", "acquire", "wait", "join", "join_thread"}
WAITING = BLOCKING | {"shutdown"}  # the method names a local alias is tracked for
CLASSES = {"protocol-bound", "safety-bound", "configurable", "test-only", "defect"}
_UNKNOWN = object()  # an argument that is not a literal: its value is not read structurally
_ABSENT = object()  # an argument not given: the method's default (an infinite wait)


def _literal(node: ast.expr) -> object:
    """The value of a literal argument (`-1` included), else `_UNKNOWN`."""
    if isinstance(node, ast.Constant):
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
    ):
        value = node.operand.value
        return -value if isinstance(value, (int, float)) and not isinstance(value, bool) else _UNKNOWN
    return _UNKNOWN


def _no_deadline(call: ast.Call) -> bool:
    """`await_settled(stage, operation, done, lambda: None)`: the project helper told to wait with no cutoff."""
    deadline = call.args[3] if len(call.args) > 3 else None
    deadline = next((k.value for k in call.keywords if k.arg == "deadline"), deadline)
    return (
        isinstance(deadline, ast.Lambda)
        and isinstance(deadline.body, ast.Constant)
        and deadline.body.value is None
    )


def _argument(call: ast.Call, slot: int, keyword: str) -> object:
    """The literal value given for one parameter, positionally at `slot` or by `keyword`; `_ABSENT` when not given."""
    if len(call.args) > slot:
        return _literal(call.args[slot])
    return next((_literal(k.value) for k in call.keywords if k.arg == keyword), _ABSENT)


def _unbounded(call: ast.Call, method: ast.Attribute | None) -> bool:
    """`method`: the called attribute, read through a local alias when the call is `alias()`. A bound is accepted
    only when it is provable from the call: a spread (`*args`, `**kwargs`) proves none, and a literal `None`
    timeout (`-1` for `acquire`) is the infinite wait it means in the stdlib signatures."""
    name = getattr(call.func, "id", "") if method is None else method.attr
    if name == "await_settled":
        return _no_deadline(call)
    if method is None or name not in WAITING:
        return False
    if any(isinstance(a, ast.Starred) for a in call.args):
        return True
    if name == "shutdown":  # shutdown(wait=True, cancel_futures=False)
        if call.args:  # a positional non-literal is `socket.shutdown(how)` or a variable `wait`: not read
            return _literal(call.args[0]) is True
        return _argument(call, 0, "wait") is not False
    if name == "get":
        # Queue.get(block=True, timeout=None); dict.get(key, default) has a non-True first argument
        block = _argument(call, 0, "block")
        if block is False or (len(call.args) > 0 and block is not True):
            return False
        timeout = _argument(call, 1, "timeout")
    elif name == "acquire":  # Lock.acquire(blocking=True, timeout=-1)
        if _argument(call, 0, "blocking") is False:
            return False
        timeout = _argument(call, 1, "timeout")
        if timeout == -1 and type(timeout) is int:
            return True
    else:  # result, join, wait (timeout=None); join_thread()
        timeout = _argument(call, 0, "timeout")
    # absent (a `**kwargs` spread proves no bound) or literal None
    return timeout is _ABSENT or timeout is None


# concurrent.futures: wait(fs, timeout=None, ...), as_completed(fs, timeout=None)
FUTURES_WAITS = {"wait", "as_completed"}


def _futures_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The names a module binds to `concurrent.futures.wait` / `as_completed` (any `as` name, at any depth), and
    the dotted names it binds to the `concurrent.futures` module itself (`import concurrent.futures [as cf]`,
    `from concurrent import futures [as f]`). T-HANG F4a: these waits were not seen."""
    functions: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module == "concurrent.futures" and alias.name in FUTURES_WAITS:
                    functions.add(alias.asname or alias.name)
                elif node.module == "concurrent" and alias.name == "futures":
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "concurrent.futures":
                    modules.add(alias.asname or alias.name)
    return functions, modules


def _futures_wait(call: ast.Call, functions: set[str], modules: set[str]) -> bool:
    """A futures `wait` / `as_completed` call with no provable `timeout` (slot 1 or keyword; absent, literal None
    or behind a spread)."""
    func = call.func
    named = isinstance(func, ast.Name) and func.id in functions
    dotted = (
        isinstance(func, ast.Attribute) and func.attr in FUTURES_WAITS and ast.unparse(func.value) in modules
    )
    if not (named or dotted):
        return False
    if any(isinstance(a, ast.Starred) for a in call.args):
        return True
    timeout = _argument(call, 1, "timeout")
    return timeout is _ABSENT or timeout is None


def _aliases(node: ast.AST, inherited: dict[str, ast.Attribute]) -> dict[str, ast.Attribute]:
    """Simple aliases of a waiting bound method in one scope (`g = fut.result`), nested scopes excluded; a scope
    sees its enclosing scopes' aliases. Over-approximate: a later rebinding of the name is not tracked."""
    found = dict(inherited)
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        target: ast.expr | None = None
        if isinstance(child, ast.Assign) and len(child.targets) == 1:
            target = child.targets[0]
        elif isinstance(child, ast.AnnAssign):
            target = child.target
        value = child.value if isinstance(child, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(target, ast.Name) and isinstance(value, ast.Attribute) and value.attr in WAITING:
            found[target.id] = value
        stack.extend(ast.iter_child_nodes(child))
    return found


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
    node: ast.AST,
    function: str,
    rel: str,
    contexts: set[str],
    found: set[tuple[str, str, str]],
    aliases: dict[str, ast.Attribute],
    futures: tuple[set[str], set[str]] = (set(), set()),
) -> None:
    for child in ast.iter_child_nodes(node):
        scope = (
            child.name
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            else function
        )
        inner = (
            _aliases(child, aliases)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
            else aliases
        )
        if isinstance(child, ast.Call):
            func = child.func
            method = func if isinstance(func, ast.Attribute) else None
            if isinstance(func, ast.Name) and func.id in aliases:
                method = aliases[func.id]  # `g()` after `g = fut.result` is keyed as `fut.result`
            if _futures_wait(child, *futures):
                found.add((rel, scope, ast.unparse(func)))
            elif _unbounded(child, method):
                receiver = ast.unparse(method.value) if method is not None else ""
                if receiver not in contexts:
                    found.add((rel, scope, ast.unparse(method if method is not None else func)))
        if isinstance(child, (ast.With, ast.AsyncWith)):
            for item in child.items:
                expr = item.context_expr
                if _executor_with(item) and isinstance(expr, ast.Call):
                    found.add((rel, scope, f"with {ast.unparse(expr.func)}"))
        _visit(child, scope, rel, contexts, found, inner, futures)


def scan(root: Path = SRC) -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        _visit(tree, "<module>", rel, _context_vars(tree), found, _aliases(tree, {}), _futures_names(tree))
    return found


def _allowlist() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    return rows


def test_allowlist_rows_are_complete() -> None:
    for row in _allowlist():
        assert set(row) == {"file", "function", "call", "why", "class"}, row
        assert row["class"] in CLASSES and row["why"].strip(), row


def test_no_unbounded_wait_defects_remain() -> None:
    assert [row for row in _allowlist() if row["class"] == "defect"] == []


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


def _scan_source(tmp_path: Path, source: str) -> set[tuple[str, str]]:
    probe = tmp_path / "src" / "probe.py"
    probe.parent.mkdir(exist_ok=True)
    probe.write_text(source, encoding="utf-8")
    global ROOT
    saved, ROOT = ROOT, tmp_path
    try:
        return {(function, call) for _, function, call in scan(tmp_path / "src")}
    finally:
        ROOT = saved


def test_the_scan_sees_the_review_bypasses(tmp_path: Path) -> None:
    """T-HANG F4, the three controls of the review: the direct call, a local bound-method alias and an explicit
    `timeout=None` are each an unbounded wait."""
    found = _scan_source(
        tmp_path,
        "def direct(fut):\n    fut.result()\n"
        "def aliased(fut):\n    get_result = fut.result\n    get_result()\n"
        "def explicit_none(fut):\n    fut.result(timeout=None)\n",
    )
    assert found == {("direct", "fut.result"), ("aliased", "fut.result"), ("explicit_none", "fut.result")}


UNBOUNDED_FORMS = [
    "t.join(None)",
    "fut.result(None)",
    "q.get(True)",
    "q.get(True, None)",
    "q.get(block=True)",
    "q.get(block=True, timeout=None)",
    "lock.acquire(True)",
    "lock.acquire(timeout=-1)",
    "lock.acquire(True, -1)",
    "lock.acquire(blocking=True)",
    "pool.shutdown(True)",
    "pool.shutdown(wait=True, cancel_futures=True)",
    "ev.wait(*a)",
    "fut.result(**kw)",
    "ev.wait(timeout=None)",
]
BOUNDED_FORMS = [
    "q.get(True, 5)",
    "q.get(False)",
    "lock.acquire(False)",
    "lock.acquire(True, 2)",
    "t.join(s)",
    "fut.result(3)",
    "pool.shutdown(False)",
    "pool.shutdown(wait=False)",
    "pool.shutdown(s)",
    "d.get('k', None)",
    "d.get(s)",
    "ev.wait(timeout=s)",
]


def test_the_scan_reads_each_literal_bound(tmp_path: Path) -> None:
    """The rest of the F4 class, one function per form: positional None, block/blocking True, `acquire` -1,
    `shutdown(True)` and spreads are unbounded; a literal or variable timeout, a non-blocking flag and `dict.get`
    are not. Aliases: a module alias, an alias seen from a nested function, and an alias called with a bound."""
    lines = [
        f"def u{i}(t, fut, q, lock, pool, ev, a, kw):\n    {form}\n" for i, form in enumerate(UNBOUNDED_FORMS)
    ]
    lines += [
        f"def b{i}(t, fut, q, lock, pool, ev, d, s):\n    {form}\n" for i, form in enumerate(BOUNDED_FORMS)
    ]
    lines += [
        "g = queue_obj.get\n",
        "def module_alias():\n    g()\n",
        "def outer(fut):\n    r = fut.result\n    def inner():\n        r()\n",
        "def alias_bounded(fut):\n    b = fut.result\n    b(4)\n",
    ]
    found = _scan_source(tmp_path, "".join(lines))
    expected = {(f"u{i}", form.split("(")[0]) for i, form in enumerate(UNBOUNDED_FORMS)}
    expected |= {("module_alias", "queue_obj.get"), ("inner", "fut.result")}
    assert found == expected


def test_the_scan_sees_futures_wait_and_as_completed(tmp_path: Path) -> None:
    """T-HANG F4a: the three review sites' form (`wait` imported from `concurrent.futures`), an `as` name, a
    function-level import and the module forms are unbounded without a timeout; a timeout given (positional,
    keyword, a variable) is bounded, and a `wait` that is not the futures one is read as a method or not at all."""
    found = _scan_source(
        tmp_path,
        "import concurrent.futures\n"
        "import concurrent.futures as cf\n"
        "from concurrent import futures as fx\n"
        "from concurrent.futures import FIRST_COMPLETED, wait, as_completed as ac\n"
        "def u1(fs):\n    done, _ = wait(list(fs), return_when=FIRST_COMPLETED)\n"
        "def u2(fs):\n    wait(fs)\n"
        "def u3(fs):\n    for f in ac(fs):\n        pass\n"
        "def u4(fs):\n    concurrent.futures.wait(fs)\n"
        "def u5(fs):\n    cf.as_completed(fs, None)\n"
        "def u6(fs):\n    fx.wait(fs, timeout=None)\n"
        "def u7(fs, a):\n    wait(*a)\n"
        "def u8(fs):\n    from concurrent.futures import wait as w\n    w(fs)\n"
        "def b1(fs, s):\n    wait(fs, s)\n"
        "def b2(fs):\n    wait(fs, timeout=2, return_when=FIRST_COMPLETED)\n"
        "def b3(fs, s):\n    ac(fs, timeout=s)\n"
        "def b4(fs, s):\n    cf.wait(fs, s)\n"
        "def b5(ev, fs):\n    ev.wait(5)\n",
    )
    assert found == {
        ("u1", "wait"),
        ("u2", "wait"),
        ("u3", "ac"),
        ("u4", "concurrent.futures.wait"),
        ("u5", "cf.as_completed"),
        ("u6", "fx.wait"),
        ("u7", "wait"),
        ("u8", "w"),
    }
    # without the import, a free function named `wait` is not the futures one
    assert _scan_source(tmp_path, "def f(fs):\n    wait(fs)\n") == set()
