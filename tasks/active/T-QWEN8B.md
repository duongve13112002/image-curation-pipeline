# T-QWEN8B: pinned Qwen3-VL-Embedding-8B entries and a server A4 run guide

Decision 232 (tasks/DECISIONS_INDEX.md). R-004, R-008, R-028, R-033, R-038, R-040.

## Brief header

- **Goal:** `Qwen/Qwen3-VL-Embedding-8B` becomes a runnable A4 candidate on a server: pinned image and text model entries in the production example profile and a server run guide for the A4 comparison. It never runs on the dev machine.
- **Done check:** the new entries pass profile validation (a test loads them and refuses a wrong `output_dim` and a missing file pin); every listed file has its size and SHA-256 from the hub; a server run guide section exists; the targeted tests, `ruff check`, `ruff format --check` and bare `python -m mypy` pass in the worktree.
- **Scope:** `configs/curation.example.yaml` (the `models` section, next to the 2B entries), a server overlay or run-guide section under `configs/overlays/` or `docs/run-guide.md` (worker picks one, says why), `models/README.md`, `docs/stages/S2-gpu-pass.md` if it lists candidates, tests under `tests/profile/`, this task file, `docs/implementation-notes.md`.
- **Out of scope:** any dev profile (`configs/curation.dev*.yaml`) gains no 8B entry; no weight download; no GPU job; no change to adapters or `embedding.main_model.chosen`.
- **Run limit:** about 60 minutes. Network only for hub metadata and the small non-LFS files (config, tokenizer, preprocessor, chat template; a few MB) into `.tmp/` to hash, deleted afterwards. No safetensors download, no GPU, no paid call.

## Configuration impact

