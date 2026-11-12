# T-011b: faiss GPU build chosen through the profile

## Task brief

- **Task name:** T-011b (decision 146): support the GPU build of faiss for the S4 candidate search, chosen by `dedup.candidate_search.compute: gpu` with GPU ids from the profile ([docs/stages/S4-dedup.md](../../docs/stages/S4-dedup.md), [N135](../../docs/note/N135-faiss-and-numpy-facts-for-s4.md)). R-IDs: R-005, R-030.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** small feature plus dependency research and a dev-GPU smoke; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: dependency resolution per platform, no silent fallback, GPU lifecycle.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** Step 0 written 2026-11-12, research done (no install, no GPU job, no Git write); STOPPED for the PM's answers to Q1-Q5. No code, requirements, profile or note file changed yet.
- **What was already done:** `src/curation/dedup/search.py:119` already moves the index to the configured GPUs when `compute` is `gpu` and refuses on a CPU-only build; the CPU build `faiss-cpu` is pinned in `requirements-cpu.txt` (T-011).
- **Expected output:** a verified, per-platform answer (Windows dev machine, Linux server) on which faiss GPU build installs into the project `.venv` with the project's CUDA and torch, recorded in a note; the GPU dependency profile carries it where it installs (never a fabricated lockfile, never a system or conda install); the example profiles state the `compute` value that matches each environment profile, with the mismatch found by the demo (`configs/curation.example.yaml` sets `gpu` while CI installs the CPU build) resolved and explained; a dev-GPU smoke of the GPU index when installable, else `not_run` with the reason.
- **Constraints and security cautions:** install only into the project `.venv`; no system tools; the GPU smoke follows `gpu-live-run` with the VRAM check before and after and the peer notices (decisions 145, 149); never touch `.secrets/`.
- **What must not be repeated:** a silent CPU fallback; claiming a wheel exists without reading the package index for the exact platform tag.
- **Ignored evidence paths:** None.

### Research required before code

- The package index entries (names, versions, platform tags, CUDA versions) of every faiss GPU distribution, read raw for `win_amd64` and `manylinux x86_64` with Python 3.12.
- Compatibility with the installed torch CUDA 13.0 build (decision 123) and with numpy in `.venv`.
- faiss GPU limits that the profile rule `dedup_search_limits` relies on (k and nprobe at most 2048), read from the installed version's source or docs.

### Research answers (read raw 2026-11-12; PyPI JSON and simple index, upstream INSTALL.md and wiki, `pip --dry-run`)

