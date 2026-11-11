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

(to be written by the developer)
