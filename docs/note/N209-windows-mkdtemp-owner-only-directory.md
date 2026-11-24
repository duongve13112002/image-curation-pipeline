# N209: `tempfile.mkdtemp` on Windows creates an owner-only directory (Python 3.12.10)

- **Date:** 2026-11-24 (T-TESTHYG H6).
- **Source:** the installed CPython 3.12.10 (`Lib/tempfile.py`, read raw), and a live probe on the dev machine (win32, a non-elevated administrator account), `icacls` and `Get-Acl` read-only.
- **Class:** source-verified (`tempfile.py`), experiment (the resulting DACL); the CPython release note that introduced the restricted DACL is **not re-read here** (no network): assumption, to be cited from the primary source before it is relied on elsewhere.
- **Used by** `decode/generation.py` (`tempfile.mkdtemp(dir=base)` under `<scratch>/decode-frames`) and `exit_record.py`.

| Claim | Where | Class |
|---|---|---|
| `mkdtemp` creates the directory with `os.mkdir(file, 0o700)` and returns its absolute path | `Lib/tempfile.py:360`, `:384`, `:395` | source-verified |
| The docstring of `os.mkdir` in 3.12.10 still says the mode argument is ignored on Windows | `help(os.mkdir)` | experiment (stale text) |
| The directory nevertheless gets an explicit DACL of `SYSTEM:(OI)(CI)(F)`, `BUILTIN\Administrators:(OI)(CI)(F)`, `OWNER RIGHTS:(OI)(CI)(F)`, without the inherited entries of its parent | `icacls` of a fresh `mkdtemp` directory, owner `<host>\<user>` (the creating account) | experiment |
| The creating identity can delete its own directory (`shutil.rmtree`) | same probe | experiment |
| A directory created by another identity (the Codex sandbox account) denies even `READ_CONTROL` to this account: `icacls <dir>` answers "Access is denied" on `.tmp/worktrees/cifix6/.tmp/decode-frames/tmphmtzu2tu`, while its parent (inherited `CodexSandboxUsers:(M)`) lists normally | `icacls` on the existing directory (read only, nothing changed) | experiment |

Conclusion for T-TESTHYG H6: the leftover `tmp*` directories are not left by a normal user-run test. A directory made by the same account that later deletes it is deletable. The undeletable ones are owner-only directories whose owner is the sandbox identity of the run that made them, and only an elevated administrator or that identity can remove them. The owner SID of the leftover directories could not be read (the DACL denies reading it): that part is inferred from the denied `READ_CONTROL` and from the three worktrees all having had sandboxed reviewer runs.
