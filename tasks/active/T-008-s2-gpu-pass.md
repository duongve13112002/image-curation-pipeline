[NEW TASK: T-008] Build the S2 GPU pass (S2a main embedding, S2b SSCD copy descriptor, S2c baseline heads) over the S1 thumbnails, in one read per shard, on one or many GPUs. Step 0 first, then STOP until the PM approves the plan.

Kind: code
R-IDs: R-003, R-014, R-031, R-035, R-037, R-040
Task file: tasks/active/T-008-s2-gpu-pass.md
Approach note: none: the stage is specified in `docs/stages/S2-gpu-pass.md` (read by the PM) with notes N001, N002, N008 to N010, N023, N025, N033 to N039; GPU rules in `docs/rules/PLATFORM_GPU_RULES.md` and `docs/gpu-execution.md`; models in `docs/model-storage.md` and `models/README.md`
Test sets: not applicable: the seed project's class sets do not exist in this repository; a new test tree `tests/gpu_pass` (CPU-only by default, GPU smoke tests marked and skipped without a GPU), run once after the last edit together with `tests/stages`

## Brief header

- **Goal:** a stage `gpu_pass` that reads the S1 thumbnails of a source through the storage layer (`src/curation/storage/`, public calls only) and writes, per shard, Parquet tables of the main embedding (fp16), the SSCD 512-d descriptor (fp16, L2 and centering per N002) and the head scores named in the stage document (`iqa`, `nsfw_level`, `watermark_p`, `text_area_ratio`; `image_type` and `aigc_p` are phase 2 and stay out). Scores only, no decision (R-002).
- **Configuration (AGENTS.md section 5, decision 92):** every model is a profile value (repository, revision, file, size, hash, precision, batch size, input size, resize or pad); device selection (auto-discovery or explicit ids), VRAM budget per device, workers and timeouts are profile values; an absent key is refused; no model name, device or batch size typed in source. Which models the example and dev profiles name is a **Step 0 question to the PM** (model identity is never guessed): propose, per slot, the candidates the stage document names, with the size of each download, staying within the 40 GB cap of decision 87; the PM downloads the approved files into `models/` (decision 82) and gives you their recorded revision and hash.
- **Execution (AGENTS.md section 8):** one data-parallel process per configured GPU through a dynamic queue over shards with bounded retries; a GPU whose VRAM budget cannot hold every model runs them one after another and frees VRAM in between; models load on demand and every process stops when its queue drains, after any outcome; resumable per (stage, shard, config hash, model revision) on the storage layer's shard commit (R-031); one writer per shard, no process-local lock or state decides correctness (decision 92). CPU execution is a profile choice for tests and small runs, never a silent fallback when a configured GPU is busy or missing (peer rule: a busy GPU means wait).
- **Models load only from configured local artifacts verified by size and hash** (`docs/model-storage.md`); no download inside the pipeline or the tests; Hugging Face and torch caches pointed inside the project (AGENTS.md section 6); the token of decision 87 is never read by this stage.
- **Tests:** the default suite runs on CPU with tiny labelled test doubles of the model interface (deterministic outputs) and checks shapes, dtypes, normalisation, batching, resume, the shard tables and the refusals; a small real-model test runs only when the configured artifact is present (skip with the reason otherwise); GPU smoke tests are marked and skipped without a GPU. Mutation testing on the changed lines (about 5 to 10).
- **Scope:** `src/curation/gpu_pass/**` (new), `tests/gpu_pass/**` (new), the profile model, example profiles and exported schema, `contracts/README.md` (the new tables), `docs/stages/S2-gpu-pass.md`, `docs/gpu-execution.md`, `docs/execution.md`, `docs/dependencies-and-environments.md` and the GPU requirements file (versions only; installs into the project `.venv` only after the PM approves the list in Step 0), `docs/note/**` and its index, `docs/implementation-notes.md`, this task file.
- **Out of scope:** S3 and later stages, the concept queries (T-009), phase-2 probes, the bake-off (T-020), the VLM client (T-012a, another developer in parallel; do not touch `src/curation/vlm/**`), changes to `src/curation/decode/**` or `src/curation/storage/**` (report a needed change to the PM), Git writes, network, paid calls.
- **User decisions to honour:** 82, 87 (models in `models/`, 40 GB cap, token only in `.secrets/`), 85 (VRAM check before and after every GPU run, back to baseline), 92, 102, 113 to 118; standing rules S07 (GPU peers) and the peer rules.
- **Done check:** (1) the stage runs end to end on CPU with the test doubles over a tiny synthetic tree decoded by S0/S1, resumes after an injected kill at a shard boundary and after a failed model load; (2) every profile key has the full Configuration audit row (override and refusal tests); (3) `tests/gpu_pass` and `tests/stages` pass once on Windows through `test_slot.py`; ruff, format, mypy, schema check clean; (4) when the approved artifacts are present, one real-model smoke on the dev GPU with the VRAM record before and after (gpu-live-run skill), else `not_run` with the reason; (5) Linux and Python 3.11 reasoning written for every test (lesson of CI window 10).
- **Research required before code:** one row each in a `Research evidence` table with file:line of the installed source or the primary document: the loading and preprocessing call of each proposed model in the installed library version (input size, normalisation, dtype, device); SSCD's expected preprocessing and output; torch's CUDA device enumeration and memory reporting in the installed version; how each library is kept from writing a global cache.
- **High-risk task** (GPU and process lifecycle): Step 0 includes a pre-mortem (VRAM not returned, a worker that outlives its queue, a model loaded twice per process, a silent CPU fallback, a resume that mixes model revisions) with the test that stops each. Two reviewers of different families.
- **Output:** Step 0 under `## Step 0` (citations checked, unknowns, at most 5 ranked questions each with your recommended answer, the model proposal with sizes, the plan with a checkable finish line, the pre-mortem, Configuration impact), then STOP. After approval: the build, then a reply under 20 lines in the ORCHESTRATION 8.4 format; full report, commands and audit rows in this file.
- **Step budget:** Step 0 about 40 tool calls; build about 250. **Run limit:** Step 0 45 minutes. No GPU job, download or install during Step 0.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you are started in (`gpu-dev`); never edit the main checkout. Tests run through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a short `--basetemp` under your worktree's `.tmp/` (create the parent first); one test tree per pytest call.
- Python 3.11 and 3.12, Windows and Linux; no OS-specific separators or temp behaviour in shared logic; tests never write outside the project root.
- Edit with the edit tools only. No sub-agents. Never open, list or search `.secrets/`. `dataset/real_dataset/` is read only and not needed in Step 0.

## Task brief

- **Task name:** T-008 S2 GPU pass.
- **Responsible role:** developer.
- **Task difficulty and assigned model:** large, high-risk; Claude Code, Sonnet 5.5.
- **Reasoning effort and reason:** high (GPU lifecycle, configuration of every model).
- **Current status:** not started. `main` has S0 and S1 (T-006, T-007, T-007a) and the storage layer (T-005a to T-005c).
- **What was already done:** the stage document and the model notes; no code.
- **Constraints and security cautions:** never a download in code or tests; no GPU job outside the approved smoke; VRAM back to baseline.
- **What must not be repeated:** the decode and storage reviews (their findings are fixed); do not reopen S0/S1 behaviour.

## Step 0

Written 2026-11-11, about 33 tool calls, no edit outside this file and `.tmp/T-008/`, no GPU job, download, install or network call. Recall searched first (settled points used: decisions 82, 85, 87, 92, 103, 115, 119). Statements marked **[A]** are assumptions: no GPU library is installed (see Unknown 1), so none of them was checked against installed source.

### Citations checked (what I actually read)

- Read: AGENTS.md; `docs/stages/S2-gpu-pass.md`; `docs/gpu-execution.md`; `docs/rules/PLATFORM_GPU_RULES.md`; `docs/model-storage.md`; `docs/dev-machine.md`; `docs/dependencies-and-environments.md`; notes N001, N002, N008, N009, N010, N023, N025, N033, N034, N035, N037, N039 (each says "research agent read it, PM did not re-read": leads, not evidence); `contracts/README.md` (tables, decode columns, index); `src/curation/decode/{run,shard,index,settings,thumbs,__init__}.py`; `src/curation/storage/{layer,shards,__init__}.py`; `src/curation/profile/{model,reads}.py`; both example profiles.
- **Verified here (experiment, Windows, Python 3.12.10, pyarrow 26.0.1):** a `fixed_size_list<halffloat>[8]` column writes to Parquet and reads back bit-exactly as float16 (`.tmp/T-008/f16.py`). Linux/3.11: same pinned pyarrow wheel (argued, not run).
- **Verified here (read-only machine facts):** `nvidia-smi`: one GPU, NVIDIA GeForce RTX 5070 Laptop, 8151 MiB total, 0 MiB used, no compute process, driver 616.92, compute capability 12.0 (Blackwell). The project `.venv` is Python 3.12.10 with the CPU profile only: **no torch, torchvision, transformers, timm, safetensors, pyiqa, onnxruntime or paddle** (`pip list`, `site-packages`); no `wheelhouse/`, no `requirements-gpu.txt`, `models/` holds only its README.
- Existing code that S2 plugs into: the decode pass writes, per shard, `files.parquet`, `features.parquet` (one row per `content_id`: `thumb_shard` = `<shard>/<tar>`, `thumb_offset`) and tar files; `read_index` lists the current shards; each shard's thumbnails can be read with ONE seekable `store.open_listed` plus `thumbs.read_member` per offset (`read_thumbnail` would re-read the state file per image, so S2 will not use it). Every process opens its own `Storage` (`process_id` is per object; probe prefix per process), so the layer already allows one process per GPU.

### Unknowns and failure modes

1. **No GPU library is installed; installing is PM-gated.** The brief's research rows ("loading and preprocessing call of each model in the installed version", torch device enumeration and memory reporting, cache behaviour) cannot be filled from installed source today. The RTX 5070 (sm_120) needs a torch wheel built for CUDA 12.8 or newer **[A]**; pip online state is `not_run` (T-002). Until the PM installs and I read the source, every library claim below is an assumption.
2. **Model facts not read from primary sources.** Exact file names, sizes, preprocessing and licences of SigLIP 2 variants, SSCD, the Freepik and watermark checkpoints, and pyiqa weights; whether the Freepik model needs `trust_remote_code` (I will refuse any model that does and report it). Sizes below are **derived from parameter counts**, not measured.
3. **Text area (PaddleOCR) runs on another framework.** Paddle is a separate framework (`docs/dependencies-and-environments.md`, N039) with no known wheel for sm_120 **[A]**; the alternative (an ONNX export on onnxruntime) adds a dependency and a file nobody has named.
4. **SSCD centering needs a corpus mean**, which a per-shard stage cannot know.
5. **S2 is refused by the loader in `score` mode today:** `embedding.main_model.chosen` is `fit_from_gt` and `revision` is `pin_required`, and `reads.py` makes S2 read them.
6. **CI has no torch.** Default tests must not import torch; real-model tests skip with a reason. Spawned worker processes must import test doubles by module path (Windows and Linux both spawn).
7. **Shard windows and RAM:** several model groups on a small GPU need the shard's images more than once; holding JPEG bytes (60 to 120 GB per million thumbnails, `docs/model-storage.md`, so about 60 to 120 KB each, estimate A15) per shard bounds RAM by `runtime.shard_size`.
8. **Two nodes on one shard** (decision 92 later): the layer has no claim for a shard, so two writers would both commit; known limit, stated in the docs, not solved here (one pass per source at a time, as for decode).

### Questions (ranked by impact; each with my recommendation)

