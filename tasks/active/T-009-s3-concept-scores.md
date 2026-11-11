# T-009: S3 concept scores and folder health

## Task brief

- **Task name:** T-009, stage S3 of [docs/stages/S3-concept-scores.md](../../docs/stages/S3-concept-scores.md): concepts, concept text embeddings, `concepts`, `concept_stats`, `concept_scores`, `keyword_scores`, folder health. The concept tree (`concept_relations`, relation labeling and its review) is T-010 and out of scope.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a new stage on GPU blocks, many tables, statistics over all images.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke only when the PM authorizes it).
- **Current status:** approach note pending (scout), then Step 0.
- **What was already done:** S0 to S2 exist (T-006, T-007, T-008, merged): image embeddings of the main model per shard, the model registry, the GPU scheduler, resumable shard state; the storage layer (T-005a); multi-keyword concept parsing rules are decided (decisions 79, 81, 83, 84) and parts may exist in `src/curation/` (find them, never duplicate them).
- **Expected output:** the S3 stage per its document and [contracts/README.md](../../contracts/README.md), resumable per (stage, shard, config hash, model revision), every table Parquet or Arrow, tested on CPU with labelled doubles and on tiny synthetic data; a dev-GPU smoke only when the PM authorizes it.
- **Constraints and security cautions:** no paid call, no network beyond loopback, never open, list, search or copy anything under `.secrets/`; no Git writes; no threshold typed (R-004: `min_coherence` and the like stay `fit_from_*` sentinels); no keyword list, regular expression or per-language rule for content (R-032, S36).
- **What must not be repeated:** the decisions on concepts and keywords (79, 81, 83, 84) and on model storage (122 to 125); read them in `tasks/DECISIONS_INDEX.md`.
- **Ignored evidence paths:** None: the inputs are tracked documents and code; the approach note will be under `.tmp/T-009/` of the main checkout and is cited by path.

### Research required before code

- The text side of the main embedding model in the installed `transformers` (SigLIP 2 smoke choice, decision 120): how to get text embeddings, the token limit and truncation, normalisation, and whether image and text embeddings are in one space as the S2 adapter stores them.
- `torch.topk` and matrix products on GPU blocks with fp16 inputs: dtype and accuracy of the result (installed torch version).
- Median and MAD over all images of every concept without holding the full matrix (an exact or a bounded-error streaming method, with its error bound), and whether the contracts already fix the method.

### Configuration impact

To be filled in Step 0: every key under `concepts.*`, `embedding.concept_queries`, the GPU block sizes, `concepts.top_k`, `concepts.health.*` (fitted values as sentinels), with schema and example profile entries.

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