| # | Question | Finding | Class |
|---|---|---|---|
| 1 | faiss GPU distributions on PyPI, Python 3.12 | `faiss-gpu` 1.16.0 (uploaded 2026-11-10 with `faiss-cpu` 1.16.0; project URLs and author are Meta/facebookresearch/faiss, MIT; one file `cp310-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64`, 137 MB, classifier CUDA 12, Linux only; requires `numpy>=1.25`, `packaging`, `nvidia-cuda-runtime-cu12<13,>=12.6`, `nvidia-cublas-cu12<13,>=12.6`, `nvidia-curand-cu12<11,>=10.3.7`). Third party `faiss-gpu-cu12` and `-cu11` (Di-Is, MIT; latest 1.14.1.post1; cp310-cp313 `manylinux_2_17_x86_64`; `numpy<3,>=2`; cu12 needs `nvidia-cuda-runtime-cu12>=12.1.105`). `faiss-gpu-cu13`: HTTP 404 (does not exist). `faiss` 1.5.3 is a stale sdist. **No release of any of them has a `win_amd64` (or macOS) wheel**: `pip install --dry-run --no-deps --only-binary=:all: --platform win_amd64 --python-version 3.12` gives "No matching distribution" for `faiss-gpu==1.16.0` and `faiss-gpu-cu12`; the same command for `manylinux_2_28_x86_64` gives "Would install faiss-gpu-1.16.0". Upstream INSTALL.md (main, 1.16.0): GPU build is conda, Linux x86-64 only, CUDA 11.4/12.1, plus `faiss-gpu-cuvs` (conda, CUDA 13.2, Linux). The pip publisher identity of `faiss-gpu` is inferred from the metadata, not proven | documented (PyPI index, upstream docs) and experiment (dry-run) |
| 1b | Shares the `.venv` with torch 2.14.0+cu130 (decision 123)? | **Windows: moot, nothing installs.** Linux: the wheel links the CUDA 12 runtime, installed as separate `nvidia-*-cu12` packages beside torch's cu13 libraries (different package and soname names), numpy 2.4.6 satisfies both numpy bounds. Whether two CUDA runtimes load in one process, and whether the wheel contains kernels for the server's GPU architecture (not on the index page), is **unverified** and needs a Linux GPU | assumption; not_run |
| 2 | faiss GPU limits | wiki Faiss-on-the-GPU: "`k` and `nprobe` must be <= 2048 for all indices"; v1.16.0 `DeviceDefs.cuh` has `GPU_MAX_SELECTION_K 2048` (1024 only for old CUDA); `index_cpu_to_gpus_list(index, co=None, gpus=None, ngpu=-1)` in v1.16.0 python wrapper (our call `gpus=ids` is valid) | documented, source-verified (raw files, not the installed build: the installed build is CPU-only) |
| 3 | `requirements-*.txt` today | `requirements-cpu.txt` carries `faiss-cpu==1.16.0` and `packaging==26.3`, and is installed by CI; `requirements-gpu.txt` starts with `-r requirements-cpu.txt`. A GPU faiss line added there would install BOTH wheels on Linux; both provide the top-level `faiss` package, so the files overwrite each other (conflict, order-dependent) | source-verified (files); the overwrite is an inference, to be proven by the dry-run report |

### Step 0

**Unknowns and failure modes**

1. Windows dev machine: no faiss GPU wheel exists, so the "smoke-tested on the dev GPU" part of decision 146 cannot be done there. Building from source or WSL/conda would be a system install or a non-project environment (AGENTS section 4), refused.
2. Both builds installed at once (`-r requirements-cpu.txt` inside the GPU profile): the last writer wins, silently. The refusal in `FaissIndex` covers only a CPU build, not a mixed install.
3. `FaissIndex.__init__` trains and fills the whole CPU index before it checks for GPU support (`search.py:105-126`): a GPU request on a CPU build wastes the full build first, then refuses. The check must come first.
4. `ParameterSpace().set_index_parameter(index, "nprobe", ...)` is called on the already moved GPU index (`search.py:128`); a plain `ParameterSpace` may not handle GPU or replica/shard wrappers, and the `RuntimeError` branch would then wrongly say "no nprobe". Safer: set `nprobe` on the CPU index before cloning (the cloner copies it). Unverified without a Linux GPU.
5. `index_cpu_to_gpus_list` with several ids replicates by default (`co=None`): a hidden deployment default (full index per GPU, VRAM x N) that the profile does not state. The GPU copy holds float32 vectors (about `n x dim x 4` bytes plus temp memory) and must fit `runtime.vram_budget_gb`; today nothing checks it.
6. Single key `compute` drives both the exact engine (numpy or torch) and faiss: on the dev machine `compute: cpu` means the exact engine below `exact_below_occurrences` is numpy on CPU, not torch on the GPU.
7. The wheel's CUDA 12 runtime next to torch's cu13 libraries and its GPU architecture coverage are unverified (Linux, not_run here).

**Questions (ranked, with proposals)**

