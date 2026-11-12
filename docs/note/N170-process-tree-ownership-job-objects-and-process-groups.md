# N170 Owning an agent CLI's whole process tree: Windows job objects, POSIX sessions and process groups, and what each does not cover

- **Sources** (all read 2026-11-13 through a fetch that returned the page text; the quoted sentences are from that text):
  - Microsoft Learn, *Job Objects*: <https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects> (`ms.date` 2025-07-14).
  - Microsoft Learn, *AssignProcessToJobObject*: <https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject> (`ms.date` 2018-12-05).
  - Microsoft Learn, *JOBOBJECT_BASIC_LIMIT_INFORMATION*: <https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information> (`ms.date` 2018-12-05).
  - Linux man-pages, `PR_SET_PDEATHSIG(2const)`: <https://man7.org/linux/man-pages/man2/PR_SET_PDEATHSIG.2const.html>; `waitid(2)`: <https://man7.org/linux/man-pages/man2/waitid.2.html>.
  - Installed CPython 3.12.10 `Lib/subprocess.py` (lines 1538-1561: `_winapi.CreateProcess(... creationflags ...)`, the process handle is kept as `Handle(hp)`, the thread handle is closed with `_winapi.CloseHandle(ht)`; lines 785-787: `start_new_session` and `process_group` are POSIX only) and `_winapi` (no `CREATE_SUSPENDED` attribute; the flag value is a Win32 constant, 0x00000004).
