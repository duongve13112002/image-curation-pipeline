"""Delete the stored conversation of a finished Antigravity (agy) job by exact ID (decision 91).

Documentation: tools/agent-workflow/README.md. The orchestrator runs it; the shell guard is not loosened.

    python -B -I tools/agent-workflow/agy_purge.py purge --job-id <JobId> --conversation-id <uuid> [--delete]
    python -B -I tools/agent-workflow/agy_purge.py record --job-id <JobId> --workspace <name> --started <ISO time>

`purge` removes, for one conversation ID, only these entries of the Antigravity CLI store:
`brain/<id>/` (a tree), `conversations/<id>.db` with its SQLite side files, and `presence/<id>.lock`. The default
is a dry run. Exit codes: 0 done (a dry run lists what would go), 1 nothing to do, 2 refused, 3 failed.
`record` appends the finished job to the ledger `.tmp/pm-state/agy-jobs.jsonl` (called by gemini-review.ps1 and
gemini-launch.ps1).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import stat
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS_REL = (
    ".tmp",
    "agy-work",
    "_results",
)  # artifact-bound: where the agy scripts write a job's result
LEDGER_REL = (".tmp", "pm-state", "agy-jobs.jsonl")
STORE_PARTS = (
    ".gemini",
    "antigravity-cli",
)  # artifact-bound: the Antigravity CLI store under the home
STORE_FOLDERS = (
    "brain",
    "conversations",
    "presence",
)  # artifact-bound: the three folders the tool may touch
SQLITE_SIDE_SUFFIXES = ("-wal", "-shm", "-journal")  # protocol-bound: SQLite side-file names
# The same worker marker the hooks use: cli_worker.py sets it for the workers it starts.
WORKER_ENV_FLAG = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"
JOB_ID = re.compile(
    r"^[A-Za-z0-9._-]{1,64}$"
)  # protocol-bound: the -JobId pattern of the agy scripts
EXIT_DONE, EXIT_NOTHING, EXIT_REFUSED, EXIT_FAILED = 0, 1, 2, 3


class Refused(Exception):
    """The request is refused; nothing is deleted (exit 2)."""


def load_sibling(name: str) -> Any:
    """Load a module that sits next to this script (it runs as `python -I`, without a package)."""
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / f"{name}.py"
        )
        if spec is None or spec.loader is None:
            raise SystemExit(f"cannot load {name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def store_root() -> Path:
    """The Antigravity CLI store. One function so tests replace it; no option or variable of the tool redirects it."""
    return Path.home().joinpath(*STORE_PARTS)


def canonical_uuid(text: object) -> str:
    """The ID only as a canonical lowercase UUID (parsed, then compared with its own canonical text)."""
    try:
        canonical = str(uuid.UUID(text))  # type: ignore[arg-type]
    except (ValueError, TypeError, AttributeError):
        canonical = ""
    if not isinstance(text, str) or not text or canonical != text:
        raise Refused(f"conversation id {text!r} is not a canonical UUID; nothing deleted")
    return canonical


def kind_of(path: Path) -> str:
    """`absent`, `link` (symlink or junction), `dir`, `file` or `other`. An entry that cannot be inspected is a
    refusal naming the path, never `absent`."""
    fs_links = load_sibling("fs_links")
    try:
        if fs_links.is_link(path):
            return "link"
        info = os.lstat(path)
    except OSError as exc:
        if getattr(exc, "errno", None) in fs_links.MISSING_ERRNOS or (
            getattr(exc, "winerror", None) in fs_links.MISSING_WINERRORS
        ):
            return "absent"
        raise Refused(f"{path}: cannot be inspected: {exc.__class__.__name__}: {exc}") from exc
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


def read_record(root: Path, job_id: str) -> tuple[dict[str, Any], str]:
    """The result record of a finished job of this checkout: (parsed JSON, `.done` text); refused otherwise."""
    if not JOB_ID.fullmatch(job_id) or set(job_id) <= {"."}:
        raise Refused(f"job id {job_id!r} is not a valid job id; nothing deleted")
    results = root.joinpath(*RESULTS_REL)
    for folder in (root / ".tmp", root / ".tmp" / "agy-work", results):
        if kind_of(folder) == "link":
            raise Refused(f"{folder}: is a link; nothing deleted")
    # Exact name: a case-insensitive file system must not let `JOB` reach the record of `job`.
    try:
        with os.scandir(results) as it:
            names = {e.name for e in it}
    except FileNotFoundError:
        names = set()
    except OSError as exc:
        raise Refused(f"{results}: cannot be listed: {exc.__class__.__name__}: {exc}") from exc
    paths = {suffix: results / f"{job_id}{suffix}" for suffix in (".json", ".done")}
    for suffix, label in (
        (".done", "is not finished (no .done marker)"),
        (".json", "has no result file"),
    ):
        if paths[suffix].name not in names or kind_of(paths[suffix]) != "file":
            raise Refused(f"job {job_id} {label}: {paths[suffix]}")
    try:
        data = json.loads(paths[".json"].read_text(encoding="utf-8-sig"))
        done = paths[".done"].read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        raise Refused(
            f"{paths['.json']}: unreadable result: {exc.__class__.__name__}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise Refused(f"{paths['.json']}: the result is not a JSON object")
    return data, done


def check_ownership(root: Path, job_id: str, conversation_id: str) -> None:
    data, _ = read_record(root, job_id)
    recorded = data.get("conversation_id")
    if not isinstance(recorded, str) or not recorded:
        raise Refused(f"job {job_id} recorded no conversation_id; nothing deleted")
    if recorded != conversation_id:
        raise Refused(f"job {job_id} recorded another conversation than {conversation_id}")


@dataclass(frozen=True)
class Artifact:
    path: Path
    tree: bool
    entries: int  # files and links below a tree (0 for a file)


def count_tree(path: Path) -> int:
    """Entries below a directory without entering a link; an entry that cannot be listed or inspected refuses."""
    total, stack = 0, [path]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                children = [Path(e.path) for e in it]
        except OSError as exc:
            raise Refused(f"{folder}: cannot be listed: {exc.__class__.__name__}: {exc}") from exc
        for child in children:
            total += 1
            if kind_of(child) == "dir":  # a link is counted, never entered
                stack.append(child)
    return total


def build_plan(store: Path, conversation_id: str) -> list[Artifact]:
    """Inspect the store root and the three folders, then every artifact of this one ID; refuse on any link,
    unexpected type or inspection error before anything is removed."""
    for folder in (store, *(store / name for name in STORE_FOLDERS)):
        kind = kind_of(folder)
        if kind == "link":
            raise Refused(f"{folder}: is a link or junction; nothing deleted")
        if kind not in ("absent", "dir"):
            raise Refused(f"{folder}: is not a directory; nothing deleted")
    plan: list[Artifact] = []
    brain = store / "brain" / conversation_id
    db = store / "conversations" / f"{conversation_id}.db"
    files = [db, *(db.with_name(db.name + s) for s in SQLITE_SIDE_SUFFIXES)]
    files.append(store / "presence" / f"{conversation_id}.lock")
    kind = kind_of(brain)
    if kind == "dir":
        plan.append(Artifact(brain, True, count_tree(brain)))
    elif kind != "absent":
        raise Refused(f"{brain}: is a {kind}, not a plain directory; nothing deleted")
    for path in files:
        kind = kind_of(path)
        if kind == "file":
            plan.append(Artifact(path, False, 0))
        elif kind != "absent":
            raise Refused(f"{path}: is a {kind}, not a plain file; nothing deleted")
    return plan


def delete_plan(plan: Sequence[Artifact]) -> tuple[list[Path], list[str]]:
    """Remove each artifact after inspecting it again; trees go through cli_worker.remove_tree_no_follow (a nested
    link is removed itself, its target stays). Returns (removed, failures); a failure does not stop the others."""
    remove_tree = load_sibling("cli_worker").remove_tree_no_follow
    removed: list[Path] = []
    failed: list[str] = []
    for item in plan:
        try:
            if kind_of(item.path) != ("dir" if item.tree else "file"):
                failed.append(f"{item.path}: changed after planning; not removed")
                continue
        except Refused as exc:
            failed.append(str(exc))
            continue
        if item.tree:
            remove_tree(item.path, removed, failed)
            continue
        try:
            item.path.unlink()
        except OSError as exc:
            failed.append(f"{item.path}: {exc.__class__.__name__}: {exc}")
        else:
            removed.append(item.path)
    return removed, failed


def ledger_path(root: Path) -> Path:
    return root.joinpath(*LEDGER_REL)


def append_ledger(root: Path, row: Mapping[str, Any]) -> None:
    path = ledger_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def now_text() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def purge(
    job_id: str, conversation_id: str, *, delete: bool, root: Path, store: Path, out: list[str]
) -> int:
    canonical = canonical_uuid(conversation_id)
    check_ownership(root, job_id, canonical)
    plan = build_plan(store, canonical)
    if not plan:
        out.append(f"nothing to do: no stored data of {canonical} under {store}")
        return EXIT_NOTHING
    verb = "deleted" if delete else "would delete"
    if not delete:
        out.extend(
            f"would delete {a.path}" + (f" (directory tree, {a.entries} entries)" if a.tree else "")
            for a in plan
        )
        out.append("dry run: nothing deleted; pass --delete to delete")
        return EXIT_DONE
    removed, failed = delete_plan(plan)
    out.extend(f"{verb} {p}" for p in removed)
    out.extend(f"NOT removed {line}" for line in failed)
    if failed:
        return EXIT_FAILED
    append_ledger(
        root,
        {"event": "purged", "job_id": job_id, "conversation_id": canonical, "time": now_text()},
    )
    return EXIT_DONE


def record(job_id: str, workspace: str, started: str, *, root: Path, out: list[str]) -> int:
    """Append the finished job to the ledger: job, conversation, workspace, start, end, status."""
    try:
        data, done = read_record(root, job_id)
    except Refused as exc:
        # The launcher still logs the job; an unreadable result is a status, not a crash.
        data, done = {}, f"unreadable: {exc}"
    conversation = data.get("conversation_id")
    row = {
        "event": "finished",
        "job_id": job_id,
        "conversation_id": conversation if isinstance(conversation, str) else "",
        "workspace": workspace,
        "started": started,
        "ended": now_text(),
        "status": str(data.get("status", "UNKNOWN")),
        "done": done.strip(),
    }
    append_ledger(root, row)
    out.append(f"recorded {job_id} in {ledger_path(root)}")
    return EXIT_DONE


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("purge", help="delete one finished job's conversation (dry run by default)")
    p.add_argument("--job-id", required=True)
    p.add_argument("--conversation-id", required=True)
    p.add_argument("--delete", action="store_true", help="really delete; without it only list")
    r = sub.add_parser("record", help="append a finished job to the ledger")
    r.add_argument("--job-id", required=True)
    r.add_argument("--workspace", required=True)
    r.add_argument("--started", required=True)
    return parser.parse_args(argv)


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path = ROOT,
    env: Mapping[str, str] | None = None,
) -> int:
    a = parse_args(argv)
    env = os.environ if env is None else env
    out: list[str] = []
    try:
        if a.cmd == "purge":
            if env.get(WORKER_ENV_FLAG) == "1":
                raise Refused("a worker session may not delete conversation data; nothing deleted")
            code = purge(
                a.job_id, a.conversation_id, delete=a.delete, root=root, store=store_root(), out=out
            )
        else:
            code = record(a.job_id, a.workspace, a.started, root=root, out=out)
    except Refused as exc:
        out.append(f"REFUSED: {exc}")
        code = EXIT_REFUSED
    except OSError as exc:
        out.append(f"FAILED: {exc.__class__.__name__}: {exc}")
        code = EXIT_FAILED
    print("\n".join(out))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
