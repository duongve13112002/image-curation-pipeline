# N222 - A DACL write re-inherits the parent's ACEs into a DACL that is not auto-inherited (T-AGYACLFIX)

Used by: `tools/agent-workflow/agy_backend.py` (`WinDacl.remove`, `WinDacl.reset`, `settle_dacl`, `reinherited_only`),
`tools/agent-workflow/tests/test_agy_aclfix.py`. Classes: documented, experiment (one machine, Windows 11 10.0.26300).

## Claims

| # | Claim | Class | Source |
|---|---|---|---|
| 1 | Writing a DACL with `SetNamedSecurityInfo` propagates inheritable ACEs to existing children; it does not reorder ACEs; inherited ACEs are put after all non-inherited ACEs of the children. | documented (re-read 2026-11-29) | https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-setnamedsecurityinfow (Remarks) |
| 2 | The caller needs `WRITE_DAC` or must own the object to set the DACL. | documented | same page, `pDacl` |
| 3 | `SetFileSecurity` is "obsolete" (use `SetNamedSecurityInfo`); security applied to a directory is "not inherited by its children"; setting a DACL needs `WRITE_DAC` or ownership. | documented (re-read 2026-11-29) | https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-setfilesecuritya (the W variant page returned 404 on 2026-11-29; the A page is the same function) |
| 4 | A folder whose DACL lacks `AI` (SE_DACL_AUTO_INHERITED) and whose effective inherited ACEs carry no `ID` flag is rewritten by `SetNamedSecurityInfoW(DACL \| UNPROTECTED)`: the parent's ACEs are added as `ID` ACEs next to the explicit copies, `AI` is set, stale `ID` ACEs are dropped, and the explicit ACEs keep their order. Same code path for a normal restore and a crash recovery (both call `WinDacl.remove`); the interrupt of the agy turn is not a cause. | experiment | `.tmp/T-AGYACLFIX/probe1.py`, `probe2.py` (scratch folders under this worktree, removed); evidence of the defect: T-AGYMATRIX turn 12 (`mxt12`, before without `ID` effective ACEs, after with five) |
| 5 | The grant write (`WinDacl.grant`) already performs that re-inheritance; the restore inherits the result. The turn's `during` SDDL shows the five `ID` ACEs. | experiment | `probe1.py`, `[flat] granted` row |
| 6 | `SetFileSecurityW` with a security descriptor converted from the recorded SDDL writes the DACL verbatim: no `AI` added, no inheritance computed, the root's SDDL string round-trips exactly; children of an unprotected folder are not touched. | experiment | `probe2.py` (`settled reset=True strict_equal=True` for a flat and an interleaved form), `probe3.py` |
| 7 | Replacing a protected (`P`) folder DACL by an unprotected one through `SetFileSecurityW` rewrote the child's DACL to a protected explicit copy. The restore never does this: `settle_dacl` resets only when the header (protection flag, `AI` ignored) equals the before header. | experiment (`probe3.py`, folder made with Python `os.mkdir(mode=0o700)`) | |
| 8 | After the propagating grant and removal, the children of the workspace hold re-inherited copies (`AI` set, extra `ID` ACEs); they are not compared and not reset (pre-existing, also on the normal path). | experiment | `probe2.py` child rows |

## Why the root cause is not "interrupt vs normal"

Turns T1-T11 and T12 of the matrix ran the same functions. T1-T11 worktrees already held their inherited ACEs with `ID`
flags (only `AI` was missing), so the re-inheritance added nothing; mxt12's before DACL lacked the effective `ID` ACEs
(its inherited ACEs were stored as explicit copies), so it added five. A fresh folder under a parent without `AI` shows
the same form (`probe1.py`, `[fresh]`), so any workspace in that state fails the same way.

## Decision

Windows cannot make `SetNamedSecurityInfoW` leave such a DACL unchanged (claim 4). The restore therefore removes the
grant ACE (propagating to the children, as before) and, when the result differs from the recorded before DACL only in
inherited (`ID`) ACEs (explicit ACEs equal and in order, same protection), writes the recorded before DACL back with
`SetFileSecurityW` (claim 6) and compares again with `dacl_equal` (not widened). A real difference (an explicit ACE
added, removed or reordered, protection changed) is not reset and fails loudly with both SDDL strings, as before.
`SetFileSecurityW` is documented obsolete (claim 3); its replacement for a root-only verbatim write
(`SetSecurityInfo`/`NtSetSecurityDescriptor` on a handle) was not measured here.
