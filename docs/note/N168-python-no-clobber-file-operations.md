# N168 CPython 3.12: which file operations replace an existing destination (the apply script's no-clobber rules)

- **Sources:**
  - Docstrings of `os.link`, `os.rename`, `os.replace`, `shutil.copy2`, `shutil.copyfile` and `msvcrt.locking` of the project interpreter, CPython 3.12.10 (MSC v.1943, 64 bit), printed by the probe `.tmp/T-013b/research_docs.py` (not committed) on 2026-11-13.
  - Experiment on the dev machine (Windows 11, NTFS, same probe): `os.link(a, b)` and `os.rename(a, b)` with an existing `b`; a 326-character path written without the extended-length prefix.
  - Experiments in `tests/apply/` (run on Windows here and on Linux in CI): `test_publish_refuses_an_existing_destination_on_every_path`, `test_a_second_run_on_one_journal_is_refused_while_the_lock_is_held`, `test_a_path_longer_than_260_characters_is_copied_and_moved`, and the review round 1 tests `test_ensure_dir_creates_nothing_through_a_link`, `test_undo_never_follows_a_link_below_the_quarantine_root`.
- **Class:** source-verified (docstrings), experiment (Windows here; Linux through the CI run of the same tests), assumption where marked.
- **Checked:** 2026-11-13
- **Used in:** src/curation/apply/fsops.py, src/curation/apply/lock.py, src/curation/apply/recover.py, docs/execution.md (Apply script).

## Facts

| Claim | Class | Evidence |
| --- | --- | --- |
| `os.replace` renames "overwriting the destination" | source-verified | docstring: "Rename a file or directory, overwriting the destination." |
| `shutil.copy2` copies data and metadata and does not refuse an existing destination | source-verified (docstring has no refusal) | docstring: "Copy data and metadata. Return the file's destination." |
| On Windows `os.link(a, b)` and `os.rename(a, b)` raise `FileExistsError` (winerror 183, errno 17) when `b` exists | experiment | probe output: `link onto existing: FileExistsError 183 17`, `rename onto existing: FileExistsError 183 17` |
| On POSIX `os.link` raises `FileExistsError` when the destination exists (link(2) EEXIST) | assumption, checked by the Linux CI run of `test_publish_refuses_...` | the test asserts the old bytes stay and `publish` returns False |
| On POSIX `os.rename` replaces an existing file | assumption (library reference, not re-read offline); the code never renames onto a name it does not own on POSIX: it publishes with `os.link` or an `O_EXCL` placeholder, and renames a source only onto its attempt's tomb (a fresh random name); on Windows it publishes with `os.rename`, which refuses an existing target (row above) | — |
| A hard link cannot cross a volume (`EXDEV`, Windows error 17) | assumption; the cross-volume branch is tested with a labelled double (`test_a_move_across_volumes_copies_verifies_then_removes`) | — |
| A 326-character path is written without the `\\?\` prefix on this machine (long paths enabled) | experiment | probe output `long path plain ok, len 326`; the code adds the prefix anyway on Windows so a machine without the setting behaves the same |
| `msvcrt.locking(fd, LK_NBLCK, 1)` raises `OSError` when another handle holds the region; the region may lie beyond the end of the file | source-verified (docstring) and experiment (lock test on Windows) | docstring: "the locked region ... may continue beyond the end of the file"; `ApplyLocked` raised in the test |
| On Windows `os.unlink` of a file with the READONLY attribute raises `PermissionError` (WinError 5), while `os.rename` of it to a new name in the same directory succeeds; `shutil.copystat` copies the attribute onto the copy | experiment (Windows, review round 2 probes and `test_read_only_inputs_never_abort_the_run_or_leave_tombs`, `test_a_temporary_copy_of_a_read_only_file_is_removable`) | the round 1 code failed with `[WinError 5] Access is denied` unlinking a `.part` after `copystat`; the round 2 code publishes with `os.rename` and copies times only (`os.utime`) |
| `os.path.samestat` of two `os.lstat` results tells whether two names are one file on Windows (file index and volume serial) and POSIX (inode and device) | experiment (Windows: `test_undo_keeps_the_quarantine_when_the_restored_link_is_replaced[True]`); POSIX: assumption, checked by the Linux CI run | — |
| A junction (made by `_winapi.CreateJunction`, no privilege needed) is not `S_ISLNK` but its `os.lstat` carries `FILE_ATTRIBUTE_REPARSE_POINT`, which `fsops.is_link` checks; `os.path.isdir` follows it | experiment (Windows) | the round 1 junction tests above: `check_under` and `ensure_dir` refuse the junction and the target directory stays unchanged |
