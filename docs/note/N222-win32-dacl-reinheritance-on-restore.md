# N222 - A DACL write re-inherits the parent's ACEs into a DACL that is not auto-inherited (T-AGYACLFIX)

Used by: `tools/agent-workflow/agy_backend.py` (`WinDacl.remove`, `WinDacl.reset`, `settle_dacl`, `reset_is_exact`),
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
| 7 | Replacing a protected (`P`) folder DACL by an unprotected one through `SetFileSecurityW` rewrote the child's DACL to a protected explicit copy. The restore never does this: `settle_dacl` resets only when the header (protection flag, `AI` ignored) equals the before header. | experiment | `probe3.py` (folder made with Python `os.mkdir(mode=0o700)`) |
| 8 | After the propagating grant and removal, the children of the workspace hold re-inherited copies (`AI` set, extra `ID` ACEs); they are not compared and not reset (pre-existing, also on the normal path). | experiment | `probe2.py` child rows |
| 9 | `WinDacl.grant` and `WinDacl.remove` (and `icacls /remove:g`) leave the explicit ACEs in their order, also when explicit allows precede an explicit deny: no canonical reordering by `SetNamedSecurityInfoW` (the hypothesis tested and not supported). A plain `os.mkdir` folder under this tree's scratch parent reproduces the T12 shape exactly: explicit copies of the parent's ACEs plus four `OICIIOID` ACEs in `before`; after the removal the same explicit ACEs and five extra `ID` ACEs (the parent's deny `D;OICIID;FA` and four allows). The archived T12 `after` lists the explicit ACEs in another order (deny, `AU`, `SY`, `BA`, `BU`, capability SID; `before`: deny, capability SID, `BA`, `SY`, `AU`, `BU`) and has `O:`/`G:` prefixes `WinDacl.sddl` never returns; its writer is unknown. | experiment (T-AGYACLFIX2 round 2, scratch folders under the worktree `.tmp/aclfix2c/`, removed; one machine) | probe script `.tmp/aclfix2c/probe.py` (removed); `test_the_archived_t12_pair_is_refused_only_for_its_explicit_reorder` |

## Why the root cause is not "interrupt vs normal"

Turns T1-T11 and T12 of the matrix ran the same functions. T1-T11 worktrees already held their inherited ACEs with `ID`
flags (only `AI` was missing), so the re-inheritance added nothing; mxt12's before DACL lacked the effective `ID` ACEs
(its inherited ACEs were stored as explicit copies), so it added five. A fresh folder under a parent without `AI` shows
the same form (`probe1.py`, `[fresh]`), so any workspace in that state fails the same way.

## Decision

Windows cannot make `SetNamedSecurityInfoW` leave such a DACL unchanged (claim 4). The restore therefore removes the
grant ACE (propagating to the children, as before) and, when the recorded before DACL is exactly the result minus
removable inherited (`ID`) ACEs (`reset_is_exact`, below; same protection), writes the recorded before DACL back with
`SetFileSecurityW` (claim 6) and compares again with `dacl_equal` (not widened). Any other difference (an ACE added,
removed or reordered, protection changed) is not reset and fails loudly with both SDDL strings, as before.
`SetFileSecurityW` is documented obsolete (claim 3); its replacement for a root-only verbatim write
(`SetSecurityInfo`/`NtSetSecurityDescriptor` on a handle) was not measured here.

## Guard added by T-AGYACLFIX2 (the reset only removes inherited ACEs that cannot change access)

The recovery reads `before` from a record file, so the verbatim write must not trust it. `settle_dacl` (one choke point for
the restore and the recovery) resets only when `reset_is_exact(before, after)` holds, and `_identity(ws)` still equals the
recorded identity immediately before `SetFileSecurityW` (`DaclRace`: restore reports a problem, recovery refuses).

**The rule (rounds 1 and 2, S31; it replaces `reinherited_only` and `reset_widens`):** after the normalisation `dacl_equal`
uses (`AI` ignored in the header, protection kept), the headers are equal and `before`'s ACE list equals `after`'s ACE list
with zero or more removable ACEs dropped, in the same order. Removable: (a) an inherited (`ID`-flagged) ALLOW ACE (types `A`,
`OA`, `XA`, `ZA`), or (b) an inherited DENY ACE (`D`, `OD`) whose explicit twin, an earlier kept ACE with the same type,
rights, object GUIDs, trustee and flags apart from `ID`, exists. An ACE that is not a plain six-field ACE (conditional,
resource attribute, garbage) makes the rule false. The explicit ACEs are never reordered: claim 9 found no writer here that
reorders them, so an `after` with the explicit ACEs in another order is refused.

**What it guarantees:** the written DACL is exactly the current DACL minus inherited allows and minus inherited denies that
an earlier kept explicit deny already repeats (so no access changes: a repeated deny earlier in the list decides the same
requests). It cannot reorder any ACE (reproduced by the review: an inherited allow ahead of an explicit deny gave Everyone
full control; an inherited deny and allow swapped does the same), cannot drop or add any other deny, cannot drop an explicit
ACE, and cannot add any ACE the folder lacks, so a forged record cannot widen access or remove a deny that is not repeated.
The twin must come first: a twin after the dropped deny would let the allows between them win. A refusal returns the
unchanged DACL; the callers'
`dacl_equal` check then reports both SDDL strings and keeps the record (restore: problem and outcome `differs`; recovery:
refusal). The match is greedy, which is exact: a removable ACE equal to the next wanted one can always be the match.

- **Stale inherited allow ACEs (claim 4):** the OS write drops an `ID` ACE the parent no longer produces. A `before` that
  holds such an allow ACE is not a subsequence of `after`, so it is refused (fail closed, record kept for the PM). Measured on
  a scratch folder (`test_real_stale_inherited_allow_is_refused_and_the_record_kept`, experiment). A hand-made `ID` ACE in a
  test form must be one the scratch parent produces.
- **A deny the parent gains during the turn:** the removal's write copies it into the folder as an `ID` deny. With an
  explicit twin in `before` (the fresh-folder shape, claim 9) the reset drops it (the folder equals `before`; the twin denies
  the same). Without a twin the reset is refused and the record kept: the folder then holds the extra deny (it only narrows
  access) and the turn fails loudly until the PM reviews it. This replaces the earlier "accepted behaviour" text, which dropped
  any such deny.
- **Live T12 shape (PM ruling, pending user review: a fresh worktree of this tree has this shape, so refusing it would block
  every per-turn grant):** the five ACEs the removal added in T-AGYMATRIX turn 12 (`mxt12.after.sddl.txt`) are four inherited
  allows (`A;ID` for `BA`, `SY`, `AU` 0x1301bf, `BU` 0x1200a9) and one inherited DENY (`D;OICIID;FA` for the parent's deny SID),
  whose explicit twin `D;OICI;FA` is in `before`. The shape resets, as the probe's fresh folder does (claim 9). The archived
  pair itself does not reset: its explicit ACEs are reordered (claim 9), which is refused; with `before`'s explicit order it
  resets (`test_the_archived_t12_pair_is_refused_only_for_its_explicit_reorder`). Why the archived `after` is reordered is
  unexplained: neither `WinDacl` nor `icacls` reorders, and the file carries `O:`/`G:` prefixes, so another reader or writer
  produced it.
- Not closed: the path-based writes have a check-then-write window after the identity re-check (no handle-based API was used).
