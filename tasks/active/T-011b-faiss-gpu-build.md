# T-011b: faiss GPU build chosen through the profile

## Task brief

- **Task name:** T-011b (decision 146): support the GPU build of faiss for the S4 candidate search, chosen by `dedup.candidate_search.compute: gpu` with GPU ids from the profile ([docs/stages/S4-dedup.md](../../docs/stages/S4-dedup.md), [N135](../../docs/note/N135-faiss-and-numpy-facts-for-s4.md)). R-IDs: R-005, R-030.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** small feature plus dependency research and a dev-GPU smoke; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: dependency resolution per platform, no silent fallback, GPU lifecycle.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created.
- **What was already done:** `src/curation/dedup/search.py:119` already moves the index to the configured GPUs when `compute` is `gpu` and refuses on a CPU-only build; the CPU build `faiss-cpu` is pinned in `requirements-cpu.txt` (T-011).
- **Expected output:** a verified, per-platform answer (Windows dev machine, Linux server) on which faiss GPU build installs into the project `.venv` with the project's CUDA and torch, recorded in a note; the GPU dependency profile carries it where it installs (never a fabricated lockfile, never a system or conda install); the example profiles state the `compute` value that matches each environment profile, with the mismatch found by the demo (`configs/curation.example.yaml` sets `gpu` while CI installs the CPU build) resolved and explained; a dev-GPU smoke of the GPU index when installable, else `not_run` with the reason.
- **Constraints and security cautions:** install only into the project `.venv`; no system tools; the GPU smoke follows `gpu-live-run` with the VRAM check before and after and the peer notices (decisions 145, 149); never touch `.secrets/`.
- **What must not be repeated:** a silent CPU fallback; claiming a wheel exists without reading the package index for the exact platform tag.
- **Ignored evidence paths:** None.

### Research required before code

- The package index entries (names, versions, platform tags, CUDA versions) of every faiss GPU distribution, read raw for `win_amd64` and `manylinux x86_64` with Python 3.12.
- Compatibility with the installed torch CUDA 13.0 build (decision 123) and with numpy in `.venv`.
- faiss GPU limits that the profile rule `dedup_search_limits` relies on (k and nprobe at most 2048), read from the installed version's source or docs.

### Configuration impact

To be completed in Step 0.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
