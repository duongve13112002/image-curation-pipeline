# Local filesystem write inventory

T-ANCHORWRITE (decisions 699-701; R-029, R-030, R-031, R-040). Contract and threat model: `src/curation/storage/anchored.py` module docstring and [N232](note/N232-anchored-filesystem-writes.md). A row is **anchored** when the act goes through `anchored.pin` (a directory pinned from the volume root, no link followed, single-component names); **path** when it still acts on a checked pathname (exposed to a parent swap; migrates in the named wave).

## Method and coverage

A lexical scan of `src/curation` (272 hits in 77 files for `os.replace/rename/link/unlink/remove/rmdir/mkdir/makedirs/utime`, `Path.unlink/rmdir/mkdir/rename/replace/write_bytes/write_text/touch`, `shutil.copy*/move/rmtree`, write-mode `open`, `tempfile`, Arrow/Parquet sinks, `.save`) was classified by reading the hit lines. Three groups are **not local writes of their own**: `writer.write_bytes(...)` / `w.write_bytes(...)` / `write_bytes(backend, ...)` and `pq.write_table`/`ipc.new_file` into a storage writer go through the storage layer, so they are anchored on a posix backend since wave 1; `str.replace` hits (`concepts/context.py:790`, `fit/cal_inputs.py`, `fit/cv.py`, `fit/external.py`, `fit/pairs.py`, `flags/chain.py`, `gpu_pass/passes.py`, `ground_truth/keywords.py`, `ground_truth/scenarios.py`, `ground_truth/user_verdicts.py:194`, `profile/rules.py`, `vlm/adapters/base.py`, `vlm/secret.py`, `decode/listing.py`) change no file; image `.save` into an in-memory buffer (`decode/settings.py`, `decode/thumbs.py`, `ground_truth/transforms.py`, `review/export.py`, `vlm/images.py`) writes no file. Per-line leaf behaviour below is source-verified for `storage/posix.py`, `apply/*` and `storage/scratch.py`; the remaining direct writers are classified per module from their hit lines and must be re-read line by line in their wave before migration (assumption until then).

## Wave 1: storage backend (anchored, this change)

| Root | Writer and caller | Primitive (now) | Leaf behaviour | Backend |
|---|---|---|---|---|
| Configured local storage root (`data_root`) | `PosixBackend.open_writer` / `_PosixWriter` (every layer write, Arrow/Parquet sinks included) | pin(parent, create) + exclusive `create_file` of `<name>.<hex>.tmp`, fsync, `rename(replace=True)`, dir fsync | final name atomically replaced; temporary removed on abort or failure | posix, anchored |
| Same | `create_exclusive`, `create_if_absent` (authority claims, confirmation reservations) | pin + exclusive temporary + `rename(replace=False)` (Windows no-replace rename; Linux `linkat` + unlink) | existing final returns False; temporary never survives | posix, anchored |
| Same | `delete` | pin(parent) + `kind` + `unlink` | directory refused; missing ignored; a link leaf removes the link only | posix, anchored |
| Same | `retire_record` | pin + `rename(replace=True)` to a random name + `unlink` | directory refused; missing ignored | posix, anchored |
| Same | `copy` (destination) | as `open_writer`; the source read stays path-based (a read) | final replaced | posix, anchored |
| Same | `remove_empty_dir` (orphan sweep) | pin + `kind` + `rmdir` | non-empty, pinned elsewhere, or link leaf: ignored; link on the route: `AnchorRefused` | posix, anchored |
| Same | module helpers `make_dirs_durable`, `replace_with_retries`, `fsync_dir`, `temp_name` | path | kept unchanged for the unmigrated callers below | path |

## Later waves: direct local writers (path-based today)

