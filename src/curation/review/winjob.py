"""The Windows ownership scope of one agent CLI call (T-013c, review rounds 1 and 2, findings F1): a job object that ends every
process in it when its last handle closes, so a descendant of the CLI cannot outlive the call or a launcher that died abruptly.

The child is created INSIDE the job: `CreateProcessW` gets the job in a process attribute list
(`PROC_THREAD_ATTRIBUTE_JOB_LIST`, Windows 10 and newer), so no instant exists in which the child runs, or merely exists,
outside the job (a launcher that dies between "created" and "assigned" used to leave an unowned process behind). The job
carries `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and neither breakaway flag, so a descendant cannot leave it. Sources and what this
does not cover (a process started through WMI or a service): note N170. The whole module body is Windows only;
`process.open_container` imports it on Windows and nowhere else."""

from __future__ import annotations

import sys

if sys.platform == "win32":
    import contextlib
    import ctypes
    import math
    import msvcrt
    import subprocess
    from collections.abc import Callable, Mapping, Sequence
    from ctypes import wintypes
    from pathlib import Path
    from typing import IO, Any

    from .process import ContainmentError

    PROC_THREAD_ATTRIBUTE_JOB_LIST = (
        0x0002000D  # protocol-bound: `UpdateProcThreadAttribute` key (Windows 10 and newer)
    )
    PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002  # protocol-bound: `UpdateProcThreadAttribute` key
    EXTENDED_STARTUPINFO_PRESENT = 0x00080000  # protocol-bound: `CreateProcess` creation flag
    CREATE_UNICODE_ENVIRONMENT = 0x00000400  # protocol-bound: `CreateProcess` creation flag
    STARTF_USESTDHANDLES = 0x00000100  # protocol-bound: `STARTUPINFO.dwFlags`
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000  # protocol-bound: `LimitFlags` value (N170)
    JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1  # protocol-bound: `JOBOBJECTINFOCLASS` value
    JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3  # protocol-bound: `JOBOBJECTINFOCLASS` value
    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9  # protocol-bound: `JOBOBJECTINFOCLASS` value
    # protocol-bound: capacity of the PID list buffer; only asked while the active count is 1, so a list that does not fit
    # (the query then fails) already shows more than one process and counts as alive
    PID_SLOTS = 2
    JOB_KILL_EXIT_CODE = 1  # protocol-bound: the exit code `TerminateJobObject` gives the processes it ends
    DUPLICATE_SAME_ACCESS = 0x00000002  # protocol-bound: `DuplicateHandle` option
    WAIT_OBJECT_0 = 0x00000000  # protocol-bound: `WaitForSingleObject` result
    WAIT_TIMEOUT = 0x00000102  # protocol-bound: `WaitForSingleObject` result
    INFINITE = 0xFFFFFFFF  # protocol-bound: `WaitForSingleObject` timeout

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

    class _ProcessIdList(ctypes.Structure):
        """`JOBOBJECT_BASIC_PROCESS_ID_LIST` with room for `PID_SLOTS` ids (a longer list fails the query: fail closed)."""

        _fields_ = [
            ("NumberOfAssignedProcesses", wintypes.DWORD),
            ("NumberOfProcessIdsInList", wintypes.DWORD),
            ("ProcessIdList", ctypes.c_size_t * PID_SLOTS),
        ]

    class _StartupInfo(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class _StartupInfoEx(ctypes.Structure):
        _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", ctypes.c_void_p)]

    class _ProcessInformation(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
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
        k.TerminateJobObject.restype = wintypes.BOOL
        k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.TerminateProcess.restype = wintypes.BOOL
        k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetCurrentProcess.argtypes = []
        k.DuplicateHandle.restype = wintypes.BOOL
        k.DuplicateHandle.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.HANDLE),
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.GetExitCodeProcess.restype = wintypes.BOOL
        k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.InitializeProcThreadAttributeList.restype = wintypes.BOOL
        k.InitializeProcThreadAttributeList.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        k.UpdateProcThreadAttribute.restype = wintypes.BOOL
        k.UpdateProcThreadAttribute.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        k.DeleteProcThreadAttributeList.restype = None
        k.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        k.CreateProcessW.restype = wintypes.BOOL
        k.CreateProcessW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        return k

    class _WinChild:
        """The root process of a call, as the handle `CreateProcessW` returned (held until the scope closes, so its PID cannot be
        reused while the runner looks at it). The part of the `subprocess.Popen` interface the runner uses."""

        def __init__(self, k: Any, handle: int, pid: int, argv: Sequence[str]) -> None:
            self._k, self._h, self._argv = k, handle, list(argv)
            self.pid = pid
            self.returncode: int | None = None

        def _look(self, milliseconds: int) -> int | None:
            if self.returncode is not None or self._h is None:
                return self.returncode
            result = self._k.WaitForSingleObject(self._h, milliseconds)
            if result == WAIT_TIMEOUT:
                return None
            if result != WAIT_OBJECT_0:
                raise ctypes.WinError(ctypes.get_last_error())
            code = wintypes.DWORD()
            if not self._k.GetExitCodeProcess(self._h, ctypes.byref(code)):
                raise ctypes.WinError(ctypes.get_last_error())
            self.returncode = int(code.value)
            return self.returncode

        def poll(self) -> int | None:
            return self._look(0)

        def wait(self, timeout: float | None = None) -> int:
            milliseconds = (
                INFINITE if timeout is None else min(INFINITE - 1, math.ceil(max(0.0, timeout) * 1000))
            )
            code = self._look(milliseconds)
            if code is None:
                raise subprocess.TimeoutExpired(self._argv, timeout if timeout is not None else 0.0)
            return code

        def kill(self) -> None:
            if self.returncode is None and self._h is not None:
                self._k.TerminateProcess(self._h, JOB_KILL_EXIT_CODE)

        def close(self) -> None:
            if self._h is None:
                return
            try:
                with contextlib.suppress(OSError):
                    self._look(
                        0
                    )  # keep the exit code of a child that ended; a failed look must not keep the handle open
            finally:
                self._k.CloseHandle(self._h)
                self._h = None  # type: ignore[assignment]

    def _environment_block(env: Mapping[str, str]) -> Any:
        """The UTF-16 environment block of `CreateProcessW` (sorted by name, as the API documents; no NUL inside a string)."""
        parts = []
        for name, value in sorted(env.items(), key=lambda item: item[0].upper()):
            if "\0" in name or "\0" in value or not name or "=" in name[1:]:
                raise ValueError("an environment entry holds a NUL or an empty or malformed name")
            parts.append(f"{name}={value}\0")
        return ctypes.create_string_buffer(("".join(parts) + "\0").encode("utf-16-le") + b"\0\0")

    def _owned(release: contextlib.ExitStack, undo: Callable[..., Any], *args: Any) -> None:
        """Register `undo(*args)` with `release`; when the registration itself fails (an allocation failure), run it now, so no
        resource is left between its acquisition and the guard that releases it."""
        try:
            release.callback(undo, *args)
        except BaseException:
            undo(*args)
            raise

    class Job:
        """A job object that ends every process in it when its last handle closes (the launcher's death included)."""

        def __init__(self) -> None:
            self._k = _kernel32()
            handle = self._k.CreateJobObjectW(None, None)
            if not handle:
                raise ContainmentError(f"CreateJobObject failed (error {ctypes.get_last_error()})")
            try:  # until `self._job` holds the handle, this block is the only owner of it
                limits = _ExtendedLimits()
                limits.BasicLimitInformation.LimitFlags = (
                    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE  # no breakaway flag
                )
                if not self._k.SetInformationJobObject(
                    handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
                ):
                    error = ctypes.get_last_error()
                    raise ContainmentError(f"SetInformationJobObject failed (error {error})")
                self._children: list[_WinChild] = []
                self._job: int | None = handle
            except BaseException:
                self._k.CloseHandle(handle)
                raise

        def _inheritable(self, stream: IO[bytes], release: contextlib.ExitStack) -> int:
            """A duplicate of the stream's OS handle that the child may inherit (the original stays non-inheritable). The
            duplicate is registered with `release` the moment it exists, so a failure of any later step closes it."""
            source = msvcrt.get_osfhandle(stream.fileno())
            duplicate = wintypes.HANDLE()
            me = self._k.GetCurrentProcess()
            if not self._k.DuplicateHandle(
                me, source, me, ctypes.byref(duplicate), 0, True, DUPLICATE_SAME_ACCESS
            ):
                raise OSError(f"DuplicateHandle failed (error {ctypes.get_last_error()})")
            handle = duplicate.value
            if (
                not handle
            ):  # a success that wrote no handle: NULL is never valid, and the child would inherit nothing
                raise OSError("DuplicateHandle reported success but returned no handle")
            _owned(release, self._k.CloseHandle, handle)
            return handle

        def spawn(
            self,
            argv: Sequence[str],
            *,
            cwd: Path,
            env: Mapping[str, str] | None,
            stdin: IO[bytes],
            stdout: IO[bytes],
            stderr: IO[bytes],
        ) -> _WinChild:
            """Create the child inside the job in ONE call (the job is in the attribute list), with exactly the three given
            streams inherited. A refusal of the attribute is a `ContainmentError`; any other failure is an `OSError`."""
            if self._job is None:
                raise ContainmentError("the job is closed")
            if any("\0" in element for element in argv):
                raise ValueError("embedded null character in the command")
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline(list(argv)))
            environment = None if env is None else _environment_block(env)
            k = self._k
            child: _WinChild | None = None
            registered = False  # True only once the job's own list holds the child: the hand-over is complete
            created = _ProcessInformation()
            with (
                contextlib.ExitStack() as release
            ):  # every native resource is registered the moment it is acquired

                def drop_unowned() -> None:
                    """The handles of a created process the job does not own yet (the thread handle never is owned). Until the
                    child is registered this guard is responsible for the process handle, whether or not a `_WinChild` was built
                    around it (`close` is idempotent)."""
                    if created.hThread:
                        k.CloseHandle(created.hThread)
                    if not registered:
                        if child is not None:
                            child.close()
                        elif created.hProcess:
                            k.CloseHandle(created.hProcess)

                inherited: list[int] = []
                for stream in (stdin, stdout, stderr):
                    inherited.append(self._inheritable(stream, release))
                size = ctypes.c_size_t(0)
                k.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))  # asks for the size
                attributes = ctypes.create_string_buffer(size.value)
                if not k.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)):
                    raise OSError(
                        f"InitializeProcThreadAttributeList failed (error {ctypes.get_last_error()})"
                    )
                _owned(release, k.DeleteProcThreadAttributeList, attributes)
                jobs = (wintypes.HANDLE * 1)(self._job)
                if not k.UpdateProcThreadAttribute(
                    attributes, 0, PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs, ctypes.sizeof(jobs), None, None
                ):
                    raise ContainmentError(
                        f"the job list attribute was refused (error {ctypes.get_last_error()}; it needs Windows 10 or newer)"
                    )
                handles = (wintypes.HANDLE * len(inherited))(*inherited)
                if not k.UpdateProcThreadAttribute(
                    attributes,
                    0,
                    PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                    handles,
                    ctypes.sizeof(handles),
                    None,
                    None,
                ):
                    raise OSError(f"UpdateProcThreadAttribute failed (error {ctypes.get_last_error()})")
                info = _StartupInfoEx()
                info.StartupInfo.cb = ctypes.sizeof(info)
                info.StartupInfo.dwFlags = STARTF_USESTDHANDLES
                info.StartupInfo.hStdInput, info.StartupInfo.hStdOutput, info.StartupInfo.hStdError = (
                    inherited
                )
                info.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
                _owned(release, drop_unowned)  # before the call: it fills `created`, whatever happens next
                if not k.CreateProcessW(
                    None,
                    command,
                    None,
                    None,
                    True,
                    EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
                    environment,
                    str(cwd),
                    ctypes.byref(info),
                    ctypes.byref(created),
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                child = _WinChild(k, created.hProcess, int(created.dwProcessId), argv)
                self._children.append(child)
                registered = (
                    True  # committed only after the append: from here `Job.close` owns the process handle
                )
            return child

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

        def _only_exited_children_listed(self) -> bool:
            """True when every child of this scope has exited and the job's PID list names no other process. False when it
            cannot be told (a failed query, a list longer than the buffer): the caller then treats the scope as alive."""
            try:
                if any(child.poll() is None for child in self._children):
                    return False
            except OSError:
                return False
            listing = _ProcessIdList()
            if self._job is None or not self._k.QueryInformationJobObject(
                self._job,
                JOB_OBJECT_BASIC_PROCESS_ID_LIST,
                ctypes.byref(listing),
                ctypes.sizeof(listing),
                None,
            ):
                return False
            ours = {child.pid for child in self._children}
            return all(
                listing.ProcessIdList[i] in ours
                for i in range(min(listing.NumberOfProcessIdsInList, PID_SLOTS))
            )

        def alive(self) -> bool:
            """True while a process of the job that has not exited runs; True when it cannot be told (fail closed). The job's
            active count lags the root's exit signal: on CI under load it still counted a root whose handle was signalled
            (`ActiveProcesses` 1 for up to about 13 ms, the PID list naming only that root), so a root that has exited is
            never counted as a process left behind: the one counted process is it when every child has exited and the PID
            list holds no other process (a live descendant is always in that list)."""
            count = self.active()
            if count is None:
                return True
            return count > 1 or (count == 1 and not self._only_exited_children_listed())

        def kill(self) -> None:
            if self._job is not None:
                self._k.TerminateJobObject(self._job, JOB_KILL_EXIT_CODE)

        def _close_job(self) -> None:
            if self._job is not None:  # closing the last handle ends whatever still runs in the job
                handle, self._job = self._job, None
                self._k.CloseHandle(handle)

        def close(self) -> None:
            """Close the job, then every child handle; a failure of one step never skips the others."""
            errors: list[Exception] = []
            try:
                self._close_job()
            except Exception as exc:
                errors.append(exc)
            # a child leaves the list only as it is closed: no step can drop one unclosed
            while self._children:
                child = self._children.pop()
                try:
                    child.close()
                except Exception as exc:
                    errors.append(exc)
            if errors:
                first = errors[0]
                # the traceback holds this frame: a local that still held the error would make a reference cycle, and
                # whatever the frames reference would then live until the next garbage collection
                del errors
                try:
                    raise first
                finally:
                    del first
