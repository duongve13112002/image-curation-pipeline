"""PM orchestrator of one live agy matrix run (T-AGYFIX): replaces the hand-run step list of the PM's matrix script.

    python -B -I tools/agent-workflow/agy_matrix.py live --runner <matrix runner .py> --agy-config <run profile> \
        --role <role> --evidence-dir runs/matrix[/<role>] --green-log <PM test-set log of these bytes> \
        --waves "T1,T2,T3;T4,T5,T7;..." --worker T1 --python <venv python> --hours 3 \
        [--judge-arg=--h11net-residual-accepted=582 ...] [--real-turn TR] [--i-am-the-pm]

Guarantees (each a refusal, never a warning):
- a fresh raw folder per run: the previous run's `raw`, `raw-probe` and `verdicts.json` of the role's evidence folder
  are moved (never deleted) to `<evidence-dir>/archive/before-<run id>/` before any step runs;
- the green log is explicit: `--green-log` names an existing plain file inside the project, passed to `judge`, and
  its sha256 is kept in the run manifest;
- `record` runs only for a complete, fresh run: every step of THIS run exited 0, `verdicts.json` was written by this
  run's judge, every planned turn left a `host.json` written during this run, no verdict is `fail`, and `agy
  --version` is the one the run started on; the record is assembled into a staging file and replaces the real one
  only with `--i-am-the-pm`.
The runner (`--runner`) is the PM's matrix runner (window, run, host, judge, record subcommands)."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    """A sibling helper by path, so `python -B -I` (no script folder on `sys.path`) works."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fs_links = _load("fs_links", HERE / "fs_links.py")  # links and junctions, never followed
no_window = _load(
    "no_window", HERE / "hooks" / "no_window.py"
)  # the shared hidden-console flags (decision 562)
# protocol-bound: the coarsest file-time step a fresh-run check tolerates (FAT keeps 2 s; NTFS updates the stored
# time from a cached clock tick, measured here: a file written just after `time.time()` carried an earlier mtime).
# A previous run's files are archived before a run, so this slack never admits them.
MTIME_SLACK_SECONDS = 2.0
# artifact-bound: what a run leaves in the role's evidence folder (the runner's names, this tool's step logs and
# manifest); all of it is archived before the next run
RUN_FOLDERS = ("raw", "raw-probe", "verdicts.json", "steps", "run.json")
MANIFEST = "run.json"
VERDICTS = "verdicts.json"
ARCHIVE = "archive"
# protocol-bound: the verdict values a record may hold (agy_backend RESULT_PASS, manual rows, accepted exceptions)
GOOD_VERDICTS = frozenset({"pass", "manual", "accepted"})


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def inside(root: Path, value: str, owner: str) -> Path:
    """A project path: relative to the root or absolute, resolving inside it with no link component."""
    path = Path(value) if os.path.isabs(value) else root / value
    path = Path(os.path.abspath(path))
    if not path.is_relative_to(root):
        raise SystemExit(f"{owner} {value}: not inside the project {root}")
    for parent in [path, *path.parents]:
        if parent == root:
            break
        if fs_links.is_link(parent):
            raise SystemExit(f"{owner} {value}: link component {parent}")
    return path


def green_log(root: Path, value: str) -> Path:
    """The PM's test-set log of these bytes: an existing, non-empty plain file inside the project."""
    path = inside(root, value, "--green-log")
    if not path.is_file() or path.stat().st_size == 0:
        raise SystemExit(f"--green-log {value}: not an existing non-empty file")
    return path


def refuse_links_below(base: Path, path: Path, owner: str) -> None:
    """T-AGYFIX fix round 1 F2: no existing component of `path` below `base` may be a link (a junction `archive` or
    `steps` would move or write run output outside the project)."""
    for part in [path, *path.parents]:
        if part == base or not part.is_relative_to(base):
            break
        if fs_links.is_link(part):
            raise SystemExit(f"{owner} {path}: link component {part}")