| Wave | Module (root) | Primitives | Leaf behaviour (summary) |
|---|---|---|---|
| 1 | `storage/scratch.py` (scratch cache and staging roots) | mkdir, exclusive open, `os.replace`, `os.link`, `os.unlink`, `os.utime`, `touch` | token and size checks; broken cache entry replaced; staged file hard-link publication |
| 1 | `storage/authority.py:479-507` (claim files under the data root) | mkdir, exclusive open, unlink | exclusive create; owner removal |
| 1 | `storage/layer.py:336`, `storage/probe.py:116-127` (data root) | mkdir, append open, `write_bytes` | capability probe files under the run's probe prefix |
| 1 | `storage/tables.py`, `timing.py:368` | Arrow/Parquet into a storage writer or a local path (re-check `timing.py`) | replaced on commit |
| 2 | `apply/fsops.py`, `apply/journal.py`, `apply/lock.py`, `apply/recover.py` (apply destination, quarantine, journal) | makedirs/mkdir, rename, link, rmdir, utime, unlink, `os.replace`, Parquet/IPC | no-clobber publication, verified removal, journal ordering |
| 2 | `ground_truth/voc_import.py`, `ground_truth/pins.py` | mkdir, copyfileobj + `os.replace`, exclusive open, Parquet, unlink | replaced or exclusive pin files |
| 2 | `gpu_pass/custody.py`, `gpu_pass/fetch.py` (model destination) | mkdir, part append/write, `os.rename`, `os.link`, unlink, utime | resumable partial download; verified no-clobber model publication |
| 2 | `gpu_pass/environment.py`, `gpu_pass/run.py`, `gpu_pass/adapters/mistral_embedding.py` | rmtree, mkdir, touch, `write_bytes` | environment and adapter staging |
| 3 | `fit/evidence.py`, `fit/overlay.py`, `fit/vlm_confirm.py`, `fit/probe.py`, `fit/probe_confirm.py` | mkdir, `write_bytes` + `os.replace`, exclusive open, `os.link`, unlink, rmtree, copystat, tempfile, Parquet | evidence directories replaced or published no-clobber; reservations exclusive |
| 3 | `review/run.py`, `review/process.py`, `review/answer.py`, `concepts/context.py`, `concepts/schedule.py` | rmtree, mkdir, `write_text`/`write_bytes`, write open, exclusive open + `os.link`, Parquet | review batch trees replaced; context publication no-clobber |
| 3 | `embedding_eval/*` (`__main__`, `aigc_driver`, `aigc_fetch`, `aigc_materialize`, `snapshot`) | mkdir, exclusive/append open, `os.replace`, unlink, Parquet | resumable fetch; materialized tables replaced |
| 4 | `decode/frames.py`, `decode/generation.py`, `exit_record.py`, `cancel.py`, `profile/export.py`, `export/manifest.py` | exclusive open, tempfile, unlink, rmdir, mkdir, `write_bytes`, Parquet/IPC | temporary frames removed; manifest written whole (re-check whether `export/manifest.py` targets a storage writer) |

## Limits that stay after wave 1

- Reads, listings and stats stay path-based: they change nothing (a swapped parent can make a read return outside bytes; not a write, out of this task's scope).
- `copy` reads its source by path (`posix.py` `copy`): a parent of the source swapped after `local_path` lets outside bytes be copied into the store. A read leak, never a write outside the root; accepted limit.
- Linux: a pinned descriptor does not stop an actor with write access outside the root from renaming an ancestor away; the act then lands in the moved directory, never in a pre-existing outside object.
- Windows: the chain is pinned with traverse access; a process already holding a delete-capable handle on a chain directory makes the pin fail (retried as `posix.anchor`, then raised).
- Windows reparse points: every directory on the route carrying any reparse tag is refused, not only symlinks and junctions: OneDrive placeholders (cloud files), WOF-compressed and deduplicated entries too. Fails closed; accepted limit (move the data root to a plain directory).
- Filesystems: only those `storage.posix.filesystems` lists (decision 713; the example profiles list ntfs, ext4 (ext2/3/4), tmpfs, xfs, btrfs; nfs, smb and overlayfs only when a profile lists them). Windows maps `ntfs` alone and refuses remote devices whatever the list, so ReFS and Dev Drive (ReFS) volumes are refused; accepted limit. XFS, Btrfs, NFS, SMB and overlayfs accept by statfs magic but no native test has run on them yet. The list only admits or refuses a write location, so it is left out of every stage view and stage hash (`profile/reads.py`, decision 675 rule for operational settings): editing it never reruns a finished stage; it still moves the whole-profile hash.
