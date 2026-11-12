# T-008c: NudeNet as the second NSFW model in S2c

## Task brief

- **Task name:** T-008c (decision 143): NudeNet joins S2c as the second NSFW model, so an explicit image is auto-rejected only when both NSFW models agree (R-001 two independent signals); disagreement goes to review ([docs/stages/S2-gpu-pass.md](../../docs/stages/S2-gpu-pass.md) S2c, [docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md)). R-IDs: R-001, R-009, R-035.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** medium feature plus a dev-GPU smoke; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a detector with its own runtime (the scout must say which: ONNX or other), mapping detector output to a per-image score without hand-written rules, VRAM discipline.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created; approach scout next.
- **What was already done:** S2c NSFW classifier (Freepik model, T-008); S5 `filters.nsfw.level_map` (T-012 piece 1, merge pending).
- **Expected output:** a pinned, verified NudeNet artifact (downloaded by the PM), a second NSFW score per image written by S2c, S5 combining both signals per the profile (agreement rule configurable, cut points fitted, sentinels until then), CPU tests with labelled doubles, a dev-GPU or CPU smoke as the runtime allows. Reports keep saying there is no hash screening (R-009).
- **Constraints and security cautions:** install only into the project `.venv`; one heavy model at a time; no paid call; never touch `.secrets/`; never claim CSAM screening; test fixtures must be synthetic (no explicit images in the repository).
- **What must not be repeated:** a typed threshold; a per-label hand-written rule list (the mapping of detector labels to the score is a profile value and the cut points are fitted).
- **Ignored evidence paths:** None.

## Step 0 (2026-11-12, worker Sonnet 5.5; read-only so far, nothing but this file and `.tmp/t008c/` written; no explicit image seen or fetched)

### 1. Unknowns and failure modes

