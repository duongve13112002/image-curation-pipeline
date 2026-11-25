"""Delete the stored conversation of a finished Antigravity (agy) job by exact ID (decision 91).

Documentation: tools/agent-workflow/README.md. The orchestrator runs it; the shell guard is not loosened.

    python -B -I tools/agent-workflow/agy_purge.py purge --job-id <JobId> --conversation-id <uuid> [--delete]
    python -B -I tools/agent-workflow/agy_purge.py record --job-id <JobId> --workspace <name> --started <ISO time>

`purge` removes, for one conversation ID, only these entries of the Antigravity CLI store:
`brain/<id>/` (a tree), `conversations/<id>.db` with its SQLite side files, and `presence/<id>.lock`. The default
is a dry run. Exit codes: 0 done (a dry run lists what would go), 1 nothing to do, 2 refused, 3 failed.
`record` writes one event file per finished job below `.tmp/pm-state/agy-ledger/` (called by gemini-review.ps1
and gemini-launch.ps1).

Every file system step goes through `anchored_fs.py` (directories held open from the account home or the project
root down, no link followed, no path string re-resolved between a check and its operation).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import uuid
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS_PARTS = (
    ".tmp",
    "agy-work",
    "_results",
)  # artifact-bound: where the agy scripts write a job's result
LEDGER_PARTS = (".tmp", "pm-state", "agy-ledger")  # one exclusive-create file per event below it
STORE_PARTS = (
    ".gemini",
    "antigravity-cli",
)  # artifact-bound: the Antigravity CLI store under the account home
STORE_FOLDERS = (
    "brain",
    "conversations",
    "presence",
)  # artifact-bound: the three folders the tool may touch
SQLITE_SIDE_SUFFIXES = ("-wal", "-shm", "-journal")  # protocol-bound: SQLite side-file names
# The worker marker the hooks use: cli_worker.py sets it for the workers it starts. A courtesy against accidental
# use by a worker, not an authorization boundary (README).
WORKER_ENV_FLAG = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"
JOB_ID = re.compile(
    r"^[A-Za-z0-9._-]{1,64}$"
)  # protocol-bound: the -JobId pattern of the agy scripts
WORKSPACE = re.compile(
    r"^[A-Za-z0-9._-]{1,64}$"
)  # protocol-bound: the workspace-name pattern of agy-job.ps1
STATUS = re.compile(
    r"^[A-Za-z0-9_.-]{1,32}$"
)  # bound: an agy status word; anything else is recorded INVALID
STARTED = re.compile(
    r"^[0-9T:.+Z-]{10,40}$"
)  # bound: an ISO 8601 time as `ToString('o')` writes it
DONE_CODE = re.compile(r"^(?:exit\s+)?(-?\d{1,9})$")  # the two `.done` spellings of the agy scripts
MAX_RECORD_BYTES = 16 * 1024 * 1024  # bound: a result file larger than this is refused unread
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


anchored = load_sibling("anchored_fs")


def account_home() -> Path:
    """The account home from the operating system's account record, never from `HOME` or `USERPROFILE`. One
    function so tests replace it; no option or variable of the tool redirects it."""
    return Path(anchored.os_account_home())


def canonical_uuid(text: object) -> str:
    """The ID only as a canonical lowercase UUID (parsed, then compared with its own canonical text)."""
    try:
        canonical = str(uuid.UUID(text))  # type: ignore[arg-type]
    except (ValueError, TypeError, AttributeError):
        canonical = ""
    if not isinstance(text, str) or not text or canonical != text:
        raise Refused(f"conversation id {text!r} is not a canonical UUID; nothing deleted")
    return canonical


def check_job_id(job_id: str) -> None:
    if not JOB_ID.fullmatch(job_id) or set(job_id) <= {"."}:
        raise Refused(f"job id {job_id!r} is not a valid job id; nothing deleted")


def open_results(stack: ExitStack, root: Path) -> Any:
    """The held `_results` folder of this checkout; a link anywhere below the project root refuses."""
    try:
        return anchored.open_chain(stack, str(root), RESULTS_PARTS)
    except anchored.NotFound as exc:
        raise Refused(f"{exc}: no result folder; nothing deleted") from exc


def read_member(results: Any, job_id: str, suffix: str, names: set[str], missing: str) -> bytes:
    name = f"{job_id}{suffix}"
    if (
        name not in names
    ):  # exact name: a case-insensitive file system must not let `JOB` reach `job`
        raise Refused(f"job {job_id} {missing}: {results.child(name)}")
    try:
        return results.read_file(name, MAX_RECORD_BYTES)
    except anchored.NotFound as exc:
        raise Refused(f"job {job_id} {missing}: {exc}") from exc
    except anchored.Unsafe as exc:
        raise Refused(str(exc)) from exc  # names the exact file that failed


def list_results(results: Any) -> set[str]:
    try:
        return set(results.names())
    except anchored.Unsafe as exc:
        raise Refused(str(exc)) from exc


def read_done(results: Any, job_id: str) -> str:
    """The `.done` marker text of a finished job; refused when the job never finished."""
    check_job_id(job_id)
    raw = read_member(
        results, job_id, ".done", list_results(results), "is not finished (no .done marker)"
    )
    return raw.decode("utf-8-sig", errors="replace")


def read_result(results: Any, job_id: str) -> dict[str, Any]:
    check_job_id(job_id)
    raw = read_member(results, job_id, ".json", list_results(results), "has no result file")
    path = results.child(f"{job_id}.json")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError as exc:  # includes UnicodeDecodeError
        raise Refused(f"{path}: unreadable result: {exc.__class__.__name__}: {exc}") from exc
    if not isinstance(data, dict):
        raise Refused(f"{path}: the result is not a JSON object")
    return data


def check_ownership(data: Mapping[str, Any], job_id: str, conversation_id: str) -> None:
    recorded = data.get("conversation_id")
    if not isinstance(recorded, str) or not recorded:
        raise Refused(f"job {job_id} recorded no conversation_id; nothing deleted")
    if recorded != conversation_id:
        raise Refused(f"job {job_id} recorded another conversation than {conversation_id}")


@dataclass(frozen=True)
class Artifact:
    path: str
    parent: Any  # the held folder that contains the entry
    name: str
    tree: bool
    entries: int  # files and links below a tree (0 for a file)


def build_plan(
    store: Any, conversation_id: str, stack: ExitStack
) -> tuple[list[Artifact], list[str]]:
    """Hold the three store folders, then inspect every artifact of this one ID through them; refuse on a link,
    an unexpected type or any inspection error before anything is removed. Returns (artifacts, absent paths)."""
    folders: dict[str, Any] = {}
    for name in STORE_FOLDERS:
        try:
            folders[name] = stack.enter_context(store.open_dir(name))
        except anchored.NotFound:
            folders[name] = None
    plan: list[Artifact] = []
    absent: list[str] = []
    db = f"{conversation_id}.db"
    wanted = [
        ("brain", conversation_id, True),
        *(("conversations", db + s, False) for s in ("",) + SQLITE_SIDE_SUFFIXES),
    ]
    wanted.append(("presence", f"{conversation_id}.lock", False))
    for folder_name, entry, tree in wanted:
        folder = folders[folder_name]
        path = os.path.join(store.path, folder_name, entry)
        kind = "absent" if folder is None else folder.kind(entry)
        if kind == "absent":
            absent.append(path)
            continue
        if kind != ("dir" if tree else "file"):
            raise Refused(
                f"{path}: is a {kind}, not a plain {'directory' if tree else 'file'}; nothing deleted"
            )
        count = 0
        if tree:
            try:
                with folder.open_dir(entry) as sub:
                    count = sub.count_entries()
            except anchored.NotFound as exc:
                raise Refused(f"{exc}: vanished while it was being planned") from exc
        plan.append(Artifact(path, folder, entry, tree, count))
    return plan, absent


def delete_plan(plan: Sequence[Artifact]) -> tuple[list[str], list[str]]:
    """Remove each artifact through its held folder after looking at it again. A directory is entered only through
    its own held handle; a link inside is removed as an entry and its target is never entered. Returns
    (removed, failures); a failure does not stop the others."""
    removed: list[str] = []
    failed: list[str] = []
    for item in plan:
        try:
            kind = item.parent.kind(item.name)
        except anchored.Unsafe as exc:
            failed.append(str(exc))
            continue
        if kind != ("dir" if item.tree else "file"):
            failed.append(f"{item.path}: changed after planning; not removed")
            continue
        item.parent.remove_tree(item.name, removed, failed)
    return removed, failed


def now_text() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_event_name(event: str) -> str:
    """A unique file name per event; tests replace it to provoke a collision."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{event}-{uuid.uuid4().hex}.json"


