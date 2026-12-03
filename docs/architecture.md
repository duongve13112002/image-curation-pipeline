# Architecture: image curation funnel

Source: the PM's Technical Proposal ([N000](note/N000-proposal-provenance.md)), revised with the user's answers of 2026-11-10 (decisions 31 to 49). Every number below has a research note; items tagged **[A]** are assumptions and **[P]** are PM proposals, each with an experiment in [stages](stages/README.md). Requirements: [R-IDs](../tasks/REQUIREMENTS.md).

## Goal

Turn crawled images, of any number and in any folder layout, into a curated dataset for general text-to-image training, with a recorded reason for every decision, without losing correct images and without a person looking at every image. The result is a manifest (R-029); a separate script applies it. Nothing assumes a dataset size, folder count or hardware (R-033, R-037).

## Principles

1. **Recall first (R-001).** Auto-reject only when two independent signals agree; doubt goes to review, which agent CLIs perform automatically (R-034).
2. **Nothing is deleted by the pipeline.** It writes `remove` and reason codes; the apply script acts.
3. **Decide, then act (R-002).** Stages write scores; the policy is a pure function of scores and configuration.
4. **Hard versus soft (R-003).** Hard: technical facts only (undecodable, truncated, animated, degenerate size, exact duplicate). Everything else is soft with mode `off|flag|review|reject`.
5. **No guessed thresholds, no hand-written rules (R-004, R-032).** Content decisions come from models and thresholds fitted on ground truth (`fit_from_gt` until then); no keyword lists, regular expressions or per-language rules.
6. **No brute force (R-032).** Duplicate and concept candidates come from approximate nearest-neighbour indexes and blocked GPU matrix products, never all pairs.
7. **Decide per cluster (R-005).** Duplicates are clustered first; the representative carries the concept decision.
8. **Labels, not paths.** Tags in the manifest are the truth; folders are views built by the apply script.
9. **Columnar and resumable (R-030, R-031).** Every table and intermediate is Parquet or Arrow; every stage is idempotent per (stage, shard, config hash, model revision) and resumes where it stopped.
10. **Parallel by default (R-033).** Independent shards and stages run concurrently on one or many GPUs and CPU workers.

## Input modes (R-011, R-013)

Each configured source has a root path (or URI) and a mode.

| Mode | Grouping | Concepts | Stages that run |
| --- | --- | --- | --- |
| `free_style` | none; folder names ignored | none from names | S0, S1, S2, S4, S5, S8, S9 (quality, duplicates, safety); S3, S6 and S7 skip concept checks |
| `folder` | the folder that directly holds images is one concept | text file in the folder (optional; line 1 one or more keywords split on `input.folder_mode.keyword_separator`, default `\|`; then one description covering all of them), else the mapping CSV row, else the folder name formatted by `input.folder_mode.folder_name_format` (decision 675) | all stages |

