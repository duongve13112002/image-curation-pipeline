# T-011: S4 duplicate clusters with audit

## Task brief

- **Task name:** T-011, stage S4 of [docs/stages/S4-dedup.md](../../docs/stages/S4-dedup.md): SSCD centering over the corpus, exact, hash (LSH) and embedding (approximate kNN) edges, `dup_edges`, union-find clusters with the chaining guard, `clusters`, and the audit export for experiment A7. The representative choice needs S5 and stays a documented hook here (no placeholder: the column is written when S5 exists, per the contract).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: approximate nearest-neighbour search on GPU, union-find over all inputs, a cluster-size guard.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke only when the PM authorizes it).
- **Current status:** approach note pending (scout), then Step 0.
- **What was already done:** S0 to S2 exist (T-006, T-007, T-008, merged): `content_id`, `phash144` (S1), the L2-normalised raw SSCD descriptor in fp16 per shard (S2b, decision 120: centering moved to S4), resumable shard state, the storage layer (T-005a).
- **Expected output:** the S4 stage per its document and [contracts/README.md](../../contracts/README.md), resumable, Parquet or Arrow tables, never all pairs (R-032), thresholds as `fit_from_*` sentinels (R-004), tested on CPU with labelled doubles and tiny synthetic data; a dev-GPU smoke only when the PM authorizes it.
- **Constraints and security cautions:** no paid call, no network beyond loopback, never open, list, search or copy anything under `.secrets/`; no Git writes; install nothing (a needed package is reported to the PM, who installs into the project `.venv` only; decision 82); Windows and Linux both supported, so an index library without Windows support needs a stated fallback.
- **What must not be repeated:** decision 120 (centering in S4), decisions 122 to 125 (model storage); read them in `tasks/DECISIONS_INDEX.md`.
- **Ignored evidence paths:** None: the inputs are tracked documents and code; the approach note will be under `.tmp/T-011/` of the main checkout and is cited by path.

### Research required before code

- Which approximate nearest-neighbour library runs on the dev machine (Windows, one 8 GB GPU) and on a Linux GPU server: FAISS (CPU and GPU builds, wheels per platform), cuVS, or another; what is installed in `.venv` today; note N048 and the S4 references first.
- LSH for 144-bit pHash at a Hamming radius: a method with a recall statement (multi-index hashing or bit sampling), from a primary source.
- Union-find over all inputs when the edges do not fit in RAM, and how the chaining guard (cluster cap, medoid check) is applied.

### Configuration impact

To be filled in Step 0: every key under `dedup.*` (near-dup thresholds as sentinels, kNN k, index parameters, cluster cap, block sizes), with schema and example profile entries.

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
|  |  |  |  |  |  |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