New `models.qwen3-vl-embedding-8b` (adapter `qwen3vl_embedding_vision`) and `models.qwen3-vl-embedding-8b-text` (adapter `qwen3vl_embedding_text`, `path` = the image entry's folder, decision 122) with repository, revision, files (path, size_bytes, sha256), `output_dim: 4096`, `precision: bf16`, `batch_size` and `vram_gb` as `fit_from_bench`, `input` from the checkpoint's own preprocessor_config.json. The coupled keys of T-020b (`embedding.main_model.chosen`, `concepts.text_model`, `embedding.query_instruction`, `concepts.query_text.lowercase`) are documented for the server switch, not changed.

## Step 0 (awaiting PM approval; no edit beyond this section)

**1. Unknowns and failure modes**
- Sharded weights: the 2B entry lists one `model.safetensors`; the 8B needs 4 shards plus `model.safetensors.index.json`. Unknown whether the registry/verifier (`model_store`) and the adapter loader accept them. If not, STOP and report (no adapter change).
- Hub calls (`HfApi().model_info(files_metadata=True)` / `get_paths_info(expand=True)`) not yet verified in the installed `huggingface_hub`; network or hub rate limit could fail. Revision may move between lookup and run, so it is pinned by SHA.
- 8B `preprocessor_config.json` may differ from the 2B (`max_pixels`, `resample`); read, never copy.
- Hash of small files downloaded into `.tmp/qwen8b-hash/` (project-local cache dirs, deleted after). The LFS hash from hub metadata equals the file hash by definition.
- Tests that sweep the example profile (digest pin, `test_config_key_effect`, configs sweep) may break on added entries.
- Secret-shaped values: none will be written (hub metadata is public; no token used).

**2. Questions (each with a proposed answer)**
1. Where does the run guide live? Proposed: a section in `docs/run-guide.md` (existing A4 section if there is one), not a new overlay, because the entries are in the example profile and the guide only lists key switches.
2. Pin the shards inside both entries (image and text), as the 2B does with its duplicated list? Proposed: yes, identical lists, as the 2B pattern.
3. List every small tokenizer file as the 2B does? Proposed: yes, same set plus the index file and 4 shards (only what the loaders read).

**3. Plan**
1. Research (read-only plus hub metadata): read registry schema and verifier for shard support; verify `huggingface_hub` calls in `.venv`; get the revision SHA, LFS hashes and sizes; download and hash the small files; read the 8B preprocessor_config.json. Record in Research evidence (cite N010).
2. If shards are supported: add the two entries after the 2B-text entry in `configs/curation.example.yaml`; update `models/README.md`, `docs/stages/S2-gpu-pass.md` (if it lists candidates), `docs/implementation-notes.md`.
3. Add `tests/profile/test_t_qwen8b_profile.py` mirroring `test_t020b_profile.py`: load the entries; refuse wrong `output_dim`; refuse a file without sha256 or size; text entry path binding.
4. Run guide section: copy files to `models/qwen3-vl-embedding-8b/`, keys to switch together (T-020b), S2 reruns for every slot, `batch_size`/`vram_gb` stay `fit_from_bench`, VRAM before/after, results returned as run report files; no speed or quality number.
5. Checks: new tests, tests importing changed modules, configs sweep / key-effect / digest-pin suites if applicable, 3-5 mutants (wrong size, missing shard, swapped hash) on a scratch copy, `ruff check`, `ruff format --check`, bare `python -m mypy`; clean `.tmp/`; fill Configuration audit.

**Finish line:** done check of the header, mapped: entries load + refusal tests (step 3), every file has hub size and SHA-256 (step 1-2), guide exists (step 4), lint/type/tests pass (step 5).

## Steps

1. Research: registry and verifier accept shards; hub revision, LFS hashes, small-file hashes and the 8B preprocessor config read (below). 15 files pinned.
2. Entries added to `configs/curation.example.yaml` after the 2B-text entry; `models/README.md`, `docs/implementation-notes.md`, `docs/run-guide.md` (section "Server only: the A4 arm with Qwen/Qwen3-VL-Embedding-8B") updated. `docs/stages/S2-gpu-pass.md` already names "2B or 8B": unchanged.
3. `tests/profile/test_t_qwen8b_profile.py`: 9 tests pass. 6 mutants on a scratch copy (wrong shard size, swapped shard hash, missing shard, wrong text revision, text path to the 2B folder, output_dim 2048), all killed.
4. Sweep (`tests/profile`, the fit, stages, ground_truth, export, router settings and embedding_eval tests): 17 failed, 2277 passed, 2 skipped; all failures come from the new entries (Blocker). `ruff check` passes; `ruff format --check` flags only `docs/dependencies-and-environments.md` (not touched here; the new test file is formatted); bare `python -m mypy`: no issues in 498 files.

## Fix 1 (PM option D)

The entries moved out of `configs/curation.example.yaml` (it is unchanged again) into the new `configs/curation.server.qwen8b.example.yaml`, which `extends: curation.example.yaml` and carries the two entries (same pins), the four switch keys and the header comment. `extends` merges maps by key: `src/curation/profile/load.py:38-48` (`merge_nodes`; a key absent from the parent is added, line 45-46) applied over the chain at `load.py:179-181`. `docs/run-guide.md` has its `## Commands` heading back and step 2 points at the new file; `models/README.md` and `docs/implementation-notes.md` name it. Tests: `tests/profile/test_t_qwen8b_profile.py` (12 tests: merged profile and four keys, half switch refused, no `configs/curation.dev*.yaml` profile has an 8B entry, pins, refusals, adapter width double). The root copier lists Git-tracked files only, so the test copies the server file into its root explicitly. Two new-line mutants (`lowercase: true`, text_model kept at the 2B twin) and the six earlier ones, all killed. `.tmp/T-QWEN8B/` removed at the end. Sweep after fix 1 (same file list as before): 2297 passed, 2 skipped, 0 failed (565 s). `ruff check` and `ruff format --check` on the new test file pass, bare `python -m mypy`: no issues in 498 files. Steps 3-4 above describe the first attempt; this line supersedes their failure counts.

## Blocker (superseded by Fix 1; kept for the record)

The sentinel scan covers every entry of `models`, not only the chosen ones. The new `batch_size` and `vram_gb` = `fit_from_bench` (required by the brief) make every profile that extends the example and loads in mode `score` refuse: "models.qwen3-vl-embedding-8b.batch_size: sentinel 'fit_from_bench' is read by S2, S3 in mode 'score'". The 2B avoids this because `configs/curation.dev.example.yaml` lines 35-36 override its two keys, and the brief forbids a dev-profile 8B entry. Failing: 8 in `tests/profile/test_examples_and_modes.py`, `test_roles.py::test_a_sentinel_leaf_is_accepted...`, and others in `test_validation.py`, `test_t008c_profile.py`, `test_nsfw_safe_pair_profile.py`, `test_paths.py` (17 in all). Real effect: every dev `score` run is refused until fixed. Options: (A) override `batch_size` and `vram_gb` of both 8B keys in `configs/curation.dev.example.yaml` as load-only guesses like the 2B's (outside the brief's scope); (B) give the entries real numbers (contradicts "stay fit_from_bench"); (C) make the sentinel scan skip models that are neither chosen nor in a slot (a profile-rule code change, outside scope). Not applied; the tree is left as is.

