# N164 PowerShell `Start-Process -RedirectStandardOutput`: written asynchronously on Unix, and `WaitForExit(Int32)` does not wait for it

- **Sources:**
  - PowerShell `StartProcessCommand`, `src/Microsoft.PowerShell.Commands.Management/commands/management/Process.cs`, branch `master`, read 2026-11-12: <https://raw.githubusercontent.com/PowerShell/PowerShell/master/src/Microsoft.PowerShell.Commands.Management/commands/management/Process.cs> (read through a fetch summary that quoted the lines below).
  - .NET `Process.WaitForExit` reference, read 2026-11-12: <https://learn.microsoft.com/en-us/dotnet/api/system.diagnostics.process.waitforexit?view=net-8.0> (doc commit `f6dc559d968ce033b95a43673b3d5489d3446527`).
  - Windows PowerShell 5.1.26100.9711 on the dev machine: member names of `(Get-Command Start-Process).ImplementingType` listed by reflection (probe `.tmp/T-FUP-A/startproc_members.ps1`, not committed).
- **Class:** assumption (PowerShell 7 source read through a summary); experiment (Windows PowerShell 5.1 reflection); documented (.NET).
- **Checked:** 2026-11-12
- **Used in:** tools/agent-workflow/pm-supervisor.ps1 (`Invoke-Bounded`), tools/agent-workflow/tests/test_pm_supervisor.py.

## Facts

| Claim | Source | Class |
| --- | --- | --- |
| On Unix (`#if UNIX`), `Start-Process` without shell execute creates `new Process() { StartInfo = startInfo }`, calls `SetupInputOutputRedirection(process)`, starts it and, when `RedirectStandardOutput` is set, calls `process.BeginOutputReadLine()`. | PowerShell `Process.cs`, `BeginProcessing`, via summary | assumption |
| `SetupInputOutputRedirection` sets `RedirectStandardOutput = true`, adds `StdOutputHandler` to `OutputDataReceived` and opens `_outputWriter = new StreamWriter(new FileStream(<file>, FileMode.Create))`; `StdOutputHandler` writes each non-empty line and flushes it. The writer is disposed by `StreamClosing` about one second after the process exits. | same | assumption |
| On Windows the same cmdlet calls `StartWithCreateProcess`, which hands the child a file handle (`GetSafeFileHandleForRedirection(..., FileMode.Create)`) as `hStdOutput`: the child writes into the file itself. Windows PowerShell 5.1 has the same members (`StartWithCreateProcess`, `GetSafeFileHandleForRedirection`) and no output-writer field. | same via summary; 5.1 reflection | assumption; experiment |
| "When standard output has been redirected to asynchronous event handlers, it is possible that output processing will not have completed when this method returns. To ensure that asynchronous event handling has been completed, call the WaitForExit() overload that takes no parameter after receiving a true from this overload." | .NET `WaitForExit(Int32)` remarks | documented |
| The parameterless `WaitForExit()` "ensures that all processing has been completed, including the handling of asynchronous events for redirected standard output" and waits without a bound. | .NET `WaitForExit()` remarks | documented |

## Consequence

On Linux and macOS, reading a `Start-Process -RedirectStandardOutput` file right after `$p.WaitForExit(<ms>)` returns `$true` can find it empty or holding only part of the output. Waiting with the parameterless overload has no time bound. The supervisor therefore reads the child's streams itself (`ReadToEndAsync`) and waits for the exit and the end of both streams under one deadline.
