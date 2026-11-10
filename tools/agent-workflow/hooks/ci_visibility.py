"""SessionStart hook: warn when a CI visibility window may have left the repository public (decision 75).

The warning is driven by the state file of tools/ci/gh_ci.py first (local, no network), so it appears even
when `gh` is missing, unauthenticated or slow; a live check (`gh repo view`, `gh run list`) bounded by
`session_check_timeout_seconds` adds a warning when the repository is public with no unfinished run.
Never blocks: exit 0 on every path, no output when there is nothing to report. Worker sessions are skipped.
Usage: python -B -I ci_visibility.py [--config <ci_config.json>] [--root <project root>]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]
HOOKS = Path(__file__).resolve().parent
CI_DIR = ROOT / "tools" / "ci"


def load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def is_worker(event: dict[str, object]) -> bool:
    """Same rule as session_context.py (shared there, not copied)."""
    session_context = load_module(HOOKS / "session_context.py", "session_context")
    return bool(session_context.is_worker(event.get("session_id")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=CI_DIR / "ci_config.json")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw or "{}")
    except (OSError, ValueError):
        event = {}
    try:
        if isinstance(event, dict) and is_worker(event):
            return 0
        gh_ci = load_module(CI_DIR / "gh_ci.py", "gh_ci")
        root = args.root.resolve()
        cfg = gh_ci.ci_config.load(args.config, root)
        message = gh_ci.session_warning(cfg, root)
    except Exception as exc:  # never block the session; name the problem instead
        message = f"[ci-visibility] check unavailable: {type(exc).__name__}: {exc}"
    if message:
        print(
            json.dumps(
                {
                    "systemMessage": message,
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": message,
                    },
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
