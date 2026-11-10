#!/usr/bin/env python3
"""Read-only environment report (T-002). Standard library only.

Reads CPU, RAM, OS, Python and pip configuration, disk space and filesystem
types, process limits, one `nvidia-smi` query and the installed torch and
transformers versions (package metadata, no import). It installs nothing,
makes no network probe and loads no model. A fact that cannot be read is
`unknown` with the reason; a fact that needs a GPU run or a model import is
`not_run` with the reason.

Parsers read machine-readable output where the tool offers it (CSV, key
lists, `--output=` columns). A parser accepts a value only when the shape and
the count match what was expected; otherwise the item is `unknown`.

Usage, from the project root with the project venv:
    .venv/Scripts/python.exe -B -I tools/env_report.py --out .tmp/T-002/environment-report.md
"""

from __future__ import annotations

import argparse
import csv
import importlib.metadata as importlib_metadata
import io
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
SCRIPT_VERSION = "3"
TIMEOUT_S = 30
MAX_OUTPUT_LINES = 200
IS_WINDOWS = os.name == "nt"
GIB = 1024**3
# Fields of `nvidia-smi --query-gpu`, in the order the CSV rows carry them.
GPU_QUERY_FIELDS = ["index", "name", "driver_version", "memory.used", "memory.total"]

_USERINFO = re.compile(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@")


@dataclass
class Evidence:
    """One command (or in-process read) and its raw output.

    `output` is stdout plus stderr for display; `stdout` alone is what parsers read.
    """

    command: str
    output: str
    exit_code: int | None
    stdout: str = ""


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
    return Evidence(shown, out or "(no output)", proc.returncode, proc.stdout)


def ps(script: str) -> Evidence:
    """Run one read-only PowerShell query (Windows only)."""
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script])


def local(label: str, text: str) -> Evidence:
    """Record a value read in-process; the label names the call."""
    return Evidence(f"in-process: {label}", text, 0, text)


