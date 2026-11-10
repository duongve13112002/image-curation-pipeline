# T-003 Ground-truth scenarios (documentation part)

Kind: docs
R-IDs: R-007, R-018, R-004, R-030, R-032
Task file: tasks/active/T-003-ground-truth-scenarios.md

## Brief header

- **Goal:** a complete, implementable specification of the ground-truth scenario builder over the user's gold set `dataset/real_dataset/`, so that the later code task needs no product decision: scenario definitions, the answer-key tables, the configuration keys and the labelling instructions.
- **Done check:** `.venv/Scripts/python.exe -B -I tools/agent-workflow/setup_project.py check` reports 0 fail; every scenario listed in `dataset/README.md` rule 2 has a section in the scenario specification with its inputs, its construction steps, its answer-key columns and the metric it feeds; every answer-key table and column appears in `contracts/README.md`; every tunable value is a named profile key in the example profile with its validation. List the commands and output in this file.
- **Scope (may change):** `docs/stages/G-ground-truth.md`, `contracts/README.md` (ground-truth tables only), `configs/curation.example.yaml` (ground-truth block only), `dataset/README.md` (rules for agents only), `docs/test-plan.md` (ground-truth part), `docs/implementation-notes.md`, `tasks/IMPLEMENTATION_PLAN.md` (split the T-003 row into this documentation part and the code part; add experiment A16 to the experiments list), `prompts/README.md` (the concept line now carries keywords, noticed in T-KW), this task file.
- **Out of scope:** any code; building any scenario; copying, moving, renaming or editing anything under `dataset/`; any threshold value; the teacher panel experiment A10 itself (specify only what it needs from the scenarios); `tasks/STATUS.md` and `tasks/DECISIONS_INDEX.md`.
- **Output:** a reply under 15 lines in the ORCHESTRATION 8.4 format; details in this file.
- **Step budget:** about 40 tool calls; past it, stop and report.
- **Run limit:** 60 minutes; no GPU, no network, no paid calls, no installs. Reading image files is not needed; read `info.txt` files and directory listings only.
- **Trivial:** no.

## The user's decisions (verbatim, do not narrow)

- R-007 and the opening prompt: "Ground truth là folder dataset/ tôi gán nhãn sẵn"; agents mix and merge its folders into test scenarios; a verifier is never scored on labels from its own family.
- Decision 80: "tui cũng mới copy folder dataset/real_dataset/ trong đó có tập dataset nó sẽ là tập test cho bạn".
- Decision 81, answer 3: every image of a multi-keyword folder shows all of that folder's keywords ("mặc định là đúng do tui đã manual").
- Decision 71 and R-004: no threshold is guessed; S36: "tránh hardcode hay rulebase brute force".

## Facts (measured by the PM on 2026-11-11)

43 concept folders, 936 images (jpg, webp, png), every folder has a two-line `info.txt`; 9 folders have several keywords; the same keyword occurs in several folders; 4 folders hold 438 `*.ideogram.json` side files (non-image rows, decision 67). The gold label of an image is the full keyword list of its folder; it says nothing about keywords of other folders the image might also show.

## Required content

1. **Scenarios** (each reproducible from a seed and written as copies or manifests under `data_root` or `.tmp/`, never in place): merged folders; an image placed in a wrong folder; a split folder; added near-duplicates (resized, re-encoded, cropped copies); folders without `info.txt`; a mapping CSV instead of text files; a free-style mix; and the multi-keyword cases that decisions 79 and 81 make testable (for example a composite folder that receives images from a single-keyword folder sharing one of its keywords, and a composite folder split into its keywords). For each: what is known from gold and what is not (state the limits honestly: a moved image is known not to belong to the composite only as far as gold says).
2. **Answer keys:** Parquet tables keyed by the occurrence and content identifiers of `contracts/README.md`, with the expected outcome, expected tags and the scenario and seed that produced the row.
3. **Configuration:** seeds, proportions, transformation parameters of the near-duplicate copies, output locations and scenario selection are profile values with validation; nothing is typed in source. Name the override and refusal tests the code task must add.
4. **Metrics and use:** which experiment each scenario feeds (the fitted thresholds of S6 and S8, experiments A6, A10, A16), with confidence intervals because the set is small, and the independence rule (a model never scores labels it produced).
5. **Labelling instructions** for agent reviewers who judge review batches (what to look at, the verdict vocabulary of `contracts/README.md`, what to do when unsure).
6. Record every choice the decisions do not state in `docs/implementation-notes.md` as a PM proposal.

## Task brief

- **Task name:** T-003 ground-truth scenarios, documentation part.
- **Responsible role:** documentation writer; Step 0 in this file, then stop until the PM approves.
- **Task difficulty and assigned model:** medium; Claude Code CLI worker, Sonnet 5.5 (the warm T-KW worker, same documents).
- **Reasoning effort and reason:** medium; a specification built on existing contracts.
- **Preloaded skills:** `handoff-report`.
- **Current status:** `docs/stages/G-ground-truth.md` describes the branch in general; `dataset/README.md` lists the scenario kinds in one rule; no answer-key table exists.
- **What was already done:** T-KW specified multi-keyword concepts (commit "Specify multi-keyword concepts"); the gold set is in place.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** `dataset/` is read only; user text is quoted verbatim, never translated; never read `.secrets/`; the PM commits.
- **What must not be repeated:** inventing product semantics; hand-written content rules; a scenario whose answer key claims more than gold knows.
- **Ignored evidence paths:** `dataset/real_dataset/` (Git-ignored; listings and `info.txt` only).

### Research required before code

None: documentation of project-owned contracts and scenarios; no external API, library or algorithm is introduced (image transformations are named only as configurable parameters; their library is chosen by the code task with its own research).

### Configuration impact

A new ground-truth scenario block in the example profile (seeds, proportions, near-duplicate transformation parameters, output locations, scenario selection); schema and loader belong to T-005 and the code part of T-003.

## Step 0

(worker fills: unknowns and failure modes, at most 5 ranked questions with proposed answers, plan with finish checks)

## Steps

## Completion report

## Handoff