def write_event(root: Path, row: Mapping[str, Any]) -> str:
    """One small file per event, created exclusively below a held chain with no link (no lock needed, no line can
    be torn). Returns its path."""
    data = (json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
    with ExitStack() as stack:
        folder = anchored.open_chain(stack, str(root), LEDGER_PARTS, create=True)
        name = new_event_name(str(row["event"]))
        try:
            return str(folder.create_file(name, data))
        except FileExistsError as exc:
            raise Refused(f"{folder.child(name)}: already exists; nothing written") from exc


def purge(
    job_id: str, conversation_id: str, *, delete: bool, root: Path, home: Path, out: list[str]
) -> int:
    canonical = canonical_uuid(conversation_id)
    with ExitStack() as stack:
        results = open_results(stack, root)
        read_done(results, job_id)  # unfinished first: its result is not even parsed
        check_ownership(read_result(results, job_id), job_id, canonical)
    return purge_store(canonical, delete=delete, home=home, out=out, job_id=job_id, root=root)


def purge_store(
    conversation_id: str,
    *,
    delete: bool,
    home: Path,
    out: list[str],
    job_id: str,
    root: Path = ROOT,
) -> int:
    """Delete one conversation's store entries after the caller proved ownership: `purge` from a script job's result
    file, `cli_worker.py retire --purge-transcript` from the registry entry of an agy worker (T-AGYPEER)."""
    canonical = canonical_uuid(conversation_id)
    with ExitStack() as stack:
        try:
            store = anchored.open_chain(stack, str(home), STORE_PARTS)
        except anchored.NotFound as exc:
            out.append(f"nothing to do: the store {exc} does not exist")
            return EXIT_NOTHING
        plan, absent = build_plan(store, canonical, stack)
        out.extend(f"absent {p}" for p in absent)
        if not plan:
            out.append(f"nothing to do: no stored data of {canonical} under {store.path}")
            return EXIT_NOTHING
        if not delete:
            out.extend(
                f"would delete {a.path}"
                + (f" (directory tree, {a.entries} entries)" if a.tree else "")
                for a in plan
            )
            out.append("dry run: nothing deleted; pass --delete to delete")
            return EXIT_DONE
        anchored.checkpoint("planned", store.path)
        removed, failed = delete_plan(plan)
    out.extend(f"deleted {p}" for p in removed)
    out.extend(f"NOT removed {line}" for line in failed)
    if failed:
        return EXIT_FAILED
    try:
        write_event(
            root,
            {"event": "purged", "job_id": job_id, "conversation_id": canonical, "time": now_text()},
        )
    except (Refused, anchored.Unsafe, OSError) as exc:
        out.append(f"deleted, but the ledger event was not written: {exc}")
        return EXIT_FAILED
    return EXIT_DONE


def check_pattern(label: str, value: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Refused(f"{label} {value!r} does not match {pattern.pattern}; nothing recorded")
    return value


def record(job_id: str, workspace: str, started: str, *, root: Path, out: list[str]) -> int:
    """Write the event of a finished job: job, conversation, workspace, start, end, status. Every field is
    validated and bounded; a job without its `.done` marker is refused, an unreadable result gets its own event."""
    check_job_id(job_id)
    check_pattern("workspace", workspace, WORKSPACE)
    check_pattern("started", started, STARTED)
    with ExitStack() as stack:
        results = open_results(stack, root)
        done = read_done(results, job_id)
        try:
            data, event = read_result(results, job_id), "finished"
        except Refused:
            data, event = {}, "result_unreadable"
    conversation = data.get("conversation_id")
    status = data.get("status")
    code = DONE_CODE.fullmatch(done.strip())
    row = {
        "event": event,
        "job_id": job_id,
        "conversation_id": conversation
        if isinstance(conversation, str) and is_canonical_uuid(conversation)
        else "",
        "workspace": workspace,
        "started": started,
        "ended": now_text(),
        "status": status if isinstance(status, str) and STATUS.fullmatch(status) else "INVALID",
        "done_code": int(code.group(1)) if code else None,
    }
    if event == "result_unreadable":
        row["status"] = "UNREADABLE"
    out.append(f"recorded {job_id}: {write_event(root, row)}")
    return EXIT_DONE


def is_canonical_uuid(text: str) -> bool:
    try:
        canonical_uuid(text)
    except Refused:
        return False
    return True


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("purge", help="delete one finished job's conversation (dry run by default)")
    p.add_argument("--job-id", required=True)
    p.add_argument("--conversation-id", required=True)
    p.add_argument("--delete", action="store_true", help="really delete; without it only list")
    r = sub.add_parser("record", help="write the event file of a finished job")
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
                a.job_id,
                a.conversation_id,
                delete=a.delete,
                root=root,
                home=account_home(),
                out=out,
            )
        else:
            code = record(a.job_id, a.workspace, a.started, root=root, out=out)
    except (Refused, anchored.Unsafe) as exc:
        out.append(f"REFUSED: {exc}")
        code = EXIT_REFUSED
    except OSError as exc:
        out.append(f"FAILED: {exc.__class__.__name__}: {exc}")
        code = EXIT_FAILED
    print("\n".join(out))
    return code


if __name__ == "__main__":
    # A path or name that the console encoding cannot show must not turn a result into a traceback.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    raise SystemExit(main())