Mapping CSV (folder mode): UTF-8; column 1 folder name, column 2 keywords (optional, `input.folder_mode.concept_csv.name_column_enabled`; one or more, split on the same separator as the text file), column 3 detailed description; any language; matched after Unicode NFC and trimming; unmatched folders fall back to their name and appear in the report. A concept with several keywords is one composite concept: the folder stays the unit of verification against the whole description, a kept image gets every keyword it shows as its own tag, and the same keyword text in several folders is one tag (decisions 79, 81; [contracts](../contracts/README.md#tags)). When a text file and a CSV row disagree, the text file wins and the conflict is reported. Sources of different modes can be mixed in one run; duplicates are found across all of them.

## Flow

```mermaid
flowchart TB
  IN[Input sources: free_style or folder mode] --> S0[S0 Integrity - CPU]
  S0 -->|undecodable, animated| HARD[Hard reasons]
  S0 --> S1[S1 Features, hash, thumbnail - CPU]
  S1 --> S2a[S2a Main embedding - GPU]
  S1 --> S2b[S2b SSCD descriptor - GPU]
  S1 --> S2c[S2c Quality and safety models - GPU]
  S2a --> S3[S3 Concept scores and tree - folder mode]
  S2b --> S4[S4 Duplicate clusters - ANN]
  S2c --> S5[S5 Soft flags]
  S3 --> S6[S6 Router per cluster]
  S4 --> S6
  S5 --> S6
  S6 -->|confident| S8[S8 Decision policy]
  S6 -->|uncertain or candidate concepts| S7[S7 VLM adjudication]
  S7 --> S8
  S8 -->|review queue| R[R Agent review - Claude, Codex, Antigravity]
  R --> S8
  S8 --> S9[S9 Manifest]
  S9 --> AP[Apply script: copy or remove, parallel - separate]
  G[G Ground truth from the user's dataset/] -.-> S6
  G -.-> S8
```

| Stage | Document | Runs on | Output |
| --- | --- | --- | --- |
| S0 | [integrity](stages/S0-integrity.md) | CPU (one pass with S1) | `files` rows |
| S1 | [features](stages/S1-features.md) | CPU | features, hashes, thumbnail shards |
| S2 | [gpu-pass](stages/S2-gpu-pass.md) | GPU | main embedding, SSCD, model scores |
| S3 | [concept-scores](stages/S3-concept-scores.md) | GPU, CPU | top-K concepts, metrics, concept tree (folder mode) |
| S4 | [dedup](stages/S4-dedup.md) | GPU | clusters, representatives |
| S5 | [soft-flags](stages/S5-soft-flags.md) | CPU | flags per configuration |
| S6 | [router](stages/S6-router.md) | CPU | band per cluster |
| S7 | [vlm](stages/S7-vlm.md) | HTTP to the configured backend | probabilities for options A to D |
| S8 | [policy](stages/S8-policy.md) | CPU | outcome, tags, reasons, review queue |
| R | [policy](stages/S8-policy.md#agent-review) | agent CLIs on the dev machine | review verdicts |
| S9 | [export](stages/S9-export.md) | I/O | manifest; separate apply script |
| G | [ground-truth](stages/G-ground-truth.md) | user, agents | labels, thresholds |

S0 and S1 are one decode pass per shard; S2a, S2b and S2c run in parallel on the same thumbnail batch; S3, S4 and S5 run in parallel; the concept tree needs only concept text and starts early; G runs from the start and gates S6 and S8 thresholds.

## Why this order [P]

Decode once and reuse thumbnails (decode is the costliest CPU step). Hash, SSCD and embedding before the VLM so decisions are per cluster and the VLM sees only representatives. Quality scores before the router because they are cheap and the representative choice needs them. VLM after the router because it is the most expensive model step; agent review after the VLM because it spends subscription quota. Policy separate from scoring so changing a threshold costs CPU only. The apply script is separate so no file moves without a dry run.

Decision 210 disables present-head auto-accept in the example profiles through `router.present_auto_accept`. Such pairs enter the normal VLM queue as uncertain; if no usable answer is available within the call budget, they go to review. Candidate routing is unchanged.

Decision 223 permits an unfitted present cut while auto-accept is off; S6 emits no present band and handles unfitted absent cuts conservatively as described in [S6](stages/S6-router.md).

## Outcomes

Every occurrence ends with one outcome (`keep`, `no_match`, `review`, `reject`, `duplicate`, `non_image`, `invalid`), tags, flags and reason codes; the full enums and the outcome-to-`remove` table are in [contracts](../contracts/README.md#enums), the decision logic in [S8](stages/S8-policy.md). A tag is one keyword verbatim (decisions 68, 79); free-style rows have none.

Two tracks stay separate: the concept track and the suitability track (watermark, text, NSFW, quality, AI). An **export profile** (S9) decides which flags set `remove`, so a policy change needs no rerun.

## Cost model (estimates, not measurements [P])

Timings are derived per million images from FLOP counts or stated assumptions and must be replaced by measurements on the user's machines ([gpu-execution](gpu-execution.md)). The main unknowns are the CPU cores available and the share of clusters that reach the VLM and agent review.

## Out of scope

Training, cropping, aspect-ratio bucketing, captioning and preference optimisation, until the user adds them.
