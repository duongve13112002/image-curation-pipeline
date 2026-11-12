# T-FUP: non-blocking review findings kept for one follow-up task

Status: not started. Each item came from a review that passed (only P0 to P2 block, AGENTS.md section 13); the full text is in the named task file or review report. One worker takes them as one task after T-TAGS, with a class sweep per item.

| Source | Item | Where |
| --- | --- | --- |
| T-011b review | F1 to F4 (P3) and the S4 `vram_check` | `tasks/active/T-011b-faiss-gpu-build.md` |
| T-022 piece 1 review | N1 `config_hash` scope, N2 overlay restore | `tasks/active/T-022-fit-mode.md` |
| T-012 piece 2 review | the P3 list | `tasks/active/T-012-2-router-and-vlm-stage.md` |
| T-012 piece 1 review | the `_band` check | `tasks/active/T-012-1-s5-flags-and-rep.md` |
| T-008c review | F1 no test changes only `min_nsfw_level` and expects a new stage hash (mutant survived); F2 `preload_dlls` falls back to the system DLL path and prints to stdout; F3 the S5 doc sentence "NudeNet did not run -> review" read literally sends every gated-out image to review; F4 onnxruntime CUDA memory has no cap and is outside the VRAM budget check; F5 `curation validate` accepts combinations only the stage refuses (an `onnx` block on another adapter, `vram_gb: 0` with cuda; mutant survived) | `tasks/active/T-008c-nudenet-second-nsfw.md` |
| PM merge run 2026-11-12 | `tests/gpu_pass/test_download.py::test_threads_that_want_the_same_file_ask_the_hub_once` failed once in a 3505-test `-n 2` run on the merged main (T-010 merge), then passed 3 of 3 alone: a likely timing assumption under load; find and remove it | `tests/gpu_pass/test_download.py` |
| T-008c worker | the spawned-worker test allows 60 s per shard including model load; a timeout kill is reported as "worker died" | same |
| T-TAGS review | `obj()` takes `retired` and `optional` as named parameters, so no profile key can be called `retired` (`profile/model.py:39`); nothing checks that a retired name is not also a live field (`profile/spec.py:378`) | `tasks/active/T-TAGS-tags-list-column.md` |
| PM merge run 2026-11-12 | `tools/env_report.py` is not `ruff format` clean (outside the CI format scope) | `tools/env_report.py` |
| T-TOOL-4 P4/P5 re-review (Claude) | (a) Linux `(st_dev, st_ino)` reuse after delete and re-create passes the identity check (within the stated residual); (b) the residual (a held directory's contents may change after the scan) is in the task file only: add a README line; (c) `list`/`adopt` flag only a root `.git`, not nested checkouts; (d) `_archive_reports` copies reports out of an unadopted worker base temp, so `pm-archive` can grow; (e) a failed `removed` append after a removal is uncaught and leaves the nonce valid | `tools/agent-workflow/purge_tmp.py`; reports `.tmp/T-TOOL-4/claude-rereview.md` |
| T-012-3 re-review | a folder-mode item with no route (`unprocessed`, `too_large`) lists no concept in its batch row, so a `keep` with no tags is accepted and the item ends untagged instead of tagged with its folder concept (no image lost) | `src/curation/review/export.py`, `review/import_.py:82` |
| T-020d incident | the per-profile SHA-256 gate used while `run_approval_gate.py` cannot record (T-TOOL-4 D7) does not cover the files a profile `extends`; a merge into main changed `configs/` under a running GPU job and S3 refused at load (repaired from byte-identical copies) | `tasks/active/T-020d-a4-public-dataset.md`, `tools/agent-workflow/run_approval_gate.py` |
| T-DISK class sweep | `tests/fit/conftest.py` and `tests/profile/profile_helpers.py` copy whole `configs/`, `contracts/schemas`, `evidence/` directories; an ignored `*.local.yaml` would be copied; reuse `copy_tracked` | `tests/fit/conftest.py:34-39`, `tests/profile/profile_helpers.py:251-252` |
| T-012-3 worker | the dedup_rep shard id is spelled `shard_id_for(REP_STAGE, ALL_SHARD)` at both ends; a `rep_shard_id()` helper in `flags/tables.py` would make it one | `src/curation/flags/tables.py`, `router/inputs.py`, `decision/inputs.py` |