def read_file(path: str, keep: re.Pattern[str] | None = None) -> Evidence:
    """Read a small text file (procfs, sysfs, cgroup files); no writes."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return Evidence(f"read {path}", f"{type(exc).__name__}: {exc}", None)
    if keep is not None:
        text = "\n".join(line for line in text.splitlines() if keep.search(line))
    if not text.strip():
        return Evidence(f"read {path}", "(empty)", None)
    return Evidence(f"read {path}", text.strip(), 0, text)


def unique_match(pattern: str, text: str) -> str | None:
    """The stripped single capture of `pattern`; None when absent or ambiguous."""
    hits = re.findall(pattern, text, re.MULTILINE)
    if len(hits) != 1:
        return None
    value = hits[0].strip()
    return value or None


def field_value(text: str, name: str) -> str | None:
    """Value of one `Format-List` field; None unless the field appears exactly once."""
    return unique_match(rf"^{re.escape(name)}\s*:(.*)$", text)


def csv_table(text: str, columns: list[str]) -> list[dict[str, str]] | None:
    """Rows of a CSV table whose header is exactly `columns`; None on any mismatch."""
    records = [r for r in csv.reader(io.StringIO(text)) if r]
    if not records or records[0] != columns:
        return None
    rows = []
    for raw in records[1:]:
        if len(raw) != len(columns):
            return None
        rows.append(dict(zip(columns, (c.strip() for c in raw), strict=True)))
    return rows or None


def lscpu_topology(text: str) -> tuple[int, int] | None:
    """(physical cores, logical CPUs) from `lscpu -p=CPU,CORE,SOCKET`; None if malformed.

    Physical cores are the distinct (socket, core) pairs, which stays right on
    hybrid CPUs where the socket and core counts multiply to the wrong number.
    """
    cpus: set[str] = set()
    cores: set[tuple[str, str]] = set()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3 or not parts[0].isdigit():
            return None
        cpus.add(parts[0])
        if parts[1] or parts[2]:  # offline CPUs have empty CORE and SOCKET
            if not (parts[1].isdigit() and parts[2].isdigit()):
                return None
            cores.add((parts[2], parts[1]))
    if not cpus or not cores:
        return None
    return len(cores), len(cpus)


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
        columns = ["Name", "NumberOfCores", "NumberOfLogicalProcessors"]
        ev = ps(
            "Get-CimInstance Win32_Processor | Select-Object "
            + ",".join(columns)
            + " | ConvertTo-Csv -NoTypeInformation"
        )
        rows = csv_table(ev.stdout, columns)
        usable = rows is not None and all(
            r["NumberOfCores"].isdigit()
            and int(r["NumberOfCores"]) > 0
            and r["NumberOfLogicalProcessors"].isdigit()
            for r in rows
        )
        value, reason = "", ""
        if rows is not None and usable:
            cores = sum(int(r["NumberOfCores"]) for r in rows)
            logical_cim = sum(int(r["NumberOfLogicalProcessors"]) for r in rows)
            names = "; ".join(r["Name"] for r in rows)
            value = f"{names}; physical cores {cores}; logical {logical_cim}"
        else:
            reason = "Win32_Processor CSV did not have the expected columns; see output"
        items.append(
            Item(
                "CPU model and physical or logical core counts",
                "value" if value else "unknown",
                value,
                reason,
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
        model = unique_match(r"^Model name:(.*)$", ev.stdout)
        topo_ev = run(["lscpu", "-p=CPU,CORE,SOCKET"])
        topo = lscpu_topology(topo_ev.stdout) if topo_ev.exit_code == 0 else None
        if model and topo and topo[0] > 0:
            value = f"{model}; physical cores {topo[0]}; logical {topo[1]}"
            reason = ""
        else:
            value = ""
            reason = (
                "lscpu did not give one model name and a CPU,CORE,SOCKET table "
                "in the expected form"
            )
        items.append(
            Item(
                "CPU model and physical or logical core counts",
                "value" if value else "unknown",
                value,
                reason,
                [ev, topo_ev],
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
        usable_cpus = len(os.sched_getaffinity(0))
        items.append(
            Item(
                "CPU cores this process may use (affinity)",
                "value",
                str(usable_cpus),
                evidence=[local("len(os.sched_getaffinity(0))", str(usable_cpus))],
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
        total = field_value(total_ev.stdout, "TotalPhysicalMemory")
        free_kib = field_value(free_ev.stdout, "FreePhysicalMemory")
        if total is None or not total.isdigit():
            return [
                Item(
                    "RAM (physical)",
                    "unknown",
                    reason="TotalPhysicalMemory not returned exactly once",
                    evidence=[total_ev, free_ev],
                )
            ]
        txt = f"{int(total) / GIB:.2f} GiB total"
        if free_kib and free_kib.isdigit():
            txt += f"; {int(free_kib) / 1024**2:.2f} GiB free now"
        return [Item("RAM (physical)", "value", txt, evidence=[total_ev, free_ev])]
    ev = read_file("/proc/meminfo", re.compile(r"^(MemTotal|MemAvailable):"))
    total_kib = unique_match(r"^MemTotal:\s*(\d+)\s*kB", ev.stdout)
    avail_kib = unique_match(r"^MemAvailable:\s*(\d+)\s*kB", ev.stdout)
    if total_kib is None:
        return [
            Item(
                "RAM (physical)",
                "unknown",
                reason="/proc/meminfo not readable or MemTotal not present once",
                evidence=[ev],
            )
        ]
    txt = f"{int(total_kib) / 1024**2:.2f} GiB total"
    if avail_kib:
        txt += f"; {int(avail_kib) / 1024**2:.2f} GiB available now"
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
        caption = field_value(ev.stdout, "Caption")
        items.append(
            Item(
                "OS edition and build",
                "value" if caption else "unknown",
                caption or "",
                "" if caption else "Win32_OperatingSystem query gave no Caption once",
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
    first_line = ver.stdout.strip().splitlines()[:1]
    ver_ok = (
        ver.exit_code == 0 and bool(first_line) and first_line[0].startswith("pip ")
    )
    items.append(
        Item(
            "pip version",
            "value" if ver_ok else "unknown",
            first_line[0] if ver_ok else "",
            ""
            if ver_ok
            else f"pip --version did not print a 'pip <version>' line "
            f"(exit {ver.exit_code})",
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
    # One read-only query call: machine-readable CSV, one row per GPU, no units.
    ev = run(
        [
            "nvidia-smi",
            f"--query-gpu={','.join(GPU_QUERY_FIELDS)}",
            "--format=csv,noheader,nounits",
        ]
    )
    rows = csv_table_rows(ev.stdout) if ev.exit_code == 0 else None
    if rows is None:
        reason = (
            f"nvidia-smi query output was not {len(GPU_QUERY_FIELDS)}-column CSV "
            f"with unique GPU indexes (exit {ev.exit_code})"
        )
        return [
            Item(name, "unknown", reason=reason, evidence=[ev]) for name in names_list
        ]

    names = "; ".join(f"GPU{r['index']} {r['name']}" for r in rows)
    gpu_item = Item(
        "GPU model and count",
        "value",
        f"{len(rows)} GPU(s): {names}",
        evidence=[ev],
    )
    drivers = sorted({r["driver_version"] for r in rows})
    driver_txt = (
        f"driver {drivers[0]}" if len(drivers) == 1 else f"drivers {', '.join(drivers)}"
    )
    cuda_item = Item(
        "GPU driver and CUDA version",
        "unknown",
        reason=(
            f"{driver_txt} read from the query; CUDA version is not a --query-gpu "
            "field and this report does not parse the plain nvidia-smi header"
        ),
        evidence=[ev],
    )
    bad = [
        r["index"]
        for r in rows
        if not (r["memory.used"].isdigit() and r["memory.total"].isdigit())
    ]
    if bad:
        vram_item = Item(
            "VRAM in use per GPU",
            "unknown",
            reason=f"memory.used or memory.total not numeric for GPU(s) {', '.join(bad)}",
            evidence=[ev],
        )
    else:
        vram_item = Item(
            "VRAM in use per GPU",
            "value",
            "; ".join(
                f"GPU{r['index']}: {r['memory.used']} MiB used of "
                f"{r['memory.total']} MiB"
                for r in rows
            ),
            evidence=[ev],
        )
    torch_item = Item(
        "torch.cuda availability and device properties",
        "not_run",
        reason="needs importing torch; deferred to T-002b (GPU measurements)",
    )
    return [gpu_item, cuda_item, vram_item, torch_item]


def csv_table_rows(text: str) -> list[dict[str, str]] | None:
    """Parse headerless `nvidia-smi --query-gpu` CSV rows; None unless the shape fits."""
    rows = []
    for raw in csv.reader(io.StringIO(text)):
        if not raw:
            continue
        if len(raw) != len(GPU_QUERY_FIELDS):
            return None
        rows.append(dict(zip(GPU_QUERY_FIELDS, (c.strip() for c in raw), strict=True)))
    if not rows:
        return None
    indexes = [r["index"] for r in rows]
    if not all(i.isdigit() for i in indexes) or len(set(indexes)) != len(indexes):
        return None
    return rows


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
    items: list[Item] = []
    anchor: Path | None = None
    try:
        anchor = nearest_existing(path)
        usage = shutil.disk_usage(str(anchor))
    except (OSError, ValueError) as exc:
        reason = f"cannot measure {path}: {type(exc).__name__}: {exc}"
        items.append(
            Item(
                f"free disk on {label}",
                "unknown",
                reason=reason,
                evidence=[local(f"shutil.disk_usage({str(path)!r})", reason)],
            )
        )
    else:
        note = ""
        if anchor != path:
            note = f"; path does not exist yet, nearest existing ancestor {anchor} measured"
        items.append(
            Item(
                f"free disk on {label}",
                "value",
                f"{usage.free / GIB:.2f} GiB free of {usage.total / GIB:.2f} GiB "
                f"({path}{note})",
                evidence=[local(f"shutil.disk_usage({str(anchor)!r})", repr(usage))],
            )
        )
    if anchor is None:
        items.append(
            Item(
                f"file system type of {label}",
                "unknown",
                reason="no existing ancestor could be measured",
            )
        )
        return items
    if IS_WINDOWS:
        drive = os.path.splitdrive(os.path.abspath(anchor))[0]
        if not re.fullmatch(r"[A-Za-z]:", drive):
            items.append(
                Item(
                    f"file system type of {label}",
                    "unknown",
                    reason=f"not a drive-letter path (got {drive or 'no drive'!r}; "
                    "UNC or relative)",
                )
            )
            return items
        vol = ps(
            f"Get-Volume -DriveLetter {drive[0]} | "
            "Format-List DriveLetter,FileSystemType,FileSystemLabel,Size,SizeRemaining"
        )
        fs_type = field_value(vol.stdout, "FileSystemType")
        items.append(
            Item(
                f"file system type of {label}",
                "value" if fs_type else "unknown",
                fs_type or "",
                "" if fs_type else "Get-Volume gave no FileSystemType exactly once",
                [vol],
            )
        )
        return items
    if shutil.which("df"):
        df_ev = run(["df", "--output=fstype", str(anchor)])
    else:
        df_ev = Evidence("df --output=fstype", "df not found on PATH", None)
    # `--output=fstype` prints a header line "Type" and one value line.
    lines = [line.strip() for line in df_ev.stdout.splitlines() if line.strip()]
    fs_type = (
        lines[1]
        if df_ev.exit_code == 0 and len(lines) == 2 and lines[0] == "Type"
        else None
    )
    items.append(
        Item(
            f"file system type of {label}",
            "value" if fs_type else "unknown",
            fs_type or "",
            ""
            if fs_type
            else f"df --output=fstype did not give a Type header and one value "
            f"(exit {df_ev.exit_code})",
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