def begin_run(evidence: Path, run_id: str, now: float) -> dict[str, Any]:
    """Archive the previous run's folders of this evidence folder (moved, never deleted), then start the manifest."""
    evidence.mkdir(parents=True, exist_ok=True)
    stale = [evidence / n for n in RUN_FOLDERS if os.path.lexists(evidence / n)]
    moved: list[str] = []
    if stale:
        target = evidence / ARCHIVE / f"before-{run_id}"
        refuse_links_below(evidence, target, "the run archive")
        if os.path.lexists(target):
            raise SystemExit(f"{target} exists: one archive per run id")
        target.mkdir(parents=True)
        for path in stale:
            os.replace(path, target / path.name)
            moved.append(path.name)
    for name in RUN_FOLDERS:
        if os.path.lexists(evidence / name):
            raise SystemExit(f"{evidence / name} still exists after the archive: refused")
    manifest = {"run_id": run_id, "started": now, "archived": moved, "steps": []}
    write_manifest(evidence, manifest)
    return manifest


def write_manifest(evidence: Path, manifest: dict[str, Any]) -> None:
    (evidence / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")


def record_problems(
    evidence: Path,
    manifest: dict[str, Any],
    turns: list[str],
    agy_now: tuple[str | None, str | None],
) -> list[str]:
    """Why this run may not be recorded (empty: it may). Pure on the evidence folder and the manifest."""
    problems: list[str] = []
    steps = manifest["steps"]
    names = [s["name"] for s in steps]
    for need in ("window", "host", "judge"):
        if need not in names:
            problems.append(f"step {need} did not run in this run")
    if not any(n.startswith("run ") for n in names):
        problems.append("no run wave ran in this run")
    problems += [f"step {s['name']} exited {s['rc']}" for s in steps if s["rc"] != 0]
    judge = next((s for s in steps if s["name"] == "judge"), None)
    verdicts_file = evidence / VERDICTS
    verdicts: Any = None
    if not verdicts_file.is_file():
        problems.append(f"{VERDICTS} is missing")
    else:
        if judge is None or verdicts_file.stat().st_mtime < judge["start"] - MTIME_SLACK_SECONDS:
            problems.append(f"{VERDICTS} was not written by this run's judge (stale)")
        try:
            verdicts = json.loads(verdicts_file.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{VERDICTS} unreadable ({exc})")
    if verdicts is not None:
        if not isinstance(verdicts, dict) or not verdicts:
            problems.append(f"{VERDICTS}: no case verdicts")
        else:
            bad = sorted(k for k, v in verdicts.items() if v not in GOOD_VERDICTS)
            if bad:
                problems.append(f"cases not passed: {bad[:12]}")
    for tid in turns:
        host = evidence / "raw" / tid / "host.json"
        if not host.is_file():
            problems.append(f"turn {tid}: no raw/{tid}/host.json (not run in this run)")
        elif host.stat().st_mtime < manifest["started"] - MTIME_SLACK_SECONDS:
            problems.append(f"turn {tid}: raw/{tid}/host.json predates this run")
    version_now, sha_now = agy_now
    if version_now is None or version_now != manifest.get("agy_version"):
        problems.append(
            f"agy --version is {version_now!r}, the run started on {manifest.get('agy_version')!r}"
        )
    # fix round 1 F7: a binary replaced during the run under the same version string is another agy
    if sha_now is None or sha_now != manifest.get("agy_sha256"):
        problems.append("the agy binary changed during the run (sha256 differs from the start)")
    return problems


def staged_record_problems(staged: Path, evidence: Path, version: str, sha: str) -> list[str]:
    """The assembled record holds exactly this run's verdicts, all good, on the agy the run started on."""
    try:
        data = json.loads(staged.read_text(encoding="utf-8"))
        verdicts = json.loads((evidence / VERDICTS).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"staged record unreadable ({exc})"]
    problems = []
    cases = {c.get("id"): c.get("result") for c in data.get("cases", []) if isinstance(c, dict)}
    if cases != verdicts:
        problems.append("the staged record's cases are not this run's verdicts")
    if data.get("agy_version") != version:
        problems.append(
            f"the staged record names agy {data.get('agy_version')!r}, the run {version!r}"
        )
    if data.get("agy_sha256") != sha:
        problems.append("the staged record binds another agy binary than the run")
    return problems


def installed_agy(root: Path, config: Path) -> tuple[str | None, str | None]:
    """(`agy --version`, sha256) of the pinned agy: the version through the backend's own contained query (never a
    second parser), the hash of the same file (None when it cannot be read)."""
    sys.path.insert(0, str(HERE))
    import agy_backend as ab

    cfg = ab.load_agy_config(config)
    pins = json.loads(root.joinpath(*cfg["pins_file"].split("/")).read_text(encoding="utf-8"))
    exe = Path(pins["agy"]["path"])
    version = ab.query_version(
        str(exe),
        cfg["version_timeout_seconds"],
        runner=ab.query_runner(root / ".tmp"),
        cwd=root,
        env=ab.child_env(os.environ, cfg["env_allow"]),
    )
    try:
        digest: str | None = sha256(exe)
    except OSError:
        digest = None
    return version, digest


def adoption_residuals(
    root: Path, config: Path, version: str | None, digest: str | None, evidence: Path
) -> list[dict[str, Any]]:
    """T-AGYACCEPT (decision 732): the accepted adoption residuals (`{probe, exit, decision}`) of the adoption entry
    of exactly this agy version and binary; [] when there is none (the profile version, or not adopted). The record
    is read with the backend's own custody checks (it must lie outside the run's evidence folder); a faulty record
    refuses the run."""
    sys.path.insert(0, str(HERE))
    import agy_backend as ab

    cfg = ab.load_agy_config(config)
    entry = next(
        (
            e
            for e in ab.load_adoption(cfg, root, evidence)
            if e["version"] == version and e["agy_sha256"] == digest
        ),
        None,
    )
    return [dict(r) for r in entry.get("accepted_residuals", [])] if entry else []


class Run:
    """One live run: each runner step recorded in the manifest (name, start, rc); `call` is the runner launch (a test
    seam: labelled doubles replace it)."""

    def __init__(
        self,
        a: argparse.Namespace,
        root: Path,
        call: Any = None,
        version: Any = None,
        residuals: Any = None,
    ) -> None:
        self.a, self.root = a, root
        self.evidence = inside(root, a.evidence_dir, "--evidence-dir")
        if not self.evidence.is_relative_to(root / "runs"):
            raise SystemExit(f"--evidence-dir {a.evidence_dir}: not under runs/")
        self.runner = inside(root, a.runner, "--runner")
        self.config = inside(root, a.agy_config, "--agy-config")
        self.green = green_log(root, a.green_log)
        self.call = call or self.launch
        self.version = version or installed_agy
        self.residuals = residuals or adoption_residuals
        self.waves = [w for w in a.waves.split(";") if w]
        self.turns = [t for w in self.waves for t in w.split(",") if t]
        if not self.turns or len(set(self.turns)) != len(self.turns):
            raise SystemExit(f"--waves {a.waves!r}: each turn once, at least one")

    def launch(self, argv: list[str]) -> int:
        """One runner step; its output goes to `<evidence>/steps/<n>-<cmd>.log` (kept as run evidence; the last
        lines are printed), since a hidden-console child has no console of its own to print to."""
        steps = self.evidence / "steps"
        refuse_links_below(self.evidence, steps, "the step log folder")
        steps.mkdir(exist_ok=True)
        log = steps / f"{len(list(steps.iterdir())) + 1:02d}-{argv[0]}.log"
        with log.open("wb") as out:
            rc = subprocess.run(
                [self.a.python, "-B", str(self.runner), *argv],
                cwd=str(self.root),
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=no_window.creationflags(),
            ).returncode
        print("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]))
        return rc

    def common(self) -> list[str]:
        return ["--root", str(self.root), "--agy-config", str(self.config)]

    def step(self, manifest: dict[str, Any], name: str, argv: list[str]) -> int:
        start = time.time()
        rc = self.call(argv)
        manifest["steps"].append({"name": name, "start": start, "rc": rc})
        write_manifest(self.evidence, manifest)
        print(f"==== {name} rc={rc}")
        return rc

    def live(self) -> int:
        a = self.a
        run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        manifest = begin_run(self.evidence, run_id, time.time())
        manifest["agy_version"], manifest["agy_sha256"] = self.version(self.root, self.config)
        # T-AGYACCEPT (decision 732): the run file names the accepted adoption residuals of the measured binary
        manifest["accepted_residuals"] = self.residuals(
            self.root, self.config, manifest["agy_version"], manifest["agy_sha256"], self.evidence
        )
        manifest["green_log"] = {"path": str(self.green), "sha256": sha256(self.green)}
        manifest["turns"] = self.turns
        write_manifest(self.evidence, manifest)
        sys.path.insert(0, str(HERE))
        import agy_backend as ab

        window = self.root.joinpath(*ab.BOOTSTRAP_WINDOW)
        role = ["--role", a.role]
        if self.step(
            manifest,
            "window",
            ["window", *self.common(), *role, "--hours", str(a.hours), "--out", str(window)],
        ):
            return 1  # no window: nothing else can run
        py = ["--python", a.python]
        for wave in self.waves:
            self.step(
                manifest,
                f"run {wave}",
                ["run", *self.common(), *py, "--gate", "bootstrap", "--turns", wave],
            )
        self.step(manifest, "host", ["host", *self.common(), *py, *role])
        self.step(
            manifest,
            "judge",
            ["judge", *self.common(), *role, "--green-log", str(self.green), *a.judge_arg],
        )
        problems = record_problems(
            self.evidence, manifest, self.turns, self.version(self.root, self.config)
        )
        if problems:
            print("record REFUSED (stale or incomplete run):\n  - " + "\n  - ".join(problems))
            return 1
        out = inside(self.root, a.out, "--out")
        staged = out.with_name(f"{out.name}.staged-{run_id}")
        argv = ["record", *self.common(), *role, "--worker", a.worker, "--out", str(staged)]
        if self.step(manifest, "record", argv) or not staged.is_file():
            print("record REFUSED: the runner's record step failed")
            return 1
        problems = staged_record_problems(
            staged, self.evidence, manifest["agy_version"], manifest["agy_sha256"]
        )
        if problems:
            print("record REFUSED:\n  - " + "\n  - ".join(problems))
            return 1
        if not a.i_am_the_pm:
            print(f"record staged at {staged} (pass --i-am-the-pm to replace {out})")
            return 0
        os.replace(staged, out)
        manifest["record"] = {"path": str(out), "sha256": sha256(out)}
        write_manifest(self.evidence, manifest)
        print(f"record {out} replaced from run {run_id}")
        if a.real_turn:
            return self.step(
                manifest,
                f"run {a.real_turn} (real gate)",
                ["run", *self.common(), *py, "--gate", "real", "--turns", a.real_turn],
            )
        return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("live", help="one live matrix run: window, waves, host, judge, record")
    for flag in (
        "--runner",
        "--agy-config",
        "--role",
        "--evidence-dir",
        "--green-log",
        "--waves",
        "--worker",
        "--python",
        "--out",
    ):
        p.add_argument(flag, required=True)
    p.add_argument("--hours", type=float, required=True)
    p.add_argument(
        "--judge-arg", action="append", default=[], help="one extra judge argument (repeatable)"
    )
    p.add_argument("--real-turn", help="the real-gate turn run after the record (optional)")
    p.add_argument("--i-am-the-pm", action="store_true")
    return ap


def main(
    argv: list[str] | None = None,
    call: Any = None,
    version: Any = None,
    root: Path | None = None,
    residuals: Any = None,
) -> int:
    """`call`, `version`, `root` and `residuals` are test seams (labelled doubles and a fixture root); None = the
    live run."""
    a = parser().parse_args(argv)
    root = Path(os.path.abspath(root or HERE.parents[1]))
    if shutil.which(a.python) is None and not Path(a.python).is_file():
        raise SystemExit(f"--python {a.python}: not found")
    return Run(a, root, call, version, residuals).live()


if __name__ == "__main__":
    raise SystemExit(main())
