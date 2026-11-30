# Requirements

Active requirements; cite R-IDs in every brief, plan and report. Class: **user** = stated by the user; **PM** = PM default in force, awaiting the user's explicit confirmation ([STATUS](STATUS.md)); the PM part never overrides a user part. Provenance: [DECISIONS_INDEX](DECISIONS_INDEX.md). Numbers retired on 2026-11-10 are listed at the end; IDs are never reused.

## Outcome and policy

| ID | Requirement | Class |
| --- | --- | --- |
| R-001 | Recall first: losing a correct image is worse than keeping a wrong one; nothing is deleted by the pipeline. Doubt that remains after calibration is kept with an `uncertain` flag and a reason code in the manifest (filterable at training time), not sent to review; only a bounded monitoring sample (a profile value, a count per run) goes to review (decision 291) | user |
| R-002 | The pipeline decides; a separate script acts. The pipeline's output is a manifest; the label manifest is the truth, folders are views | user |
| R-003 | Hard reasons only for technical facts (undecodable, corrupt or truncated file; animated GIF, APNG or WebP; zero-variance image; side below the fitted minimum; duplicate non-representatives); everything else is a soft filter whose levels map to `flag`, `review` or `reject` per configuration | user |
| R-004 | Thresholds are configuration, never hard-coded and never guessed: every threshold is produced by an agent-run experiment on ground truth or a benchmark (the `fit` mode), with an evidence report; until then it holds a `fit_from_*` sentinel; published values are only experiment starting points | user (decision 71) |
| R-005 | Duplicates are found across all inputs; decisions are per duplicate cluster; every member's source folder is a candidate concept | user, PM (per cluster) |
| R-006 | A VLM verifies only uncertain cases, under a call budget, calibrated on ground truth, never thresholded at 0.5; without token logprobs it answers in a structured form with a warning | user |
| R-007 | Ground truth comes from the user's labelled subset `dataset/` (small, many folders, already classified; every image of a multi-keyword folder shows all of that folder's keywords, decision 81); agents mix and merge its folders into test scenarios to measure the algorithm; AI labels are silver, the user's labels gold | user |
| R-008 | No invented benchmarks or numbers; every external claim has a link, a verification class and an uncertainty statement | user |
| R-009 | Safety: no known-content hash list exists (decision 50), so the pipeline has no hash screening; the NSFW model flags and agent review judges; reports state the gap and never claim CSAM screening | user |
| R-015 | A concept tree (parent, child, same, sibling) is built with an LLM and reviewed; a present child implies the parent; parent-child pairs never form a merged concept | user |
| R-016 | An image may carry several unrelated concepts (multi-label); the number of tags per image is unlimited unless `concepts.max_tags` (default `null`, else an integer of at least 1) is set; each tag needs strong evidence | user |
| R-017 | An image whose own concept is absent gets the right concept as a tag only with strong embedding evidence and a VLM yes | user |
| R-018 | Concept presence means visible to a person; too small to see counts as absent | user |
| R-019 | Non-image files are found by decoding, not by extension | user |
| R-020 | Every occurrence ends with one outcome (`keep`, `no_match`, `review`, `reject`, `duplicate`, `non_image`, `invalid`), tags, flags and reason codes ([contracts](../contracts/README.md#enums)) | user |
| R-035 | Policy defaults: NSFW `explicit` excluded, `suggestive` kept with a flag, uncertain to review; watermark obvious excluded, medium to review, slight flagged; text-heavy kept (excluding screenshots and documents is optional, default off); AI-generated excluded when metadata proves it, a model detector flags (its action configurable); animated files excluded; NSFW, watermark, text and AI signals come from models | user |
| R-036 | Operating point: recall retained of at least 0.98 with a review rate of at most 5%, confirmed after the bake-off. The review load must stay usable at a billion images: beyond the bounded monitoring sample, doubt is kept flagged instead of reviewed (decision 291) | user |

## Input, output and data

| ID | Requirement | Class |
| --- | --- | --- |
| R-011 | Input sources are configured one by one, each in a mode: **free-style** (folder names are ignored; no concept check from names; only the general filters run) or **folder mode** (images grouped by the folder that directly contains them; each such folder is one concept) | user |
| R-013 | Folder mode: each folder that directly holds images is a concept; its keywords and description come from an optional text file (`info.txt`, line 1 one or more keywords separated by `input.folder_mode.keyword_separator`, default `|`, then one description covering all of them), else a mapping CSV row (column 1 folder, column 2 keywords with the same separator, optional by configuration, column 3 description; any language; matched by folder path, else unique leaf name, after NFC and trimming), else the folder name (one keyword, never split); concept files are never listed as images. A concept may carry several keywords; keywords equal after NFC and Unicode case folding are one keyword and one tag, even across folders | user (decisions 79, 81, 83) |
| R-014 | In folder mode every image is scored against all concepts, not only its own folder's | user |
| R-021 | Inputs are images only: no source URL, licence or caption handling | user |
| R-029 | Output manifest (Parquet or Arrow) per source and run: one row per occurrence with `relative_path`, `remove` and `tags` (a list of strings: the kept keywords verbatim, one per element, `[]` when none; decision 152). A separate parallel apply script copies or moves kept files into one folder per tag (untagged files into a configured folder) and moves removed files to quarantine with an undo journal (delete only when configured); dry-run by default. Defaults: `no_match` and unresolved review are kept (configurable) | user (decisions 44, 65 to 67, 152) |
| R-030 | Every table, intermediate and result is stored as Parquet or Arrow (embeddings as fp16 arrays with an index table). Two non-tabular exceptions are intended: thumbnails are stored in TAR archives, and reports and metadata files (for example `decode_meta.json`) are JSON (decision 632) | user (decision 632) |
| R-031 | Every stage is resumable: idempotent per (stage, shard, config hash, model revision); a rerun skips finished work | user |
| R-032 | No brute force and no hand-written rules: candidate search uses approximate nearest-neighbour indexes, not all pairs; content decisions come from models and calibrated thresholds, never from keyword lists, regular expressions or per-language rules; technical facts (a file cannot be decoded) are handled directly. The S4 embedding search is an exact blocked search below `candidate_search.exact_below_occurrences` searchable descriptors and the approximate index above it; this bounded exact path is intended, and a run that needs the index without an index engine is refused, never answered by all pairs (decision 632) | user (decision 632) |
| R-037 | The design is scale-agnostic: no dataset size, folder count or per-folder count is assumed | user |

## Platform, models and process

| ID | Requirement | Class |
| --- | --- | --- |
| R-012 | Training target: general text-to-image (diffusion) | user |
| R-022 | Every repository file is English; chat with the user is Vietnamese | user |
| R-024 | The VLM call configuration supports top-k, top-p, min-p, penalties, seed, stop, token logprobs, thinking mode, effort and budget, per role and per engine | user |
| R-025 | The pipeline runs fast on local disk, on S3-compatible object storage (MinIO) and on a ReadWriteMany Kubernetes PVC; storage capabilities are probed at start | user |
| R-026 | The VLM call supports structured output (`json_object`, `json_schema`) and schema files | user |
| R-027 | No I/O bottleneck on the PVC or object storage; bottlenecks are measured and attributed | user |
| R-028 | The code is location-agnostic: edited in the dev environment, deployed by the user to a cluster, a server or another machine | user |
| R-033 | GPU work: no fixed hardware is assumed; every GPU stage runs on one or many GPUs from configuration; VRAM is measured before a run and must return to that baseline after it; independent work runs in parallel instead of waiting | user |
| R-034 | Review is automatic and runs on the dev machine: the pipeline exports review batches, agent CLIs (Claude Code, Codex, Antigravity) judge them within quota, verdicts are imported and S8 reruns | user (decision 72) |
| R-038 | The VLM is reached over HTTP through a configured provider: the user's backend in OpenAI style, `llama-server` (dev, Qwen3.5-4B GGUF) or a cloud API (Claude, Gemini) with keys in `.secrets/` and a user-given call budget; no production VLM is named in the repository; local model artifacts (embeddings, heads) are uploaded in advance | user |
| R-040 | Everything works on the dev machine first, end to end; the user runs production on the server from the agent's run guide | user (decision 61) |
| R-041 | A tag is one keyword verbatim (one piece of text-file line 1, of the CSV name column, or the folder name); a kept image of a composite concept gets every keyword it shows; no translation and no parent tag added | user (decisions 68, 79, 81) |
| R-039 | Working data lives under `data_root`, by default `data/` inside the repository (Git-ignored), configurable | user |

Retired on 2026-11-10: R-010 (fixed scale and hardware; replaced by R-033 and R-037), R-023 (named dev GPU and model; the dev profile keeps the model choice as a profile value). Questions still open: [STATUS.md](STATUS.md).
