# N186: Windows error mode (`SetErrorMode`) and child inheritance

Task T-SEMODE. Primary sources read 2026-11-16 (Microsoft Learn).

| Claim | Class | Source |
| --- | --- | --- |
| `SetErrorMode(UINT)` returns the previous mode; flags `SEM_FAILCRITICALERRORS` 0x0001 (no critical-error box), `SEM_NOGPFAULTERRORBOX` 0x0002 ("does not invoke Windows Error Reporting"), `SEM_NOOPENFILEERRORBOX` 0x8000 (`OpenFile` shows no box) | documented | https://learn.microsoft.com/en-us/windows/win32/api/errhandlingapi/nf-errhandlingapi-seterrormode |
| "A child process inherits the error mode of its parent process"; `GetErrorMode` reads the process mode | documented | same page |
| `SEM_NOGPFAULTERRORBOX` only stops WER being invoked; the WER UI itself is disabled with `WerSetFlags(WER_FAULT_REPORTING_NO_UI)` | documented | same page |
| Page advises every application call `SetErrorMode(SEM_FAILCRITICALERRORS)` at startup so dialogs do not hang it | documented | same page |
| `CREATE_DEFAULT_ERROR_MODE` (0x04000000): the new process does not inherit the caller's mode; the default is to inherit | documented | https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags |
| `SetThreadErrorMode(DWORD, LPDWORD)` is per thread, Windows 7+; a thread starts with the process mode | documented | https://learn.microsoft.com/en-us/windows/win32/api/errhandlingapi/nf-errhandlingapi-setthreaderrormode |
| Python 3.12.10 `subprocess.Popen` passes `creationflags=0` by default, so `CREATE_DEFAULT_ERROR_MODE` is not set | source-verified (installed `subprocess.py`) | local |
| `ctypes.windll.kernel32.GetErrorMode()` / `SetErrorMode(int)` work on the installed Python (a child printed a mode containing 0x8003) | experiment | `test_test_slot.py` |
| Registry WER settings or a JIT debugger could still show UI despite the flags | assumption (not tested; no registry edits allowed) | - |
| A crashing child (`ctypes.memset(0, 0, 1)`) exits non-zero within the timeout under the slot | experiment | `test_test_slot.py` |

Design: the slot ORs `0x8003` into its own mode (`GetErrorMode`), the child inherits it, the slot restores the previous mode in `finally`. Thread mode is not used: the child inherits the process mode.
