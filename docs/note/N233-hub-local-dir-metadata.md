# N233: huggingface_hub local-dir download metadata layout

- **Class:** source-verified (installed `huggingface_hub` 2.4.0, `.venv/Lib/site-packages/huggingface_hub/`, read 2026-12-06); experiment (CPython 3.12.10 `os.walk` and junctions).
- **Used by:** T-CLIPCACHE, `src/curation/gpu_pass/adapters/mistral_embedding.py` `_HUB_LOCAL_DIR_METADATA`.

## Findings

- `_local_folder._huggingface_dir(local_dir)` returns `local_dir / ".cache" / "huggingface"`, creates it, writes `CACHEDIR.TAG` and a `.gitignore` containing `*` (and briefly `.gitignore.lock`).
- `get_local_download_paths`: per-file metadata at `<local_dir>/.cache/huggingface/download/<filename>.metadata` (nested folders mirror the repo path), lock `<same>.lock`; `get_local_upload_paths` uses `upload/` likewise.
- `_tree_cache.tree_cache_folder_for_local_dir(local_dir)` is `os.path.join(local_dir, ".cache", "huggingface")`; `_tree_cache_path` writes the repo listing to `<that>/trees/<commit_hash>.json` (used by `_snapshot_download` for `local_dir` downloads).
- So a `snapshot_download(local_dir=...)` folder holds `.json` data files (`trees/*.json`) under `.cache/huggingface/` at the folder root; the library writes no `.py` there.
- Experiment (`.tmp` probe, T-CLIPCACHE): on CPython 3.12.10 Windows, `os.walk(followlinks=False)` descends into a directory junction, and `Path.is_symlink()` is `False` for it (`is_junction()` is `True`); a link check must also test `FILE_ATTRIBUTE_REPARSE_POINT`.
