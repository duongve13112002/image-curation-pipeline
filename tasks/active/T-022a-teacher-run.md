# T-022a teacher run (decision 168): dev VLM setup, smoke and silver teacher run

Phase A (this file's first part): acquire and verify the dev VLM files and the `llama-server` build, smoke the server on the dev GPU, then stop. Phase B (the silver teacher run) comes in a later PM message.

## Task brief

- **Task name:** T-022a phase A: dev VLM setup and smoke (kind: run)
- **Responsible role:** run worker (Claude Code, Sonnet 5.5; effort not set by the brief, not claimed)
- **R-IDs:** R-040, R-006, R-008, R-007
- **Goal / done check:** the two GGUF files and a CUDA `llama-server` build sit under the project `models/`, each verified; one smoke (server start, S7 client capability probe and three gold-image requests, teardown with VRAM at baseline) is recorded; STOP.
- **Scope:** `models/` (binaries, Git-ignored), `models/README.md`, `docs/note/N171-...`, `docs/note/README.md`, this file, `.tmp/T-022a-teacher/` scratch. **Out of scope:** phase B, anything under `src/`, `configs/`, `tests/`, paid or cloud calls, other downloads.
- **Budget:** 90 minutes, about 60 tool calls.
- **Authorization (user decisions, as quoted by the PM):** decision 82 ("the PM downloads the model files (and the `llama-server` build for the test VLM) itself and places them inside the project (`models/` and project folders only, nothing installed system-wide), each recorded with source, revision, size and hash"; delegated to this worker); decision 87 (downloads up to 40 GB into `models/`); decision 13 (`Qwen3.5-4B-UD-Q2_K_XL.gguf` with `mmproj-F16.gguf` from `unsloth/Qwen3.5-4B-GGUF`); decision 168 (this dev-GPU job, VRAM check before and after, GPU peer notices by the PM, no paid call).

## Step 0

1. **Unknowns and failure modes:** (a) llama.cpp Windows CUDA asset choice for compute capability 12.0 and driver 616.92 (CUDA UMD 13.4); (b) whether the installed build returns logprobs on the chat route for a Qwen3.5 mmproj model; (c) whether the S7 client can talk to the server with an unchanged `src/`; (d) VRAM 8151 MiB total: context and slots must fit; (e) the tool guard allows shell writes only under `.tmp/`, so downloads run through small scripts under `.tmp/T-022a-teacher/`.
2. **Questions (none blocking; user-away default, decision 78):** Q1 where the binaries go: the worktree's `models/` would be deleted with the worktree, so they go into the canonical project `models/` (Git-ignored, shared with every other model); PM decision pending user review. Q2 llama.cpp tag: releases publish binaries only on `b<N>` pre-release tags (the "latest" release `v0.9.0` has one asset, `nightly-tag.txt`); the newest tag with Windows assets, `b12329`, is used; PM decision pending user review.
3. **Plan:** (1) hub metadata and download of the two files, verify; (2) release assets, CUDA choice, download, digest check, extract; (3) notes and README rows; (4) smoke profile and driver under `.tmp/`, `run_approval_gate.py check`, preflight, one smoke, teardown. Finish line = the done check above.

## Configuration impact

None for runtime code: no change under `src/` or `configs/`. The smoke uses a scratch profile under `.tmp/T-022a-teacher/` that extends `configs/curation.dev.example.yaml` and sets the deployment values (loopback URL, pinned revision, seeds); server flags are recorded below as run values, not defaults. No Configuration audit rows: no operational value is added to the repository.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Hub files, sizes, SHA-256, revision | `HfApi.model_info(files_metadata=True)`, huggingface_hub 2.4.0, 2026-11-13 | raw API | repo sha `e87f176479d0855a907a41277aca2f8ee7a09523`; Q2_K_XL 1940825248 B sha256 `79aa0b58...9463`; mmproj-F16 672423616 B sha256 `cd88edcf...f864`; licence apache-2.0 | documented |
| Release assets | `gh api repos/ggml-org/llama.cpp/releases/tags/b12329` | raw API | Windows assets and published `digest` fields (see N171) | documented |
| Blackwell needs CUDA 12.8; release arch set | `ggml/src/ggml-cuda/CMakeLists.txt` and `.github/workflows/release.yml` at master, read 2026-11-13 | raw | `120 == Blackwell, needs CUDA v12.8`; release is built with `GGML_NATIVE=OFF`, so `120a-real` is added only for toolkit >= 12.8: the 12.4 build has no sm_120 device code (only PTX for older archs), the 13.5 build has it | source-verified |
| GPU compute capability | `nvidia-smi --query-gpu=compute_cap` | run | 12.0 | experiment |
| Driver and runtime | NVIDIA CUDA compatibility guide, minor version compatibility page | summary (WebFetch) | CUDA 13.x runtime runs on drivers >= 580 within the 13 family, with a limited feature set; driver 616.92 reports CUDA UMD 13.4, the build uses runtime 13.5; whether a 13.5 runtime on a 13.4 driver is fully functional is shown only by the smoke | documented, then experiment |
| Server flags | `llama-server --help` of build 12329 | raw | see Smoke | experiment |

## Steps and progress

- Step 1 done: both GGUF files downloaded anonymously at revision `e87f1764...`, size and SHA-256 equal to the hub metadata (`VERIFIED`), in `models/qwen3.5-4b-gguf/` of the canonical project root.
- Step 2 done: `b12329` assets `llama-b12329-bin-win-cuda-13.5-x64.zip` and `cudart-llama-bin-win-cuda-13.5-x64.zip` downloaded, digests equal to GitHub's published values, extracted into `models/llama.cpp-b12329-win-cuda/`; `llama-server --version`: 0.9.0-dev (build 12329, commit 0d69255c5), Clang 20.1.8.
- Step 3 prep done: scratch profile `.tmp/T-022a-teacher/smoke.yaml` (extends the dev example; loopback `http://127.0.0.1:8089/v1`, pinned revision, seed 0, smoke timeouts) loads with `VlmSettings.from_config(..., ["scorer"])`; driver `.tmp/T-022a-teacher/smoke_driver.py` uses `VlmClient.call` (the first call of a role is the capability probe) and `prepare_image` (the client's own function) for the sent size.
- Gate: `run_approval_gate.py check --run t022a-smoke --profile .tmp/T-022a-teacher/smoke.yaml` printed `REFUSED: no approval manifest t022a-smoke.json: record it after the user approved the profile` (no runtime loader bound, decision 172); dev job under decision 168 goes ahead; the gate was not bypassed or edited.
- Preflight (2026-11-13): `nvidia-smi`: RTX 5070 Laptop, 0 MiB used of 8151 MiB, no compute process; port 8089 not listening.
- Smoke (GPU live, dev smoke only; details in [N171](../../docs/note/N171-llama-cpp-dev-build.md)): server `llama-server.exe -m Qwen3.5-4B-UD-Q2_K_XL.gguf --mmproj mmproj-F16.gguf --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`, started with `Start-Process` (PID 12556, recorded in `.tmp/T-022a-teacher/server.pid`), `TEMP`/`TMP` under `.tmp/T-022a-teacher/`. Ready in about 7 s. Resident VRAM 3378 MiB. The first driver run failed before any request (my scratch profile lacked storage sentinels values; fixed in `smoke.yaml`, no `src/` change); the second run passed. Through `VlmClient.call` (role `scorer`, probe on the first call): **logprobs over the letters came back** (`score_first_token`, letters A-D all present, no warning), answers valid (`D`,`D`,`D`), sent 681x1024, 891x1024, 492x1024 JPEG (from 3404x5116, 1024x1177, 1229x2560), latency 610/531/297 ms, prompt tokens 754/977/575. No `src/` change was needed to talk to the server. Evidence: `.tmp/T-022a-teacher/smoke_result.json`.
- Teardown: `Stop-Process -Id 12556`; child PID 23332 gone; port 8089 has no listener; VRAM 0 MiB (baseline 0), `nvidia-smi` lists no compute process.
- Cleanup: removed `.tmp/T-022a-teacher/{dl,hf,data,scratch}`, `release.yml`, `cuda-cmake.txt`; kept the small cited files (`smoke.yaml`, `smoke_driver.py`, `smoke_result.json`, `help.txt`, `server.err.log`, scripts).
- Progress: phase A done; STOP, waiting for the PM's phase B message.

## Completion report

- **Work completed:** steps 1 to 3 of phase A; `models/README.md` rows; N171 and its index row.
- **Result and evidence:** see Steps; hashes in `models/README.md` and N171.
- **PM decisions pending user review:** (1) binaries live in the canonical project `models/`, not the worktree's; (2) tag `b12329` (newest with Windows assets; the "latest" release has none) and the CUDA 13.5 build, because the 12.4 build has no sm_120 device code.
- **Problems, risks and remaining work (for phase B):** the 13.5 runtime on a 13.4 driver worked in the smoke. The server warns that Qwen-VL wants `--image-min-tokens 1024` for grounding; not applied, a phase B choice. The smoke profile needed about 15 sentinel values (storage, backend timeouts and retries, `image_resample`, scorer seed) that the dev example leaves open; phase B needs the same, the teacher role in particular, in its own profile. The run approval gate refuses without a manifest (decision 172).
- **Noticed, not done:** `docs/dev-machine.md` "Not verified" still lists the llama.cpp build and logprobs as unverified (docs are updated once, at acceptance); the N055 caveat about `max_tokens` on the build is open (the smoke used `max_tokens: 1` and got one token back); `tasks/STATUS.md` is PM-owned.

### Configuration audit

Not applicable: no operational value added to the repository (see Configuration impact). Scratch values are in the Git-ignored `.tmp/` profile and are not decisions.

## Handoff

- **Current status:** phase A complete; no process of mine runs; GPU at baseline 0 MiB.
- **What was already done:** model files and CUDA build downloaded and verified; documented in N171 and `models/README.md`; one smoke passed with logprobs.
- **What the next agent must do:** phase B per the PM's message: reuse `.tmp/T-022a-teacher/smoke.yaml` as the base of a scratch profile (add the `teacher` role values), repeat the preflight and the gate check, start the server with the recorded flags, and stop it by PID.
- **What must not be repeated:** the downloads and the build selection; the 12.4 CUDA build; the approval gate invocation without `--run` and `--profile`.

## Phase B: silver teacher run on the dev gold (2026-11-13)

Authorization: decision 168 (silver teacher run on local `llama-server`, about 1872 calls, one GPU job, VRAM check before and after, no paid call). Run kind, no `src/`, `configs/` or `tests/` change.

### Phase B steps and progress

- Step 1 (scenario): `python -m curation.ground_truth build` builds `gold_baseline` (always built, one instance, "every gold folder and its `info.txt`, copied as is", G doc) for the whole dev gold; the opaque id is `sc-d0bc086ce2646b01` (hash of seed, kind, instance, gold fingerprint), 1374 rows (936 images plus 438 side files), built in 13 s on the CPU. Every other scenario is `enabled: false` in my scratch profile, so no other crawl copy was written (PM decision pending user review: the brief's "936-image count" is the whole gold, which only the baseline covers). The silver CLI reads no S0 to S2 table (`candidates_of` reads the scenario's answer key and crawl copy only), so none is needed.
- `--project-root` is the canonical project root (the main checkout), not the worktree: the Git-ignored gold set exists only there and the profile loader refuses a gold path outside the project root (first attempt: `ground_truth.gold_source.root ... is not a directory`; second: `resolves ... to a location outside the project root`). `PYTHONPATH` is this worktree's `src`, so the worktree's code runs. `data_root` is `.tmp/worktrees/tteach/data` (relative to the canonical root), physically inside this worktree, so `dataset/real_dataset/` stays read only and phase C finds the tables in this worktree.
- Step 2 (profile): `.tmp/T-022a-teacher/silver.yaml` extends `smoke.yaml`. Values I set, with reasons: `storage.data_root` and `storage.scratch.path` (above); `ground_truth.scenarios.*.enabled: false` for the eleven others (only the baseline is needed); `ground_truth.min_items_per_class: 30` (the value of `configs/curation.dev.fitted.yaml`, the dev file's own number; the main example holds the sentinel); `review.batch_size: 20`, `review.contact_sheet: {grid: [4, 5], thumb_long_side: 256}`, `review.cross_family_check_fraction: 0.1` (the loader refuses the sentinels; used only by the disagreement contact sheets, 20 thumbnails per sheet; the fraction is unused by the silver export); `vlm.budget_calls.main: 1960` (planned 1872, plus 5 percent for retries 1965.6 rounded down; within the brief's ceiling of 2 x 936 x 1.05). The teacher role is the dev example's (thinking off, prompt id `teacher_label_v0`, max_tokens 256, temperature 0, seed 0, bound to `main`, base_urls `http://127.0.0.1:8089/v1` from phase A). `runtime.vram_check` is the dev example's (tolerance 64 MiB). Run id `t022a-silver-dev-20261113-1`.
- Step 3 (plan): `silver --plan-only` printed `silver plan: 936 images asked ({'gold_images': 936, 'no_keywords': 0, 'not_asked_cap': 0, 'asked': 936}), 1872 calls (two answer orders per image), no cap, 16 images per resumable chunk` = 59 chunks (936 / 16 rounded up); 1872 is below the 2000 stop line.
- Gate: `run_approval_gate.py check --run t022a-silver-dev-20261113-1 --profile .tmp/T-022a-teacher/silver.yaml` printed `REFUSED: no approval manifest t022a-silver-dev-20261113-1.json: record it after the user approved the profile` (decision 172; dev job under decision 168 goes ahead; not bypassed).
- Preflight (2026-11-13): `nvidia-smi`: RTX 5070 Laptop, 0 MiB used of 8151 MiB (baseline), no compute process; port 8089 not listening.
- Progress: READY FOR GPU; GPU free, starting the server, then the one silver job. The CLI has no stop-after-first-chunk option, so the full command runs in the background by recorded PID and the first committed chunk is read back while it runs; I stop it by PID if that sample is not sane.
- Step 4 (run, 2026-11-13, started 06:14): server `llama-server.exe` with the N171 flags, PID 31248 (child 30040), port 8089, ready 4.8 s after launch, VRAM 0 MiB before, 3232 MiB resident (3382 MiB observed during requests; the only samples taken, not a measured peak). Silver command PID 2276 (children 10624, 10172), log `.tmp/T-022a-teacher/silver.err.log`. **The command refused on the first chunk after about 30 s:** `refused: 10 of 32 request(s) of the chunk produced no outcome (first: ProviderRejected: main: HTTP 400: Failed to load image or audio file); nothing of the chunk is committed, a rerun asks it again (calls already counted by the ledger stay counted)`. No silver table was written, so the five-row sample could not be read back (the 22 answered requests are discarded with the chunk).
- Root cause (source-verified in the server log and the client code): the build's multimodal loader cannot decode WebP: `server-b.err.log` holds exactly 10 lines `mtmd_helper_bitmap_init_from_buf: failed to decode webp buffer` (the 10 failed requests = 5 WebP images x 2 answer orders; every other request answered, 22 of 22). `curation.vlm.images.prepare_image` sends an image unchanged when its longest side is at most `vlm.image_max_side` (1024) and its format is one the providers take (`MIME_BY_FORMAT` includes WebP); only larger images become a JPEG copy. The gold has 79 `.webp` files (831 jpg, 26 png), so about 8 percent of the images would fail in every chunk. No profile value fixes it (a smaller `image_max_side` would only re-encode WebP above that size and would change every image; `transport: file_url` reads the same file with the same decoder), and the brief forbids a `src/` change, so I stopped (the same step would fail on a rerun).
- Step 5 (teardown): `Stop-Process -Id 31248`; server child 30040, silver PID 2276 and its children 10624 and 10172 all gone; port 8089 has no listener; VRAM 0 MiB (baseline 0 MiB, tolerance 64 MiB); `nvidia-smi` lists no compute process.
- Step 6 (results): gold check **not run** (no chunk committed, so no `teacher_gold_check`, no `silver_labels`, no review export). Calls: 32 counted by the ledger of 1960 budget (22 answered, 10 rejected before any decode), so a rerun has 1928 left unless the PM resets `data/vlm-budget`. Latency, server-side `total time` of the 22 answered requests: min 1013 ms, median 1260 ms, max 1447 ms (too few for a 95th percentile; one slot; no throughput claim; client-side per-request latency is not recorded because the chunk was discarded). Startup 4.8 s. Built and kept for the rerun: scenario `sc-d0bc086ce2646b01` (`data/ground_truth/sc-d0bc086ce2646b01/crawl-403eaff69a5f4760`, `data/registry`, `data/vlm-budget`). The silver run id `t022a-silver-dev-20261113-1` has no committed shard.
- Not run: the silver labels, the gold check, the disagreement export, the five-row sample, the 95th percentile. Watermark, NSFW, blur, compression and type labels would rest on silver trust beyond the gold check (F5, R-007) and no CSAM screening exists (R-009): unchanged by this stop.
- Options for the PM (a source change is the PM's call, so none is taken): (A) a role or backend value such as `image.reencode_formats: [webp]` (or a "decode check" in `prepare_image`) so a format the backend cannot decode becomes the role's JPEG copy, with a test and the Configuration audit rows; (B) a llama.cpp build with WebP support (not published among the `b12329` assets as far as read: unchecked, the asset list has no WebP variant); (C) exclude the 79 WebP images from the dev gold (changes the gold set: a user decision, not taken). Recommendation: A. With A the rerun is the same command and profile; nothing else blocks.
- Noticed, not done: `silver_cli` discards a whole chunk when any request fails, so one bad image blocks 15 good ones (a design choice of T-022a piece 2, not touched); the phase A smoke did not hit it because its three images were JPEG.
- Progress: stopped at the same-step-would-fail-twice rule; phase B blocked, waiting for the PM. Nothing runs.

## AUTO PROGRESS [tteach-dev] 2026-11-13T06:55:27+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (worktree tteach):
  - `## tteach`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M contracts/vlm-request.md`
  - `M docs/implementation-notes.md`
  - `M docs/note/README.md`
  - `M docs/rules/VLM_VERIFIER_RULES.md`
  - `M docs/stages/S7-vlm.md`
  - `M src/curation/ground_truth/silver.py`
  - `M src/curation/profile/enums.py`
  - `M src/curation/profile/model.py`
  - `M src/curation/vlm/client.py`
  - `M src/curation/vlm/images.py`
  - `M src/curation/vlm/settings.py`
  - `... 13 more lines`
- last changed files: `worktree tteach\tasks\active\T-012a-backend-image-formats.md`; `worktree tteach\.tmp\T-012a-formats\final_sections.txt`; `worktree tteach\.tmp\T-012a-formats\mutants.py`; `worktree tteach\.tmp\T-012a-formats\impl_notes.txt`; `worktree tteach\.tmp\T-012a-formats\notes_index.txt`; `worktree tteach\docs\note\N174-llama-server-b12329-image-decoding.md`; `worktree tteach\docs\note\N173-gemini-image-formats.md`; `worktree tteach\docs\note\N172-anthropic-image-formats.md`; `worktree tteach\.tmp\T-012a-formats\new_client_tests.txt`; `worktree tteach\tests\vlm\test_vlm_images.py`
- last assistant text: Recording the mutant results so far in the task file, since the context limit is close.

## Phase B rerun (2026-11-13, run id `t022a-silver-dev-20261113-1`)

Authorization: decision 168. Run kind; no `src/`, `configs/` or `tests/` change (worktree commit `9c91739`, the T-012a formats change). Approach note: the phase B record above and `tasks/active/T-012a-backend-image-formats.md`.

- **Profile:** the same `.tmp/T-022a-teacher/silver.yaml`; it does **not** set `accepted_image_formats` and inherits `[jpeg, png]` from `configs/curation.dev.example.yaml` through `smoke.yaml` (checked with `silver_check.py`: silver, vlm, teacher, review all OK with the new code).
- **Gates:** `run_approval_gate.py check --run t022a-silver-dev-20261113-1 --profile .tmp/T-022a-teacher/silver.yaml` printed `REFUSED: no approval manifest t022a-silver-dev-20261113-1.json: record it after the user approved the profile` (decision 172; dev job under decision 168; not bypassed). `scripts/gpu_preflight.py` does not exist in this tooling: own preflight by `nvidia-smi` before the server: RTX 5070 Laptop, 0 MiB of 8151 MiB, no compute process, port 8089 free. Plan (`silver --plan-only`): 936 images, 1872 calls, 16 images per chunk (59 chunks); remaining budget 1928 >= 1872.
- **READY FOR GPU** (07:05): server with the N171 flags on loopback (`-c 8192 -np 1 --reasoning off --no-webui --cache-ram 0 -ngl 99`), launcher `start_server.py`, PID 2116 (recorded in `.tmp/T-022a-teacher/server.pid`), ready within seconds, 3232 MiB resident. Silver command by `start_silver.py`, PID 28756 (log `silver-c.out.log`, `silver-c.err.log`).
- **First committed chunk (07:06:15, read back with `readback2.py`):** 32 rows (16 images x two orders), all `status ok`, orders forward and reverse, schema `source_id, relative_path, split, keywords, order, status, answer, request_hash`. The sent form (the client's own `prepare_image` with the backend's list; `image_sent` is a `VlmResult` field, not a table column, so it is computed, not read from the table): 8 WebP by content sent as `image/jpeg` (resized copies), 8 JPEG sent as `image/jpeg`. Sample of 5 incl. two WebP: `Lăng_Chủ_tịch_Hồ_Chí_Minh/lang_chu_tich_ho_chi_minh_001118.webp` (WebP, sent JPEG 1024x1024, both answers valid JSON), `Bánh_Chưng/banh_chung_000199.jpg` (**WebP by content under a `.jpg` name**, sent JPEG 1024x767, both valid), three JPEG rows with valid answers in both orders. Server log: 0 `failed to decode` lines in the whole run. Previews in `.tmp/T-022a-teacher/sample/`.
- **Run result (the command's own line, 07:43):** `silver run t022a-silver-dev-20261113-1: accepted, 5437 labels, 179 order disagreements to review, 59 chunks (0 resumed); 9 review file(s)`. Started 07:05:36, ended 07:43:02 (about 37.5 minutes for 1872 calls, one slot; no throughput claim). No chunk was discarded (59 of 59 committed, nothing refused). The only stderr text is the existing alpha note `main IMAGE_FORMAT_CHANGED image.format: the image has transparency, which JPEG cannot hold: the copy is PNG` (the unchanged alpha rule; not a failure).
- **Sent forms over all 936 images (content format -> media type, `sent_tally.py`):** JPEG 750 -> `image/jpeg`; **WebP 159 -> `image/jpeg` (JPEG copies)**; PNG 27 -> `image/png`. 81 of the 159 WebP images are not named `.webp` (the extension count of phase B, 79, undercounts); the 159 are by content.
- **Calls:** 1904 counted by the ledger of 1960 (32 earlier + 1872 now), 56 left. **VRAM:** before 0 MiB; during the run 3388 MiB (the only samples taken: 3232 at start, 3388 at 07:24 and 07:34; not a measured peak); after teardown 0 MiB (baseline 0, tolerance 64 MiB).
- **Teardown:** `Stop-Process -Id 2116`; silver PID 28756 had exited; no process of mine runs, port 8089 has no listener, `nvidia-smi` lists no compute process.
- **Outputs:** silver labels `data/shards/*/silver/*/silver_labels.parquet` (and `teacher_answers.parquet`, `silver_review_items.parquet` per chunk), review export `data/review/t022a-silver-dev-20261113-1/silver-1..9.parquet` and `.png` (9 files), scenario `data/ground_truth/sc-d0bc086ce2646b01/`, ledger `data/vlm-budget/`.
- **Gold check:** reported as the command printed it: `accepted` (R-007: the labels count as silver only because of this check; no CSAM screening exists, R-009). The numbers behind it (per-attribute agreement) are in the silver tables; I did not recompute them.
- **Not run:** the 95th percentile latency (client-side latency not recorded), a measured VRAM peak, any review of the 9 disagreement sheets (phase C), `tests/` (no source change).
- **Noticed, not done:** the 159 WebP images are re-encoded copies of lossy sources (one extra compression pass, N172); 81 WebP files are named `.jpg`/other, so any extension-based count is wrong; `scripts/gpu_preflight.py` still does not exist.
- **Handoff labels:** **Current status:** the silver teacher run is complete and accepted by the gold check; nothing runs; GPU at baseline. **What was already done:** phase A (build and smoke), phase B stop on WebP, T-012a formats change, this rerun. **What the next agent must do:** phase C (review of the 9 disagreement sheets by agent CLIs within quota, then import); the PM sends the GPU-free notice. **What must not be repeated:** the full run (1872 calls) or any rerun without a PM reset of `data/vlm-budget` (56 calls left); sending WebP bytes to this server build.