1. Windows has no faiss GPU wheel (any distribution, any release). Proposal: accept; the dev machine keeps `faiss-cpu` and `compute: cpu` for S4; the dev-GPU faiss smoke is `not_run` with this reason; Linux GPU evidence comes from a user-run Linux GPU server (R-040 run guide), `not_run` in CI.
2. Where does the GPU line go? Proposal: split `requirements-cpu.txt` into `requirements-base.txt` (everything except faiss) plus `requirements-cpu.txt` = `-r base` + `faiss-cpu==1.16.0`; `requirements-gpu.txt` = `-r base` + torch stack + `faiss-gpu==1.16.0 ; sys_platform == "linux" and platform_machine == "x86_64"` + `faiss-cpu==1.16.0 ; sys_platform == "win32"` (Windows GPU profile keeps CPU faiss). CPU and GPU faiss are never both listed for one platform; CI still installs `requirements-cpu.txt`, so `ci.yml` needs no change. Pin `faiss-gpu` 1.16.0 (same version as `faiss-cpu`, Meta project URLs) over the third-party `faiss-gpu-cu12` 1.14.1.post1.
3. One key or two? Proposal: keep the single `dedup.candidate_search.compute` (decision 146 names it); on the dev machine the exact engine below the size is then numpy on CPU, which is cheap there (small n). Dropped alternative: a second `index.compute` key so exact-torch and faiss-cpu can mix, at the cost of a schema change in every profile.
4. Example profiles. Proposal: `curation.example.yaml` stays the GPU-server template (`compute: gpu`, comment naming the Linux `faiss-gpu` build); `curation.dev.example.yaml` overrides `dedup.candidate_search.compute: cpu` with the reason (Windows, `faiss-cpu`); a CPU/CI-style example is added only if a test or the demo needs one. No fallback is added: a GPU request on a CPU build still refuses (before any index work, see failure mode 3).
5. Multi-GPU layout. Proposal: add a required `dedup.candidate_search.index.gpu_layout: replicate | shard` (checked only when `compute` is `gpu`) instead of the hidden `co=None` default, and a refusal when the float32 index exceeds `runtime.vram_budget_gb`. Narrower alternative: only document the replicate default (a hidden default: counts as a defect under section 5).

**Plan (after approval; finish line = the checks below)**

1. `search.py`: capability check first; `nprobe` on the CPU index before cloning; layout option; VRAM estimate refusal. Tests `tests/dedup/test_t011b_*.py` with a labelled fake `faiss` module (no GPU here): refusal before any train/add, ids and layout passed through, nprobe set before clone, 2048 and VRAM refusals.
2. Requirements split and `docs/dependencies-and-environments.md`; N155 (faiss GPU distribution matrix per platform tag, with the dry-run commands) and N156 (GPU API semantics: limits, `index_cpu_to_gpus_list`, nprobe on GPU) if Q5 is accepted; update N135 rows 2, "Not verified" and row 8.
3. Example profiles (Q4), schema/rule edits and `tests/profile/test_t011b_*.py` (override: `compute` cpu/gpu, ids; refusal: unknown layout).
4. One Linux resolver check: `pip install --dry-run --report` into `.tmp/` for `manylinux_2_28_x86_64`, Python 3.12, torch cu130 plus `faiss-gpu`, recorded in N155 (no install, no GPU).
5. Finish checks: `test_slot.py -- python -m pytest tests/dedup tests/profile -q` (changed modules) once after the last edit, ruff check and format. `not_run`: faiss GPU index on any GPU (no Windows wheel; no Linux GPU here), CI. CI proposal for the PM: an optional step on both runners, `pip install --dry-run --no-deps --only-binary=:all: --platform manylinux_2_28_x86_64 --python-version 3.12 faiss-gpu==1.16.0`, so the Linux wheel's existence is checked without a GPU.

### Configuration impact

| Setting | Schema and profile source | Change |
|---|---|---|
| `dedup.candidate_search.compute` (`gpu` or `cpu`) | existing enum, `configs/curation.example.yaml:223`, dev example | unchanged semantics; dev example sets `cpu` (Q4) |
| GPU ids for the faiss index | existing `runtime.gpus` (settings `gpus`); `None` means all visible GPUs | unchanged; test with a non-default list and an id out of range (refusal) |
| `k + 1` and `nprobe` at most 2048 on `gpu` | existing rule `dedup_search_limits` (safety-bound, upstream limit) | unchanged; confirm both refusals have tests |
| multi-GPU layout (Q5) | new `dedup.candidate_search.index.gpu_layout` | added only if Q5 is accepted; else documented as a defect-free default |
| VRAM fit of the GPU index | existing `runtime.vram_budget_gb` | new refusal (Q5) |
| faiss package per environment | requirements files (Q2), not runtime config | `faiss-gpu` only on Linux x86_64 in the GPU profile |
| Retained literals | 2048 limit: safety-bound; float32 4 bytes: protocol-bound | none else added |

