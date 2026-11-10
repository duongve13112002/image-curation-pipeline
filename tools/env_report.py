#!/usr/bin/env python3
"""Read-only environment report (T-002). Standard library only.

Reads CPU, RAM, OS, Python and pip configuration, disk space and filesystem
types, process limits, one `nvidia-smi` call and the installed torch and
transformers versions (package metadata, no import). It installs nothing,
makes no network probe and loads no model. A fact that cannot be read is
`unknown` with the reason; a fact that needs a GPU run or a model import is
`not_run` with the reason.

Usage, from the project root with the project venv:
    .venv/Scripts/python.exe -B -I tools/env_report.py --out .tmp/T-002/environment-report.md
"""

from __future__ import annotations

import argparse
import importlib.metadata as importlib_metadata
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_VERSION = "2"
TIMEOUT_S = 30
MAX_OUTPUT_LINES = 200
IS_WINDOWS = os.name == "nt"
GIB = 1024**3

_USERINFO = re.compile(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@")


@dataclass
class Evidence:
    """One command (or in-process read) and its raw output."""

    command: str
    output: str
    exit_code: int | None


@dataclass
class Item:
    name: str
    status: str  # "value" | "unknown" | "not_run"
    value: str = ""
    reason: str = ""
    evidence: list[Evidence] = field(default_factory=list)


def redact(text: str) -> str:
    """Hide user:password in URLs (for example a private pip index)."""
    return _USERINFO.sub(r"\1<redacted>@", text)


def run(argv: list[str]) -> Evidence:
    """Run one read-only command without a shell and capture its output."""
    shown = subprocess.list2cmdline(argv)
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=TIMEOUT_S,
            check=False,
        )
    except FileNotFoundError:
        return Evidence(shown, "executable not found", None)
    except subprocess.TimeoutExpired:
        return Evidence(shown, f"timed out after {TIMEOUT_S} s", None)
    except OSError as exc:
        return Evidence(shown, f"OS error: {exc}", None)
    out = redact((proc.stdout + proc.stderr).strip())
    return Evidence(shown, out or "(no output)", proc.returncode)


def ps(script: str) -> Evidence:
    """Run one read-only PowerShell query (Windows only)."""
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script])


def local(label: str, text: str) -> Evidence:
    """Record a value read in-process; the label names the call."""
    return Evidence(f"in-process: {label}", text, 0)