1. **Dependencies.** May I write `requirements-gpu.txt` (torch and torchvision with a CUDA 12.8+ build, transformers, safetensors, timm, pyiqa and what it pulls in; exact versions from a `pip install --dry-run` that you run, since pip-online is untested) and may **you** install it into the project `.venv`? Recommendation: yes. First build step is then the Research evidence table from installed source. CI stays on `requirements-cpu.txt`, so torch tests skip there. Without this, the real-model smoke and the research rows are `not_run`.
2. **Scope of S2c: text area.** Recommendation: **split `text_area_ratio` into T-008b**. T-008 delivers S2a, S2b and the heads `iqa`, `nsfw_level`, `watermark_p`; the adapter interface, scores table and registry are generic, so T-008b only adds an adapter and a model entry once you choose Paddle (separate profile or container) or an ONNX export. No placeholder: the key `gpu_pass.heads.text_area_ratio` simply does not exist until T-008b. If you prefer it inside T-008, tell me which runtime and who supplies the files. NudeNet stays out (not in the brief's score list, AGPL assumption N035).
3. **Models (identity, sizes):** the table below. Recommendation: download now only the five rows marked **now**; the bake-off candidates (Qwen3-VL-Embedding, Meta CLIP 2) wait for T-020, because Qwen needs its own adapter and the 8B model does not fit the dev GPU.
4. **SSCD centering and L2.** Recommendation: S2b stores the **L2-normalised raw descriptor** (fp16); centering uses a corpus mean, so it is a **global step in S4** (mean over all stored descriptors, subtract, L2 again, no brute force). Alternative: the profile names a mean-vector file of the DISC training set (one more artifact, hash and provenance, **[A]** that the repository ships one). I deviate from the brief's "L2 and centering in S2" only on that point.
5. **Profile shape.** Recommendation: add a top-level `models` registry (one entry per artifact: adapter kind, repository, revision, files with size and SHA-256, precision, batch size, input size and resize mode, normalisation, declared VRAM) and a `gpu_pass` block that binds slots to registry ids; `embedding.main_model.revision` and `embedding.copy_descriptor.{model,revision}` are removed in favour of the registry (one source of truth, no duplicated revision). The dev profile sets `embedding.main_model.chosen` to the SigLIP 2 entry as a **smoke choice** (purpose `smoke`, comment "not the A4 result") so S2 can run before the bake-off; production keeps `fit_from_gt`. Needs your yes because it changes T-005's schema and touches decision 71's "never typed by hand".

### Model proposal (identity is yours to approve; sizes derived, to be replaced by your download record)

| Slot | Candidate (stage document) | Loader kind (profile `adapter`) | Download size [derived] | Fits 8 GB dev GPU | Status |
|---|---|---|---|---|---|
| S2a main | SigLIP 2 So400m, one fixed-resolution checkpoint (variant, for example patch14 at 384, is your call; naflex needs another preprocessing and is not proposed) | `siglip2_vision` (vision tower and pooled output, 1152-d **[A]**) | about 4.5 GB (full fp32 checkpoint, 0.9 to 1.1 B params with the text tower; S3/T-009 needs the text tower from the same file) | yes: vision tower fp16 about 1 GB | **now** |
| S2a alt | Qwen3-VL-Embedding-2B (2048-d) / 8B (4096-d) | later adapter (T-020) | about 4.5 GB / about 17 GB | 2B to measure / 8B no (N010) | later |
| S2a alt | Meta CLIP 2 ViT-H/14 | later adapter (T-020) | about 4 to 5 GB | yes | later (licence CC-BY-NC, N009) |
| S2b | SSCD `sscd_disc_mixup` TorchScript, ResNet50, 512-d (hosted by the authors, not on Hugging Face **[A]**: revision = the file's SHA-256) | `torchscript_descriptor` | about 0.1 GB | yes | **now** |
| IQA | TOPIQ-NR (pyiqa; SRCC 0.93 KonIQ, 0.050 s on a 3090, N023) over MUSIQ (0.87, 0.035 s). Licence PolyForm Noncommercial (N023): research use, as for N009 | `pyiqa_metric` (weights loaded from a local file, never pyiqa's own download **[A]**) | about 0.1 to 0.2 GB | yes | **now** |
| NSFW | Freepik `nsfw_image_detector`, EVA02-base 448, four levels, MIT (N034) | `hf_image_classifier` (if it loads without remote code) | about 0.4 GB | yes | **now** |
| Watermark | `prithivMLmods/Watermark-Detection-SigLIP2`, SigLIP2-base 224 classifier, Apache-2.0 (N037) | `hf_image_classifier` | about 0.4 GB | yes | **now** |
| Text area | PaddleOCR detector (N039) | Q2: T-008b | n/a | n/a | later |

**Now total about 5.6 GB** (under the 40 GB cap of decision 87; with both bake-off alternatives about 15 GB, with the 8B model about 32 GB). The token of decision 87 is not read by this stage; you download. All five fit one 8 GB GPU together (weights about 2 GB in fp16 plus activations **[A]**), so the dev run uses one model group; a smaller GPU runs groups one after another.

### Plan

**Design (decided unless you object):**
- **Unit of work = one decode shard** (shard id, input digest and attempt id taken from `read_index`; an `IndexStale` is refused). Stage `gpu_pass`; state, commit and resume through the layer (`shard_writer`, `resume_check`, `sweep_orphans`); input digest = hash of (decode shard id, decode attempt id, decode input digest).
- **Per shard, committed files:** `index.parquet` (`content_id`, `status` ok or `thumb_unreadable`, `problem`: every `features` row gets one row, so no image vanishes, R-001); `embedding.parquet` (`content_id`, `model_id`, `vector` fp16 fixed-size list); `copy_descriptor.parquet` (same layout, 512-d, L2-normalised); `scores.parquet` (the contract's long table: `content_id`, `signal`, `model_id`, `value`, `extra` JSON, plus `stage_hash`); `gpu_meta.json` (per-slot repository, revision, file hashes, precision, libraries, device name, counts). `nsfw_level.value` = probability-weighted level, `extra` = the four probabilities and the model's own label names; `watermark_p.value` = probability of the profile-named label, validated against the checkpoint's own label map (no word typed in source). Scores only (R-002).
- **Read once:** the shard's thumbnails are read from each tar through one `open_listed` handle in offset order and kept as JPEG bytes; every model group decodes batches from those bytes with a small thread pool; images decoded once per group and shared by that group's models; each model applies its own profile-given preprocessing.
- **Executor:** parent resolves devices (`runtime.gpus`: `auto` or ids), records a VRAM baseline per device with `nvidia-smi` (a parsed CSV; double in tests), waits while free VRAM is below the budget (timeout, then refusal; never CPU), spawns one **spawn-context process per device**, hands shards through a dynamic queue, collects results, retries a failed shard up to `runtime.retry_limit` (on any worker), and in a `finally` stops every process it started (recorded handles: terminate, then kill after a bound), then re-reads VRAM and compares with the baseline (`runtime.vram_check`). A worker opens its own `Storage`, verifies each artifact's size and SHA-256 against the registry before loading, loads a group on demand, unloads at the end of its queue and exits. CPU is allowed only when the profile lists the device `cpu` explicitly.
- **Groups by VRAM:** the declared `vram_gb` of each model (a measured value, sentinel `fit_from_bench` refused at run) is packed in profile order into groups within `runtime.vram_budget_gb`; a model larger than the budget is refused at start.
- **Libraries:** torch and the model libraries are imported only inside the adapters, after `HF_HOME`, `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `TORCH_HOME`, `XDG_CACHE_HOME`, `HF_HUB_DISABLE_TELEMETRY` and the pyiqa cache are set to project paths; loading always from the local file (`local_files_only=True`, `trust_remote_code=False`); a hash mismatch or a missing file is a refusal before any import. Python 3.11 safe (no `itertools.batched`, no 3.12 syntax).
- **Stage hash** (docs/execution.md): the values of every key S2 reads, each used model's repository, revision, file hashes, precision, input size, resize mode and normalisation, library versions and `CODE_VERSION`. Batch size, devices, workers and budgets are not results and stay out (writing that down in the contract).
- **Reader:** `read_gpu_pass_tables(store, source_id, stage_hash)` follows the decode index and raises `GpuPassStale` when any shard is missing or was written under another stage hash, so a run interrupted between model revisions can never be mixed.

**Steps and finish line (maps to the done check):**
1. After Q1: Research evidence table from installed source (one row per brief item). Gate for step 4.
2. Profile: `models` registry, `gpu_pass` block, `runtime.vram_check` extras, `reads.py` rules for S2, exported schema, both example profiles, profile tests (done check 2, 3).
3. `src/curation/gpu_pass/`: settings, stage hash, shard plan from the decode index, tables, shard commit, reader (done check 1).
4. Executor and lifecycle: device resolution, VRAM probe, process per GPU, queue, retries, teardown (done check 1).
5. Adapters `siglip2_vision`, `torchscript_descriptor`, `hf_image_classifier`, `pyiqa_metric` with artifact verification and cache pinning (done check 4).
6. `tests/gpu_pass`: doubles of the model interface, end to end over a tiny tree decoded by S0/S1, injected kill at a shard boundary, failed model load, refusals, Hypothesis for the validators (config parser, `nvidia-smi` CSV parser), a real-model test that skips without the artifact, GPU smoke marked and skipped; mutants (5 to 10); docs; `ruff`, `format`, `mypy`, schema check.
7. Finish line: `tests/gpu_pass` and `tests/stages` pass once through `test_slot.py` on Windows; lint clean; the audit table complete; dev-GPU smoke with VRAM before and after (gpu-live-run skill) if the artifacts are present, else `not_run` with the reason; Linux and Python 3.11 reasoning written per test.

### Pre-mortem (high-risk) with the test that stops each

| Failure | Stopped by |
|---|---|
| VRAM not returned | Workers are processes, so exit frees the context; the parent compares per-device VRAM with the baseline after every outcome. Test: probe double returns baseline plus a leak, the pass raises `VramNotReturned` (also after a failed pass); the dev smoke records real before/after. |
| A worker outlives its queue | Parent `finally` stops every recorded process (terminate, join, kill after a bound). Tests: normal end, worker that raises, worker that blocks, parent interrupted: afterwards no handle is alive, asserted by handle, never by name. |
| A model loaded twice in one process | Registry keyed by model id inside the worker, load/unload counters on the double. Test: N shards, one worker, each model loaded once and unloaded once; with a budget that forces groups, once per group per cycle (documented). |
| Silent CPU fallback | Device text comes only from the profile; a configured GPU that is missing or busy raises `DeviceUnavailable` after the wait; after load, the adapter asserts its parameters sit on the requested device type. Tests: no-CUDA double with `[0]` refuses; `cpu` only when listed; real adapter test checks the device. |
| Resume mixes model revisions | Revision, file hashes and preprocessing in the stage hash; reader checks it. Tests: change one revision, every shard is redone (`stage_hash_mismatch`); mixed run, reader raises `GpuPassStale`. |
| Kill at a shard boundary or failed load leaves garbage | Layer commit is state-file-last; orphans swept. Tests: injected kill between shards, resume computes only the rest and the result equals an uninterrupted run; failed load commits nothing, a rerun completes. |
| Unverified or substituted weights | Size and SHA-256 checked before load. Tests: one flipped byte, wrong size, missing file each refuse before any import. |
| A library writes a global cache or goes online | Cache variables set before import, offline flags on. Test: after adapter setup the variables point inside the project; a guard test fails on a path outside it. |

### Configuration impact

New or changed keys; each gets validated schema in `profile/model.py` (and exported schema), an example value in both profiles, an override test and a refusal test (full audit rows go in the completion report):

| Key | Meaning | Source | Retained literal class |
|---|---|---|---|
| `models.<id>.adapter` | loader kind (enum of the adapters that exist) | registry | protocol-bound (code branches on it) |
| `models.<id>.repository`, `.revision`, `.files[]` (`path`, `size_bytes`, `sha256`) | artifact identity, verified before load | registry, filled from the PM's download record | artifact-bound; `pin_required` refused at run |
| `models.<id>.precision`, `.batch_size`, `.vram_gb` | dtype, batch, declared VRAM (sentinel `fit_from_bench` until measured) | registry | configurable |
| `models.<id>.input` (`size`, `resize`, `mean`, `std`, adapter extras) | preprocessing, from the model's own config | registry | artifact-bound |
| `gpu_pass.main_embedding.model`, `.copy_descriptor.model`, `.heads.{iqa,nsfw_level,watermark_p}.{model,enabled,positive_label}` | slot binding | `gpu_pass` | configurable |
| `gpu_pass.decode_threads`, `.prefetch_batches` | thumbnail decode threads and queued batches per worker | `gpu_pass` | configurable |
| `gpu_pass.worker_stop_s` | bound before a worker is killed at teardown | `gpu_pass` | configurable (resource bound) |
| `runtime.gpus`, `.vram_budget_gb`, `.retry_limit`, `.shard_size`, `.resume` | already in the schema; now read by S2 | `runtime` | configurable |
| `runtime.vram_check.{before, after_must_match_baseline}` (exist) plus `.tolerance_mb`, `.wait_timeout_s`, `.poll_s` (new) | VRAM baseline, wait while busy, comparison tolerance | `runtime.vram_check` | configurable |
| `paths.models_dir` (exists) | root of the registry's `files[].path`, containment checked after links | `paths` | configurable |
| `embedding.main_model.chosen`, `.candidates` (exist), `.revision` and `embedding.copy_descriptor.{model,revision}` (removed, Q5) | which registry entry is the main embedding | `embedding` | configurable |

Literals I keep and classify: `halffloat` dtype of the vectors and 512-d descriptor width (artifact-bound: the model's output, checked at load), table and column names (protocol-bound), the label-probability formula of `nsfw_level` (documented in the contract), `CODE_VERSION` (protocol-bound). No model name, device, batch size, threshold or path is typed in source; `defect`: none known.

**Budget:** build about 250 tool calls as briefed; steps 1 and 5 depend on Q1; steps 2, 3, 4 and 6 (doubles) do not. Waiting for your answers to Q1 to Q5 and the plan approval; after approval I start with step 2 and 3 and report the Q1-dependent rows when the installation exists.

## Build

PM answers (2026-11-11, decision 78, pending user review): Q1 yes (requirements-gpu.txt, no install, then `READY FOR INSTALL`); Q2 split `text_area_ratio` to T-008b; Q3 the five models; Q4 SSCD centering in S4; Q5 `models` registry + `gpu_pass` block, dev SigLIP 2 provisional.

### Steps (two lines each; state at the first context nudge)

- Step 1 profile schema: done. `models` registry (`adapter`, `repository`, `revision`, `files[]`, `precision`, `batch_size`, `vram_gb`, `input`, `metric`, `output_dim`), `gpu_pass` block, `runtime.vram_check.{tolerance_mb,wait_timeout_s,poll_s,query_timeout_s}`; `embedding.main_model.revision` and `embedding.copy_descriptor.{revision,input}` removed; rules `models_in_registry`, `metric_only_for_pyiqa`, `output_dim_for_embeddings`; `reads.py` rows (S2 reads `input.sources[].id`, no longer `runtime.shard_size`); both example profiles; `tests/profile` rows added. (The schema export was rewritten at the end of the decision-122 step and `--check` is clean.)
- Step 2 `src/curation/gpu_pass/` core written, ruff, format and mypy clean: `settings.py`, `errors.py`, `artifacts.py`, `environment.py`, `devices.py` (nvidia-smi probe, wait, baseline check), `tables.py`, `preprocess.py`, `plan.py`, `stagehash.py`, `host.py` (groups, ModelHost), `shard.py`, `worker.py`, `launch.py`, `run.py`, `reader.py`, `adapters/__init__.py` (factory). The real adapters (`adapters/siglip2.py`, `sscd.py`, `hf_classifier.py`, `pyiqa_metric.py`) are NOT written: they need the installed libraries (the PM's install answer).
- Step 3 (CPU phase) done: `tests/gpu_pass` (doubles, end to end, spawn lifecycle, devices, files, data, shard contracts, settings), contracts, docs, `requirements-gpu.txt`, schema export rewritten. Counts and commands are in "Checks (CPU phase)" below.
- Next (after the PM's install and downloads): Research evidence rows from the installed source, the four real adapters, registry values in both profiles, a real-model test that skips without the artifacts, the dev-GPU smoke with VRAM before and after (gpu-live-run skill), mutation testing, final report. Scratch scripts live in `.tmp/T-008/` (remove at the end).
- Working rules learned: write files with LF (`newline="\n"`, then `eol_check.py --fix`); python heredocs are blocked, use script files under `.tmp/T-008/`; the Edit tool for tracked files; a worker cannot rename or delete tracked or untracked files outside `.tmp/` (the PM removed the superseded stubs).

### Install-answer phase (2026-11-11, PM facts: cu130 torch 2.14.0, transformers 5.22.2, timm 1.0.31, pyiqa 0.1.6.2 `--no-deps`, four models downloaded into the MAIN checkout's `models/`)

Progress (state at the first context nudge of this phase):
- Done: `requirements-gpu.txt` pinned to the PM's install list (cu130) and `docs/dependencies-and-environments.md` updated. Read the installed `transformers` source (`SiglipVisionModel`, `SiglipForImageClassification`, `TimmWrapperForImageClassification`, `TimmWrapperConfig.from_dict` fills `id2label` from `label_names`) and ran `.tmp/T-008/probe_load.py` (CPU, offline, `local_files_only=True`, `trust_remote_code=False`): SigLIP vision pooled output (n, 1152), Freepik labels neutral/low/medium/high, logits (n, 4), watermark labels "No Watermark"/"Watermark", logits (n, 2), SSCD (n, 512) of unit norm at 288 and 320 input. Adapters written: `adapters/{_torch,siglip2,hf_classifier,sscd}.py`; `pyiqa_metric` waits for the PM. Registry values of the four models filled in `configs/curation.example.yaml` (revision, files, size, SHA-256, preprocessing from the files' own configs; SSCD preprocessing 320 squash with ImageNet mean/std is an ASSUMPTION, the README text was not re-read); dev profile: provisional `batch_size`/`vram_gb`, `retry_limit: 1`, `iqa` disabled, `vram_budget_gb: 7` (the GPU reports 8151 MiB, so 8 GiB could never be free). `settings.py` now validates only the registry entries a slot names; `devices.wait_for_free` refuses a budget larger than the device at once.
- **Finding for the PM (pyiqa):** the installed `pyiqa 0.1.6.2` (March 2023, the newest wheel the resolver found) contains NO `topiq` code at all (`grep -ri topiq` over the package: 0 hits; its registry lists musiq, maniqa, nima, clipiqa, hyperiqa and others, not topiq_nr). TOPIQ-NR needs a newer pyiqa release; proposal and options below.
- Done since: pyiqa proposal written (section below); opt-in markers `real_models` and `gpu_smoke` (`pyproject.toml`, `tests/gpu_pass/conftest.py`); `tests/gpu_pass/test_real_models.py` (CPU, real files; run by `.tmp/T-008/run_real_models.py` against the main checkout's `models/`: 3 PASS, no MISSING weights, log `.tmp/T-008/real_models.log`); `test_gpu_smoke.py` (not run); `test_adapters.py` (import safety, factory), `test_adapters_tiny.py` (real loaders on tiny random checkpoints and the whole pass through spawned CPU workers with the default adapters: 2 passed); notes N127 and N128; mypy override for torch, transformers, timm (also checked with them skipped, as CI).
- Done at the end of the phase: docs, suites, ruff/mypy/schema, mutation testing, audit rows (sections below). Left for the PM: the pyiqa answer (then `pyiqa_metric`, `models.topiq-nr`, `iqa` enabled) and the GPU smoke authorisation. (The stub files and the two stray `events-*.log` files were removed by the PM.)

### `iqa` (TOPIQ-NR) proposal: waits for the PM's answer

**Facts read from the installed `pyiqa 0.1.6.2` (`.venv/Lib/site-packages/pyiqa`, source-verified):**
1. **It contains no TOPIQ.** No file, class or registry key named `topiq` or `cfanet`; `default_model_configs.py` lists `musiq`, `maniqa`, `nima`, `clipiqa`, `hyperiqa`, `dbcnn`, `tres` and others. 0.1.6.2 is dated 2023-03-30 (`version.py`); the dry run's resolver picked it, so it is the newest release that has a wheel for this environment (my inference; the report shows only the chosen file). TOPIQ-NR (N023, SRCC 0.93 on KonIQ) needs a newer release.
2. **`import pyiqa` imports the whole toolbox**: `pyiqa/__init__.py` star-imports `archs, data, losses, metrics, models, test, train, utils, matlab_utils, api_helpers`. In 0.1.6.2 that reaches `cv2` (`utils/img_util.py`, `utils/lmdb_util.py`, `losses/iqa_losses.py`), `lmdb`, `scipy`, `einops`, `yaml` (`utils/options.py`), `requests` (`utils/download_util.py`), and `tensorboard` lazily (`utils/logger.py`). There is no narrower entry point: `create_metric` is in `api_helpers`, imported through the same `__init__`. `cv2` would come from `opencv-python-headless` (a different distribution but the same module), so only the GUI build must stay out. `pandas`, `imgaug`, `scikit-image`, `yapf`, `addict` are declared but no top-level import of them was found in 0.1.6.2 (not proof for a newer release).
3. **Weights are downloaded by the library** (`utils/download_util.load_file_from_url` into the torch hub directory, which our worker pins under `.cache/gpu_pass/torch`), but the architectures accept a local file: MUSIQ takes `pretrained_model_path` (`archs/musiq_arch.py:294-344`, `arch_util.load_pretrained_network`). Weight URLs for MUSIQ are in `musiq_arch.py:20-28` (`https://github.com/chaofengc/IQA-PyTorch/releases/download/v0.1-weights/musiq_koniq_ckpt-e95806b9.pth`, plus ava, spaq, paq2piq). The TOPIQ file name and URL cannot be read here (not in this release); from memory only, it is a `cfanet_nr_koniq_res50-*.pth` on the same release page (**unverified**).
4. Licences in the wheel: `LICENSE` and `LICENSE_NTU-S-Lab` (S-Lab terms) beside the Apache classifier; N023 records PolyForm Noncommercial for the weights: research use only. Vendoring pyiqa code into this repository (option b) is therefore the PM's licence call, not mine.

**Options (ONE to be chosen; my recommendation first):**
- **(a) newer pyiqa, `--no-deps`, an explicit pinned list.** Recommended **if** the newest release's source shows a small import closure. I cannot give the exact package list today because I cannot read a TOPIQ-bearing release. **One command that gives me what I need, download only, nothing installed** (the sdist or wheel is data, extracted into its own directory, I read it with `-I` scripts):
  `D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -m pip download pyiqa --no-deps --no-build-isolation --cache-dir .cache\pip -d .tmp\T-008\pyiqa-dl` (if pip refuses an sdist without a build step, add `--only-binary=:all:` and tell me which versions exist: `pip index versions pyiqa`), then unpack the archive into `.tmp\T-008\pyiqa-src\` and tell me the version. With that I deliver: the exact import closure of `pyiqa` at that version (each package pinned from your `pip` report, never `opencv-python`), the TOPIQ-NR weight file name and URL read from its registry, and the `pyiqa_metric` adapter.
- **(b) load TOPIQ-NR without pyiqa** (arch file plus `timm` ResNet-50, no toolbox imports): smaller dependency set (nothing beyond torch and timm, already installed) and no `cv2` import path, but it copies S-Lab-licensed architecture code into the repository and must reproduce pyiqa's preprocessing and score mapping exactly; smaller only if the licence allows it and the arch file is self-contained (unverified). Needs the same download to read the source.
- **(c) MUSIQ now (narrow option, dropped unless you want it):** `musiq` exists in the installed 0.1.6.2 and N023 lists it as the lower-scoring alternative (0.87 versus 0.93 SRCC on KonIQ). It would need `pyiqa==0.1.6.2 --no-deps` plus `lmdb`, `scipy`, `einops`, `pyyaml`, `requests` (the closure above; `numpy`, `Pillow`, `tqdm`? not re-checked) and the weight `musiq_koniq_ckpt-e95806b9.pth`. It changes the recorded S2 choice from TOPIQ-NR to MUSIQ, so it is your call.

Until you answer, `gpu_pass.heads.iqa.enabled: false` in the dev profile and `models.topiq-nr` keeps its `pin_required` values; the `pyiqa_metric` kind raises "not implemented yet" if a profile enables it.

### TOPIQ-NR on pyiqa 0.1.16 (PM decision: option (a); the section above is superseded where it speaks of 0.1.6.2)

Evidence: [N132](../../docs/note/N132-pyiqa-0-1-16-topiq-nr-path.md) (installed source, `.tmp/T-008/trace_imports.py`, `.tmp/T-008/probe_pyiqa.py`). **Nothing was installed or downloaded by me.**

| Question | Answer (class) |
|---|---|
| Is TOPIQ-NR in 0.1.16? | Yes: `topiq_nr` = `CFANet(resnet50, cfanet_nr_koniq_res50, use_ref=False)`, score `~0..1` (source-verified) |
| Exact packages still to install | **One: `facexlib`**, imported unconditionally at `pyiqa/archs/topiq_arch.py:31` (used only by the face models); the probe shows `import pyiqa` OK and `import pyiqa.archs.topiq_arch` failing with `No module named 'facexlib'` (experiment). Everything else on the path is already in the `.venv`: `torch 2.14.0+cu130`, `torchvision 0.29.0+cu130`, `timm 1.0.31`, `huggingface_hub 2.4.0`, `numpy 2.4.6`, `pillow 13.0.0`, `requests 2.34.2`, `tqdm 4.70.1`, `PyYAML 6.0.3`, `opencv-python-headless 5.0.0.93` |
| Its version and its own requirements | **Not readable offline** (not installed; from memory it needs a few image and tracking packages, **unverified**). PM: `.venv\Scripts\python.exe -m pip install --dry-run --only-binary=:all: --no-deps --cache-dir .cache\pip --report .tmp\T-008\facexlib-report.json facexlib` shows the wheel; to read its requirements download it: `... -m pip download facexlib --no-deps --only-binary=:all: --cache-dir .cache\pip -d .tmp\T-008\facexlib-dl`, and send me the file name (its `METADATA` lists `Requires-Dist`). I then give the exact wheel list; if `facexlib` has no wheel, or pulls packages that need a build or a GUI OpenCV, the fallback is below |
| Can the import path avoid the heavy optional packages? | **Yes.** Not imported by `pyiqa` (static closure and probe, nothing loaded): `accelerate`, `bitsandbytes`, `datasets`, `openai-clip`, `tensorboard`, `pre-commit`, `ruff`, `pytest`, `pandas`, `scikit-image`, `scipy`, `sentencepiece`, `addict`, `future`, `yapf`, `einops`; `transformers` is not imported by it either (it is installed for the other models). So `pyiqa 0.1.16 --no-deps` + `facexlib` (+ what facexlib's wheel declares) is the whole set. Do not install the declared `Requires-Dist` list |
| Narrowest entry point | Not `create_metric`: for `CFANet` it imports every `*_arch.py` of the package (exceptions swallowed) and **builds the backbone with `timm.create_model('resnet50', pretrained=True)`, a second hidden download** (`topiq_arch.py:304-306`). The adapter will import `pyiqa.archs.topiq_arch.CFANet` and build it with `backbone_pretrain=False, pretrained=False, use_ref=False`, then load the checkpoint itself (`torch.load(..., weights_only=True)`, key `params`, `strict=True`) after the SHA-256 check; its input is RGB in `[0, 1]` and the model normalises inside (source-verified); native resolution handling is read when I write the adapter |
| Weight file and URL | `cfanet_nr_koniq_res50-9a73138b.pth` from `https://huggingface.co/chaofengc/IQA-PyTorch-Weights/resolve/main/cfanet_nr_koniq_res50-9a73138b.pth` (`topiq_arch.py:40` and `arch_util.get_url_from_name`, with the installed hub's URL template; `main` is not a pin). **PM records** the commit SHA of that repository, the file's size and SHA-256, and downloads it into `models/topiq-nr/` (or lets decision 122's auto-download fetch it once the registry has the record) |
| Licence | the package: PolyForm Noncommercial 1.0.0 plus `LICENSE-S-Lab` (wheel metadata and files, source-verified). The weights' own licence is on the model card: **not read** (N023 says non-commercial); your decision whether research use is acceptable (R-009 unaffected) |
| Risk | the checkpoint is a torch pickle; pyiqa itself loads it with `weights_only=False` (code can run). We load it only after the SHA-256 matches the record, with `weights_only=True`; if that refuses the file (non-tensor content), I stop and ask |

**Fallback if `facexlib` cannot be installed as wheels:** (a2) an import shim that puts a minimal `facexlib.utils.face_restoration_helper` module into `sys.modules` before `topiq_arch` is imported (the name is used only for `gfiqa` models, never run here): no extra package, but it is a deliberate fake module tied to this pyiqa release, so I would propose it only with your approval and a real-weights test; (b) a pyiqa-free copy of the CFANet architecture (S-Lab licence question, as before). Until your answer, `iqa` stays off and `pyiqa_metric` stays "not implemented yet".

### Model location (decision 122, PM reading pending user review): plan and Configuration impact

Order: (1) `models.<id>.path` given: that folder is used as is; every file is verified (size, SHA-256) and any problem is refused with the full list, nothing is downloaded over it. (2) No path: the default folder `paths.models_dir/<model id>`; all files present and verified: use them. (3) Files missing there: downloaded (if `model_store.download.enabled`) from the pinned source only, each file verified before it gets its final name; a file that is present but wrong is **never overwritten** (refused with the list; the operator deletes it). (4) Downloads off: the refusal lists the missing files with their records (path, size, SHA-256, source) to upload. `files[].path` is now relative to the model folder (it was relative to `paths.models_dir` with the model id as first segment); the registry values and tests change accordingly. A given path is checked for containment in the project like `paths.models_dir` (AGENTS.md section 6): **PM question, my conservative choice**: an outside path is refused; say if a model store outside the project is wanted.

Download protocol (standard library only, no `huggingface_hub` call, no new package): URL `{hub_endpoint}/{repository}/resolve/{revision}/{file}` for `source: huggingface` (template read in the installed `huggingface_hub`, N133), the pinned URL for `source: url` (SSCD; token never sent). The token (first non-empty line of `model_store.download.token_key_file`, read only by project code at download time, never logged) goes only to the hub host and is dropped on a redirect to another host (the hub's CDN), as `huggingface_hub` does. Bytes: the cap is checked before the first byte (sum of the sizes of the missing files, over all models) and while reading (a file never accepted above its recorded size). Safety with several processes or machines (decision 92): a temporary name per owner (`<file>.part-<token>`), a verified file is installed with one atomic rename, an existing verified file is never downloaded again, an `O_EXCL` `<file>.claim` only avoids duplicate work (a stale claim, not refreshed for `claim.stale_s`, is taken over; two owners at worst download twice, never corrupt), a dead owner's partial file is adopted by rename and resumed with an HTTP `Range` request, and a waiter polls every `claim.poll_s` until the file verifies or `claim.wait_timeout_s` passes. Library caches (`HF_HOME`, `HF_HUB_CACHE`, `TORCH_HOME`, ...) live under `paths.cache_dir`.

New profile keys (each with example values, an override test and a refusal test; `reads.py` rows for S2 and S3): `paths.cache_dir`; `models.<id>.source` (`huggingface` | `url`); `models.<id>.path` (null | project folder); `model_store.download.{enabled, max_total_gb, hub_endpoint, token_key_file, block_kb, timeouts.{connect_s, read_s}, retries.{max, backoff_s}, claim.{stale_s, poll_s, wait_timeout_s}}`. Literals: the URL template and the `.part-`, `.claim` suffixes are protocol-bound; the `Authorization: Bearer` header is protocol-bound; no value above is hard-coded. Tests: a loopback HTTP server (thread) is the fake hub: ranges, redirects to a second loopback host, injected errors; never the real network.

**Status of the decision-122 step (2026-11-11): implemented and tested on the CPU; not run against the real hub.** Done: stray files gone and the mypy file list is a glob; notes renumbered N131/N132 and the hub protocol written as N133 (every link fixed; the old `N127-...md` and `N128-...md` files are one-line "SUPERSEDED, DELETE" stubs that the PM removes); pyiqa 0.1.16 trace (above); profile model: `paths.cache_dir`, `models.<id>.{source,path}`, `model_store.download.*` (`profile/{model,enums,reads}.py`, both example profiles, folder-relative `files[].path`, schema export rewritten and `--check` clean); `gpu_pass/{settings,artifacts,fetch,modelstore,environment,worker,run}.py`; `tests/gpu_pass/{fake_hub,test_download}.py` (loopback double of the hub and its CDN: 34 tests incl. two spawned processes and two end-to-end pass tests), extended settings/profile/files tests. `ensure_models` runs once in the parent after the "nothing pending" return and before any GPU read or worker. **Lapse to report:** I rewrote 10 registry path prefixes in `configs/curation.example.yaml` with a scratch script (`.tmp/T-008/edit_yaml.py`) instead of the Edit tool, which breaks the "tracked files only through Edit/Write" rule; the result equals an edit, I did not repeat it, and the diff is reviewable. **PM questions (decision 78, conservative choice taken):** a given `path` outside the project root is refused (say if a model store outside the project is wanted); a present wrong-size file is never overwritten; `max_total_gb` is GiB. The full reading is in `docs/implementation-notes.md` ("T-008 model location and download").

### GPU smoke: written, NOT run (waits for your authorisation and the models-directory answer)

**How the smoke finds the models.** The pass looks for `<project>/models/<id>/<file>` (default folders, decision 122; containment checked after links, AGENTS.md section 6), so a worktree cannot use the main checkout's `models/`. **Run it from the main checkout after the merge**, where `models/` already holds the four models (the CPU rehearsal below read exactly those files with the folder-relative registry). The smoke sets `model_store.download.enabled` to false itself: it never downloads and a missing file is a skip. Nothing is copied or linked.

**Steps (PM, from `D:\Project_github\image-curation-pipeline` after the merge, dev GPU idle, no other session on it; gpu-live-run skill):**
1. Before: `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `nvidia-smi --query-compute-apps=pid,used_memory --format=csv`; write both down (the dev machine reported `0, 0 MiB, 8151 MiB` when idle).
2. Run (the test is skipped unless selected with `-m gpu_smoke`; the base temp is outside `.tmp/gpu-smoke`, which the test recreates):
```
D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -B -m pytest tests/gpu_pass/test_gpu_smoke.py -m gpu_smoke -q -s -rs --basetemp=.tmp/gpu-smoke-bt -p no:cacheprovider
```
3. After: the same two `nvidia-smi` commands; then delete `.tmp/gpu-smoke` and `.tmp/gpu-smoke-bt` (keep `report.json` if it is to be cited).

**Expected output.** The pytest `-s` output is one JSON object (the same object is saved as `.tmp/gpu-smoke/report.json`) followed by `1 passed`, with these keys: `images: 12`, `shards: 3` (decode shard size 4), `seconds_wall (a smoke, not a measurement)`, `baseline_mb` and `after_mb` (`{"0": [used, 8151.0]}`; `after` used within `runtime.vram_check.tolerance_mb` of `baseline` used), `compute_apps_before` and `compute_apps_after` (no worker pid in the second), `sscd_descriptor_norm_min_max` (both within 0.005 of 1), `sscd_self_similarity_two_resizes` and `sscd_max_similarity_to_unrelated` (the first larger than the second; no number is a threshold, R-004), `peak_reserved_mb_per_shard` (each at most `7 * 1024`), `worker_pids`, `statuses`. A skip (`-rs` prints the reason) means a model file is missing or no GPU/torch: that is not a pass. **Asserted:** 12 synthetic structured images (10 distinct plus one picture at two sizes) through the real dev profile (`vram_budget_gb: 7`, `iqa` off): every index row `ok`, embedding width 1152, descriptor width 512, `nsfw_level` and `watermark_p` in `[0, 3]`, VRAM back at the baseline, every worker dead, no worker pid among the compute apps, the SSCD checks above. **It claims no speed.** If it fails, the failure text is the evidence; I do not retry it.

**`assumption` listed for the smoke (item 6): the SSCD preprocessing (320 square squash, ImageNet mean and std) is not read from the model's README** ([N131](../../docs/note/N131-s2-model-loaders-installed-source.md)); the norm and the two-resizes check are what the smoke can say about it, and a failure of the relative check means the preprocessing or the half-precision path is wrong, not that the model is. **CPU rehearsal of that check (experiment, fp32, not the GPU smoke; `.tmp/T-008/sscd_rehearsal.py` on the main checkout's real SSCD file, the smoke's own images, thumbnails resized to 256 px):** raw descriptor norms 0.99999994 to 1.0000001; cosine of the two resizes 0.9115; largest cosine to any of the 10 unrelated pictures 0.6132 (smallest 0.4244). The GPU run in fp16 will differ in the later digits; this only shows that the check is well-posed.

**Known risks of the first GPU run** (assumptions until it runs): the `CUDA_VISIBLE_DEVICES` plus `CUDA_DEVICE_ORDER` pinning; fp16 numerics of the EVA02 timm model (its checkpoint is bf16) and of the TorchScript SSCD model in half precision (`models.<id>.precision` can be set to `fp32` or `bf16` without a code change); `peak_vram_mb` reports `torch.cuda.max_memory_reserved` (allocator only, not the CUDA context, so the `nvidia-smi` baseline comparison is the real check); the provisional `batch_size` 16 and `vram_gb` values of the dev profile; `shard_timeout_s` 900 includes the SHA-256 of the 4.5 GB SigLIP file and the model load of the worker's first shard.

### READY FOR INSTALL (first report; superseded: the PM ran the dry run and the install, see "Install-answer phase" above)

**READY FOR INSTALL: requirements-gpu.txt is a draft; run the dry-run first and send me its output.** Run it from the worktree root with the project `.venv` (pip's cache stays under the project; nothing is installed by `--dry-run`, but pip may download the wheels it needs to read their metadata, torch alone is a few GB, into `.cache/pip`):

```
cd D:\Project_github\image-curation-pipeline\.tmp\worktrees\gpu-dev
D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -m pip install --dry-run --only-binary=:all: --cache-dir .cache\pip --report .tmp\T-008\dry-run-report.json -r requirements-gpu.txt
```

What I need back: pip's console output (it lists "Would install ..." with the resolved versions) and `.tmp\T-008\dry-run-report.json` (or just its list of `name==version`). Why a draft: I had no network (your rule), so only `torch==2.14.0+cu128` and `torchvision==0.29.0+cu128` carry a source (N016); `transformers`, `safetensors`, `timm` and `pyiqa` are unpinned on purpose (a guessed pin would be invented), and the `+cu128` tag is my assumption (any CUDA 12.8 or newer build runs on the RTX 5070; if the index has no `2.14.0+cu128`, pip says so and lists what exists, then tell me which tag to use). **Read the report for `opencv-python`** (the GUI build): pyiqa declares it, it provides the same `cv2` module as the project's `opencv-python-headless`, and the two must not be installed together; if it appears, do not install, tell me, and I propose `--no-deps` for pyiqa with an explicit list read from its metadata. After your answer I replace the bare lines with `==<version>`, remove the DRAFT block and send the real install command (same file, no `--dry-run`).

### Download list (never downloaded by me; destinations are under `models/`, files verified by size and SHA-256 before every load)

Record for each file: repository and **revision** (the commit SHA shown by the source), file name, `size_bytes`, `sha256` (PowerShell: `(Get-Item f).Length` and `(Get-FileHash -Algorithm SHA256 f).Hash.ToLower()`), and send the table; I enter it into the `models` registry (`repository`, `revision`, `files[]`). File names below are **expected [A]**, not read from the sources. Total about 5.6 GB (Step 0 estimate, derived from parameter counts).

| Registry id | Source | Expected files | Destination |
|---|---|---|---|
| `siglip2-so400m` | Hugging Face `google/siglip2-so400m-patch14-384` (your variant choice, N008; the fixed-resolution checkpoint, not NaFlex) | `model.safetensors`, `config.json`, `preprocessor_config.json` (the tokenizer files can wait for T-009) | `models/siglip2-so400m/` |
| `sscd-disc-mixup` | the authors' TorchScript file `sscd_disc_mixup.torchscript.pt` from the SSCD repository's model table (facebookresearch/sscd-copy-detection; N002); not on Hugging Face, so the revision is the file's SHA-256 | `sscd_disc_mixup.torchscript.pt` | `models/sscd-disc-mixup/` |
| `freepik-nsfw` | Hugging Face `Freepik/nsfw_image_detector` (N034) | `model.safetensors` (or the weight file the repository ships), `config.json`, `preprocessor_config.json`; **tell me if the card says `trust_remote_code`: I refuse such a model** | `models/freepik-nsfw/` |
| `watermark-siglip2` | Hugging Face `prithivMLmods/Watermark-Detection-SigLIP2` (N037) | `model.safetensors`, `config.json`, `preprocessor_config.json` | `models/watermark-siglip2/` |
| `topiq-nr` | the weight file that `pyiqa` loads for `topiq_nr` (N023) | **deferred**: the name and URL are in the installed pyiqa's model registry; I read them after your install and send you the exact URL | `models/topiq-nr/` |

### Checks (CPU phase; Windows, Python 3.12.10 `.venv`, each suite once on the final bytes, through `tools/agent-workflow/test_slot.py`)

**Final run of the decision-122 step (2026-11-11; last code edit `gpu_pass/{environment,run}.py` (run-time containment of `paths.cache_dir`) and `test_models_files.py`, then each suite once, in separate calls, and ruff, mypy, schema and eol again; nothing but this file changed afterwards).**

| Command (`<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest <dir> -q --basetemp=.tmp/T-008/bt/<x> -p no:cacheprovider`) | Result |
|---|---|
| `tests/gpu_pass` | 347 passed, 5 skipped (4 opt-in `real_models`/`gpu_smoke`, 1 symlink test: this account cannot create links), 73.7 s |
| `tests/stages` | 287 passed, 1 skipped, 43.4 s |
| `tests/profile` | 1052 passed, 2 skipped, 196.1 s (an earlier run of the same tree failed only `test_generated_schema_files_have_no_drift...` and `test_every_block_has_an_override_and_a_refusal_row`: the schema was rewritten and the new `model_store` block got its override and refusal rows) |
| `ruff check src tests`; `ruff format --check src tests` | All checks passed; 166 files already formatted |
| `python -m mypy` (bare, config `files`) | Success: no issues found in 153 source files; same with torch, transformers, timm and pyiqa skipped (`.tmp/T-008/nogpu.toml`, as CI) |
| `python -m curation.profile.export --dir contracts/schemas --check`; `eol_check.py` | exit 0; "eol_check: clean" |
| opt-in `real_models` on the real files, CPU, after the registry became folder-relative (`.tmp/T-008/run_real_models.py` against the main checkout's `models/`; log `.tmp/T-008/real_models.log`) | 3 PASS: shapes (1152, 4, 2, 512), labels, remote-code refusal |
| CPU rehearsal of the smoke's SSCD check (`.tmp/T-008/sscd_rehearsal.py`) | norms 1.0, two resizes 0.9115, best unrelated 0.6132 (see the smoke section) |
| `-m gpu_smoke` in the worktree (no model files here) | 1 skipped with the missing-file list: the collection, the image helper and the skip path work; **no GPU job ran** |

**Defects found by the final run and fixed:** (1) a test double (`doubles.log_event`) let two worker threads append to one file without a lock: on Windows an interleaved line made `test_cpu_compute_runs_workers_on_cpu_with_no_gpu_read` fail 1 time in 12 (`IndexError`); with the lock 30 of 30 runs passed. (2) `tests/gpu_pass/test_settings.py` and `test_pass.py` clashed by module name with `tests/stages` for mypy: renamed to `test_gpu_settings.py` / `test_gpu_pass.py`; the PM removed the old stubs and `pyproject.toml` is back to the glob. (3) no test covered the "model did not arrive on the requested device" refusal: added.

**Targeted mutation testing** (scratch copy `.tmp/T-008/mut`, script `.tmp/T-008/mutate.py`, the worktree sources untouched): M1 `devices.wait_for_free` small-device refusal removed: killed (the test then waits for the whole timeout, so the kill is a hang killed at 150 s, not a clean assertion); M2 `model_directory` multi-directory check removed: killed; M3 `to_device` device check removed: killed (after the test added above); M4 lazy registry parse removed: **survived**, a test was added (`test_a_registry_entry_no_slot_names_is_not_validated`), then killed; M5 reader stage-hash check removed: killed; M6 opt-in skip removed: killed; M7 (`SLOT_ORDER.index` replaced by 0): survived, an equivalent mutant (the slots are built in slot order already). Not mutated: the adapters' numeric paths (a mutant there needs a GPU or a real model to judge).

**Targeted mutation testing, decision-122 code** (scratch copy, `.tmp/T-008/mutate2.py`, log `.tmp/T-008/mutation2.log` and `m3.log`; the tests that should kill each run in `test_download.py`): D1 cap check removed: killed (`test_the_cap_refuses_before_the_first_byte`); D2 token sent to every origin of a redirect chain: killed; D3 a present wrong file no longer refused inside `fetch_file`: **survived**, because `ensure_models` refuses it first; a direct `fetch_file` test was added, then killed; D4 given path fetched instead of refused: killed; D5 stale claim never taken over: killed; D6 pre-validation of every source removed: killed (this is the one that found the real defect: four requests reached the hub before the refusal); D7 `Range` never sent: killed; D8 https-to-http redirect accepted: **survived**, no test could reach it with plain-http loopback servers; a test with labelled connection doubles was added, then killed; D9 downloading-off ignored: killed. D10 an outside `paths.cache_dir` accepted by `check_cache_dir`: killed; D11 the parent's early cache check removed: killed. 11 mutants, 2 survived and were turned into tests.

`not_run`: the Linux and Python 3.11 runs (CI covers them; the tests contain no 3.12-only call and no OS-specific path; the download tests use loopback sockets, `os.utime`, `os.replace` and `O_EXCL`, all available there), any CUDA context, the dev-GPU smoke (`-m gpu_smoke`, waits for the PM), `pyiqa_metric` and `iqa` (wait for the PM), **a download from the real Hugging Face hub or the real SSCD URL (no network in this task; the client was exercised only against the loopback double, N133)**, a download with a real token (the token tests use an owned dummy).

Tests by area (Linux and Python 3.11 reasoning is written in each module's docstring): `test_gpu_settings.py` (147: overrides, refusals, missing keys, sentinels, slot bindings, stage-hash sensitivity, grouping, Hypothesis validator property), `test_devices.py` (parser with Hypothesis, probe, wait, baseline), `test_models_files.py` (containment, size, hash, cache pinning, host load and unload), `test_data.py` (preprocessing, tables, fp16 round trip, prefetcher), `test_shard_units.py` (model-answer contract, unreadable member, stale decode attempt, peak above budget), `test_gpu_pass.py` (end to end values, resume, retry, stale reader, `runtime.resume: false`, devices, VRAM defect, cpu compute), `test_spawn.py` (real spawned processes: normal end with exit code 0, child environment, two workers, crash and resume, hang killed after `shard_timeout_s`, worker that ignores stop, failed second start, pickling).

### Configuration audit (CPU phase; the registry values of the five models stay sentinels until your download record)

Validation: `src/curation/gpu_pass/settings.py` (run-time) and `src/curation/profile/model.py`, `rules.py` (profile). Example: `configs/curation.example.yaml` and `configs/curation.dev.example.yaml`. Override test: `tests/gpu_pass/test_gpu_settings.py::OVERRIDES` (value reaches the settings) and, for the profile, `tests/profile/test_validation.py`. Refusal test: `::REFUSALS`, `::MISSING` (absent key refused, no default), `::SENTINEL_KEYS` (a sentinel is refused at run). Reads: `profile/reads.py` (`models.**` to S2 and S3, `gpu_pass.**` to S2, `runtime.*` as listed).

| Key | Used by | Override test (non-default value) | Refusal test | Literal class |
|---|---|---|---|---|
| `paths.models_dir` | `artifacts.resolve_files` (containment after links) | `models/alt` | None, empty, outside the project (`test_models_files`) | configurable |
| `runtime.gpus` | `devices.resolve_devices` | `[0, 1]`, `auto` | empty, duplicate, negative, other string, missing device | configurable |
| `runtime.vram_budget_gb` | `host.pack_groups`, wait, peak check | 24 | 0, string, below a model's `vram_gb` | configurable |
| `runtime.retry_limit` | `run._drive` | 3 | negative, non-integer | configurable |
| `runtime.vram_check.{before,after_must_match_baseline}` | `run_gpu_pass` | existing profile tests; `after` needs `before` | non-bool, missing | configurable |
| `runtime.vram_check.{tolerance_mb,wait_timeout_s,poll_s,query_timeout_s}` | `devices.*` | 32, 1, 2, 9 | negative or 0, missing, sentinel | configurable (resource bound) |
| `runtime.resume` | storage layer (`resume_check`); the reader ignores it on purpose | `test_resume_false_redoes_every_shard_and_the_tables_stay_readable` | existing storage tests | configurable |
| `gpu_pass.compute`, `.cpu_processes` | `run_gpu_pass` | `cpu`, 3 | `tpu`, 0 | configurable |
| `gpu_pass.decode_threads`, `.prefetch_batches` | `shard.Prefetcher` | 8, 5 | 0 | configurable (resource bound) |
| `gpu_pass.shard_timeout_s`, `.worker_stop_s` | `run._drive`, `run._teardown` | 7, 3 (spawn tests use 4 and 1) | 0, negative, missing, sentinel | configurable (resource bound) |
| `gpu_pass.heads.{iqa,nsfw_level,watermark_p}.{enabled,model}` | slot binding | disabled heads drop their slot; other model | non-bool, unknown id, wrong adapter | configurable |
| `gpu_pass.heads.watermark_p.positive_label` | `shard._score_row`, `_check_output` | `wm` | empty, missing, sentinel, not in the model's labels (`test_shard_units`) | artifact-bound (from the checkpoint's own label map) |
| `embedding.main_model.chosen`, `embedding.copy_descriptor.model` | slot binding | another registry id | unknown id, wrong adapter, missing, sentinel | configurable |
| `models.<id>.adapter` | `adapters.default_adapter_factory` | `pyiqa_metric` | unknown kind | protocol-bound (code branches on it) |
| `models.<id>.{repository,revision,files[]}` | identity, verification, stage hash | `revision` changes the hash and redoes shards | empty, missing, sentinel, size 0, bad sha256, path outside `models_dir`, flipped byte, wrong size, missing file | artifact-bound |
| `models.<id>.{precision,batch_size,vram_gb}` | adapters, chunking, grouping | `bf16`, 16, 2.5 | `int4`, 0, sentinel | configurable (batch size and VRAM are not in the stage hash; precision is) |
| `models.<id>.input.{resize,size,resample,mean,std}` | `preprocess.prepare` | `pad`, 20, `mean: None` | bad mode, size 0 or null, bad filter, wrong channel count, non-numbers, size given with `resize: none` | artifact-bound (from the model's own processor config) |
| `models.<id>.metric` | `shard._score_row` (`extra`) | `other_metric` | missing for pyiqa, refused on other kinds | artifact-bound |
| `models.<id>.output_dim` | `shard._check_output`, tables | 32 | 0, missing for embedding kinds, sentinel | artifact-bound (checked against every model answer) |

**Install-answer phase rows** (values now filled; the module `test_settings.py` was renamed `test_gpu_settings.py` because mypy refuses the duplicate module name of `tests/stages/test_settings.py`, the old file is a docstring-only stub to delete):

| Key / value | Where set | Override test | Refusal test | Class |
|---|---|---|---|---|
| `models.{siglip2-so400m,sscd-disc-mixup,freepik-nsfw,watermark-siglip2}.{repository,revision,files[],output_dim}` in `curation.example.yaml` | PM's download record (`models/README.md`), SHA-256 and size read from the files | `test_gpu_settings::OVERRIDES` (revision, files, output_dim); `test_real_models` loads the real files and checks the widths | `REFUSALS`, `SENTINEL_KEYS`, wrong hash or size in `test_models_files` | artifact-bound |
| `models.<id>.input.*` of those four | the files' own `preprocessor_config.json`; **SSCD: ASSUMPTION** (320 squash, ImageNet mean and std, README text not re-read) | `OVERRIDES` (`pad`, 20, mean, std) | `REFUSALS` | artifact-bound (SSCD row: unverified) |
| `models.<id>.{batch_size,vram_gb}` in `curation.dev.example.yaml` (16; 2.0, 0.5, 1.0, 0.5) | PROVISIONAL dev values (not measured; the base example keeps `fit_from_bench`, R-004) | `OVERRIDES` (16, 2.5) | `REFUSALS` (0, sentinel, `vram_gb` above the budget) | configurable |
| `runtime.vram_budget_gb: 7`, `runtime.retry_limit: 1` (dev profile) | dev machine reports 8151 MiB; 7 GiB fits, 8 GiB can never be free | `OVERRIDES` (24, 3) | `REFUSALS` (0, string); `devices::test_a_budget_larger_than_the_whole_device_is_refused_at_once_not_waited_for` | configurable |
| `gpu_pass.heads.iqa.enabled: false` (dev profile) | `topiq-nr` waits for the PM (no TOPIQ in pyiqa 0.1.6.2) | `OVERRIDES` (disabled drops the slot) | `REFUSALS` (non-bool, wrong adapter) | configurable |
| `gpu_pass.heads.watermark_p.positive_label: Watermark` | the checkpoint's `id2label` ("No Watermark"/"Watermark") | `OVERRIDES` (`wm`) | `REFUSALS` (empty), label absent from the checkpoint (`test_shard_units`) | artifact-bound |
| device refusal in `adapters/_torch.to_device` (model not on the requested device) | no config value; guards "no silent CPU run" | `test_adapters_tiny::test_a_model_that_did_not_arrive_on_the_requested_device_is_refused` | same | safety-bound |

**Decision-122 rows** (validation: `profile/model.py` and `gpu_pass/settings.py`; example values in `configs/curation.example.yaml` (sentinels `deploy_required`, `design_required`, `null`) and `configs/curation.dev.example.yaml` (the values in the table). Override test = a non-default value reaches the settings (`test_gpu_settings.py::OVERRIDES`) and is accepted by the profile (`tests/profile/test_validation.py::OVERRIDES`); refusal test = `test_gpu_settings.py::REFUSALS`/`MISSING`/`SENTINEL_KEYS` and `tests/profile/test_validation.py::REFUSALS`. "Behaviour" names the test that shows the value changes what the code does):

| Key | Example (dev) | Used by | Behaviour test | Class |
|---|---|---|---|---|
| `paths.cache_dir` | `.cache` | `environment.pin_caches`, `check_cache_dir`, worker, parent | `test_models_files::test_another_cache_directory_...` (moves every library cache; an outside folder is refused, also at the start of a pass) | configurable |
| `models.<id>.source` | `huggingface`; `url` for SSCD | `fetch.source_url` | `test_download::test_the_hub_url_is_the_template_...`, `test_the_token_is_never_sent_to_a_pinned_file_url`; `test_gpu_settings::test_a_url_source_is_one_pinned_file_whose_digest_is_its_revision` | configurable (picks the protocol) |
| `models.<id>.path` | `null` | `artifacts.model_folder`, `modelstore.ensure_models` | `test_download::test_a_given_folder_is_used_as_is_and_never_downloaded_into`; not in the stage hash (`test_gpu_settings` hash list) | configurable |
| `model_store.download.enabled` | `true` | `modelstore.ensure_models` | `test_downloading_off_refuses_with_the_records_to_upload_and_asks_nothing`; pass-level `test_with_downloading_off_the_pass_stops_before_any_worker_or_gpu_read` | configurable |
| `model_store.download.max_total_gb` | `40` (decision 87) | `modelstore` (before the first byte) | `test_the_cap_refuses_before_the_first_byte` (cap minus one byte refused, exactly the cap allowed) | configurable (resource bound) |
| `model_store.download.hub_endpoint` | `https://huggingface.co` | `fetch.source_url` | every download test points it at the loopback double | configurable |
| `model_store.download.token_key_file` | `null` | `fetch.read_token` (under `.secrets/` only; first non-empty line) | `test_the_token_reaches_the_hub_and_is_dropped_on_the_redirect_to_the_cdn`, `test_a_gated_model_without_a_token_...`, `test_a_key_file_...` (refusals); dummies only | configurable |
| `model_store.download.block_kb` | `1024` | `fetch._transfer` | `OVERRIDES` (reaches `block_bytes`); the tests use 4 KiB blocks | configurable (resource bound) |
| `model_store.download.parallel_files` | `4` | `modelstore` pool | `test_files_of_one_run_are_fetched_concurrently_up_to_the_profile_value` (1 gives one at a time, 5 gives several) | configurable |
| `model_store.download.timeouts.{connect_s,read_s}` | 15, 60 | `fetch._connect` | `OVERRIDES`; a stalled server is the real-network case, `not_run` | configurable (resource bound) |
| `model_store.download.retries.{max,backoff_s}` | 3, 2 | `fetch._download` | `test_transient_errors_are_retried_and_a_persistent_one_is_refused` | configurable |
| `model_store.download.claim.{stale_s,poll_s,wait_timeout_s}` | 120, 2, 3600 | `fetch.fetch_file`, `_adopt_dead_part` | stale claim taken over, live claim waited for, wait timeout refused, dead part adopted (`test_download`) | configurable |

Literals of the decision-122 path, classified: URL template `{endpoint}/{repo}/resolve/{revision}/{file}`, `Authorization: Bearer`, `Range: bytes=<n>-`, the `Content-Range` pattern, the redirect statuses and `MAX_REDIRECTS = 8`: protocol-bound (N133; a bound on redirect chains, HTTP client hygiene, not a deployment choice); `.part-` and `.claim` suffixes: protocol-bound (names of temporary files in the model folder); `HEARTBEAT_FRACTION = 4` (a claim owner refreshes its claim four times per `claim.stale_s`): safety-bound; `HASH_BLOCK` (1 MiB streaming-hash read): protocol-bound; `RETRY_STATUS` (429, 500, 502, 503, 504) and "network error": protocol-bound; the 40-hex revision and `owner/name` repository shape: artifact-bound (pin check); `SUBDIR = "gpu_pass"`: protocol-bound; `User-Agent: image-curation-pipeline`: protocol-bound and generic (no user, project path or e-mail is sent). `defect`: none known.

Literals kept in the changed path, classified: file names of the shard (`index.parquet` and the others) and `status` codes: protocol-bound; `halffloat`: protocol-bound (the contract); `CODE_VERSION = "gpu_pass.v1"`: protocol-bound; `PCI_BUS_ID` and the cache and offline variable names: protocol-bound (library conventions, unverified until the install); `QUEUE_POLL_S = 0.2` in `run.py` and `shard.py`: safety-bound (how often a waiting thread rechecks a stop flag; not a deployment value); `EPSILON_GB = 1e-9`: protocol-bound (float slack); `ADAPTER_LIBRARIES` (the libraries whose versions enter the hash): artifact-bound; test values in `tests/gpu_pass`: test-only. `defect`: none known. Hidden defaults: none (every `from_values` read refuses a missing key; `test_settings::MISSING`).

### Research evidence (CPU phase)

Classes: documented, source-verified, experiment, assumption (AGENTS.md section 3). Every row about an installed library is an **assumption** until the PM installs and I read the installed source; the adapters are not written until then.

| Item (brief's research list) | Evidence | Class | Used by |
|---|---|---|---|
| `fixed_size_list<halffloat>` writes to Parquet and reads back bit-exactly | `.tmp/T-008/f16.py`, pyarrow 26.0.1, Windows, Python 3.12.10; the CPU test `test_data.py::test_the_vector_table_stores_float16_and_survives_a_parquet_round_trip` repeats it on every CI run (Linux, 3.11) | experiment | `tables.vector_table` |
| `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits` prints `0, 0, 8151` on the dev machine; `--query-compute-apps=pid,used_memory` exits 0 with no rows when idle | run in this session, read-only; the real `NvidiaSmiProbe` returns `{0: VramReading(0, 0.0, 8151.0)}` | experiment | `devices.parse_nvidia_smi_csv`, VRAM baseline |
| Thumbnail members are read from the decode tar through a seekable handle and `curation.decode.thumbs.read_member` | read in `src/curation/decode/{thumbs,run}.py`, exercised end to end by `test_gpu_pass.py` against the real S0/S1 output | source-verified | `shard.read_thumbnails` |
| The storage layer gives one writer per shard, state last, `resume_check` and `sweep_orphans`; `resume_check` answers "not done" under `runtime.resume: false` | read in `src/curation/storage/shards.py`; the reader consequence is tested | source-verified | `shard.ShardProcessor.run`, `reader` |
| `spawn` start method on Windows and Linux, picklability of `WorkerArgs`, `StorageSettings` and the factory; exit codes of a hard crash (3), a terminate and a stop | `test_spawn.py` on Windows 3.12; Linux argued, run by CI | experiment (Windows), assumption (Linux) | `launch.ProcessLauncher` |
| torch: wheel for compute capability 12.0 (CUDA 12.8 or newer), index and version tag | N016 for 2.14.0 and 0.29.0 only; the index and the `+cu128` tag are assumed | documented (versions), assumption (index, tag) | `requirements-gpu.txt` |
| torch: `CUDA_VISIBLE_DEVICES` plus `CUDA_DEVICE_ORDER=PCI_BUS_ID` make a child see exactly one GPU, `torch.cuda.mem_get_info` and `max_memory_allocated` semantics, `empty_cache` | not read | assumption | `worker.process_entry`, adapters' `peak_vram_mb` |
| Loading and preprocessing call of SigLIP 2, the two Hugging Face classifiers (`local_files_only`, `trust_remote_code=False`, label map `id2label`, processor mean, std, size, resample), the SSCD TorchScript file (`torch.jit.load`, input size, normalisation, output 512-d), pyiqa `create_metric('topiq_nr')` with a local weight file, its input range and its cache directory | not read | assumption | the four adapters, `models.<id>.input` |
| Cache variables a library honours (`HF_HOME`, `HF_HUB_CACHE`, `TORCH_HOME`, `XDG_CACHE_HOME`, pyiqa's own directory) | not read | assumption | `environment.cache_environment` |
| Model licences and file lists (SigLIP 2, SSCD, Freepik, watermark, TOPIQ) | notes N002, N008, N023, N034, N037 are agent-read leads, not re-read | assumption | download list |
| (later phases) Loading and preprocessing of the four real models, label maps, SSCD output | read in the installed `transformers`/`timm`/`torch` and run on the CPU with the real files: [N131](../../docs/note/N131-s2-model-loaders-installed-source.md); the SSCD preprocessing stays an `assumption` there | source-verified, experiment; assumption (SSCD preprocessing) | the adapters, `models.<id>.input` |
| (later phases) `topiq_nr` on pyiqa 0.1.16: registry, import closure, hidden backbone download, weight name and URL, licence | [N132](../../docs/note/N132-pyiqa-0-1-16-topiq-nr-path.md) | source-verified, experiment | `pyiqa_metric` (not written) |
| (decision 122) Hub file URL template, redirect and token behaviour, `Range` resume, retries | the installed `huggingface_hub` 2.4.0 source: [N133](../../docs/note/N133-hub-file-download-protocol.md); the client itself ran only against a loopback double | source-verified; assumption (real hub behaviour unchanged) | `fetch.py` |

### Noticed, not done

- **T-008b `text_area_ratio` (S2c, split from T-008 by the PM).** Scope in one paragraph: add the score `text_area_ratio` (share of the image area covered by detected text, from a text detector, never from keyword lists or per-language rules, R-030) to the S2 scores table as one more slot of the generic registry: an adapter module for the chosen detector (PaddleOCR detection only, N039, which runs on the Paddle framework and has no known wheel for sm_120 [A], or an ONNX export on onnxruntime: the PM chooses, in a separate profile or container), a `models.<id>` entry with its verified files, the key `gpu_pass.heads.text_area_ratio` (`enabled`, `model`) with its read rule, override and refusal tests, the stage-hash and contract rows, and a CPU test with a labelled double plus a real-model test that skips without the runtime. No change to the executor, tables or reader; the open questions are the runtime and who supplies the files.
- **Orchestrator cleanup (a worker cannot delete files outside `.tmp/`):** delete `docs/note/N127-s2-model-loaders-installed-source.md` and `docs/note/N128-pyiqa-0-1-6-2-contents.md` (one-line "SUPERSEDED, DELETE" stubs; the notes are N131 and N132 now; T-012a owns N127 to N130). Nothing links to them any more.
- **Smoke basetemp:** the smoke recreates `.tmp/gpu-smoke`; its command therefore uses `--basetemp=.tmp/gpu-smoke-bt` (a basetemp inside the directory it deletes would break pytest's own cleanup).

## Fix round 1

Brief: the `[NEW TASK: T-008 fix round 1]` message (findings F1 to F8, two noticed items, the IQA head; decisions 124, 129, 130). Specification: `.tmp/T-008-review/review.md` and `.tmp/T-008/gemini-review.md` (main checkout). Rules: as `## Rules`; CPU only; no Git write.

### Step 0 (written 2026-11-11, before any edit; the PM already answered the design points, so work continues)

**Root cause per finding**

- F1: liveness is tied to data arrival (`beat()` runs after a full `read(block)`), a waiter judges death from an mtime that a slow live owner does not refresh, the part is adopted by age instead of by the claim taken over, and the file renamed into place is the stream that was hashed, not the bytes on disk. Fix: a heartbeat **thread** (period `stale_s / HEARTBEAT_FRACTION`) refreshes claim and part for the whole of `_download` (connect, reads, backoff, hashing); the final check hashes the part from disk, `os.replace`, then checks `dest` again; the part is adopted only when it is named by the claim just taken over; profile relation `claim.wait_timeout_s > claim.stale_s + claim.poll_s` (else a dead owner's claim could never be taken over before a waiter gives up). Why no `stale_s > connect_s + 2*read_s + backoff` relation: with a thread beat the gap between beats does not depend on any network wait (a relation that is not needed would refuse valid profiles); I state this in `docs/model-storage.md` and the audit.
- F2: same cause (adoption by part age). Fix: the token read from the seized claim names the dead part (`<file>.part-<token>`, token shape validated before use); after an install, parts older than `stale_s` are removed.
- F3: check-then-act on the claim. Fix: take-over and release both seize the claim by renaming it to a unique name and re-reading the renamed file (token for release, age for take-over); a seized claim that was not ours or not stale is put back with `os.link`; the heartbeat only touches a claim that still holds its own token.
- F4: nothing relates `token_key_file` to the endpoint scheme. Fix: refuse at validation (settings and profile rule) unless the endpoint is https or its host is loopback; `_open` also withholds the token from a non-https, non-loopback origin.
- F5: PM decision pending user review (below). F6: broken link, untrue guarantee: true after F1. F7: `stale_s` 300 in the test helper; every wall-clock dependent assertion swept. F8: per-process verification cache keyed by (path, SHA-256) with (size, mtime_ns, inode, device).
- Noticed: transformers load report silenced through its own `logging.set_verbosity_error()` (probed on the real SigLIP file); `ModelHost.use` unloads an adapter whose `load` raised.

**Class sweep plan** (grep over `src/curation/gpu_pass/**`, and `tests/gpu_pass/**` for class 3; every instance and its outcome is listed under "Class sweep result" at the end of this section): class 1 `st_mtime`, `getmtime`, `utime`, `stale`; class 2 `unlink`, `rename`, `replace`, `open(`, `exists()` after a check; class 3 every header in `fetch._open`, every key of `runtime.vram_check`, `gpu_pass.*_s`, `model_store.download.{timeouts,retries,claim}`, and `time.`, `sleep`, `monotonic`, `timeout` in the tests.

**IQA design** (facts: [N132](../../docs/note/N132-pyiqa-0-1-16-topiq-nr-path.md) plus what I read now in the installed 0.1.16: `default_model_configs.py:485-494`, `models/inference_model.py`, `archs/topiq_arch.py`, `archs/arch_util.py`)
- Adapter `adapters/pyiqa_metric.py`: imports `pyiqa.default_model_configs.DEFAULT_CONFIGS` and `pyiqa.archs.topiq_arch.CFANet` only (not `create_metric`), takes the metric's own options (`type` must be `CFANet`, `use_ref` False, not `lower_better`), builds the network with `pretrained=False, backbone_pretrain=False` (no download), checks size and SHA-256 of the checkpoint itself, `torch.load(..., map_location="cpu", weights_only=True)`, key `params`, `module.` prefix cleaned like `clean_state_dict`, `load_state_dict(strict=True)`. Input: float32 `[0, 1]`, native resolution (the metric's config has no `test_img_size`; the network normalises with ImageNet mean/std inside); arrays of different shapes are run in groups of equal shape; output `(n, 1)` reshaped to `(n,)`, higher is better, raw (no threshold, R-004).
- Settings and profile refuse `input.mean`/`input.std` for `pyiqa_metric` (it needs `[0, 1]`). Registry `topiq-nr` filled in both example profiles; `iqa` ON in both (decision 130). Licence `cc-by-nc-sa-4.0` (decision 129) recorded in the profile comment and `models/README.md`.
- Tests: tiny labelled network double (needs torch, skipped without it); the no-network and cache-containment proof; opt-in real-file test against `pyiqa.create_metric` built with downloads off; off switch; refusal rows.

**Files I will touch** `src/curation/gpu_pass/{fetch,settings,host,artifacts,worker?,adapters/{__init__,pyiqa_metric,siglip2,hf_classifier,_torch}}.py`, `src/curation/profile/{model,rules}.py` (+ schema export), both example profiles, `requirements-gpu.txt`; tests `tests/gpu_pass/{fake_hub,gp_helpers,test_download,test_gpu_settings,test_adapters_tiny,test_real_models,test_gpu_smoke,test_models_files}.py` (+ one new test module for the pyiqa adapter), `tests/profile` rows; docs `docs/model-storage.md`, `docs/stages/S2-gpu-pass.md`, `docs/implementation-notes.md`, `contracts/README.md`, `docs/dependencies-and-environments.md`, `docs/note/N132` (+ index), `models/README.md`, this file. Out of scope untouched: `src/curation/{vlm,decode,storage}/**`.

**PM decision pending user review (F5, decision 78):** a redirect to another host is kept (followed with the token dropped, bytes verified by size and SHA-256 on disk), as N133 and the code say; no allow-list now. Recorded in `docs/implementation-notes.md` and `docs/model-storage.md`.

**Finish line:** F1 to F8 and the two noticed items fixed with tests that kill M1 and M2 and reproduce the review's two probes; `topiq-nr` produces scores through the real file on CPU and equals pyiqa's own pipeline; `tests/gpu_pass` and `tests/profile` each once after the last edit; ruff, format, mypy, schema check, eol clean; mutants and sweep recorded; scratch removed.

Progress log (two lines per step):
- Step 0 written.
- Step 1 (probes): `torch.load(weights_only=True)` accepts the real TOPIQ file (SHA-256 and size match the record; top-level dict key `params`, 524 tensors, no `module.` prefix); `CFANet(**opts, pretrained=False, backbone_pretrain=False)` + `strict=True` load OK, no socket attempt (connect and getaddrinfo patched to raise), no file written to the pinned caches (scratch `.tmp/T-008-fix1/probe_ckpt.py`). transformers 5.22.2 prints the load report through `logger.warning` (`utils/loading_report.py:273-299`), so `hf_logging.set_verbosity` silences it; `from_pretrained(output_loading_info=True)` returns `missing_keys`/`mismatched_keys`/`error_msgs`, which the new `_torch.from_pretrained_checked` refuses instead of hiding.
- Step 2 (source, DONE, ruff clean; mypy needs the `pyiqa` override added in `pyproject.toml`): `fetch.py` rewritten (heartbeat thread, disk check before and after the rename, seize-and-check take-over and release, adoption only of the part named by the seized claim, sweep of old parts, token only over https or loopback), `artifacts.py` (`sha256_of_open_file`, `VerifyCache`), `host.py` (cache, `_discard` of a half-loaded adapter), `settings.py` + `profile/{paths,rules,model}.py` (token over https, `wait_timeout_s > stale_s + poll_s`, pyiqa `input.mean/std` null), `adapters/{_torch,siglip2,hf_classifier,pyiqa_metric}.py`, both example profiles (`topiq-nr` filled, `iqa` on), `requirements-gpu.txt`.
- Step 3 (tests, in progress): `fake_hub.py` gate (`hold_after`, `held`, `gate`), `gp_helpers.py` (stale 60, wait 600, `fetch_child`), `test_download.py` (43 passed once: M1/M2 killers, real kill + resume, on-disk change refused, post-rename check, token guard), `test_gpu_settings.py` + `tests/profile/test_validation.py` rows. Still to write: `test_pyiqa_adapter.py` (tiny double, weights_only, no-network proof, off switch), real-file case in `test_real_models.py`, host cache and half-loaded-adapter tests, transformers-quiet test, smoke update, `test_adapters.py` update (the pyiqa kind is implemented now), schema export, docs, mutants, class-sweep record, final runs. `models/README.md` of the main checkout already records `topiq-nr` and its licence (the worktree copy is older and PM-owned; not edited).
- Step 3 DONE (2026-11-11, state at the second context nudge): tests written and passing once each in their own run: `test_download.py` 43 passed (before ruff reformat), `test_pyiqa_adapter.py` + `test_adapters.py` + `test_models_files.py` 45 passed 1 skipped, `test_adapters_tiny.py` 4 passed; the real-file case (opt-in) passed through `.tmp/T-008-fix1/run_real.py` on the main checkout's `models/` (log `.tmp/T-008-fix1/real.log`: 4 PASS, no "UNEXPECTED" in the output, the adapter equals `pyiqa.create_metric(... pretrained=False, backbone_pretrain=False)` + `load_weights` within 1e-5 on 3 images of 3 sizes, no cache file written, network patched to raise). `ruff check`, `ruff format --check`, `mypy` (155 files) clean; schema regenerated with `profile.export --write` (+12 lines: the three new rules) and `--check` clean; `eol_check` clean. The smoke test now expects the `iqa` signal.
- Step 4 DONE: mutants (17 runs, table below), class sweep (below), docs once (`model-storage`, `stages/S2-gpu-pass`, `implementation-notes`, `contracts/README`, `dependencies-and-environments`, N132), final runs (Checks below), cleanup of `.tmp/T-008-fix1/`.

### Class sweep result (greps over `src/curation/gpu_pass/**`; class 3 also over `tests/gpu_pass/**`)

**Class 1, liveness or staleness read from an mtime or a deadline**

| Instance | Outcome |
|---|---|
| `fetch._Heartbeat._run` (`utime` of claim and part) | **fixed (F1):** a thread refreshes both every `stale_s / 4`, independent of data arrival; refreshes the claim only while it still holds its own token |
| `fetch._take_over_if_stale` (age of the claim) | **fixed (F3):** the claim is renamed to a unique name first and the age is read from the renamed file |
| `fetch.fetch_file` waiter loop (`wall() - claim.stat().st_mtime`) | safe by construction: only a hint to call `_take_over_if_stale`, which judges the seized file again |
| `fetch._sweep_dead_parts` (age of a part) | kept, bounded: a live owner refreshes its part four times per `stale_s`; a wrongly swept part of a frozen owner costs a re-download, the installed file is already verified on disk; Windows refuses to unlink an open part (the sweep skips it) |
| `artifacts._signature` (`st_mtime_ns`) | not liveness: the F8 cache key; residual risk (a change keeping size, inode and mtime to the nanosecond) is stated in `docs/stages/S2-gpu-pass.md` and the implementation notes |
| `run._drive` `shard_timeout_s` on `time.monotonic` | a deadline per dispatched shard, not an inference from data arrival; no static relation to the SHA-256 time of a 4.5 GB model is possible (disk speed), but the hash now happens once per process (F8), so only a worker's first shard pays it; kept in "known risks of the first GPU run" |
| `run._teardown` `worker_stop_s`, `devices.wait_for_free` deadline, `shard.py`/`run.py` `QUEUE_POLL_S` | bounded joins and polls of a stop flag or another session's VRAM; no staleness is inferred from them; unchanged |

**Class 2, check then act on a shared path**

| Instance | Outcome |
|---|---|
| `fetch` claim creation `os.open(O_CREAT\|O_EXCL)` | atomic, no prior check |
| `_seize` (`os.rename` claim to `.seized-<hex>`), `seized.unlink()` at lines of `_release_claim`/`_take_over_if_stale` | **fixed (F3):** rename is atomic; the unique name is ours alone; the judgement (token or age) is made on the renamed file |
| `_put_back` (`os.link`) | fails if a newer claim exists; if it fails the live owner runs without its claim (a duplicate download at worst, never a wrong file) |
| `_adopt_dead_part` (`os.rename(dead, mine)`, `dead.unlink()`) | **fixed (F1, F2):** only the part named by the seized stale claim, token shape validated with `^[0-9a-f]{16}$`; the target name is ours |
| `_download` `part.unlink` (6 sites), `mine.unlink` | our own token-named part |
| `_install`: `os.replace(mine, dest)` | **fixed (F1):** the part is hashed from disk through one handle first and `dest` is verified again after the rename |
| `_install`: `dest.unlink()` after a failed post-check | check-then-act guarded by identity: removed only while `os.path.samestat` says it is the file we installed |
| `_sweep_dead_parts` `path.unlink()` | see class 1 |
| `artifacts.inspect_file` hash then the adapter's `open` (verify-then-load) | **accepted residual risk:** a local writer with access to `models/` can swap a file between the host's check and the adapter's open (outside the threat model); the adapter checks size and SHA-256 again immediately before `torch.load`, and `weights_only=True` means a swapped pickle cannot run code |
| `modelstore.ensure_models` existence check then `fetch_file` | `fetch_file` takes the claim and re-checks the file under it (outcome `present`) |
| `worker.py` `Storage.open` | out of scope (`src/curation/storage/**`) |

**Class 3, values crossing a trust or timing boundary**

| Instance | Outcome |
|---|---|
| `fetch._open` headers: `Accept-Encoding: identity`, `User-Agent: image-curation-pipeline`, `Range` | protocol-bound, no user data |
| `Authorization: Bearer` | **fixed (F4):** only same origin and only where `secret_may_travel` (https or loopback); validated in settings and in the profile, and checked again in `_open` and `_download` |
| redirect to another host | token dropped, bytes accepted by size and SHA-256 only; **PM decision pending user review (F5)**; redirect from https to a non-https scheme refused (unchanged) |
| `claim.{stale_s,poll_s,wait_timeout_s}` | **fixed (F1):** `wait_timeout_s > stale_s + poll_s` validated in settings and profile; no relation to `timeouts.*` or `retries.*` is needed because the heartbeat is a thread (written in `docs/model-storage.md`) |
| `timeouts.{connect_s,read_s}`, `retries.{max,backoff_s}` | bound waits inside one transfer; with the thread heartbeat they do not influence liveness; unchanged |
| `runtime.vram_check.{wait_timeout_s,poll_s,query_timeout_s}`, `gpu_pass.{shard_timeout_s,worker_stop_s}` | independent bounds, no claim derived from them; unchanged |
| tests: `time.monotonic() - started < 90` (two in `test_spawn.py`) | **fixed (F7):** now `< HANG_S / 2` with `HANG_S = 600` in `doubles.py` (a relation to the injected hang, not an absolute) |
| tests: `claim.stale_s` | helper default 60 and `wait_timeout_s` 600 (was 300); only the three staleness tests use 1.0 to 1.5 s with real elapsed time or aged files (`os.utime`), and a stalled server waits on events (`gate`, `held`), not on clocks |
| tests: `delay_s` (concurrency) and `_wait_for_part` | a slower machine widens the overlap or waits up to a 60 s deadline; no assertion fails because a machine is slow; the loopback `hold_timeout_s` (120 s) is a safety net |
| tests: `test_gpu_smoke.py` `time.monotonic()` | reported as `seconds_wall`, never asserted |

### Mutation testing (scratch copy of `src`, killers run through `test_slot.py`; `.tmp/T-008-fix1/mutate.py`)

| Mutant (line changed) | Result | Killing test |
|---|---|---|
| M1 no `_touch(part)` in the heartbeat | first run **survived** (the test only watched the claim); test now asserts the part's mtime advanced; rerun killed | `test_a_slow_live_transfer_keeps_its_claim...` |
| M1b no `_touch(claim)` | killed | same |
| M2 release removes whatever claim is there | killed | `test_a_slow_owners_release_never_removes_a_newer_owners_claim` |
| M3 take-over `if age > stale` becomes `if True` | killed | `test_taking_over_judges_the_seized_file...` |
| M4 adoption of a dead part disabled | killed | the claim-named adoption test and the really-killed-process test |
| M5 no disk check before the rename | killed | `test_a_part_that_changes_on_disk_behind_its_owner_is_never_installed` |
| M6 no check after the rename | killed | `test_a_file_that_changes_right_after_the_rename...` |
| M7 `secret_may_travel` always true | killed (2 files) | settings refusal and `_open` withholds-token tests |
| M8 relation `wait <= stale + poll` removed | killed | `test_the_wait_timeout_must_exceed...` |
| M9 cache ignores the file's signature; M9b no cache | both killed | `test_the_hash_of_an_unchanged_file_is_computed_once...` |
| M10 `_discard(adapter)` removed | killed | `test_an_adapter_whose_load_raised_halfway_is_unloaded_too` |
| M11 `weights_only=True` to `False` | killed (first attempt did not apply: the text occurs twice; script fixed) | `test_a_checkpoint_that_would_run_code...` |
| M12 transformers verbosity not silenced | first run **survived** (the test read printed text, which the library's stream handler does not route to a captured stream); test now attaches a handler to the library's logger and asserts no WARNING/ERROR record; rerun killed | `test_a_siglip_load_prints_no_load_report...` |
| M13 `strict=True` to `False` | killed | `test_a_state_dict_that_does_not_fit_the_network...` |
| M14 sweep of old parts removed | killed | `test_a_part_that_no_taken_over_claim_names_is_never_adopted...` |

A first M1b run hung for over twelve minutes (a failing assertion left the stalled server thread and two non-daemon threads waiting on the gate). The tests now open the gate in `finally` and use daemon threads; I stopped the six processes of that run by recorded PID, and the second run was clean.

### Configuration audit rows added or changed (fix round 1)

| Key | Override test | Refusal test | Behaviour test | Class |
|---|---|---|---|---|
| `model_store.download.claim.{stale_s,poll_s,wait_timeout_s}` relation `wait > stale + poll` | `test_gpu_settings::test_the_wait_timeout_must_exceed_the_stale_time_plus_a_poll` (accepted side), `tests/profile::OVERRIDES` | same test (refused side: equal and below), `tests/profile::REFUSALS` (wait 100) | `test_a_slow_live_transfer...`, `test_a_really_killed_owner...` (stale 1.5 s and 1.0 s reach the heartbeat period and the take-over) | configurable (resource bound), relation validated |
| `model_store.download.token_key_file` with `hub_endpoint` | https and loopback http accepted, plain http without a token accepted (`test_gpu_settings`, `tests/profile::OVERRIDES`) | `test_a_token_file_with_a_plain_http_remote_endpoint_is_refused`, `tests/profile::test_a_token_file_needs_an_https_or_loopback_hub` | `test_the_token_is_refused_for_a_plain_http_remote_endpoint_before_any_request`, `test_open_withholds_the_token_from_a_plain_http_remote_origin` | configurable, safety-bound rule |
| `model_store.download.block_kb` | unchanged (`OVERRIDES`) | unchanged | the heartbeat no longer depends on it (it was the beat interval's input before) | configurable (resource bound) |
| `models.<id>.input.{mean,std}` for `pyiqa_metric` | n/a (must stay null) | `REFUSALS` rows in `test_gpu_settings` and `tests/profile` | `test_pyiqa_adapter` (scores equal pyiqa's own pipeline on [0, 1] input) | artifact-bound |
| `models.topiq-nr.{repository,revision,files[],precision,batch_size,vram_gb,metric,output_dim}` | `OVERRIDES` (existing generic rows); the real file in `test_real_models` | `REFUSALS`, `SENTINEL_KEYS`, wrong size or hash in `test_pyiqa_adapter` (changed file refused before `torch.load`) | `test_pyiqa_adapter` (tiny double), `test_real_models` (real file) | artifact-bound; `precision` configurable; dev `batch_size` 16 and `vram_gb` 1.0 PROVISIONAL, not measured |
| `gpu_pass.heads.iqa.{enabled,model}` (ON in both example profiles) | `OVERRIDES` (disabled drops the slot); `test_pyiqa_adapter::test_the_off_switch_removes_the_model_from_what_a_worker_loads` | `REFUSALS` (non-bool, wrong adapter) | same off-switch test | configurable |
| `models.topiq-nr` `pretrained`/`backbone_pretrain` | none: literals `False` in `pyiqa_metric.build_network` | `test_building_the_network_touches_no_network_and_writes_no_cache_outside_the_project` | same | safety-bound (offline: no library may fetch anything; the verified file is the only weight source) |
| `RANGE_SLACK` in `pyiqa_metric.run` (input must lie in [0, 1] up to a float slack) | none | `test_pyiqa_adapter` (out-of-range input refused) | same | protocol-bound |
| `HEARTBEAT_FRACTION = 4`, `SEIZED_INFIX`, `_OWNER_TOKEN` shape | none | token-shape refusal in the adoption tests | adoption tests | safety-bound / protocol-bound |

Literals retained in the changed path: classified above; `defect`: none known. Hidden defaults: none added (`iqa.enabled` and every `models.topiq-nr` field are read from the profile and refused when missing).

### Updated GPU smoke (NOT run; same steps and command as "GPU smoke" above)

Run it from the main checkout after the merge, with `pyiqa` 0.1.16 and `facexlib` 0.3.0 installed (`--no-deps`, already in the main `.venv`); it skips with a reason if either is missing or a model file (now five models including `models/topiq-nr/cfanet_nr_koniq_res50-9a73138b.pth`) is missing. Changes to the expected output: the dev profile now has `iqa` **on** with `topiq-nr` (`batch_size` 16, `vram_gb` 1.0, provisional), so the asserted rows include the `iqa` signal (one finite value per image, higher is better; no threshold) and the report gains the key `iqa_topiq_nr_min_max_mean` (three numbers, not asserted against a threshold). Everything else (VRAM back at the baseline, workers dead, SSCD checks, `peak_reserved_mb_per_shard` at most `7 * 1024`) is unchanged. A TOPIQ-NR (ResNet-50 plus cross-scale attention) run at native 640 px thumbnails is the first GPU use of this model: fp16 numerics are an `assumption`; `models.topiq-nr.precision: fp32` is the switch, no code change.

### Checks (fix round 1; Windows, Python 3.12.10 `.venv`, `CUDA_VISIBLE_DEVICES=-1`, through `tools/agent-workflow/test_slot.py`)

| Command | Result |
|---|---|
| `pytest tests/gpu_pass -q` (once, after the last source and test edit of that tree) | 393 passed, 6 skipped (real-model and GPU opt-ins) in 91 s |
| `pytest tests/profile -q` (once) | 1066 passed, 2 skipped, **1 failed**: `test_examples_and_modes::test_base_example_lists_known_sentinels_by_path` still asserted that `models.topiq-nr.revision` is a `pin_required` sentinel (my change filled it); fixed that one assertion and reran only that module: 56 passed. The rest of the tree was not rerun (bytes unchanged) |
| opt-in real-file tests (`.tmp/T-008-fix1/run_real.py`, main checkout's `models/`, read only) | 4 passed earlier on the pre-docs bytes: the adapter equals pyiqa's own pipeline within 1e-5 on 3 images of 3 sizes; network patched to raise, no cache file written |
| `ruff check src tests tools`, `ruff format --check src tests`, `mypy` (155 files), `profile.export --dir contracts/schemas --check`, `eol_check` | clean (`ruff format --check` flags `tools/env_report.py`, which is not changed by this round) |

`not_run`: the GPU smoke and any CUDA context; the Linux and Python 3.11 runs (CI covers them: no OS-specific path, signals or 3.12-only call; `os.link`, `os.rename`, `os.replace`, `os.path.samestat` exist on both, and an open file cannot be unlinked on Windows but can on Linux, which the sweep tolerates); `tests/stages` and the rest of the suites (not asked this round); a download from the real hub or with a real token; fp16 TOPIQ numerics.

### Noticed, not done (fix round 1)

- The transformers "Loading weights" progress bar still prints on every load (out of this brief's scope).
- `models/README.md` (PM-owned, main checkout) line 23 should say that `topiq-nr` loads with `weights_only=True`.
- The `_discard` of a half-loaded adapter cannot free a device allocation that a library leaked without a reference; the VRAM check after the pass is the guard.
- The stale-claim take-over re-reads a claim after renaming it; a claim whose owner is frozen (not dead) for more than `stale_s` costs a duplicate download, by design.

### Handoff labels

- **Current status:** F1 to F8, the two noticed items and the IQA head are implemented on branch `gpu-dev` (uncommitted: no Git write was allowed); CPU tests, lint, mypy, schema and eol checks as above; GPU smoke `not_run`.
- **What was already done:** the build of `6f17d49`, the install-answer and decision-122 phases, and this fix round (above).
- **What the next agent must do:** review the delta of this round (fetch protocol, `pyiqa_metric`, host cache), then the PM runs the updated GPU smoke from the main checkout; decide F5 (redirect allow-list); delete the scratch files named under "Noticed, not done" in the build.
- **What must not be repeated:** judging liveness from data arrival or from an mtime read before a take-over; hashing the stream instead of the disk; running `create_metric` (it downloads); loading with `weights_only=False`; absolute wall-clock assertions in tests.

## Fix round 2

Brief: `[NEW TASK: T-008 fix round 2]` (N1 to N7, Gemini P3 1 and 2, one nit; the mechanical `AUTO PROGRESS` section of this file is removed). Specification: `.tmp/T-008-retest/retest.md` (main and worktree `.tmp`) and `.tmp/T-008/gemini-retest.md` (main checkout). Rules: as `## Rules`; CPU only, loopback only, no Git write.

### Step 0 (written before any edit; the PM said to continue without waiting)

- **Root cause.** Class 1: a wait loop whose exit depends on an operation succeeding. `fetch_file`'s take-over branch ends in `continue` with neither the deadline check nor a sleep (N1: an unseizable stale claim spins forever, `wait_timeout_s` ignored); an owner whose `_verify_part` fails never looks at an installed, verified `dest` (N6). Class 2: tests that hold shared state open on a failure path (N7, Gemini 1), tests whose margin is a few scheduler quanta (Gemini 2), and guarantees the code gives that no test pins (N5: mutants MC and MD).
- **Fix plan.** N1: waiter loop restructured so every path that does not `continue` after a successful take-over reaches `clock() > deadline` and then `sleep(poll_s)`; the "released between two looks" path reaches the deadline check too. N6: `present` when `dest` verifies deep. N3: `_release_claim` retries `_seize` once after `poll_s` when the claim still exists. N4: `_seize` re-checks that its target exists; `_take_over_if_stale` backs off when the seized file is gone; `_put_back` is silent for a vanished file (docstring states what is and is not guaranteed). Integrity stays with `_try_claim` (`O_EXCL`). Tests: N1 (rename patched to raise `PermissionError`, injected clock and sleep, a bounded attempt guard so a regression fails instead of spinning), N6 (gate-held owner, corrupted part, a verified `dest` written meanwhile), N3 (forced first-seize failure), N4 (rename that also moves the target away), N5 (heartbeat on a foreign claim; a replaced inode with equal size and `mtime_ns`), N7 and Gemini 1 (daemon thread, `try/finally: gate.set()`), Gemini 2 (`stale_s` 3.0).
- **Class sweep plan.** Class 1: every `while`/`sleep`/`wait`/`join`/`deadline` in `src/curation/gpu_pass/**` (grep done, list under "Class sweep result"). Class 2: every `Thread(`, `.gate`, `Event(`, `stale_s`, `sleep`, `wait(` in `tests/gpu_pass/**`.
- **Files I will touch.** `src/curation/gpu_pass/fetch.py`; `tests/gpu_pass/test_download.py`, `tests/gpu_pass/test_models_files.py`; `configs/curation.example.yaml` (comment of `claim` only); `docs/implementation-notes.md`; this file. `artifacts.py` unchanged unless N5 shows a gap (it does not: MD is a test gap). Nothing else.
- **Finish line.** `tests/gpu_pass` once after the last edit; `ruff check`, `ruff format --check`, `mypy`, `eol_check` clean; MC, MD and about four mutants of the new lines killed; scratch under `.tmp/T-008-fix2/` removed.

Progress log:
- Step 0 written; retest files, `fetch.py` and the tests read.
- Source done (`fetch.py`), tests written and passing, mutants run (below), docs and comments done, final runs and cleanup done (below).

### What changed

| Item | Change |
|---|---|
| N1 | `fetch_file` waiter: only a successful take-over `continue`s; every other path (fresh claim, vanished claim, stale but unseizable) reaches `clock() > deadline` and then `sleep(poll_s)`. Test: `test_a_stale_claim_that_cannot_be_seized_still_ends_at_the_wait_timeout` (`os.rename` of the claim raises `PermissionError`, injected clock and sleep, a guard that fails after `wait_timeout_s + 100` attempts instead of looping) and `test_a_claim_that_keeps_vanishing_between_the_two_looks...` (the vanished-claim path, same class) |
| N6 | failed `_verify_part` with `dest` verified deep: `present`. Test: `test_an_owner_whose_part_went_wrong_returns_present_when_a_verified_file_was_installed_meanwhile` (gate-held owner, part corrupted, verified `dest` written by the test as the other owner) |
| N3 | `_release_claim(claim, token, poll_s, sleep)`: when `_seize` gets nothing and the claim still exists, one retry after `poll_s` (no sleep when there is no claim). Test: `test_a_release_that_loses_the_seize_to_a_taker_tries_once_more_after_one_poll`. The race itself cannot be forced in real time without a hook; the test forces its outcome deterministically by making the first seize fail while the claim is still on disk, which is the state a put-back leaves |
| N4 | `_seize` returns the target only if it still exists; `_take_over_if_stale` returns `(False, None)` when the seized file is gone (was `age = 0.0` then a put-back); `_put_back` is silent for a vanished file; the docstring now says what Windows does (two renames can both report success; the loser backs off through the existence check; a window remains and is harmless because ownership is `_try_claim`'s `O_EXCL`). Tests: `test_a_seizer_that_lost_the_file_to_another_seizer_backs_off_without_a_warning`, `test_a_taker_whose_seized_file_is_gone_takes_nothing_and_a_missing_file_is_not_put_back` |
| N5 | MC: `test_the_heartbeat_refreshes_only_a_claim_that_still_holds_its_own_token` (foreign claim keeps its mtime while the part is refreshed; an own claim is refreshed). MD: `test_the_verification_cache_sees_a_replaced_file_of_the_same_size_and_modification_time` (new inode, same size, copied `mtime_ns`; skips with a reason on a file system that rounds mtimes or reuses inode numbers). `artifacts.py` unchanged |
| N7, Gemini 1 | `test_a_part_that_changes_on_disk_behind_its_owner_is_never_installed`: `daemon=True`, `try/finally: gate.set()`. Also `gate.set()` moved into the `finally` of `test_a_really_killed_owner...` |
| Gemini 2 | `test_a_slow_live_transfer...`: `stale_s` 1.5 to 3.0 (beat every 0.75 s), same assertions, window still twice `stale_s` (6 s). Chosen over a fake clock because the test must prove a REAL thread beats in real time (mutant M1); a starved runner now needs a 3 s stall of one thread, four times the earlier margin in absolute terms, while M1 is still killed (a missing beat is taken over at 3 s of the 6 s window) |
| N2 | `docs/implementation-notes.md` (fix round 1 bullet) reworded: a frozen owner can make that download fail, never installs a wrong file. `docs/model-storage.md` makes no such claim: unchanged |
| Nit | `configs/curation.example.yaml` `claim` comment now describes the heartbeat (stale_s / 4, dead or frozen owner, wait must exceed stale + poll). The dev profile's comment names no design: unchanged |
| AUTO PROGRESS | section removed from this file |

### Class sweep result

**Class 1: loops in `src/curation/gpu_pass/**` that wait on a file, a claim, a process or a device (each reaches a deadline check or a bound, and a bounded wait)**

| Loop | Outcome |
|---|---|
| `fetch.fetch_file` waiter | **fixed (N1):** every path but a successful take-over ends at the deadline check and `sleep(poll_s)` |
| `fetch._download` retry loop | bounded by `retries.max`, `sleep(backoff)` each turn; ok |
| `fetch._transfer` read loop | each `read` is bounded by the socket timeout (`read_s`); the size cap ends it; ok |
| `fetch._Heartbeat._run` | `Event.wait(period)`, ends on `__exit__`; ok |
| `fetch._release_claim` | at most two seizes, one `poll_s` between; ok |
| `devices.wait_for_free` | deadline check and `sleep(poll_s)` on the busy path, errors raised on the others; ok |
| `run._drive` | `results.get(timeout=QUEUE_POLL_S)` per turn, per-shard `shard_timeout_s`, dead-worker path; ok |
| `run._teardown` | joins bounded by `worker_stop_s`, terminate then kill; the final drain loop ends on `Empty`; ok |
| `shard.Prefetcher._put`, `__iter__` | `put`/`get` with `QUEUE_POLL_S` and a stop flag or a liveness check; ok |
| `worker` main loop | blocks on `jobs.get()` until a `stop` message; the parent terminates and kills a worker that stays (teardown above); ok |
| `host.ModelHost.close`, `artifacts.sha256_of_open_file` | end with the dict or the file; ok |

**Class 2: tests that start a thread or hold a gate, an event or a server, or depend on wall-clock time (`tests/gpu_pass/**`)**

| Test | Outcome |
|---|---|
| `test_a_slow_live_transfer...` | daemon threads, `gate.set()` in `finally`; margin widened (Gemini 2) |
| `test_a_slow_owners_release_never_removes...` | daemon thread, `gate.set()` in `finally`; no small `stale_s`; ok |
| `test_a_part_that_changes_on_disk...` | **fixed (N7)** |
| `test_a_really_killed_owner...` | process killed by handle in `finally`; `gate.set()` moved into the same `finally`; `stale_s` 1.0 only delays the take-over (the dead owner never refreshes), no assertion can fail because the runner is slow |
| `test_threads_that_want_the_same_file_ask_the_hub_once` | threads made daemon; no gate; `delay_s` 0.3 only widens the overlap |
| `test_processes_that_want_the_same_models...` | spawned processes joined with timeouts (unchanged); ok |
| new tests (N1, N3, N4, N5, N6) | injected clock and sleep, or a gate held with `finally`; the heartbeat test polls up to 60 s and asserts on state, not speed |
| `fake_hub` server thread (`serve_forever`) | daemon, shut down in the fixture; the held handler waits on `gate` with `hold_timeout_s` 120 as a safety net |
| `doubles.HANG_S`, `gp_helpers` ThreadLauncher | daemon thread (unchanged) |

### Mutants (scratch copies of `src`, `.tmp/T-008-fix2/mutate.py`, through `test_slot.py`, before the formatter reflowed two test files)

| Id | Change | Result | Killed by |
|---|---|---|---|
| N1-spin | take-over branch `continue`s again | killed | `test_a_stale_claim_that_cannot_be_seized...` |
| N1b | vanished claim `continue`s again | killed | `test_a_claim_that_keeps_vanishing...` |
| N6 | no `present` on a failed part | killed | `test_an_owner_whose_part_went_wrong...` |
| N3 | no retry in the release | killed | `test_a_release_that_loses_the_seize...` |
| N4a | `_seize` without the existence check | killed | `test_a_seizer_that_lost_the_file...` |
| N4b | `_put_back` without the missing-file guard | killed | `test_a_taker_whose_seized_file_is_gone...` |
| MC | heartbeat refreshes any claim | **killed** (survived in the retest) | `test_the_heartbeat_refreshes_only_a_claim...` |
| MD | signature without inode and device | **killed** (survived in the retest) | `test_the_verification_cache_sees_a_replaced_file...`; one more test of that file fails under the mutant, `test_a_pass_with_a_cache_directory_outside_the_project...`, which I take to be an effect of running from a copy of `src` inside the project's `.tmp/` (not examined further; the MD kill stands on the named test) |
| M1 (first review) | heartbeat never beats | killed with the widened margin | `test_a_slow_live_transfer...` |

### Checks (Windows, Python 3.12.10, `CUDA_VISIBLE_DEVICES=-1`, import origin asserted as this worktree's `src`, through `test_slot.py`)

| Command | Result |
|---|---|
| `pytest tests/gpu_pass -q -n 2` (once, after the last edit incl. the formatter) | 401 passed, 6 skipped (real-model and GPU opt-ins), 117.9 s |
| `pytest tests/profile/test_examples_and_modes.py -q -n 2` (once, the example profile's comment changed) | 56 passed |
| `ruff check src/curation/gpu_pass tests/gpu_pass` | All checks passed! |
| `ruff format --check src tests` | 168 files already formatted (after `ruff format` on the two test files I changed) |
| `mypy` | Success: no issues found in 155 source files |
| `eol_check` | clean |

`not_run`: Linux and Python 3.11 (CI; the new tests use `os.rename`, `os.utime`, `os.replace`, threads and monkeypatching only; the MD test skips where inode numbers are reused or mtimes are rounded); GPU, any model file, any network beyond loopback; the rest of `tests/profile`, `tests/stages`.

### Noticed, not done (fix round 2)

- `test_a_pass_with_a_cache_directory_outside_the_project_stops_before_models_or_workers` fails when the tests run against a copy of `src` placed under the project's `.tmp/` (seen only in the MD mutant run); not investigated.
- The pyiqa adapter hashes its checkpoint on every load, bypassing the host's `VerifyCache` (retest note, intended).

### Handoff labels (fix round 2)

- **Current status:** N1 to N7, both Gemini P3 items and the nit are fixed on branch `gpu-dev` (uncommitted: no Git write allowed); checks above; GPU smoke `not_run`.
- **What was already done:** the build, fix round 1 and its two retests (no P0 to P2), this round.
- **What the next agent must do:** the PM commits and merges; CI covers Linux and Python 3.11; the PM runs the updated GPU smoke from the main checkout and decides F5 (redirect allow-list).
- **What must not be repeated:** a wait loop with a branch that `continue`s without a deadline check and a sleep; a test that holds a gate without `finally: gate.set()` or uses a non-daemon thread; a margin of a few scheduler quanta.

## Fix round 3 (GPU smoke)

Brief: `[NEW TASK: T-008 fix round 3 (GPU smoke)]` (R-030, R-031, R-040). Evidence: `.tmp/T-008/gpu-smoke.log`, PM probe `.tmp/T-008/peak_probe.py`. Rules: as `## Rules`; `CUDA_VISIBLE_DEVICES=-1`, no GPU, no Git write.

### Step 0 (written before the edit; the PM said to continue without waiting)

- **Root cause.** `adapters/_torch.py` `to_device` called `torch.cuda.reset_peak_memory_stats` in a spawned worker whose CUDA context was not initialised; torch 2.14.0+cu130 raises `RuntimeError('Invalid device argument ')` there, so every load failed. CPU tests could not see it: the CUDA branch never runs without a GPU and the doubles had no lazy initialisation.
- **Class.** A torch.cuda call whose result depends on an initialised context, made before the first allocation (raise, or a silent wrong value). Sweep: every `torch.cuda.*` in `src/curation/gpu_pass/**` (grep for `cuda` found calls only in `adapters/_torch.py`; `worker.py` and `devices.py` set environment variables and call `nvidia-smi`, no torch call), each read in the installed torch source.
- **Files.** `src/curation/gpu_pass/adapters/_torch.py`, `tests/gpu_pass/test_adapters_tiny.py`, `docs/note/N131-*.md`, this file. Index row of N131 unchanged (classes already `source-verified, experiment`).
- **Finish line.** New tests fail on the old code, pass on the new; `tests/gpu_pass` once; ruff, format, mypy, eol clean; 2-3 mutants killed; scratch removed.

### Class sweep result (torch 2.14.0+cu130, `.venv/Lib/site-packages/torch/cuda/{__init__,memory}.py`)

| Instance | Before initialisation (source) | Outcome |
|---|---|---|
| `_torch.to_device`: `torch.cuda.is_available()` | `torch._C._cuda_getDeviceCount()`, no context needed; works | ok, unchanged |
| `_torch.to_device`: `torch.cuda.reset_peak_memory_stats(wanted)` | no `_lazy_init`; goes to `_cuda_resetPeakMemoryStats`: **raises** (the smoke failure; the PM probe confirms) | **fixed:** `torch.cuda.init()` first; the refusal of a model that stayed off the device is kept |
| `_torch.peak_reserved_mb`: `torch.cuda.max_memory_reserved(wanted)` | `memory_stats` reads `memory_stats_as_nested_dict`, which returns `{}` when not initialised: answers **0** (silent wrong value) | **fixed:** `torch.cuda.init()` first (a no-op when initialised); in practice already initialised after a load, now guaranteed |
| `_torch.release`: `torch.cuda.is_available()`, `torch.cuda.empty_cache()` | `empty_cache` is a no-op unless `is_initialized()`: correct (nothing cached) | ok, unchanged |
| `model.to(device=cuda)` (`to_device`, `batch_tensor`) | tensor/module moves initialise lazily (torch's normal path) | ok |
| `mem_get_info`, `synchronize`, `set_device`, `memory_*` other than the two above | not called anywhere in `gpu_pass` | n/a (facts in N131) |
| Other calls in a spawned worker before the first allocation | `worker.py` sets `CUDA_DEVICE_ORDER` and `CUDA_VISIBLE_DEVICES` before importing torch; no other torch.cuda call | ok |

### What changed

- `adapters/_torch.py`: `to_device` and `peak_reserved_mb` call `torch.cuda.init()` before the stats call, with a comment citing N131.
- `tests/gpu_pass/test_adapters_tiny.py`: labelled double `_LazyCuda` (raises on a reset before `init()`, reads 0 before it), installed as `torch` in `sys.modules` for the test only, so only the adapter helpers (which import torch inside each function) see it. Tests: `test_the_peak_reset_of_a_load_runs_on_an_initialised_cuda_context` (calls are exactly `init`, `reset`), `test_a_cuda_load_still_refuses_a_model_that_stayed_on_the_cpu`, `test_the_peak_read_never_answers_the_zero_of_an_uninitialised_context` (also pins `release`). Skip only when torch, transformers or timm is absent (the file's existing module skip).
- `docs/note/N131-...md`: new row "CUDA lazy initialisation" (experiment from the PM probe, source-verified by call) and the class line.

### Mutants (scratch copy of `src`, `.tmp/T-008-fix3/mutate.py`, `-o pythonpath=` of the copy, through `test_slot.py`)

| Id | Change | Result |
|---|---|---|
| M1 | no `init()` before the reset (equals the old code for the reset) | killed: 2 failed |
| M2 | `init()` after the reset | killed: 2 failed |
| M3 | no `init()` before the peak read | killed: 1 failed |

(A first run with only `PYTHONPATH` showed all three surviving because pytest's `pythonpath = ["src"]` puts the worktree's `src` first; the table is from the corrected run.)

### Checks (Windows, Python 3.12.10, `CUDA_VISIBLE_DEVICES=-1`, import origin asserted as this worktree's `src`, through `test_slot.py`)

| Command | Result |
|---|---|
| `pytest tests/gpu_pass -q -n 2` (once, after the last edit) | 404 passed, 6 skipped (real-model and GPU opt-ins), 64.3 s |
| `ruff check src/curation/gpu_pass tests/gpu_pass` | All checks passed! |
| `ruff format --check src tests` | 195 files already formatted (after `ruff format` on the test file and `_torch.py`) |
| `mypy` | Success: no issues found in 181 source files (first run: `torch.cuda.init` is untyped, 2 `no-untyped-call` errors; fixed by the helper `init_cuda()` that calls it through `Any`; the mutants were re-run after this refactor) |
| `eol_check` | clean |

`not_run`: the GPU smoke (PM, after the merge); Linux and Python 3.11 (CI); any real CUDA context (`CUDA_VISIBLE_DEVICES=-1`). The fix is verified only against a labelled double plus the PM's probe and the torch source; a real load on the GPU is the PM's smoke.

Source note: `init_cuda()` is a new public helper in `adapters/_torch.py` (used by `to_device` and `peak_reserved_mb`).

Noticed, not done: none.

### Handoff labels (fix round 3)

- **Current status:** root cause and class fixed in the worktree `gpu-smoke` (uncommitted); CPU checks above; GPU smoke `not_run` (the PM runs it after the merge).
- **What was already done:** the build, fix rounds 1 and 2, the first GPU smoke (failed on this defect).
- **What the next agent must do:** the PM commits, merges, runs the GPU smoke with the VRAM baseline check from the main checkout.
- **What must not be repeated:** a torch.cuda statistics call in a fresh worker without `torch.cuda.init()`; a CUDA double that does not model lazy initialisation; mutating with only `PYTHONPATH` while the pytest ini `pythonpath` is `src`.
