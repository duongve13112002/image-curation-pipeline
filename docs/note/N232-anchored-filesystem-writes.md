# N232: Anchored filesystem writes, research status

T-ANCHORWRITE, 2026-12-04. Primary web pages were unavailable: a request to the Python documentation failed with `Unable to connect to the remote server`. The URLs below are research targets, not claims that their contents were read. Do not implement a platform guarantee from an unverified lead.

The PM subsequently supplied a web-fetch agent's summary of primary pages: Python `dir_fd` is Unix-only; Windows `CreateFileW` sharing, `NtCreateFile` relative names, and `FILE_RENAME_INFO` have candidate mechanisms. This worker has not independently re-read those pages, and the summary explicitly leaves important behaviors unconfirmed. Installed CPython 3.12.10 on this Windows machine reports an empty `os.supports_dir_fd`. Native measurements and remaining limitations are recorded in the task file.

## Installed primary source: PyArrow 26.0.1

The installed `pyarrow/parquet/core.py` documents `ParquetWriter`'s `where` as a path or file-like object and passes a non-path sink to `_parquet.ParquetWriter`. The installed `pyarrow/io.pxi` documents `PythonFile` as a stream backed by a Python file object. The installed `pyarrow.ipc.new_file` docstring specifies a path, NativeFile or writable Python file object. Repository `src/curation/storage/tables.py` passes an `AtomicWriter` directly to both formats; `apply/journal.py` uses BytesIO. These are **source-verified**; exact ownership, close, flush and error propagation must be tested for the selected adapter.

## Primary-source reading still required

* [Python os](https://docs.python.org/3/library/os.html#files-and-directories), especially `open`, `supports_dir_fd`, `replace`, `rename`, `unlink`, `mkdir`, `rmdir`, `link`, and [open flags](https://docs.python.org/3/library/os.html#open-flag-constants): verify platform-specific signatures, availability, no-follow and no-replace semantics. Component-wise `dir_fd` traversal with `O_NOFOLLOW` and `O_DIRECTORY` is a **design proposal**, not an established guarantee here.
* Microsoft [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew), [file flags](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilea), [reparse-point operations](https://learn.microsoft.com/en-us/windows/win32/fileio/reparse-point-operations), [GetFinalPathNameByHandleW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew), [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle), and [FILE_RENAME_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_rename_info): verify ancestor handle access/share modes, already-open handles, reparse inspection, relative operations, rename/delete and filesystem support. Holding handles without delete sharing and final-path inspection are **candidate mechanisms**, not proof. A final-path check alone is time-of-check/time-of-use vulnerable.
* Linux [open(2)](https://man7.org/linux/man-pages/man2/open.2.html), [openat2(2)](https://man7.org/linux/man-pages/man2/openat2.2.html), [rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html), and [link(2)](https://man7.org/linux/man-pages/man2/link.2.html): verify races, no-clobber, mount and hard-link behavior; an open directory can be renamed, so a descriptor alone does not prove ongoing containment under the root pathname.

Existing [N228](N228-no-replace-publication.md) records no-replace leads and an experiment; it explicitly says its online documentation was not re-read. No blanket claim is made for network filesystems, mount changes, or privileged attackers.

## Native experiments (T-ANCHORWRITE, 2026-12-05, Windows 11 26300, local NTFS, CPython 3.12.10)

Class: experiment (`tests/storage/test_anchored.py`, `tests/storage/test_posix_anchored_race.py`). The PM's primary-source summary (`.tmp/pm-state/anchor-research.md`) is documented, partly "not confirmed"; the items below are what this machine showed.

* `os.supports_dir_fd` is empty and `os.O_NOFOLLOW` absent on this interpreter, so Windows needs ctypes.
* `NtCreateFile` with `OBJECT_ATTRIBUTES.RootDirectory` and `FILE_OPEN_REPARSE_POINT` opens and creates one component at a time and reports `FILE_CREATED`; a junction opens as itself and carries `FILE_ATTRIBUTE_REPARSE_POINT`.
* A directory handle with `FILE_TRAVERSE | FILE_READ_ATTRIBUTES | SYNCHRONIZE`, shared read/write without delete, blocks a later rename of that directory (sharing violation); a metadata-only handle does not. A prior handle with `DELETE` access makes such a pin fail with winerror 32.
* `NtSetInformationFile` with `FileRenameInformation` (10) renames relative to an independent destination handle; with `ReplaceIfExists` FALSE an existing target fails as `FileExistsError`. `FileDispositionInformation` (13) removes files and empty directories. `SetFileInformationByHandle(FileRenameInfo)` with a relative name failed with error 87.
* The POSIX-semantics classes (`FileRenameInformationEx` 65, `FileDispositionInformationEx` 64) also worked, but a POSIX replace moves a target another process holds open to `\$Extend\$Deleted`; a concurrent reader's `realpath` check then saw the key outside the root (`test_read_state_survives_a_concurrent_replace_in_another_process` and two apply custody tests failed). The classic classes keep `os.replace`'s behaviour (a sharing error, retried) and are used.
* `FILE_CREATE` on a name held by a junction fails as access denied, not as a name collision.
* The old path-based `storage/posix.py` (HEAD, sha256 prefix 3d0d6275b27d23d4) changed the outside tree in all 8 check-then-act parent-swap cases; the anchored backend refused all 8 with the outside tree byte-identical.
* The Linux branch (`dir_fd`, `O_NOFOLLOW`, `O_DIRECTORY`, `linkat`, `fstatfs`) is not run on this machine: an assumption until the Linux CI run passes.

## Linux statfs magics of `storage.posix.filesystems` (decision 713)

Source: https://raw.githubusercontent.com/torvalds/linux/master/include/uapi/linux/magic.h, re-read by the PM on 2026-12-05 (HTTP 200); every value below matches its `#define` line. Class **documented**. A wrong value would only refuse writes, never widen the accepted set. The legacy `SMB_SUPER_MAGIC` (`0x517B`, the removed smbfs) is intentionally not mapped.

| Profile name | Constant | Value | Class |
|---|---|---|---|
| ext4 | EXT2/EXT3/EXT4_SUPER_MAGIC | `0xEF53` | documented |
| tmpfs | TMPFS_MAGIC | `0x01021994` | documented |
| xfs | XFS_SUPER_MAGIC | `0x58465342` ("XFSB") | documented |
| btrfs | BTRFS_SUPER_MAGIC | `0x9123683E` | documented |
| nfs | NFS_SUPER_MAGIC | `0x6969` | documented |
| smb | CIFS_SUPER_MAGIC, SMB2_SUPER_MAGIC | `0xFF534D42`, `0xFE534D42` | documented |
| overlayfs | OVERLAYFS_SUPER_MAGIC | `0x794C7630` | documented |

Windows: `ntfs` maps to the volume name `NTFS` that `GetVolumeInformationByHandleW` returned on the dev machine (experiment, above). Linux ENOTDIR: whether `open(symlink, O_DIRECTORY | O_NOFOLLOW)` returns ELOOP or ENOTDIR is not verified here (the review's memory of `do_open`); the pin handles both (an ENOTDIR entry is checked with a no-follow `fstatat`).

