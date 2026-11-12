"""The Windows ownership scope of one agent CLI call (T-013c, review round 1 finding F1): a job object that ends every process
in it when its last handle closes, so a descendant of the CLI cannot outlive the call or a launcher that died abruptly.

The child is created suspended (`CREATE_SUSPENDED`), assigned to the job and only then resumed, so it cannot start a
descendant before it is in the job; the job carries `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and neither breakaway flag, so a
descendant cannot leave it. Sources and what this does not cover (a process started through WMI or a service): note N170.
The whole module body is Windows only; `process.open_container` imports it on Windows and nowhere else."""

from __future__ import annotations

import sys

if sys.platform == "win32":
    import ctypes
    import subprocess
    from ctypes import wintypes
    from typing import Any

    from .process import ContainmentError

    PROCESS_SET_QUOTA = (
        0x0100  # protocol-bound: Win32 access right `AssignProcessToJobObject` needs on the process
    )
    PROCESS_TERMINATE = (
        0x0001  # protocol-bound: Win32 access right `AssignProcessToJobObject` needs on the process
    )
    THREAD_SUSPEND_RESUME = 0x0002  # protocol-bound: Win32 access right `ResumeThread` needs
    CREATE_SUSPENDED = 0x00000004  # protocol-bound: `CreateProcess` creation flag (N170)
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000  # protocol-bound: `LimitFlags` value (N170)
    JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1  # protocol-bound: `JOBOBJECTINFOCLASS` value
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9  # protocol-bound: `JOBOBJECTINFOCLASS` value
    TH32CS_SNAPTHREAD = 0x00000004  # protocol-bound: `CreateToolhelp32Snapshot` flag
    JOB_KILL_EXIT_CODE = 1  # protocol-bound: the exit code `TerminateJobObject` gives the processes it ends
    RESUME_FAILED = 0xFFFFFFFF  # protocol-bound: `ResumeThread` returns (DWORD)-1 on failure

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64) for name in ("rd_ops", "wr_ops", "other_ops", "rd_b", "wr_b", "other_b")
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _Accounting(ctypes.Structure):
        _fields_ = [
            ("TotalUserTime", ctypes.c_int64),
            ("TotalKernelTime", ctypes.c_int64),
            ("ThisPeriodTotalUserTime", ctypes.c_int64),
            ("ThisPeriodTotalKernelTime", ctypes.c_int64),
            ("TotalPageFaultCount", wintypes.DWORD),
            ("TotalProcesses", wintypes.DWORD),
            ("ActiveProcesses", wintypes.DWORD),
            ("TotalTerminatedProcesses", wintypes.DWORD),
        ]

    class _ThreadEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    def _kernel32() -> Any:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.restype = wintypes.BOOL
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.QueryInformationJobObject.restype = wintypes.BOOL
        k.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        k.AssignProcessToJobObject.restype = wintypes.BOOL
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.TerminateJobObject.restype = wintypes.BOOL
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenThread.restype = wintypes.HANDLE
        k.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.ResumeThread.restype = wintypes.DWORD
        k.ResumeThread.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Thread32First.restype = wintypes.BOOL
        k.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry)]
        k.Thread32Next.restype = wintypes.BOOL
        k.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry)]
        return k

    class Job:
        """A job object that ends every process in it when its last handle closes (the launcher's death included)."""

        creationflags = CREATE_SUSPENDED  # the child cannot start a descendant before it is in the job
        new_session = False

        def __init__(self) -> None:
            self._k = _kernel32()
            handle = self._k.CreateJobObjectW(None, None)
            if not handle:
                raise ContainmentError(f"CreateJobObject failed (error {ctypes.get_last_error()})")
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE  # no breakaway flag
            if not self._k.SetInformationJobObject(
                handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                error = ctypes.get_last_error()
                self._k.CloseHandle(handle)
                raise ContainmentError(f"SetInformationJobObject failed (error {error})")
            self._job: int | None = handle

        def adopt(self, proc: subprocess.Popen[bytes]) -> None:
            """Put the suspended child into the job, then let it run. Any failure leaves the child suspended and unrun."""
            if self._job is None:
                raise ContainmentError("the job is closed")
            process = self._k.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, proc.pid)
            if not process:
                raise ContainmentError(f"OpenProcess failed (error {ctypes.get_last_error()})")
            try:
                if not self._k.AssignProcessToJobObject(self._job, process):
                    raise ContainmentError(
                        f"AssignProcessToJobObject failed (error {ctypes.get_last_error()})"
                    )
            finally:
                self._k.CloseHandle(process)
            if self._resume(proc.pid) == 0:
                raise ContainmentError("the suspended child has no thread to resume")

        def _resume(self, pid: int) -> int:
            """Resume every thread of the (fresh, one-thread) process with this PID; the number resumed."""
            invalid = ctypes.c_void_p(-1).value
            snapshot = self._k.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
            if not snapshot or snapshot == invalid:
                raise ContainmentError(f"CreateToolhelp32Snapshot failed (error {ctypes.get_last_error()})")
            resumed = 0
            try:
                entry = _ThreadEntry()
                entry.dwSize = ctypes.sizeof(entry)
                more = self._k.Thread32First(snapshot, ctypes.byref(entry))
                while more:
                    if entry.th32OwnerProcessID == pid:
                        thread = self._k.OpenThread(THREAD_SUSPEND_RESUME, False, entry.th32ThreadID)
                        if not thread:
                            raise ContainmentError(f"OpenThread failed (error {ctypes.get_last_error()})")
                        try:
                            if self._k.ResumeThread(thread) == RESUME_FAILED:
                                raise ContainmentError(
                                    f"ResumeThread failed (error {ctypes.get_last_error()})"
                                )
                        finally:
                            self._k.CloseHandle(thread)
                        resumed += 1
                    entry.dwSize = ctypes.sizeof(entry)
                    more = self._k.Thread32Next(snapshot, ctypes.byref(entry))
            finally:
                self._k.CloseHandle(snapshot)
            return resumed

        def active(self) -> int | None:
            """Processes of the job still running; None when the job cannot be asked."""
            if self._job is None:
                return 0
            info = _Accounting()
            if not self._k.QueryInformationJobObject(
                self._job,
                JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
                None,
            ):
                return None
            return int(info.ActiveProcesses)

        def alive(self) -> bool:
            count = self.active()
            return count is None or count > 0  # cannot be asked: not shown to be gone

        def kill(self) -> None:
            if self._job is not None:
                self._k.TerminateJobObject(self._job, JOB_KILL_EXIT_CODE)

        def close(self) -> None:
            if self._job is not None:  # closing the last handle ends whatever still runs in the job
                self._k.CloseHandle(self._job)
                self._job = None
