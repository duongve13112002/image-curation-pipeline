# T-010: Concept tree (relation labels and review)

## Task brief

- **Task name:** T-010, the concept tree of [docs/stages/S3-concept-scores.md](../../docs/stages/S3-concept-scores.md) (section "Concept tree"): for each concept, the `concepts.tree.neighbors` nearest concepts by text embedding (approximate or blocked search, never all pairs, R-032); the `relation_labeler` role (`vlm.roles.relation_labeler`, text only, prompt `concept_relation_v0`, schema `concept_relation.v0`) labels each pair `same / parent / child / sibling / related / unrelated`; agent review checks the graph (R-015, R-034); the tables the later stages read (tag rules of decision 68: no parent tag is added; parent-child and related pairs never become two tags of one image).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a new prompt and response schema on the S7 client, a resumable stage over concept pairs, the review export and import.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke with `llama-server` only when the PM authorizes it).
- **Current status:** approach note pending (scout), then Step 0.
- **What was already done:** S3 (T-009, merged): `concepts`, `concept_text` (one text vector per concept and query kind, from the verified SigLIP 2 text tower), readers in `src/curation/concepts`; the S7 client with provider adapters, the capability probe, the structured-answer fallback and the call budget ledger (T-012a, T-012b) in `src/curation/vlm`; the storage layer and shard state (T-005a); the profile role `relation_labeler` with `design_required` values in `configs/curation.example.yaml`.
- **Expected output:** the concept tree per the S3 document and [contracts/README.md](../../contracts/README.md), resumable per pair block, Parquet or Arrow tables, a review batch export and verdict import for the agent CLIs, the prompt and schema files, tested on CPU with labelled doubles (a fake OpenAI-compatible server) and tiny synthetic concepts in several languages kept verbatim; a dev-GPU smoke against `llama-server` only when the PM authorizes it.
- **Constraints and security cautions:** no paid call (decision 88 budgets are for pipeline tests the PM runs); no keyword lists, regular expressions or per-language rules for content (S36); concept text kept verbatim; never touch `.secrets/`; no GPU and no network beyond loopback in the build.
- **What must not be repeated:** all-pairs comparison of concepts; a typed threshold; extending the S2 or S3 registry entries; test modules named like another tree's (use the prefix `test_s3t_`); notes numbered outside the range the brief reserves.
- **Ignored evidence paths:** None: no local evidence decides this task yet.

### Research required before code

To be listed in the brief after the approach scout.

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
