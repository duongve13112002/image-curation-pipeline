# N104 Path containment: resolving links with `pathlib`, Windows drive-less paths and junctions

- **Source:** the T-005 tests `tests/profile/test_paths.py`, run on Windows 11 with Python 3.12.10 (`Path.resolve(strict=False)`, `Path.is_absolute`, `os.path.normcase`, a directory symlink, or where symlinks are not permitted a junction made with `mklink /J`, in a temporary directory; the test skips when neither can be created); the Linux behaviour is not run here (CI covers it, decision 76)
- **Class:** experiment (Windows only); the Python documentation was not re-read for this note
- **Checked:** 2026-11-11
- **Used in:** src/curation/profile/paths.py, tests/profile/test_paths.py, contracts/README.md (profile contract)

## What this project relies on

- **Resolve after links:** `Path.resolve(strict=False)` follows symbolic links and junctions for the part of a path that exists and appends the rest lexically. A configured directory is therefore resolved first and compared with the resolved project root, so a `models/` that is a junction to another drive is refused (it is outside the project) unless the key may point anywhere.
- **Both separators:** on Windows `/` and `\` both separate segments; on POSIX `\` is an ordinary file-name character. Shared logic splits on both and refuses a `..` segment before any resolution, so a profile means the same on both systems.
- **Drive-less rooted paths:** `\data` and `/data` are rooted but not absolute on Windows and absolute on POSIX (`Path.is_absolute`); a foreign-OS absolute path (`C:\x` on POSIX, `/x` on Windows) is refused with a message. One test is skipped on Windows for this reason (`test_paths.py`, "a drive-less rooted path is absolute on POSIX"); it runs in CI on Linux.
- **Case:** `os.path.normcase` lowercases on Windows only; the `.secrets` folder check uses it, so `.SECRETS/k.json` is accepted on Windows (tested, skipped elsewhere) and, by the same function, not on POSIX (not run here).
- **Credential files:** only the directory part is resolved; the file is never opened, stat'ed, listed or read (a spy test proves no call touches it).