def read_file(path: str, keep: re.Pattern[str] | None = None) -> Evidence:
    """Read a small text file (procfs, sysfs, cgroup files); no writes."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return Evidence(f"read {path}", f"{type(exc).__name__}: {exc}", None)
    if keep is not None:
        text = "\n".join(line for line in text.splitlines() if keep.search(line))
    return Evidence(f"read {path}", text.strip() or "(empty)", 0)


def sum_ints(pattern: str, text: str) -> int:
    return sum(int(x) for x in re.findall(pattern, text, re.MULTILINE))


def nearest_existing(path: Path) -> Path:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def cpu_items() -> list[Item]:
    items: list[Item] = []
    logical = os.cpu_count()
    items.append(
        Item(
            "CPU logical processors (os.cpu_count)",
            "value" if logical else "unknown",
            str(logical or ""),
            "" if logical else "os.cpu_count() returned None",
            [local("os.cpu_count()", str(logical))],
        )
    )
    if IS_WINDOWS:
        ev = ps(
            "Get-CimInstance Win32_Processor | Select-Object Name,"
            "NumberOfCores,NumberOfLogicalProcessors | Format-List"
        )
        names = [
            n.strip() for n in re.findall(r"^Name\s*:\s*(.+)$", ev.output, re.MULTILINE)
        ]
        cores = sum_ints(r"^NumberOfCores\s*:\s*(\d+)", ev.output)
        logical_cim = sum_ints(r"^NumberOfLogicalProcessors\s*:\s*(\d+)", ev.output)
        ok = cores > 0
        value = ""
        if ok:
            value = f"{'; '.join(names)}; physical cores {cores}; logical {logical_cim}"
        items.append(
            Item(
                "CPU model and physical or logical core counts",
                "value" if ok else "unknown",
                value,
                "" if ok else "Win32_Processor query gave no NumberOfCores; see output",
                [ev],
            )
        )
        items.append(
            Item(
                "CPU cores this process may use (affinity)",
                "unknown",
                reason="affinity mask not queried on Windows; os.cpu_count() ignores it",
            )
        )
        return items
    ev = run(["lscpu"])
    if ev.exit_code == 0:
        model = re.search(r"^Model name:\s*(.+)$", ev.output, re.MULTILINE)
        sockets = re.search(r"^Socket\(s\):\s*(\d+)", ev.output, re.MULTILINE)
        per_socket = re.search(
            r"^Core\(s\) per socket:\s*(\d+)", ev.output, re.MULTILINE
        )
        cpus = re.search(r"^CPU\(s\):\s*(\d+)", ev.output, re.MULTILINE)
        parts = []
        if model:
            parts.append(model.group(1).strip())
        if sockets and per_socket:
            cores = int(sockets.group(1)) * int(per_socket.group(1))
            parts.append(f"physical cores {cores}")
        if cpus:
            parts.append(f"logical {cpus.group(1)}")
        items.append(
            Item(
                "CPU model and physical or logical core counts",
                "value" if parts else "unknown",
                "; ".join(parts),
                "" if parts else "lscpu output had none of the expected fields",
                [ev],
            )
        )
    else:
        items.append(
            Item(
                "CPU model and physical or logical core counts",
                "unknown",
                reason=f"lscpu unavailable (exit {ev.exit_code})",
                evidence=[ev],
            )
        )
    if hasattr(os, "sched_getaffinity"):
        usable = len(os.sched_getaffinity(0))
        items.append(
            Item(
                "CPU cores this process may use (affinity)",
                "value",
                str(usable),
                evidence=[local("len(os.sched_getaffinity(0))", str(usable))],
            )
        )
    else:
        items.append(
            Item(
                "CPU cores this process may use (affinity)",
                "unknown",
                reason="no sched_getaffinity on this platform",
            )
        )
    return items


def ram_items() -> list[Item]:
    if IS_WINDOWS:
        total_ev = ps(
            "Get-CimInstance Win32_ComputerSystem | "
            "Select-Object TotalPhysicalMemory | Format-List"
        )
        free_ev = ps(
            "Get-CimInstance Win32_OperatingSystem | "
            "Select-Object FreePhysicalMemory,TotalVisibleMemorySize | Format-List"
        )
        total = re.search(
            r"^TotalPhysicalMemory\s*:\s*(\d+)", total_ev.output, re.MULTILINE
        )
        free_kib = re.search(
            r"^FreePhysicalMemory\s*:\s*(\d+)", free_ev.output, re.MULTILINE
        )
        if total is None:
            return [
                Item(
                    "RAM (physical)",
                    "unknown",
                    reason="TotalPhysicalMemory not returned",
                    evidence=[total_ev, free_ev],
                )
            ]
        txt = f"{int(total.group(1)) / GIB:.2f} GiB total"
        if free_kib:
            txt += f"; {int(free_kib.group(1)) / 1024**2:.2f} GiB free now"
        return [Item("RAM (physical)", "value", txt, evidence=[total_ev, free_ev])]
    ev = read_file("/proc/meminfo", re.compile(r"^(MemTotal|MemAvailable):"))
    total = re.search(r"MemTotal:\s*(\d+)\s*kB", ev.output)
    avail = re.search(r"MemAvailable:\s*(\d+)\s*kB", ev.output)
    if total is None:
        return [
            Item(
                "RAM (physical)",
                "unknown",
                reason="/proc/meminfo not readable",
                evidence=[ev],
            )
        ]
    txt = f"{int(total.group(1)) / 1024**2:.2f} GiB total"
    if avail:
        txt += f"; {int(avail.group(1)) / 1024**2:.2f} GiB available now"
    return [Item("RAM (physical)", "value", txt, evidence=[ev])]


def os_items() -> list[Item]:
    items = [
        Item(
            "OS (platform)",
            "value",
            f"{platform.system()} {platform.release()} ({platform.platform()})",
            evidence=[
                local(
                    "platform.platform(), platform.version()",
                    f"{platform.platform()}\n{platform.version()}",
                )
            ],
        )
    ]
    if IS_WINDOWS:
        ev = ps(
            "Get-CimInstance Win32_OperatingSystem | "
            "Select-Object Caption,Version,OSArchitecture | Format-List"
        )
        caption = re.search(r"^Caption\s*:\s*(.+)$", ev.output, re.MULTILINE)
        items.append(
            Item(
                "OS edition and build",
                "value" if caption else "unknown",
                caption.group(1).strip() if caption else "",
                "" if caption else "Win32_OperatingSystem query gave no Caption",
                [ev],
            )
        )
    return items


def python_items() -> list[Item]:
    venv_active = sys.prefix != sys.base_prefix
    facts = "\n".join(
        [
            f"sys.version: {sys.version}",
            f"sys.executable: {sys.executable}",
            f"sys.prefix: {sys.prefix}",
            f"sys.base_prefix: {sys.base_prefix}",
            f"venv active: {venv_active}",
            f"sys.flags.no_user_site: {sys.flags.no_user_site}",
            f"PYTHONNOUSERSITE: {os.environ.get('PYTHONNOUSERSITE', '(unset)')}",
            "PYTHONDONTWRITEBYTECODE: "
            + os.environ.get("PYTHONDONTWRITEBYTECODE", "(unset)"),
        ]
    )
    return [
        Item(
            "Python version and interpreter",
            "value",
            f"{platform.python_version()} at {sys.executable} "
            f"(venv active: {venv_active})",
            evidence=[
                local("sys.version, sys.executable, sys.prefix, sys.flags", facts)
            ],
        )
    ]


def pip_items(wheelhouse: Path) -> list[Item]:
    items = []
    ver = run([sys.executable, "-m", "pip", "--version"])
    items.append(
        Item(
            "pip version",
            "value" if ver.exit_code == 0 else "unknown",
            ver.output.splitlines()[0] if ver.exit_code == 0 else "",
            "" if ver.exit_code == 0 else f"pip did not run (exit {ver.exit_code})",
            [ver],
        )
    )
    cfg = run([sys.executable, "-m", "pip", "config", "list"])
    items.append(
        Item(
            "pip configuration (index URLs, credentials redacted)",
            "value" if cfg.exit_code == 0 else "unknown",
            cfg.output
            if cfg.exit_code == 0 and len(cfg.output) < 300
            else "see output",
            "" if cfg.exit_code == 0 else f"pip config failed (exit {cfg.exit_code})",
            [cfg],
        )
    )
    items.append(
        Item(
            "pip reachability online",
            "not_run",
            reason="no network probe: T-002 forbids network use; not measured",
        )
    )
    if wheelhouse.is_dir():
        wheels = sorted(p.name for p in wheelhouse.glob("*.whl"))
        listing = local(
            f"list *.whl in {wheelhouse}", "\n".join(wheels) or "(no .whl files)"
        )
        items.append(
            Item(
                "wheelhouse directory in the repository",
                "value",
                f"present, {len(wheels)} wheel(s)",
                evidence=[listing],
            )
        )
    else:
        items.append(
            Item(
                "wheelhouse directory in the repository",
                "value",
                "absent",
                evidence=[local(f"exists {wheelhouse}", "False")],
            )
        )
    return items


def gpu_items(skip_gpu: bool) -> list[Item]:
    names_list = [
        "GPU model and count",
        "GPU driver and CUDA version",
        "VRAM in use per GPU",
    ]
    if skip_gpu:
        return [
            Item(name, "not_run", reason="skipped by --skip-gpu") for name in names_list
        ]
    if shutil.which("nvidia-smi") is None:
        return [
            Item(name, "unknown", reason="nvidia-smi not found on PATH")
            for name in names_list
        ]
    # One read-only call (allowed once by the PM note of 2026-11-11).
    ev = run(["nvidia-smi"])
    text = ev.output
    # Newer drivers print "KMD Version" and "CUDA UMD Version" in the header.
    driver = re.search(r"(?:Driver|KMD) Version:\s*([\d.]+)", text)
    cuda = re.search(r"CUDA (?:UMD )?Version:\s*([\d.]+)", text)
    names = [
        re.sub(r"\s+(WDDM|TCC)$", "", m.group(2).strip())
        for m in re.finditer(
            r"^\|\s+(\d+)\s+(?!N/A\b)([A-Za-z][^|]*?)\s*\|", text, re.MULTILINE
        )
    ]
    mem = re.findall(r"(\d+)MiB\s*/\s*(\d+)MiB", text)
    gpu_ok = ev.exit_code == 0 and bool(names)
    gpu_item = Item(
        "GPU model and count",
        "value" if gpu_ok else "unknown",
        f"{len(names)} GPU(s): " + "; ".join(names) if gpu_ok else "",
        "" if gpu_ok else f"no GPU row parsed (nvidia-smi exit {ev.exit_code})",
        [ev],
    )
    cuda_ok = bool(driver and cuda)
    cuda_item = Item(
        "GPU driver and CUDA version",
        "value" if cuda_ok else "unknown",
        (
            f"driver {driver.group(1)}; CUDA {cuda.group(1)} "
            "(as reported by nvidia-smi)"
            if cuda_ok
            else ""
        ),
        "" if cuda_ok else "version fields not found in nvidia-smi output",
        [ev],
    )
    vram_item = Item(
        "VRAM in use per GPU",
        "value" if mem else "unknown",
        "; ".join(f"GPU{i}: {u} MiB used of {t} MiB" for i, (u, t) in enumerate(mem)),
        "" if mem else "no used/total MiB pair parsed",
        [ev],
    )
    torch_item = Item(
        "torch.cuda availability and device properties",
        "not_run",
        reason="needs importing torch; deferred to T-002b (GPU measurements)",
    )
    return [gpu_item, cuda_item, vram_item, torch_item]


def library_items() -> list[Item]:
    items = []
    for pkg in ("torch", "transformers"):
        label = f"importlib.metadata.version({pkg!r})"
        name = f"{pkg} installed version (metadata, no import)"
        try:
            version = importlib_metadata.version(pkg)
        except importlib_metadata.PackageNotFoundError:
            reason = f"not installed in {sys.executable}"
            items.append(
                Item(name, "unknown", reason=reason, evidence=[local(label, reason)])
            )
            continue
        items.append(Item(name, "value", version, evidence=[local(label, version)]))
    return items


def disk_items(label: str, path: Path) -> list[Item]:
    anchor = nearest_existing(path)
    note = ""
    if anchor != path:
        note = f"; path does not exist yet, nearest existing ancestor {anchor} measured"
    usage = shutil.disk_usage(str(anchor))
    items = [
        Item(
            f"free disk on {label}",
            "value",
            f"{usage.free / GIB:.2f} GiB free of {usage.total / GIB:.2f} GiB "
            f"({path}{note})",
            evidence=[local(f"shutil.disk_usage({str(anchor)!r})", repr(usage))],
        )
    ]
    if shutil.which("df"):
        df_ev = run(["df", "-T", str(anchor)])
    else:
        df_ev = Evidence("df -T", "df not found on PATH", None)
    if IS_WINDOWS:
        drive = Path(os.path.abspath(anchor)).drive.rstrip(":")
        if not drive:
            items.append(
                Item(
                    f"file system type of {label}",
                    "unknown",
                    reason="path has no drive letter (UNC or relative)",
                    evidence=[df_ev],
                )
            )
            return items
        vol = ps(
            f"Get-Volume -DriveLetter {drive} | "
            "Format-List DriveLetter,FileSystemType,FileSystemLabel,Size,SizeRemaining"
        )
        fs = re.search(r"^FileSystemType\s*:\s*(.+)$", vol.output, re.MULTILINE)
        items.append(
            Item(
                f"file system type of {label}",
                "value" if fs else "unknown",
                fs.group(1).strip() if fs else "",
                "" if fs else "Get-Volume gave no FileSystemType",
                [vol, df_ev],
            )
        )
        return items
    lines = df_ev.output.splitlines()
    fs_type = None
    if df_ev.exit_code == 0 and len(lines) >= 2 and len(lines[1].split()) >= 2:
        fs_type = lines[1].split()[1]
    items.append(
        Item(
            f"file system type of {label}",
            "value" if fs_type else "unknown",
            fs_type or "",
            "" if fs_type else f"df -T gave no type (exit {df_ev.exit_code})",
            [df_ev],
        )
    )
    return items


def limit_items() -> list[Item]:
    if IS_WINDOWS:
        reason = (
            "cgroups are Linux-only; Windows job-object limits are not queried "
            "by this report"
        )
        return [
            Item("process CPU limit (cgroup)", "unknown", reason=reason),
            Item("process memory limit (cgroup)", "unknown", reason=reason),
        ]
    items = []
    v2_cpu = read_file("/sys/fs/cgroup/cpu.max")
    v2_mem = read_file("/sys/fs/cgroup/memory.max")
    v1_quota = read_file("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    v1_period = read_file("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    v1_mem = read_file("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    if v2_cpu.exit_code == 0:
        cpu_val, cpu_ev = v2_cpu.output, [v2_cpu]
    elif v1_quota.exit_code == 0 and v1_period.exit_code == 0:
        cpu_val = f"v1 quota {v1_quota.output} / period {v1_period.output} us"
        cpu_ev = [v1_quota, v1_period]
    else:
        cpu_val, cpu_ev = "", [v2_cpu, v1_quota]
    items.append(
        Item(
            "process CPU limit (cgroup)",
            "value" if cpu_val else "unknown",
            cpu_val,
            "" if cpu_val else "no cgroup CPU file readable; no CPU limit visible",
            cpu_ev,
        )
    )
    if v2_mem.exit_code == 0:
        mem_val, mem_ev = v2_mem.output, [v2_mem]
    elif v1_mem.exit_code == 0:
        mem_val, mem_ev = v1_mem.output, [v1_mem]
    else:
        mem_val, mem_ev = "", [v2_mem, v1_mem]
    items.append(
        Item(
            "process memory limit (cgroup)",
            "value" if mem_val else "unknown",
            mem_val,
            "" if mem_val else "no cgroup memory file readable; no limit visible",
            mem_ev,
        )
    )
    try:
        import resource  # POSIX only

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        items.append(
            Item(
                "process address-space limit (RLIMIT_AS)",
                "value",
                f"soft {soft}, hard {hard} (-1 means unlimited)",
                evidence=[local("resource.getrlimit(RLIMIT_AS)", f"{soft}, {hard}")],
            )
        )
    except (ImportError, ValueError, OSError) as exc:
        items.append(
            Item("process address-space limit (RLIMIT_AS)", "unknown", reason=str(exc))
        )
    return items


def collect(data_root: Path, skip_gpu: bool) -> list[Item]:
    items: list[Item] = []
    items += cpu_items()
    items += ram_items()
    items += os_items()
    items += python_items()
    items += pip_items(REPO_ROOT / "wheelhouse")
    items += gpu_items(skip_gpu)
    items += library_items()
    items += disk_items("data_root", data_root)
    items += disk_items("scratch (.tmp)", REPO_ROOT / ".tmp")
    items += limit_items()
    items += [
        Item(
            "throughput of decode, storage, embedding or VLM stages",
            "not_run",
            reason="benchmarks and model loads are out of scope for T-002; "
            "deferred to T-002b",
        ),
        Item(
            "VRAM return to baseline after a GPU job",
            "not_run",
            reason="no GPU job was run",
        ),
    ]
    return items


def cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def render(items: list[Item], meta: list[str]) -> str:
    lines = [
        "# Environment report (T-002)",
        "",
        *meta,
        "",
        "## Summary",
        "",
        "| # | Item | Status | Value or reason |",
        "|---|---|---|---|",
    ]
    for i, it in enumerate(items, 1):
        shown = it.value if it.status == "value" else f"reason: {it.reason}"
        lines.append(f"| {i} | {cell(it.name)} | {it.status} | {cell(shown)} |")
    lines += ["", "## Details"]
    for i, it in enumerate(items, 1):
        lines += ["", f"### {i}. {it.name}", "", f"- Status: `{it.status}`"]
        if it.value:
            lines.append(f"- Value: {it.value}")
        if it.reason:
            lines.append(f"- Reason: {it.reason}")
        for ev in it.evidence:
            out_lines = ev.output.splitlines()
            shown = out_lines[:MAX_OUTPUT_LINES]
            if len(out_lines) > MAX_OUTPUT_LINES:
                extra = len(out_lines) - MAX_OUTPUT_LINES
                shown.append(f"[truncated: {extra} more lines]")
            exit_txt = "n/a" if ev.exit_code is None else str(ev.exit_code)
            lines += [
                "",
                "Command:",
                "```",
                ev.command,
                "```",
                f"Output (exit {exit_txt}):",
                "```",
                *shown,
                "```",
            ]
    return "\n".join(lines) + "\n"


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only environment report (T-002)."
    )
    parser.add_argument(
        "--data-root",
        default=None,
        help="intended data_root (default: <repo>/data); need not exist",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="report file; must lie inside the repository (default: stdout)",
    )
    parser.add_argument(
        "--skip-gpu",
        action="store_true",
        help="do not run nvidia-smi; GPU items become not_run",
    )
    args = parser.parse_args(argv)

    data_root = Path(args.data_root) if args.data_root else REPO_ROOT / "data"
    if not data_root.is_absolute():
        data_root = REPO_ROOT / data_root

    items = collect(data_root, args.skip_gpu)
    counts = {
        k: sum(1 for it in items if it.status == k)
        for k in ("value", "unknown", "not_run")
    }
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    gpu_note = "skipped" if args.skip_gpu else "run once"
    meta = [
        f"Generated (UTC): {stamp}",
        f"Script: tools/env_report.py version {SCRIPT_VERSION}",
        f"Interpreter: {sys.executable}",
        f"Repository root: {REPO_ROOT}",
        f"Intended data_root: {data_root}",
        (
            f"Read-only: queries only; nvidia-smi {gpu_note}; "
            "no installs, no network probe, no model load."
        ),
        (
            f"Counts: value {counts['value']}, unknown {counts['unknown']}, "
            f"not_run {counts['not_run']}"
        ),
    ]
    text = render(items, meta)

    if args.out is None:
        sys.stdout.write(text)
        return 0
    out = Path(args.out)
    if not out.is_absolute():
        out = REPO_ROOT / out
    out = out.resolve()
    if not is_inside(out, REPO_ROOT):
        print("refused: --out must be inside the repository", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {out} ({len(items)} items; {counts})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
