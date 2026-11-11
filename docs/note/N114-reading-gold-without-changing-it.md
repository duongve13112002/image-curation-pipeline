# N114 Reading and copying gold files without changing them

- **Source:** the builder's own tests (`tests/ground_truth/test_gt_safety.py`: bytes, size and `mtime_ns` of every gold file before and after a build) and the code of `gold.py`; Python `os.scandir`/`os.DirEntry` documentation was not re-read for this note.
- **Class:** **experiment** for bytes, size and modification time on Windows (Linux `not_run` locally, CI covers it); **assumption** for access times, which are not compared.
- **Checked:** 2026-11-11
- **Used in:** src/curation/ground_truth/gold.py, build.py, docs/stages/G-ground-truth.md (No answer leak)

## What this project relies on

- **Read only:** the builder opens gold files with `open(path, "rb")` or `Path.read_bytes()` and never opens one for writing; it writes only through the storage layer under `data_root`.
- **Copy semantics:** a "copy" is a read of the verified bytes (size and SHA-256 compared with the fingerprint taken at the start) and a write through `open_writer`; no OS copy call, so no link, no attribute or timestamp is carried over and the copy gets its own times. A change of a gold file during the build raises `GoldChangedError` before the state file is written.
- **Links:** the scan uses `DirEntry.is_symlink()` and, on Windows, the reparse-point attribute (`st_file_attributes`, `FILE_ATTRIBUTE_REPARSE_POINT`), so symbolic links, junctions and mount points are refused. The symlink refusal test is skipped where the account cannot create symlinks (observed: skipped here); the nested-folder refusal runs everywhere.
- **Times:** tests compare size and `mtime_ns` before and after. Reading a file may update its access time on some mounts; that is not compared and not claimed unchanged.

## Not verified

Access-time behaviour on any mount; junction refusal on Windows (no test creates one); Linux runs.