- **Class:** documented for the Microsoft and man-pages rows (the pages were read through a fetch summary, not re-read by a second reader); source-verified for the CPython rows; experiment for the last table (this repository's tests).
- **Checked:** 2026-11-13
- **Used in:** `src/curation/review/process.py` (T-013c fix round 1, finding F1 and F3), `tests/review/test_rvw_process.py`.

## Facts

| Claim | Source | Class |
| --- | --- | --- |
| "To terminate all processes currently associated with a job object, use the TerminateJobObject function." | Job Objects | documented |
| "After a process is associated with a job, by default any child processes it creates using CreateProcess are also associated with the job. (Child processes created using Win32_Process.Create are not associated with the job.)" | Job Objects | documented |
| Breakaway is allowed only with `JOB_OBJECT_LIMIT_BREAKAWAY_OK` (and the `CREATE_BREAKAWAY_FROM_JOB` flag) or `JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK`; "Prevent breakaways of any kind by setting neither ... In this option, the tool can monitor the entire process tree." | Job Objects | documented |
| "The job is destroyed when its last handle has been closed and all associated processes have been terminated. However, if the job has the JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE flag specified, closing the last job object handle terminates all associated processes and then destroys the job object itself." The flag is value 0x00002000 and "requires use of a JOBOBJECT_EXTENDED_LIMIT_INFORMATION structure". | Job Objects; JOBOBJECT_BASIC_LIMIT_INFORMATION | documented |
| A process can be associated with more than one job in a hierarchy of nested jobs "starting in Windows 8 and Windows Server 2012"; before that "the process must not already be assigned to a job; if it is, the function fails with ERROR_ACCESS_DENIED". With a process already in a job, the new job "must be empty or it must be in the hierarchy of nested jobs to which the process already belongs, and it cannot have UI limits set". | AssignProcessToJobObject | documented |
| Rights needed: the job handle `JOB_OBJECT_ASSIGN_PROCESS`; the process handle `PROCESS_SET_QUOTA` and `PROCESS_TERMINATE`. "If the job has the security limitation JOB_OBJECT_SECURITY_ONLY_TOKEN, the process must be created suspended. To create a suspended process, call the CreateProcess function with the CREATE_SUSPENDED flag." | AssignProcessToJobObject | documented |
| The job "records basic accounting information for all its associated processes, including those that have terminated"; `QueryInformationJobObject` with `JOBOBJECT_BASIC_ACCOUNTING_INFORMATION` returns it (its `ActiveProcesses` member counts the processes still running in the job). | Job Objects (the `ActiveProcesses` member name is from the structure's documented layout, not quoted from the fetched page) | documented |
| A process that has been created is not retroactively moved: assignment happens after `CreateProcess` returns, so a child the new process creates before the assignment is not in the job. Creating the process suspended and resuming it after the assignment closes that window. | derived from the two rows above and the `CREATE_SUSPENDED` sentence; not stated as one sentence by the sources | assumption (the experiment below checks the outcome) |
| `subprocess.Popen` on Windows passes `creationflags` to `_winapi.CreateProcess`, keeps the process handle and closes the thread handle at once, so a process created with `CREATE_SUSPENDED` can only be resumed by finding its thread again (Toolhelp snapshot of threads, `OpenThread`, `ResumeThread`). | CPython 3.12.10 `subprocess.py` 1538-1561 | source-verified |
| Linux: the parent-death signal is sent "upon subsequent termination of the parent thread" (the thread that created the child, not the process); "The parent-death signal setting is cleared for the child of a fork(2)"; it is cleared when a set-user-ID or set-group-ID binary is executed. The page does not say that grandchildren are covered: the setting is per process, so a CLI that forks workers leaves them running when the launcher dies. Python's `Popen(preexec_fn=...)` is the only way to call `prctl` in the child and is documented as unsafe in a process with threads, which the runner has. | `PR_SET_PDEATHSIG(2const)`; CPython `subprocess` documentation of `preexec_fn` (not re-read here) | documented |
| Linux: `waitid` with `WNOHANG | WNOWAIT` reports an exited child without reaping it: "Leave the child in a waitable state; a later wait call can be used to again retrieve the child status information." A zombie keeps its PID, so a process group id equal to that PID cannot be reused by an unrelated process until the zombie is reaped. | `waitid(2)` (the second sentence is a consequence of the PID not being free, not quoted) | documented |
| POSIX: `Popen(start_new_session=True)` makes the child a session and process-group leader, so its group id is its PID and `os.killpg(pid, SIGKILL)` reaches every descendant that stayed in the group; a descendant that calls `setsid()` or `setpgid()` leaves the group and is not reached. | CPython 3.12.10 `subprocess.py` lines 785-787 (parameter list); the `setsid` consequence is POSIX semantics, not re-read from the man page here | assumption |

## What each mechanism does not cover (residuals the runner states and checks)

| Case | Windows job object (kill on close, no breakaway flag) | POSIX session + `killpg` swept after every call |
| --- | --- | --- |
| Descendants after the direct child exits normally | Reached: the runner terminates the job and checks `ActiveProcesses == 0` | Reached while they stay in the group: swept and checked before the root is reaped |
| The launcher dies abruptly | Reached: the OS closes the job handle and kills the job | **Not covered**: nothing watches the launcher (`PR_SET_PDEATHSIG` covers the direct child only and cannot be set safely from threads). The next run finds the recorded group; it stops it only after the root's creation time matches, and with the root gone and group members left it refuses to go on (cannot prove they are the runner's) |
| A descendant that leaves the tree | Only through a service outside the job (WMI `Win32_Process.Create`, a COM or scheduled-task start): not reached, not detected | `setsid()` or `setpgid()` by a descendant: not reached, not detected |
| Containment cannot be set up (the job refuses, the assignment fails) | The runner does not run the CLI: `spawn_failed` with the reason | n/a |
| Process creation time and PID reuse | The root handle is held until the job is closed | The group id is kept reserved by the unreaped root while the sweep runs |

## Experiment (this repository, Windows 11, CPython 3.12.10)

Class: experiment (own measurements, this machine, 2026-11-13); full table in the task file `tasks/active/T-013c-agent-review-stage.md`, section *Fix round 1*.

- On the commit before the fix, a CLI that exits normally after starting a background process left that process running while `gone` was True; with the job object the same probe finds the background process ended and the call reports `gone`. A launcher killed abruptly takes its job's processes with it (test `test_the_whole_tree_ends_when_the_launcher_dies_abruptly`, Windows).
- `taskkill /T /F /PID <pid>` of a just-started venv Python (a launcher shim plus its real interpreter) exited 255 in 12 of 30 probe runs although every process of the tree was gone afterwards: the walk kills the leaf, the shim ends by itself, and the helper then reports "no running instance" for the parent. So the helper's exit code is a hint only; the recorded-child stop (`stop_recorded`) looks at the process itself, and a live-run call uses the job object, with no helper.
- Linux execution: `not_run` on the dev machine (the Linux paths run in CI only).