## PM answers to Step 0 (2026-11-12, each "PM decision pending user review")

1 Windows keeps `faiss-cpu`, `compute: cpu`, GPU smoke `not_run`; run guide for Linux in the dependencies doc. 2 Requirements split into base, with markers; CUDA 12 beside CUDA 13.0 stated as an open risk. 3 Single `compute` key; tradeoff in implementation-notes. 4 Example profiles; refusal before any train or add; `nprobe` before the clone. 5 Required `gpu_layout` and a labelled VRAM estimate refusal. 6 CI step text in the report only.

## Steps

- Step 1 (code): `FaissIndex` sets `nprobe` on the CPU index, runs `_gpu_plan` (GPU support by `get_num_gpus()`, device ids, layout present, VRAM estimate) before train and add, clones with `GpuMultipleClonerOptions.shard` from the profile. `gpu_layout` added to enums, schema (optional), rule (required on gpu), settings, `contracts/schemas/profile.v0.schema.json` (regenerated in `.tmp`, applied by edit, `--check` clean).
- Step 2 (deps): `requirements-base.txt` new; cpu = base + `faiss-cpu`; gpu = base + faiss by marker + torch stack. Two wheel file lists read over HTTP range (both ship `faiss/`); Linux dry-run with torch cu130 + `faiss-gpu` resolves (host-evaluated markers: limit in N155 row 7).
- Step 3 (profiles, docs, notes): base example `gpu` + `replicate`, dev example `cpu`; N155, N156 new, N135 corrected (`hasattr` is true on the CPU build), README index, dependencies doc with the Linux run guide, S4 stage doc, implementation notes.
- Step 4 (tests): `tests/dedup/test_t011b_faiss_gpu.py` (labelled fake faiss, 25 cases), `tests/profile/test_t011b_gpu_layout.py`; `test_validation.py` now forces `compute: gpu` for the two 2048-limit rows (the dev example is `cpu`) and its compute override row is `gpu`; `dd_helpers.py` carries `gpu_layout`. 7 mutants, all killed (scratch copy, removed).

## Completion report