1. **Class names may not be in the ONNX file.** The reference `nudenet.py` (branch `v3`, head `6ccc81c`) hard-codes the 18 labels in Python (`__labels`, order: FEMALE_GENITALIA_COVERED, FACE_FEMALE, BUTTOCKS_EXPOSED, FEMALE_BREAST_EXPOSED, FEMALE_GENITALIA_EXPOSED, MALE_BREAST_EXPOSED, ANUS_EXPOSED, FEET_EXPOSED, BELLY_COVERED, FEET_COVERED, ARMPITS_COVERED, ARMPITS_EXPOSED, FACE_MALE, BELLY_EXPOSED, MALE_GENITALIA_EXPOSED, ANUS_COVERED, FEMALE_BREAST_COVERED, BUTTOCKS_COVERED). Whether the file carries them in `metadata_props` is **unknown until the PM downloads it** (the scout's "read from metadata" was an assumption). The scout's names (`EXPOSED_ANUS`) were also wrong. If absent: the profile supplies `class_names` (artifact-bound, cited to the source commit) and the adapter checks the count against the output channels (`4 + n`).
2. **Output contract unverified on the file:** shape `(1, 4+18, N)` (N = 2100 at 320), class scores already in [0, 1] (sigmoid) and a dynamic batch axis are Ultralytics-export assumptions; fixed batch 1 means the adapter loops per image. Checked at load/first run, refused on mismatch.
3. **Preprocessing parity.** Reference: pad the image **bottom/right** with black to a square, resize to 320 (cv2 `blobFromImage`, interpolation unverified), /255, RGB, no mean/std. The repo's `pad` mode centres the image (fill = black when `mean` is null). For a score (no box coordinates) the difference is a translation; the effect is an assumption until measured.
4. **Post-processing deviation.** Reference thresholds are literals (0.2 pre-filter, NMS 0.25 / 0.45, class-agnostic NMS). We need no boxes: per class, the maximum score over all anchors. That removes three literals and cannot lose a detection the reference keeps; it can only keep one that class-agnostic NMS would have suppressed behind a higher-scoring box of another class (more recall, R-001). A deviation, to be recorded.
5. **Licence conflict.** The repo `LICENSE` (branch `v3`) and the GitHub API say **AGPL-3.0**; PyPI `nudenet` says MIT (N035 recorded only MIT). No separate weight licence found; weights are YOLOv8-derived. Release assets have no digest on GitHub: **SHA-256 can only come from the PM's download.**
6. **Runtime.** `onnxruntime` is **not installed** in `.venv` (pip list: no onnx, no onnxruntime). `onnxruntime` and `onnxruntime-gpu` share the module name, so exactly one may be installed. Whether CUDA fails loudly or falls back to CPU is not documented on the CUDA EP page (a silent fallback would break "never a silent CPU fallback"): the adapter must check `session.get_providers()` after creation. ORT's own GPU memory is invisible to torch's peak counter (`peak_vram_mb`) and its arena is held until the session dies: unload and the `nvidia-smi` baseline check are the evidence.
7. **Shared files** (`settings.py`, `profile/enums.py`, example profiles; T-020a turns adapter pins into sets, T-008b follows): edits additive and minimal, rebase onto T-020a. S5 (`src/curation/flags/`) is **not merged** in this worktree: spec only.
8. **Failure to avoid:** a missing NudeNet row must never read as "not explicit" (gated or disabled run): S5 treats it as one model only.

### 2. Questions (ranked; each with my proposal)

1. **Download and hashes.** Please download from the official release `v3.4-weights` (tag commit `5bd18dcc50c8f7cd23c93f49418c67beefde8e0f`, published 2024-06-30): `https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx` (12,150,158 B) and `.../640m.onnx` (103,538,690 B), put them in `models/` and send me their SHA-256. Proposal: both entries pinned as `source: url` (the file's SHA-256 is its identity, like `sscd-disc-mixup`); the dev example uses 320n. May I instead fetch only 320n.onnx into `.tmp/t008c/` to read its metadata now? (I will not without your yes.)
2. **Licence AGPL-3.0** (repo) vs MIT (PyPI). Proposal: accept for this research project (decision 129 reading; we neither distribute the weights nor serve them), record both in `models/README.md`, N157 and N035, and name the risk (re-check if the project is ever published or served as a network service). Confirm?
3. **Installs, only into `.venv`, only after your answer.** Index check (PyPI JSON, 2026-11-12): `onnxruntime 1.31.1` has `cp312-win_amd64` (14.9 MB) and `cp311/cp312 manylinux_2_28_x86_64` wheels; `onnxruntime-gpu 1.31.1` has `cp312-win_amd64` (168 MB) and `cp311/cp312 manylinux_2_28_x86_64` (255 MB); from 1.27 the PyPI GPU wheel is built for CUDA 13.0 and on Windows `onnxruntime.preload_dlls()` looks in torch's `lib` first (both from the ORT docs: documented; Blackwell cc 12.0 support is **not** stated: experiment). Proposal: (a) install `onnxruntime==1.31.1` (CPU) and, for the tiny test fixture only, `onnx` (version/wheels verified before the request) into `.venv`; the dev machine runs the CPU provider first; (b) pin `onnxruntime` in `requirements-cpu.txt` so CI runs the real-adapter test; (c) `requirements-gpu.txt` includes the CPU file, so it cannot also list `onnxruntime-gpu`: it gets a documented swap step (uninstall CPU, install GPU) and no pin until a CUDA smoke passes. Alternative: no `onnx`; the fixture is hand-written protobuf bytes (more code).
4. **Padding.** Proposal: reuse the existing centred `pad` (no change to `enums.py`/`preprocess.py`), note the deviation. Alternative: a new `pad_end` mode for exact reference parity (touches shared files).
5. **Signals in `scores.parquet`.** Proposal: two rows per image, `nudenet_suggestive` and `nudenet_explicit` (value = highest per-class maximum among the classes the profile maps to that level; `ignore` classes unused), the explicit row's `extra` = `{"classes": {name: max}}` for T-022; this replaces the single `nudenet` entry in `contracts/README.md`. Alternative: one row per class (18 rows per image).

Confirmed as given (no challenge): answers 2, 4, 5 (5 spec only). Answer 1: confirmed with the metadata caveat above. Answer 3: confirmed, plus: every class of the artifact must appear in the mapping (a missing or unknown class is refused at load, so nothing is ignored silently) and at least one class must map to `explicit`; the mapping keys cannot be validated by the settings (the class list lives in the artifact), so the check is at adapter load. Answer 4: both modes built (`all`, `nsfw_level_at_least`), because a single-value enum is forbidden (section 5).

### 3. Plan (finish line = the checks at the end)

What exists: slot machinery for `iqa`/`nsfw_level`/`watermark_p` (`settings.py` `SLOT_ADAPTERS`/`HEAD_SLOTS`, `shard.py` `_score_row`, `host.pack_groups` sequential first-fit in slot order, `stagehash.ADAPTER_LIBRARIES`), `source: url` pinning (sscd), `Sentinel` handling, profile schema `profile/model.py` (`gpu_pass.heads`, `filters.nsfw`), `reads.py`. Missing: adapter, slot, keys, signals, S5 spec, tests, notes.

Steps (after approval and after `Configuration impact` below is accepted; each step two task-file lines):
1. Rebase onto T-020a; with the file in hand: read ONNX metadata/IO shapes (input name, size, batch axis, output shape, names), record in Research evidence.
2. Settings/profile: slot `nudenet` (adapter `onnx_detector`) after `nsfw_level` in `SLOT_ORDER`; `ModelSpec.onnx` options (`provider`, `intra_op_threads`; in `identity()` only when set, so old hashes stay); `vram_gb` may be 0 only for provider `cpu`; schema in `profile/model.py`, both example profiles, `reads.py`.
3. Adapter `src/curation/gpu_pass/adapters/onnx_detector.py`: load by verified file, provider check (no silent fallback), `labels` = class names, `run` returns per-class max over anchors `(n, classes)` float32 in [0, 1] (non-finite or out-of-range: refused as a contract error), unload releases the session; `ADAPTER_LIBRARIES` and `ADAPTER_CLASSES` entries.
4. Shard: `_check_output` for the detector, `_score_row` writes the two level signals from `class_levels`; gated mode filters the images by the `nsfw_level` value already computed in the same shard (needs the head enabled and earlier in order: refused otherwise).
5. Tests `tests/gpu_pass/test_t008c_*.py`, `tests/profile/test_t008c_*.py`: settings override and refusal of every new key (sentinel, absent, out of range, unknown class, unmapped class, no explicit class, provider with `compute: cpu`), decode and score maths on synthetic arrays (labelled test double of the session), real-ORT run on a synthetic tiny ONNX (skipped, `not_run`, where the package is absent), gating, hash change per key, S5 rule table as a spec-only test fixture. Hypothesis property tests for the level mapping/score function; 3 to 10 mutants on changed lines.
6. S5 specification for the report (below); implement only if `src/curation/flags/` is merged before I finish.
7. At acceptance only: `models/README.md` rows, notes N157 (artifact, reference implementation, licence) and N158 (onnxruntime wheels, CUDA EP behaviour) plus the N035 update and `docs/note/README.md`, `contracts/README.md` signals, `docs/stages/S2-gpu-pass.md`/`S5-soft-flags.md`.
8. Smokes: CPU provider on a synthetic image through the real adapter (no VRAM); GPU/CUDA-provider smoke only after your answer, through `gpu-live-run` (`nvidia-smi` before and after, peer session notice, foreign process on the GPU: stop and tell you).

S5 specification (for the report; R-001, R-009): per image, Freepik level `L_f` from `filters.nsfw.level_map` (fitted), NudeNet `explicit` and `suggestive` scores against `filters.nsfw.nudenet_cuts` (new, `fit_from_gt` pair, T-022). Both explicit: `nsfw_explicit` with `filters.nsfw.actions.nsfw_explicit` (`reject`); exactly one explicit, or NudeNet not run: `filters.nsfw.uncertain` (`review`); either suggestive (and no explicit): `nsfw_suggestive` flag. `reject_requires_two_models: false` lets one explicit signal take the `nsfw_explicit` action. No hash screening and no CSAM screening exist (decision 50).

Finish checks: `test_slot.py -- python -m pytest tests/gpu_pass tests/profile -n 2 --basetemp .tmp/b/` once after the last edit; `ruff check` and `ruff format --check` on changed files (exact output quoted); real-adapter CPU smoke on the pinned file; audit table complete.

### Research required before code (planned or answered)

| Question | State |
|---|---|
| Official source, revision, files, sizes, licence of the v3 ONNX weights | Answered: release `v3.4-weights` (tag commit `5bd18dc...`), `320n.onnx` 12,150,158 B, `640m.onnx` 103,538,690 B; repo licence AGPL-3.0 (GitHub API + `LICENSE` of `v3`). **SHA-256: planned (PM download).** |
| Reference preprocessing, label order, post-processing | Answered from `nudenet.py` (branch `v3`, head `6ccc81c`); it is the repository's current source, not proved to be what built the release weights: label order verified against the file in step 1 |
| ONNX metadata: input size, names, output shape, batch axis | Planned (step 1, needs the file) |
| onnxruntime wheels and tags for this platform | Answered: see question 3 (PyPI JSON of 1.31.1) |
| CUDA EP behaviour on Windows with torch cu130; silent fallback; cc 12.0 | Partly answered (docs); rest planned as experiment (installed source + CPU/CUDA smoke) |
| ORT Python API in the installed version (`InferenceSession`, `get_providers`, `SessionOptions`) | Planned: read installed source after install |
| Reuse points in this repo | Answered above (settings, shard, host, stagehash, model.py) |

### Configuration impact

| Setting | Schema / profile source | Class |
|---|---|---|
| Model entry `models.nudenet-320n` / `nudenet-640m`: adapter `onnx_detector`, `source: url`, URL, `revision: sha256:...`, file size and SHA-256, precision, `batch_size`, `vram_gb`, `input` (resize, size = ONNX input size, resample) | existing `_model` rules + new adapter kind in `GPU_ADAPTERS`; both example profiles (dev: `batch_size`, `vram_gb` smoke values) | configurable / artifact-bound (URL, hash, size) |
| `models.<id>.onnx.provider` (`cpu` or `cuda`), `onnx.intra_op_threads` | new, required for `onnx_detector`, refused for other adapters; both profiles | configurable |
| `gpu_pass.heads.nudenet.enabled`, `.model` | `profile/model.py`, `settings.py` | configurable |
| `gpu_pass.heads.nudenet.class_levels` (class -> `ignore` / `suggestive` / `explicit`) | new; level names protocol-bound, class keys checked against the artifact at load; example maps the 18 classes (an example choice, not a threshold) | configurable data mapping |
| `gpu_pass.heads.nudenet.run_on` (`all` or `nsfw_level_at_least` + `min_nsfw_level`, sentinel `fit_from_gt`) | new | configurable |
| `filters.nsfw.nudenet_cuts` (suggestive, explicit) | new in `profile/model.py` and `reads.py`, `fit_from_gt` | threshold: sentinel until T-022 (R-004) |
| Output signals `nudenet_suggestive`, `nudenet_explicit` | `contracts/README.md` | protocol-bound |
| ORT session: execution provider chosen by the profile, device id from the pass device, no silent fallback | adapter | configurable / safety-bound (no fallback) |
| Literals: score range [0, 1] check, `4` box columns of the YOLOv8 output, 18 class count | adapter | protocol-bound / artifact-bound (count read from the file) |
| Dropped literals: reference 0.2 / 0.25 / 0.45 thresholds | not used (per-class maximum) | n/a |
| Libraries: `onnxruntime` (CPU) in `requirements-cpu.txt`; GPU swap documented | `docs/dependencies-and-environments.md`, stage hash `ADAPTER_LIBRARIES` | configurable |

Status: Step 0 approved by the PM (answers 1 to 6 of the QA FEEDBACK message); build in progress.

## Steps (build, 2026-11-12)

- **Step 1 (done):** `onnxruntime==1.31.1` and `onnx==1.23.2` installed into the main `.venv` (CPU build, `--only-binary`). ONNX metadata of both PM files read from `models/nudenet/` in the main checkout (read only): both carry Ultralytics metadata `names` (a Python-dict literal, 18 classes in the reference order), `imgsz` [320, 320] / [640, 640], `stride` 32, `batch` 1, license AGPL-3.0 (the file's own), version 8.2.46; graph: input `images` [batch, 3, height, width] float, output `output0` [batch, 22, candidates] (2100 at 320); a real CPU run on a gray input returned (1, 22, 2100) and (3, 22, 2100), class scores in [0, 3e-3] (sigmoid already). SHA-256 and sizes of both files equal the PM's record.
- **Step 2 (done):** settings and schema: `onnx_detector` adapter kind, `models.<id>.onnx.{provider,intra_op_threads}`, `gpu_pass.heads.nudenet.{enabled,model,class_levels,run_on.{mode,min_nsfw_level}}`, `filters.nsfw.nudenet_cuts.{suggestive,explicit}`; cross rules (cuts order, zero `vram_gb` only for the cpu provider); both example profiles; `contracts/schemas/profile.v0.schema.json` regenerated with `python -m curation.profile.export --dir contracts/schemas --write` (the project's own generator).
- **Step 3 (done):** adapter `src/curation/gpu_pass/adapters/onnx_detector.py`; shard: gate, class-mapping check, two level signals; stage hash entries.
- **Step 4 (done):** tests `tests/gpu_pass/test_t008c_nudenet.py`, `test_t008c_onnx_adapter.py`, `tests/profile/test_t008c_profile.py`; doubles and helpers extended (additive). First targeted run: 78 passed (gpu_pass new files). Profile suite running (slow, about 10+ min).
- **Step 5 (in progress):** docs (S2, S5, contracts done), notes N157/N158, N035 update, implementation-notes, dependencies doc; requirements pins done (`requirements-cpu.txt`: onnxruntime, flatbuffers, protobuf; `requirements-tooling.txt`: onnx, ml_dtypes). Then: mutants (3 to 6), the final one-time runs of `tests/gpu_pass` and `tests/profile` through `test_slot.py`, ruff/mypy, config audit table, handoff. NO GPU job; tell the PM before any.
- **Step 5 progress (2026-11-12, after the first final run):** mutants (scratch copy `.tmp/t008c/mut`, 2 new test files): M1 gate `>=` to `>` KILLED, M2 max to min KILLED, M3 provider check removed KILLED, M4 explicit-class check removed KILLED, M5 range bound loosened SURVIVED then KILLED after the boundary test was added, M6 run mode out of the hash KILLED, M7 mapping check dropped KILLED. CPU smoke of the real adapter on the PM's two pinned files with synthetic images (`.tmp/t008c/smoke_cpu.py`): both load through `ModelHost` (SHA-256 verified), `out (3, 18) float32`, scores 1e-6 to 9e-3, `peak_vram None`, host closed with no adapter loaded. First combined run (`tests/gpu_pass` + 6 profile modules, `-n 2`, 42 min): 1502 passed, 9 failed, 6 skipped. The 9 failures, all mine, to fix: (a) `test_adapters.py::test_the_factory_builds_the_class_of_the_registry_kind...` lists the adapter kinds (add `onnx_detector`); (b) `test_adapters_tiny.py` spawned workers: "worker 1 died with the shard in progress" (investigate: to check whether it is load-related or my change); (c) my profile test used the invalid mode `inspect` (use `score`); (d) 6 `test_schema_export` failures: the generated `profile.v0.schema.json` lacks the cross rule `vram_zero_only_for_cpu_onnx` added after the first export (regenerate with the project's generator). ruff check and format clean; mypy clean on 47 files (before the last test edit).
- **Fixes after the first run (2026-11-12):** (a) adapter-kind set now includes `onnx_detector`; (c) my profile test uses mode `score`; (d) `profile.v0.schema.json` regenerated with the project exporter; (b) `test_adapters_tiny` spawned-worker test failed twice ("worker 1 died with the shard in progress": once in the combined run, once alone at 147 s) and then PASSED twice with no source change (68 s, 56 s); the nudenet head is disabled in that registry; cause undiagnosed, treat as flaky until a CI run says otherwise. Re-run once after the last edit: `test_adapters.py`, `test_t008c_profile.py`, `test_schema_export.py`, `test_examples_and_modes.py` = 439 passed; ruff check and format clean; mypy clean on 136 files. Scratch cleaned (kept: `.tmp/t008c/mut.log`, smoke script, `.tmp/b/*.log`). The Completion report and Handoff sections below are NOT yet filled in (usage limit reached): the PM can copy them from the final reply.
- Decisions taken (PM decision pending user review): base example profile also uses `run_on.mode: all`; example class mapping (exposed genitals, anus, breast, buttocks = explicit; covered ones = suggestive; rest ignore); `intra_op_threads: 4` example; the model folder is given (`path: models/nudenet`) because the PM's layout is not the default folder; precision refused unless fp32; detector input refuses mean/std and resize none/short_side.

## Completion report

- **Work completed (Part 1, build; no GPU):** NudeNet v3 as the second NSFW model of S2c: `onnx_detector` adapter (onnxruntime, no `nudenet` package), `gpu_pass.heads.nudenet` head (class-to-level map, run modes `all` / `nsfw_level_at_least`), rows `nudenet_suggestive` and `nudenet_explicit`, `filters.nsfw.nudenet_cuts` (`fit_from_gt`), both example profiles, profile schema regenerated, S2/S5/contracts/dependencies docs, N157, N158, N035, implementation-notes. S5 combination is a specification only (`src/curation/flags/` not merged).
- **Result and evidence:** `tests/gpu_pass` + 6 profile modules, first run: 1502 passed, 9 failed, 6 skipped (42 min). 8 failures fixed; the 9th (`test_adapters_tiny` spawned-worker test) failed twice then passed twice with no source change (flaky, cause undiagnosed). After the last edit: `test_adapters.py`, `test_t008c_profile.py`, `test_schema_export.py`, `test_examples_and_modes.py` = 439 passed; ruff check and format clean; mypy clean (136 files). Mutants: 7, all killed (M5 after a boundary test). CPU smoke of the real adapter on the PM's two pinned files with synthetic images: SHA-256 verified, out (3, 18) float32, scores 1e-6 to 9e-3.
- **Important changes and reasons:** additive edits to shared `settings.py`, `profile/enums.py`, `model.py`, `rules.py`, `reads.py`, example profiles (PM rebases after T-020a). Decisions pending user review are listed under Steps (example mapping, `run_on.mode: all`, threads 4, `path: models/nudenet`, fp32 only, centred pad deviation unmeasured).
- **Problems, risks and remaining work:** no known-content hash list and no CSAM screening (R-009); the NSFW models flag, agent review judges. `not_run` for Part 1: Linux/CI, the full `tests/profile` suite (affected modules only), padding-parity experiment, S5 code. Flaky spawned-worker test to re-check in CI. Part 2 (CUDA smoke) is recorded below.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Official source, release, sizes, licence | GitHub API `/releases`, `/repos/notAI-tech/NudeNet`, `LICENSE` of branch `v3` (N157) | raw JSON and file | release `v3.4-weights` (tag commit `5bd18dc...`), `320n.onnx` 12,150,158 B, `640m.onnx` 103,538,690 B, no digest in the API, licence AGPL-3.0 (PyPI says MIT) | source-verified |
| SHA-256 of the files | PM's download `models/nudenet/*.onnx` (main checkout), hashed again by the agent | read raw | `c15d8273...1f0f` (320n) and `04fe3d77...34eb` (640m), equal to the PM's record | experiment |
| Class names, trained size, graph shapes, score range | the two ONNX files (`onnx.load`, onnxruntime 1.31.1 CPU run) (N157) | read raw | `names` (18 classes) and `imgsz` in the file's metadata; input `[batch, 3, h, w]` float dynamic; output `[batch, 22, candidates]`; batch 1 and 3 run; scores in [0, 1] on gray inputs | experiment |
| Reference pre- and post-processing | `nudenet/nudenet.py`, branch `v3`, head `6ccc81c` (N157) | raw | bottom/right black pad, resize, /255, RGB; thresholds 0.2, NMS 0.25 / 0.45 (not used here) | source-verified |
| onnxruntime wheels and tags | PyPI JSON of `onnxruntime` and `onnxruntime-gpu` 1.31.1 (N158) | raw | cp311/cp312 win_amd64 and manylinux_2_28 x86_64 for both builds; GPU wheel CUDA 13.0 by default (docs) | source-verified, documented |
| CUDA provider on Windows with torch cu130; silent fallback; cc 12.0 | ORT CUDA EP page (N158) | summary | `preload_dlls` searches torch's `lib` first; Blackwell and the failure behaviour are not stated | documented (rest not run: GPU) |
| ORT API used: `InferenceSession(path, sess_options, providers)`, `get_providers`, `get_available_providers`, `get_modelmeta().custom_metadata_map`, `SessionOptions.intra_op_num_threads`, input/output `.shape` and `.type` | installed onnxruntime 1.31.1 | exercised by `test_t008c_onnx_adapter.py` and the CPU smoke | all behave as used | experiment |
| Reuse points | `settings.py`, `shard.py`, `host.py`, `stagehash.py`, `profile/model.py`, `rules.py` | read | as in Step 0 | source-verified |

### Configuration audit

Tests: `tests/gpu_pass/test_t008c_nudenet.py` (G), `tests/gpu_pass/test_t008c_onnx_adapter.py` (A), `tests/profile/test_t008c_profile.py` (P).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Adapter kind | `models.<id>.adapter: onnx_detector` | enum `GPU_ADAPTERS`; slot `nudenet` needs it | both profiles | G `test_t008c_..._refused_naming_the_key[nudenet.model=freepik-nsfw]` | protocol-bound |
| Model identity (URL, `sha256:` revision, file, size, hash) | `models.nudenet-320n/640m.{repository,revision,files}` | url source rules of `_model`, one file | example | verified by the host before load (existing `test_models_files`); smoke hash check on the real files | artifact-bound |
| Model folder | `models.<id>.path` | `project_dir`, never downloaded into | `models/nudenet` | existing path tests | configurable |
| Execution provider | `models.<id>.onnx.provider` (`cpu`, `cuda`) | enum; required for the adapter, refused for others; cuda refused on `gpu_pass.compute: cpu`; refused when the build lacks it or did not load | cpu | G override `provider=cuda`; refusals `provider=tpu`, `onnx` on another adapter, cuda on compute cpu; A `..._not_offer`, `..._never_replaced_by_the_cpu` | configurable |
| CPU threads | `models.<id>.onnx.intra_op_threads` | integer >= 1 | 4 | G override 7; refusal 0; A spy shows 3 reach `SessionOptions` | configurable |
| Declared VRAM | `models.<id>.vram_gb` | > 0, or 0 only with provider cpu (settings and cross rule) | dev: 0 | G override 0.5; refusal `0.0` with cuda; P zero needs cpu | configurable |
| Precision | `models.<id>.precision` | `fp32` only for the adapter | fp32 | G refusal `fp16` | artifact-bound |
| Input size and resize | `models.<id>.input.{resize,size,resample,mean,std}` | squash or pad, size = file's `imgsz`, mean/std null | pad 320 / 640 | G override size 32 and `squash`; refusals mean, std, `none`, `short_side`; A size must equal `imgsz` | configurable / artifact-bound |
| Head switch and model | `gpu_pass.heads.nudenet.{enabled,model}` | bool; key of `models` with adapter `onnx_detector` | true, `nudenet-320n` | G `enabled=False`; P model 640m; refusals `yes`, `ghost`, wrong adapter | configurable |
| Class to level map | `gpu_pass.heads.nudenet.class_levels` | non-empty map, levels `ignore/suggestive/explicit`, one explicit, names equal the file's classes (at load) | 18-class example | G override new map; refusals `{}`, list, bad level, no explicit, empty name; G mapping check (not mapped / not in file) | configurable (levels protocol-bound) |
| Where it runs | `gpu_pass.heads.nudenet.run_on.{mode,min_nsfw_level}` | enum; null with `all`; number >= 0 or sentinel (refused at run) with `nsfw_level_at_least`; needs `nsfw_level` head | `all`, null | G overrides gated 1.5 and 0; pass test gates by the classifier level; refusals mode, non-null with all, null/negative/bool/sentinel/missing, no classifier head | configurable |
| NudeNet cut points | `filters.nsfw.nudenet_cuts.{suggestive,explicit}` | number in [0, 1] or `fit_from_gt`; suggestive <= explicit (rule) | `fit_from_gt` | P overrides 0.2 / 0.95; refusals above 1, below 0, reversed, missing | threshold: sentinel until T-022 (R-004); read by S5 (not built) |
| Signals `nudenet_suggestive`, `nudenet_explicit` | `contracts/README.md` | fixed names | n/a | G pass test | protocol-bound |
| Score range check [0, 1], 4 box values, input rank 4, 3 channels, output rank 3 | adapter | contract errors | n/a | A `class_maxima` test | protocol-bound |
| Class count (18) | read from the file's `names` | graph output must be `4 + n` | n/a | A refusals (names vs graph) | artifact-bound |
| Reference literals 0.2 / 0.25 / 0.45, per-class weights | not used | n/a | n/a | n/a | none (dropped, N157) |
| Stage hash | `hash_view`: onnx provider, class map, run mode, gate | n/a | n/a | G hash tests (changes with map, mode, provider, size; not with threads, batch size) | n/a |
| `CODE_VERSION` | unchanged (`gpu_pass.v1`): no old table layout or formula changed | n/a | n/a | n/a | safety-bound |

## Part 2: CUDA smoke (2026-11-12, decision 151)

- **Profile hash gate:** no profile SHA-256 was recorded in this task file before today, so none could be compared; recorded before the run: `configs/curation.example.yaml` `5fa2ba05e9068965666afd40ab92afd6f7e9b75274f906321be8b14beaf1348c`, `configs/curation.dev.example.yaml` `9597ad40e821d51824688d4b159027de300b1ec5502078468e0682ad950db97d`. The smoke builds its two model entries from the example profile (`nudenet-320n`, `nudenet-640m`) with `onnx.provider: cuda` and `vram_gb: 1` (a test override, not a profile change); the model files are verified by the host (size, SHA-256).
- **Preflight (own record, no `scripts/gpu_preflight.py`):** `nvidia-smi` before the swap: GPU 0 RTX 5070 Laptop, 0 MiB of 8151 MiB used, no compute process, driver 616.92.
- **Research (N158 updated):** `onnxruntime-gpu 1.31.1` requires (PyPI JSON `requires_dist`, source-verified) python >= 3.11, extras `cuda`: nvidia-cuda-nvrtc ~=13.0, nvidia-cuda-runtime ~=13.0, nvidia-cufft ~=12.0, nvidia-curand ~=10.0, extra `cudnn`: nvidia-cudnn-cu13 ~=9.0; ORT CUDA page (documented): PyPI GPU wheel built with CUDA 13.0 and cuDNN 9.x, "compatible with PyTorch for CUDA 13.x"; the page does not mention Blackwell (cc 12.0) or what a failed provider load does. The `.venv` torch `2.14.0+cu130` ships `cudart64_13`, `cublas64_13`, `cudnn64_9`, `cufft64_12`, `curand64_10`, `nvrtc64_130_0` in `torch/lib` (experiment, file listing): the majors match.
- **Install (main checkout `.venv`, `PIP_CACHE_DIR` under the worktree `.tmp/pipcache`, `--only-binary`):** `python -m pip uninstall -y onnxruntime` then `python -m pip install onnxruntime-gpu==1.31.1` (168.1 MB), exit 0; `import onnxruntime` works, version 1.31.1, `get_available_providers()` = `['TensorrtExecutionProvider', 'CUDAExecutionProvider', 'CPUExecutionProvider']`. For `requirements-gpu`: `onnxruntime-gpu==1.31.1` replaces `onnxruntime==1.31.1` (same import name, never both); the PM reconciles with T-011b. Requirements files not edited.

- **First GPU attempt failed, correctly refused:** ORT's CUDA provider did not load (`onnxruntime_providers_cuda.dll` depends on `cublasLt64_13.dll`, found only in the torch `lib` folder, which a plain import does not search) and the session silently ran on the CPU; the adapter's check raised `ModelLoadError: CUDAExecutionProvider was requested but the session runs on ['CPUExecutionProvider']`. That is the no-silent-fallback rule working on real hardware. Experiment (`.tmp/t008c/prov2.py`, tiny session on 320n): `onnxruntime.preload_dlls()` fixes it, and so does importing torch first. **Fix (source change, after the green build):** the adapter calls `ort.preload_dlls()` before creating a CUDA session (not for cpu); new test `test_t008c_the_cuda_dlls_are_preloaded_before_a_cuda_session_and_only_then`; re-run of `test_t008c_onnx_adapter.py` + `test_t008c_nudenet.py`: 78 passed, 1 skipped (the "build does not offer CUDA" test skips on the GPU wheel); ruff and mypy clean on the changed files.
- **Smoke (script `.tmp/t008c/smoke_gpu.py`, log `.tmp/t008c/smoke_gpu.log`):** one shard = 27 images (23 jpg + 4 webp) of the gold folder `dataset/real_dataset/Guoc_moc` (read only, numbers only, nothing displayed), 512 px JPEG thumbnails, batch 8, real `ModelHost` (size and SHA-256 verified), real `prepare`. The scenario thumbnail shards do not exist in this repository (no S1 run), so the adapter level was exercised, not a full S2 pass.
  - Provider used: `session.get_providers()` = `['CUDAExecutionProvider', 'CPUExecutionProvider']` for both models (CPU is ORT's trailing entry; the first is CUDA; the adapter refuses otherwise).
  - Parity with the CPU provider on the same inputs: 320n max abs diff 9.5e-4 (mean 3.3e-5), per-level max diff 5.7e-4 suggestive / 2.9e-4 explicit; 640m max abs diff 2.8e-4 (mean 1.0e-5), level diff 2.6e-4 / 2.8e-4. The pre-declared tolerance was 1e-2 absolute (ORT's CUDA provider uses TF32 convolutions by default, a 10-bit mantissa; scores are sigmoids in [0, 1]); the measured error is 10 to 35 times smaller; maxima equal to 3 decimals (0.594 and 0.805).
  - Time per image (27 images, after one warm-up run, 8 per batch; the timing includes the CPU `prepare` step of each image, so it is end-to-end per image for the adapter): 320n 6.2 ms, 640m 21.9 ms; model load 0.83 s and 0.74 s.
  - Peak VRAM (nvidia-smi polled every 50 ms, baseline 0 MiB): 320n 390 MiB, 640m 2186 MiB (process total, including the CUDA context); the adapter reports `peak_vram_mb` None (ORT memory is invisible to torch), so `vram_gb` in the profile is a declared value: the measured numbers support `vram_gb` 0.5 (320n) and 2.5 (640m) as declared budgets (PM decision pending user review; not changed in the example profiles, which hold cpu with 0).
  - Teardown: host closed, no adapter loaded; 118 and 120 MiB were still held by the live process (CUDA context) until it exited; after exit `nvidia-smi` reads 0 MiB used and no compute process (equal to the baseline 0 MiB). No process of mine remained; no other process was started.
- **Not run:** a full S2 pass on GPU with the NudeNet head enabled (needs S1 thumbnails), multi-GPU, Linux CUDA, TensorRT provider (listed by ORT, untested), the 640m on a batch above 8, a paid call (none).

## Handoff

- **Current status:** build complete; CUDA smoke passed for 320n and 640m (provider CUDA, parity within 1e-3, VRAM back to 0 MiB). The main `.venv` now holds `onnxruntime-gpu 1.31.1` (CPU build removed): other workers that import `onnxruntime` get the GPU wheel (CPU provider still works).
- **What was already done:** build, tests, mutants, CPU and CUDA smoke, adapter fix (`preload_dlls`) with its test, docs, N158, scratch cleaned, no Git writes.
- **What the next agent must do:** PM rebases onto T-020a, adds the `models/README.md` row, reconciles the GPU requirements text (`onnxruntime-gpu==1.31.1` replaces `onnxruntime==1.31.1`, never both) with T-011b, decides the declared `vram_gb` values (0.5 / 2.5 suggested), re-checks the flaky spawned-worker test in CI; a full S2 pass with the head enabled needs S1 thumbnails.
- **What must not be repeated:** re-asking the six settled answers; running the full suite in the worktree; regenerating the schema without `test_schema_export.py`; using explicit images; installing both onnxruntime builds.

## AUTO PROGRESS 2026-11-12T09:45:20+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t008c):
  - `## t008c`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/README.md`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M docs/dependencies-and-environments.md`
  - `M docs/implementation-notes.md`
  - `M docs/note/N035-nudenet.md`
  - `M docs/note/README.md`
  - `M docs/stages/S2-gpu-pass.md`
  - `M docs/stages/S5-soft-flags.md`
  - `M pyproject.toml`
  - `M requirements-cpu.txt`
  - `M requirements-tooling.txt`
  - `M src/curation/gpu_pass/adapters/__init__.py`
  - `... 19 more lines`
- last changed files: `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/tasks/active/T-008c-nudenet-second-nsfw.md`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/.tmp/t008c/mutate.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/tests/gpu_pass/test_t008c_onnx_adapter.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/tests/gpu_pass/test_gpu_smoke.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/tests/gpu_pass/test_t008c_nudenet.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/pyproject.toml`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/.tmp/t008c/smoke_cpu.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/src/curation/gpu_pass/adapters/onnx_detector.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/docs/implementation-notes.md`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t008c/docs/dependencies-and-environments.md`
- last assistant text: Saving progress to the task file first, then fixing the 9 failures.