## Completion report

### Research evidence

| Question | Source | Class | Answer |
|---|---|---|---|
| Hub revision and file metadata | `huggingface_hub` 2.4.0 in `.venv`: `HfApi().model_info("Qwen/Qwen3-VL-Embedding-8B", files_metadata=True)`, `siblings[].size` and `.lfs.sha256` | experiment (run 2026-11-15) | commit `2c4565515e0f265c6511776e7193b22c0968ddc7`; shard sizes equal the PM's map; LFS SHA-256 for the shards and tokenizer.json (tokenizer.json equals the 2B's) |
| Small-file hashes | `hf_hub_download(revision=...)` into `.tmp/qwen8b-hash/` (project cache), SHA-256 of the bytes, folder deleted | experiment | sizes equal the hub's (config.json 1539, preprocessor_config.json 784, index 67737); video_preprocessor, tokenizer_config, vocab, merges, special tokens, added tokens and chat template equal the 2B's hashes |
| Shards in the registry | `src/curation/gpu_pass/settings.py:546-562` (any non-empty list, unique paths; the one-file limit is ONNX only, line 642), `artifacts.py` `inspect_file` per file, `adapters/_torch.py:29-35` (one directory) | source-verified | shards and the index are expressible; the loader reads the folder with `from_pretrained` (transformers 5.22.2), which follows the index (not run with real weights) |
| 8B preprocessor | its own `preprocessor_config.json` | source-verified | `resample: 3` (BICUBIC), `max_pixels: 1310720`, `min_pixels: 4096`, mean/std 0.5 (the processor normalises); `input` equals the 2B's; `config.json`: `text_config.hidden_size 4096`, 36 layers, dtype bfloat16 |
| Width check | `adapters/qwen3vl_embedding.py:78-82` | source-verified | the profile validator only requires `output_dim` for vector adapters (`rules.py:395-412`); the comparison with the checkpoint is the adapter's, at load; tested with a labelled double |

Cites N010 (15.2 GiB BF16, decision 232). The licence of the 8B was not re-read (stated in models/README.md).

### Configuration audit

| Value | Class | Config | Example | Override test | Refusal test |
|---|---|---|---|---|---|
| repository, revision, files (path, size, sha256) | artifact-bound | `models.<id>.files` | both entries | mutants (size, hash, shard, revision) are killed | missing or malformed sha256 and missing size_bytes refused |
| output_dim 4096 | artifact-bound | `models.<id>.output_dim` | both | adapter accepts 4096 and refuses 2048 on either side (double) | missing key refused by the profile |
| precision bf16 | configurable | `models.<id>.precision` | both | existing machinery, unchanged | unchanged |
| batch_size, vram_gb | configurable | `fit_from_bench` | both | `not_run`: server measurement | sentinel refused in score mode (see Blocker) |
| input (resample, max_pixels, system_prompt) | artifact-bound | `models.<id>.input` | both | same path as the 2B | unchanged |
| text `path` | configurable | `models.<id>-text.path` | text | text path mutant killed | decision 122 |

`not_run`: weight download, GPU job, the full suite. Digest-pin suite: Not applicable (no digest pin exists for the example profile).

## Handoff

Current status: entries, docs, run guide and tests done; blocked by the sentinel consequence (17 failures). Already done: everything under Steps. Next agent: apply the PM's choice (A, B or C), rerun `tests/profile` and the sweep list, ruff and mypy. Must not be repeated: hub lookups and hashing (the values are in the yaml).