- **Work completed:** the profile-chosen faiss GPU path (Linux x86_64 only, `not_run` on any GPU), the requirements split, the example profile decision, notes N155/N156, the Linux run guide.
- **Result and evidence:** see Research evidence and the checks below. Checks: ruff check `All checks passed!`, `ruff format --check` `153 files already formatted` (src, tests/dedup, tests/profile), mypy clean on `src/curation/dedup`, `src/curation/profile` and the two new test modules (after one fix); the full run result is in the final line of this section.
- **Important changes and reasons:** a GPU request on a CPU build now refuses before any CPU training (before, after a full build); `nprobe` is set before the clone (the GPU index copies it, N156 row 4); no hidden `co=None` layout default; the VRAM estimate refuses an index that cannot fit (lower bound, labelled).
- **Problems, risks and remaining work:** (1) OPEN RISK, `not_run`: CUDA 12 runtime of `faiss-gpu` beside torch's CUDA 13.0, and kernel coverage for the server GPU (N155 row 8). (2) No faiss GPU behaviour ran anywhere: no Windows wheel, no Linux GPU, CI none; the tests use a labelled fake. (3) The dry-run could not resolve torch's Linux-only requirements on a Windows host. (4) The VRAM estimate is a lower bound, to be compared with a measurement by the run guide. (5) `faiss-gpu` publisher identity inferred from metadata. (6) Noticed, not done: `pyproject.toml` line 3 still says exact versions live in `requirements-cpu.txt` (they now live in `requirements-base.txt` plus the profile files); `tests/gpu_pass/test_data.py` docstring says the same. (7) `index.gpu_layout` is not in the stage hashes (placement, like `compute`).
- **CI change proposed (the PM applies it at the merge):** none is needed for the install (CI still installs `requirements-cpu.txt`; its comment at `ci.yml:110` stays true). Optional step on both runners, after the install step: `- name: faiss GPU wheel still resolves (no GPU needed)` / `run: python -m pip install --dry-run --no-deps --no-cache-dir --only-binary=:all: --platform manylinux_2_28_x86_64 --python-version 3.12 --target .tmp/faiss-gpu-probe faiss-gpu==1.16.0` (pip needs `--target` with `--platform`; with `--dry-run` nothing is written; the same command run here printed "Would install faiss-gpu-1.16.0"). The `win_amd64` variant must fail with "No matching distribution found" and can be a second step that expects the failure (N155 commands).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which faiss GPU distributions exist, for which platform tags | PyPI JSON and simple index of `faiss-gpu`, `faiss-gpu-cu11`, `faiss-gpu-cu12`, `faiss-gpu-cu13`, `faiss`; `INSTALL.md` on `main`; dry-runs (N155 rows 1 to 5) | raw | Only Linux x86_64 wheels; no `win_amd64` wheel of any release; `faiss-gpu-cu13` does not exist | documented, experiment |
| `faiss-cpu` and `faiss-gpu` in one environment | file lists of the two 1.16.0 Linux wheels from the zip central directories (N155 row 6) | raw | Both contain `faiss/__init__.py`, `loader.py`, `swigfaiss.py`, `_swigfaiss.abi3.so`, `libfaiss.so`: they overwrite each other | source-verified |
| Linux resolution beside torch cu130 | `pip install --dry-run --report` (N155 row 7) | raw report | No version clash; `nvidia-*-cu12` 12.9.x brought; Linux-only torch requirements not resolved on a Windows host | experiment (limited) |
| CUDA 12 runtime beside torch's CUDA 13.0, kernel coverage | none read (N155 row 8) | none | unknown | assumption, `not_run` |
| GPU limits, cloner API, layout default, `nprobe` copy, id width, scratch memory | v1.16.0 raw sources and wiki (N156 rows 1 to 7) | raw | as in the note | source-verified |
| What the installed CPU build exposes | probe in the project `.venv` (N156 row 8, N135 row 2 corrected) | run | `index_cpu_to_gpus_list` exists, `get_num_gpus()` 0, `GpuMultipleClonerOptions` absent, `code_size` per factory | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| faiss on CPU or GPU | `dedup.candidate_search.compute` | schema enum, `DedupSettings`; GPU request on a CPU build refused before any index work | base example `gpu`, dev example `cpu` | override: `test_validation` compute `gpu` row, `test_dedup_settings` override row, `test_t011b_base_example_is_the_gpu_template...`; refusal: `tpu` row, `test_t011b_a_gpu_request_on_a_cpu_build_is_refused_before_any_training_or_add` | Configurable |
| GPU ids of the index | `runtime.gpus` (`auto` or a list) | existing loader; ids faiss does not see refused | `[0]` in the dev example | override: `test_t011b_the_profile_gpu_ids_and_layout_reach_the_clone...` (`[2, 0]`), `..._every_visible_device_is_used` (`auto`); refusal: `test_t011b_a_device_id_faiss_does_not_see_is_refused...` | Configurable |
| Layout on several GPUs | `dedup.candidate_search.index.gpu_layout` | schema enum, rule `dedup_search_limits` (required on gpu), `DedupSettings` | `replicate` in the base example, inherited by the dev example | override: `test_t011b_a_layout_is_accepted_and_reaches_the_config` (4 combinations), `test_t011b_the_layout_override_reaches_the_settings`, shard reaches the clone; refusal: `test_t011b_an_invalid_layout_is_refused...` (profile and settings), `test_t011b_a_gpu_profile_without_a_layout_is_refused...`, `test_t011b_a_missing_layout_is_refused_on_gpu...`, hand-built settings test | Configurable (`DEDUP_GPU_LAYOUTS`: protocol-bound) |
| VRAM per device the index may take | `runtime.vram_budget_gb` (existing key, new use) | estimate compared per device before train | `8` in the test profile, `7` in the dev example | override: `test_t011b_the_same_index_fits_when_sharded...` (shard fits, exact budget allowed); refusal: `test_t011b_an_index_above_the_vram_budget_is_refused...`, boundary 0.99 | Configurable |
| `k + 1` and `nprobe` at most 2048 on gpu | rules `dedup_search_limits` | existing rule | n/a | existing rows (now force `compute: gpu`); `k` 2047 accepted | `FAISS_GPU_LIMIT` 2048: safety-bound (library limit, N156 row 6) |
| 8 bytes per stored id in the estimate | none (library default `INDICES_64_BIT`) | n/a | n/a | `test_t011b_the_estimate_is_codes_plus_ids_per_device...` | `GPU_ID_BYTES`: artifact-bound (N156 row 3) |
| `1 << 30` bytes per GiB | none | unit | n/a | the boundary test | protocol-bound (unit) |
| faiss package per environment | `requirements-*.txt`, not runtime config | markers; one faiss per platform | base, cpu, gpu files | `pip --dry-run` (N155); install of the CPU profile unchanged | n/a (dependency, not a literal) |

