# Project Context Snapshot

Compact authoritative snapshot, 2026-11-10 (documentation release 0.2). Requirements: [REQUIREMENTS.md](REQUIREMENTS.md); plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); day-to-day detail: [STATUS.md](STATUS.md); provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); dispatch rules: [PM_POLICY.md](../.agents/policy/PM_POLICY.md); rules: [../AGENTS.md](../AGENTS.md).

## Objective and scope

- **Product:** a curated, provenance-tracked image dataset for general text-to-image training, built from crawled images of any number and layout (R-037): free-style sources (folder names ignored) and folder-mode sources (each folder a concept, named by an optional text file, a mapping CSV or the folder name; any language). Output: a Parquet or Arrow manifest (`relative_path`, `remove`, `tags`) applied by a separate parallel script.
- **Hardware and platform:** no fixed hardware: one or many GPUs from the profile, VRAM checked before and after every job, independent work in parallel (R-033); models uploaded in advance, runs need no internet. Storage: MinIO and a ReadWriteMany PVC behind the user's web VS Code; the user sets up and deploys everything, the agent never runs kubectl (decision 57)../docs/storage-backends.md)). Dev and smoke tests on the user's RTX 5070 8 GB with Qwen3.5-4B 2-bit GGUF (decision 12, [dev-machine-8gb](../docs/dev-machine.md)). Agents: Claude Code, Codex and Antigravity (`agy`, Gemini 3.8 Flash), all on subscriptions with 5-hour and weekly limits (decisions 24, 28).
- **Design:** a funnel of ten stages plus a ground-truth branch ([architecture](../docs/architecture.md)): decode once, GPU passes over thumbnails, concept scoring against all concepts, duplicate clusters, a router, the configured VLM (the user's backend or a cloud API) on the uncertain band only, agent review, a pure-function policy, a manifest and a separate apply script.
- **Out of scope:** training, cropping, bucketing, captioning, until the user adds them.

## Facts that bind decisions

- Ground truth is the user's labelled `dataset/` (gold); teacher labels are silver; review is done by agent CLIs (R-007, R-034).
- Production model servers are outside this repository: the VLM is reached over HTTP (decision 51).
- Research notes: [docs/note/README.md](../docs/note/README.md); 97 notes, most are agent-read and not re-verified.
- Timing figures are FLOP estimates, not measurements.

## State

Documentation seeded; nothing implemented. Agent tooling rebound to this repository on 2026-11-10 (`.agents/project.json`, `setup_project.py check`). The agy runner scripts are in `scripts/agy-runner/`.
