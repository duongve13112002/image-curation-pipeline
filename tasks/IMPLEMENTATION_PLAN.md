# Implementation Plan

Plan only. **Implementation (T-005 onward) starts only after an explicit user command** (AGENTS.md). T-002 and T-003 are read-only or documentation work allowed now. Phases and gates follow the proposal ([N000](../docs/note/N000-proposal-provenance.md)); no phase duration is estimated because it depends on CPU cores, ground-truth size and review capacity.

## Phase 0 and MVP

| ID | Task | Kind | R-IDs | Depends on | Needs user go |
| --- | --- | --- | --- | --- | --- |
| T-001 | Rebind copied policy files and tools to this repository: **done 2026-11-10** (`.agents/project.json`, `setup_project.py check`; brief archived in [tasks/archive/](archive/T-001-rebinding.md)) | docs | R-008 | - | done |
| T-002 | Environment report (read-only; brief: [active/T-002](active/T-002-environment-report.md)): CPU cores, RAM, OS, Python, pip mode, disk for `data_root`, GPU and driver, torch and transformers versions | scout | R-033, R-037 | - | no |
| T-002b | Measurements: VLM smoke against the configured backend (A2), decode benchmark and middle-band share on the `dataset/` scenarios (A6, A11), and the storage benchmark on the user's storage ([storage-backends](../docs/storage-backends.md#bottleneck-map-r-027)). Runs are gated by the user's approval until T-005 provides the package for `run_approval_gate.py`; GPU preflight follows the `gpu-live-run` skill (VRAM before and after) | run | R-033 | T-002 | GPU use, run gate |
| T-003 | Ground truth, documentation part: the scenario specification in [G-ground-truth](../docs/stages/G-ground-truth.md) (eleven scenarios incl. multi-keyword, answer-key tables in the contracts, `ground_truth` profile block, split, labelling instructions) | docs | R-007, R-018 | - | `dataset/` from the user |
| T-003b | Ground truth, code part: scenario builder, `labels_gt` and `ground_truth_scenarios` writer, teacher panel (experiment A10) hooks; starts only after the explicit implementation command | feature | R-007, R-018, R-031 | T-003, T-005 | `dataset/` from the user |
| T-004 | ~~Check that CLAUDE.md and AGENTS.md are byte-identical~~ **obsolete 2026-11-10:** one `AGENTS.md`, imported by `CLAUDE.md`; `setup_project.py check` verifies the import | code | - | - | - |
| T-005 | Profile schema and loader that refuses every sentinel (`fit_from_*`, `pin_required`, `deploy_required`, `design_required`), unknown keys and missing fields, and validates the VLM request roles ([contracts/vlm-request.md](../contracts/vlm-request.md)); also JSON Schema files for the profile, decision record and manifest | feature | R-004 | - | yes |
| T-005a | Storage layer: backends (posix, object), capability probe, scratch cache, manifest-last commit; tested with local files and a labelled fake object store | feature | R-025, R-002 | T-005 | yes |
| T-006 | S0 integrity | feature | R-019 | T-005a | yes |
| T-007 | S1 features, hashes, thumbnails | feature | R-003 | T-006 | yes |
| T-008 | S2a embedding, S2b SSCD and S2c baseline models (IQA, NSFW, watermark, OCR area, AI detector) in one GPU pass | feature | R-014, R-035 | T-007 | yes, dev GPU |
| T-009 | S3 concept scores and folder health | feature | R-014 | T-008 | yes |
| T-010 | Concept-tree prompt and review | feature | R-015 | T-009 | yes |
| T-011 | S4 duplicate clusters with audit | feature | R-005 | T-008 | yes |
| T-008b | Optional text-area signal in S2c, chosen in the profile: PaddleOCR detection by default, an embedding probe or the VLM as options (decision 142) | feature | R-003, R-035 | T-008 | yes, dev GPU |
| T-008c | NudeNet as the second NSFW model in S2c, so an explicit reject needs both models to agree (decision 143) | feature | R-001, R-009, R-035 | T-008 | yes, dev GPU |
| T-011b | faiss GPU build in the GPU dependency profile, chosen by `dedup.candidate_search.compute` (decision 146) | feature | R-005 | T-011 | yes, dev GPU |
| T-012a | S7 OpenAI-compatible client with capability probe, provider adapters (`openai_compatible` for the user's backend and `llama-server`, `anthropic`, `gemini`), the structured-answer fallback, warn-and-continue for unsupported fields, and the sampling invariance test, tested against `llama-server` with Qwen3.5-4B GGUF on the dev machine (experiment A2 partial) | feature | R-006, R-038 | T-005, T-002 | yes, dev GPU |
| T-012 | S5 flags, S6 router, S7 client, S8 decisions (all outcomes, tags, no_match) and review export/import | feature | R-001, R-006, R-020, R-034 | T-003, T-009, T-011 | yes, dev GPU |
| T-013 | S9 manifest (Parquet or Arrow: `relative_path`, `remove`, `tags`) and export profiles | feature | R-002, R-029 | T-012 | yes |
| T-013b | Separate apply script: copy by tag or remove, parallel, dry-run default, resumable journal, undo journal for removals | feature | R-029, R-031 | T-013 | yes |
| T-013c | Agent review stage: review-queue batches, contact sheets, agent CLI jobs within quota, `agent_reviews` table | feature | R-034 | T-012 | yes |
| T-013a | Command-line entry points (`curate <mode>`) and a run guide for the user's server (commands, profile overlay, VRAM checks, resume, expected outputs); no Kubernetes manifests (decision 57) | feature | R-028, R-040 | T-013 | yes |
| T-014 | Pilot: a simulated crawl, never the gold folders themselves (decision 86): a shuffled copy of the gold set built by the scenarios (mixed and merged folders, wrong images, duplicates, transformed copies; `output.materialise: copies`) with its answer key, per [G](../docs/stages/G-ground-truth.md#pilot-input-t-014-decision-86); then a larger sample of the user's real data | run | R-001 | T-013, T-003 | yes |

**Gate 1:** recall retained meets the target on dev ground truth, review rate at most 5% (R-036), measured on the `dataset/` scenarios.

## Phase 2: accuracy and filters

T-020 to T-024 are started by the user's command (decision 211, 2026-11-15) and are taken up when MVP work is blocked or done; T-025 was started by the user's command of 2026-11-20 (decision 399).

| ID | Task | Kind | R-IDs |
| --- | --- | --- | --- |
| T-020 | Bake-offs: main embedding, text-query form, VLM and prompt (A3, A4, A5), watermark, IQA, NSFW | run | R-006, R-008 |
| T-021 | Linear probes on the main embedding for watermark, image type and AI-generated; compare with the baseline models | feature | R-003, R-035 |
| T-022 | `fit` mode: experiments that fit every `fit_from_*` value (router calibrator, VLM calibration per mode and backend, filter cut points, dedup thresholds) with evidence reports | feature | R-004, R-006 |
| T-023 | Retagging and several tags per image, with the concept tree rules | feature | R-015, R-016, R-017 |
| T-024 | Audit samples of every removal reason by agent review | run | R-001, R-034 |
| T-025 | Agent-review verdicts confirmed by the user feed new ground truth | run | R-007 |

**Gate 2:** audited loss of correct images within the accepted level; thresholds stable on the folder-split test set.

## Phase 3: performance and scale

| ID | Task | Kind |
| --- | --- | --- |
| T-030 | (Started by the user's command of 2026-11-21, decision 405; dev-GPU smoke and benchmarks allowed by decision 407.) Performance: lazy scoring with a late representative, batching, GPU decode for JPEG if CPU-bound (FP8 VLM dropped, decision 411) | feature |
| T-031 | Active learning over the review queue; started by the user's command (decision 371) after the T-E2ELARGE follow-up: simulation on the E2E corpus first (answer key as oracle, random-sampling baseline, untouched held-out part), then the real version with user-confirmed labels in shadow mode (unconfirmed labels never adopted and never remove an image) | feature |
| T-032 | (Conditional command, decision 413: only if off-topic images are still missed after T-030, T-NSFWSIG and a `src/` P3 batch.) Per-folder classifiers on frozen embeddings | feature |
| T-033 | Semantic density score for diversity (optional) | feature |
| T-034 | Captioning (optional, outside current scope) | feature |
| T-035 | Ray and Lance only when more than one machine is needed | feature |
| T-RESOPT | Resource use to capacity (decision 296, S43; R-030, R-031): scout every stage and the VLM client for serial requests, stage-wide barriers, repeated decode or encoder passes and "safe" low concurrency; then build concurrent in-flight requests up to the profile's parallelism, per-item flow, decode-once reuse and backoff only on real overload signals, each proven equal to the serial path by a differential test (results, failure and stop cases) with in-flight and idle-gap logs | feature |
| T-AESTHETIC | Aesthetic scoring (decision 301; R-001, R-004, R-008): research notes for each candidate (LAION improved predictor, aesthetic-predictor-v2.5, a VLM judge such as Q-Judger `Qwen/Qwen-Image-Bench` or the configured VLM with an aesthetic prompt), then an experiment on a public set with per-image human aesthetic scores: per-image rank correlation, cost per image, bias audit; ranking or flag only | run |
| T-FFBUDGET | `fit/dedup.py` and `fit/health.py` read their own validated `false_flag_budget`; `review_budget_fraction` keeps only the doubt-rate meaning (decision 298) | code |

**Gate 3:** a full pass over the user's real data, timed and reported (no fixed GPU-hour cap), with no regression against Phase 2, and the export profile approved.

## Experiments

A1 to A15 are listed with acceptance criteria in the proposal section 10.2 ([N000](../docs/note/N000-proposal-provenance.md)); each stage document names its experiments. A16 (added by T-003, multi-keyword): per-keyword VLM calls versus one subset call in the S7 partial band; recall on gold, specificity only on silver ([S7](../docs/stages/S7-vlm.md), [G](../docs/stages/G-ground-truth.md)).