## Handoff

- **Final test run (once, after the last edit, through `test_slot.py`, `-n 2`):** `tests/dedup tests/profile tests/stages/test_settings.py tests/ground_truth/test_gt_profile.py tests/vlm/test_vlm_secret.py`: **1 failed, 1554 passed, 3 skipped in 2346 s**. The failure is `tests/dedup/test_engines.py::test_a_gpu_compute_without_a_usable_cuda_device_is_refused_not_run_on_the_cpu` (T-011 test, code path untouched by this task): it assumes no visible CUDA device, and the dev `.venv` sees the RTX GPU (`torch.cuda.is_available()` is True; `CUDA_VISIBLE_DEVICES=""` does not hide it on this machine, `-1` does). With `CUDA_VISIBLE_DEVICES=-1` the file's two GPU tests pass (2 passed). Not fixed (out of scope): the test should hide the device itself. No GPU job ran; only `torch.cuda.is_available()` and an unused `TorchExact` construction touched CUDA.
- **Follow-up round (QA feedback, 2026-11-12):** `test_engines.py`: the no-CUDA refusal test now doubles `torch.cuda.is_available` (`monkeypatch`, labelled) and matches "no CUDA device"; a twin test doubles it to True and proves id mapping (`runtime.gpus [1, 0]` gives `cuda:1`, no allocation); the CPU-only faiss test doubles `faiss.get_num_gpus` to 0, so it also holds on a faiss-GPU machine. No real-GPU test was added (it would be a GPU job; none is needed). Sweep of `tests/dedup` and `tests/profile` for GPU-assuming tests: no other one (the rest are settings-only or use the `test_t011b_` fake). Stale pin texts fixed in `pyproject.toml` line 3 and `tests/gpu_pass/test_data.py`. CI dry-run step declined by the PM (run guide stays the evidence path). Checks, with `CUDA_VISIBLE_DEVICES` unset on this GPU machine: `tests/dedup tests/gpu_pass/test_data.py` 191 passed in 232 s; ruff check and `ruff format --check` clean; mypy clean on the two changed test modules. `tests/profile` untouched this round, so not rerun (its last result is the line above).
- **Current status:** built and checked on the Windows dev machine (CPU only); not committed (no Git writes). Nothing installed, no GPU used, no process left running.
- **What was already done:** see Steps; every PM answer 1 to 6 applied.
- **What the next agent must do:** (PM) apply or skip the optional CI step, merge, update `tasks/STATUS.md` and `DECISIONS_INDEX.md`; (user) run the Linux run guide in `docs/dependencies-and-environments.md` on a GPU server and report the output; until then the faiss GPU path is `not_run`.
- **What must not be repeated:** installing `faiss-gpu` or `faiss-cpu` beside the other; claiming the CUDA 12 / 13.0 coexistence works; setting `nprobe` after the GPU move; reading the dry-run resolution as proof of the Linux closure.
