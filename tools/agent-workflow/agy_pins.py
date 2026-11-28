"""T-AGYBUILD2 measure-pins command (D1'', D2): the PM writes `agy.pins_file` and checks it.

PM-run, never a builder path. Run from the project root with the project venv interpreter:

    .venv/Scripts/python.exe -B -I tools/agent-workflow/agy_pins.py measure --workspace <ws>
    .venv/Scripts/python.exe -B -I tools/agent-workflow/agy_pins.py verify --workspace <ws>

`measure` takes three executables: `--interpreter` (default: the base CPython behind the running venv, never the
venv's own `python.exe`), `--codex` (default: the `agy.test_runner` Codex command as `resolve_test_runner` resolves
it for the workspace) and `--agy` (default: `agents.antigravity.cli` of `<root>/.agents/project.json` through
`which`, the same lookup the worker start records). Each goes through `agy_backend.measure_pins`; the record is
written to a temporary file beside the target and moved over it only after the custody checks, then read back with
`load_pins`. Any refusal leaves the old file as it was. `verify` runs `load_pins` alone. Both print the
`pins_sha256` a matrix record binds, so the live matrix is rerun after every `measure`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def backend() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location("agy_backend", HERE / "agy_backend.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def default_interpreter() -> str:
    """The base CPython of the running venv. Outside a venv there is no base to derive: the PM names it."""
    if sys.prefix == sys.base_prefix:
        raise SystemExit("not running in a venv: pass --interpreter <base python executable>")
    # CPython's private but stable name for the executable a venv was created from (`site`/`venv` use it)
    base: str = sys._base_executable  # type: ignore[attr-defined]
    return os.path.realpath(base)


def default_agy(root: Path) -> str:
    """`agents.antigravity.cli` through `which`, resolved (the lookup `agy_backend.resolve_worker` stores)."""
    try:
        data = json.loads((root / ".agents" / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"{root}/.agents/project.json unreadable ({type(exc).__name__}): pass --agy"
        ) from exc
    entry = (data.get("agents") or {}).get("antigravity") if isinstance(data, dict) else None
    if (
        not isinstance(entry, dict)
        or entry.get("enabled") is not True
        or not isinstance(entry.get("cli"), str)
    ):
        raise SystemExit(
            ".agents/project.json: agents.antigravity is not enabled with a cli name: pass --agy"
        )
    found: str | None = shutil.which(str(entry["cli"]))
    if not found:
        raise SystemExit(f"agy CLI {entry['cli']!r} is not on PATH: pass --agy")
    return str(Path(found).resolve())


def default_codex(ab: Any, cfg: dict[str, Any], root: Path, ws: Path) -> str:
    """The `agy.test_runner` Codex command as resolved for the workspace. A checkout without its Git-ignored Codex
    runtime file (a worktree) refuses with the resolver's reason: the PM then names the native exe."""
    try:
        return str(ab.resolve_test_runner(cfg, root, ws, ab.GATE_NAME, os.environ)["command"][0])
    except SystemExit as exc:
        raise SystemExit(f"{exc}; pass --codex <the native codex executable>") from exc


def write_pins(ab: Any, path: Path, ws: Path, data: dict[str, Any]) -> None:
    """Custody before the write: no link component, outside the workspace, the old file (if any) a plain
    single-link file; the new bytes land in an exclusive temporary file in the same folder, then `os.replace`."""
    ab.codex().refuse_link_components(path)
    ab.outside_worktree(path, ws, "agy.pins_file")
    if not ab._absent(path, "agy.pins_file"):
        ab._plain_file(path, "agy.pins_file")
    path.parent.mkdir(parents=True, exist_ok=True)
    ab.codex().refuse_link_components(path)  # a folder made above is checked again
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(json.dumps(data, indent=1, sort_keys=True).encode("utf-8") + b"\n")
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("measure", "verify"))
    ap.add_argument("--workspace", required=True, help="agy workspace the pins are checked against")
    ap.add_argument("--config", help="agy profile file (default: the tracked agy_profiles.json)")
    ap.add_argument("--interpreter", help="base CPython executable (default: the venv's base)")
    ap.add_argument("--codex", help="Codex executable (default: the resolved agy.test_runner)")
    ap.add_argument("--agy", help="agy executable (default: agents.antigravity.cli through which)")
    a = ap.parse_args(argv)
    ab = backend()
    cfg = ab.load_agy_config(Path(a.config) if a.config else None)
    ws = Path(os.path.abspath(a.workspace))
    path = root.joinpath(*cfg["pins_file"].split("/"))
    if a.command == "measure":
        # every path rule (absolute, `.exe`, no link, outside the workspace) is `measure_exe`'s, not repeated here
        paths = {
            "interpreter": a.interpreter or default_interpreter(),
            "codex": a.codex or default_codex(ab, cfg, root, ws),
            "agy": a.agy or default_agy(root),
        }
        write_pins(ab, path, ws, ab.measure_pins(paths, root, ws))
    pins, digest = ab.load_pins(cfg, root, ws)
    for key in sorted(pins):
        print(f"{key}={pins[key]['path']} sha256={pins[key]['sha256']}")
    print(f"pins_file={path}")
    print(f"pins_sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
