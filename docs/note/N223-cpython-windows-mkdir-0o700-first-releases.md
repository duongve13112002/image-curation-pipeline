# N223 - CPython releases whose Windows `os.mkdir(path, 0o700)` restricts the directory (T-CIFIX-1129B)

Used by: `tests/test_scratch_dirs.py` (`MKDTEMP_OWNER_ONLY`, `test_windows_mkdtemp_directory_does_not_inherit`). Completes the
open item of N209 (the release that introduced the restricted DACL). Class: documented (CPython docs, read 2026-11-29),
experiment (CI run 46204967046), assumption (3.13 and later).

| # | Claim | Class | Source |
|---|---|---|---|
| 1 | "On Windows, a mode of `0o700` is specifically handled to apply access control to the new directory such that only the current user and administrators have access. Other values of mode are ignored." | documented | https://docs.python.org/3.11/library/os.html (`os.mkdir`), same text on the 3.12 page |
| 2 | "Changed in version 3.11.10: Windows now handles a mode of `0o700`." | documented | https://docs.python.org/3.11/library/os.html (`os.mkdir`) |
| 3 | "Changed in version 3.12.4: Windows now handles a mode of `0o700`." | documented | https://docs.python.org/3.12/library/os.html (`os.mkdir`) |
| 4 | `tempfile.mkdtemp` creates its directory with `os.mkdir(file, 0o700)`, so the restriction applies to it from those releases on. | source-verified (N209, `Lib/tempfile.py` of 3.12.10) | N209 |
| 5 | On 3.11.9 (the `windows-latest` Python 3.11 job) an `mkdtemp` directory kept the inherited `(I)` entries: `test_windows_mkdtemp_directory_does_not_inherit` failed there and passed on 3.12.10. This is below 3.11.10, as claim 2 says. | experiment | CI run 46204967046 |
| 6 | Versions 3.13 and later include the change (3.12.4 is the later of the two fixes, so a newer branch has it). The 3.13 page was not read. | assumption | not verified |

Version rule in the test: restricted when `(3, 11, 10) <= version < (3, 12)` or `version >= (3, 12, 4)`; every other version is a skip with the
reason, because the inheriting directory is the interpreter's documented older behaviour.
