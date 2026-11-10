# T-005 Profile schema and loader

Kind: feature
R-IDs: R-004, R-033, R-037, R-040
Task file: tasks/active/T-005-profile-schema-loader.md
Approach note: .tmp/T-005/approach-note.md
Test sets: not applicable: no pipeline test suite exists yet, this task creates the first one and with it the class sets later briefs will name: the configs sweep (every shipped file under `configs/` is loaded by a test), `test_config_key_effect` (every profile key has an owner stage and changes that stage's view) and the schema drift test; inputs are labelled synthetic profile fixtures written by the tests plus the three shipped example files, no image data

## Brief header

- **Goal:** the first pipeline code: an importable Python package with the profile schema and a loader that turns a profile file (with `extends` and overlays) into one validated, immutable configuration object, or refuses with every problem listed; plus JSON Schema files for the profile, the decision record and the manifest. Every later stage reads its settings only through this object.
- **Done check:** (1) `<.venv python> -B tools/agent-workflow/test_slot.py -- <.venv python> -m pytest <the new test folder> -q` passes on this machine; (2) ruff and mypy pass on the new package and tests with the settings the task adds; (3) a test loads all three shipped example files: `inspect` level accepts them and lists their sentinels by key path, run level refuses them and names every sentinel in a key the requested mode reads; (4) the `Configuration audit` table has one row per profile block with its override test and refusal test.
- **Scope (files the task may create or change):** the new package directory and its test directory (names proposed in Step 0), `pyproject.toml` at the root (package metadata, ruff, mypy and pytest settings), a requirements file for the CPU profile, `contracts/schemas/*.schema.json` (new files for profile, decision record, manifest; existing three may be referenced, changed only if they contradict `contracts/README.md`, with the reason), `docs/dependencies-and-environments.md`, `docs/test-plan.md` (its own rows), `docs/implementation-notes.md` (its own section), `docs/note/` (one note per external claim, plus the index), and this task file. The example profiles are changed only where they contradict the contract or miss a key the contract names (list each change with the reason).
- **Out of scope:** any stage code, storage backends (T-005a), the `curate` command (T-013a; a tiny `python -m <package>.profile <file> --mode <mode>` checker is allowed for the done check), reading any credential, network calls, `.github/`, `tools/`, `AGENTS.md`, `tasks/STATUS.md`, `tasks/DECISIONS_INDEX.md`, Git writes. CI wiring is done by the PM at integration.
- **Output:** Step 0 reply under 25 lines, then stop. After approval: a report under 15 lines in the ORCHESTRATION 8.4 format (Status, Files changed, Self-checked with commands and results, Risks and notes for QA); details in this file.
- **Step budget:** Step 0 about 25 tool calls; build in two phases of about 40 calls each (phase 1: package, schema, loader, refusal classes; phase 2: sentinels per mode, JSON Schema files, documents, mutation and property tests), each closed by a 3-line note under `## Steps`.
- **Run limit:** 150 minutes in total; CPU only; no GPU, no network except `python -m pip install` of the packages approved in Step 0 into the project `.venv`; no paid calls.
- **Trivial:** no.

## User decisions this task must honour (verbatim, do not narrow)

- "Tránh hardcode hay rulebase brute force" (S36) and AGENTS.md section 5: every deployment or user choice is a validated profile value; a missing field is refused; no silent default in source.
- Decision 79: "dấu | này dc config default là |" (the keyword separator is a profile value whose example-profile value is `|`).
- Decision 83: "Tui nghĩ ko quan trọng chữ hoa thường" (keyword comparison: NFC plus Unicode case folding; the profile key that selects the comparison is validated here, the comparison itself belongs to T-009).
- Decision 89: "resize keep ratio ... nếu set là None gửi ảnh gốc ko resize set là 1024 thì ảnh có chiều dài lớn nhất 1024 ... áp dụng mọi vlm ... default là None ... trên máy là 1024" (`vlm.image_max_side`: null or a positive integer; anything else refused).
- Decision 88: paid VLM call budgets are profile values (`vlm.budget_calls` per backend); the sentinel `ask_user` is refused at run level like the others.
- Decision 56: `data_root` is a path inside the project by default and may be configured to any path or object-store URI; containment validation applies after resolving links; input roots are read only.

## What the loader must do (from the documents; where they disagree, stop and ask in Step 0)

1. Read YAML safely (no object construction, duplicate keys refused), resolve `extends` chains and overlays with a defined merge rule (maps merge by key, scalars and lists replace; cycles and a missing parent refused), and record which file set each value (provenance by key path) for error messages and the run record.
2. Validate the merged result against one schema that is the single source of key names, types, ranges, enums and cross-field rules: unknown key refused, missing field refused (no source default for an operational value), wrong type or range refused, all problems reported together with key path and file.
3. Sentinels (`fit_from_gt`, `fit_from_bench`, `fit_from_pilot`, `fit_from_audit`, `pin_required`, `deploy_required`, `design_required`, `ask_user`; the authoritative list is `contracts/README.md#profile-contract`): typed as sentinels, never as strings that pass a numeric check. Each run mode refuses only the sentinels in keys its stages read (`docs/execution.md`, Run modes); the mapping from mode to the key paths it reads is data in the schema layer, covered by a test that fails when a key has no owner stage.
4. Paths: every configurable path is resolved (links included) and checked for containment as AGENTS.md section 6 requires; credential files must sit under `.secrets/` and are never opened, listed or read by the loader or its tests (tests use owned dummy files in a temporary folder that stands in for the root).
5. VLM request roles are validated against `contracts/vlm-request.md` and `contracts/schemas/vlm_role.v0.schema.json` (one definition, no second copy that can drift).
6. The configuration object is immutable, serialises canonically (stable key order, no floating-point surprises) and exposes a per-stage view so `docs/execution.md#stage-hash` can hash exactly the keys a stage reads.
7. JSON Schema files for the profile, the decision record and the manifest are generated from, or tested against, the same definitions as the validator, so they cannot drift; a test proves it.

## PM notes on the approach note (advice from a read-only scout; verify each item yourself)

- The hazard map in `.tmp/T-005/approach-note.md` lists places where the example profiles, `contracts/README.md`, `contracts/vlm-request.md` and `contracts/schemas/vlm_role.v0.schema.json` disagree (overlay blocks, VLM role fields and enums, model fields, the literals `probed_at_start` and `none`, the path base, the mode-to-key mapping, keys without a stated validation rule). Step 0 must list every disagreement you confirm, each with one proposed resolution and the document that should change. Rule of precedence for your proposals: a user decision in `tasks/DECISIONS_INDEX.md` wins, then `contracts/`, then the stage documents, then the examples. A point that changes product meaning is a question, not a silent choice.
- A key whose validation rule no document states gets its rule proposed in Step 0 from the owning stage document; where the stage document is silent, validate only type and presence and record the gap under `Noticed, not done` for the owning task (never invent a range).
- `tools/agent-workflow/ruff.toml` extends a root `pyproject.toml` that does not exist yet, and `tools/ci/ruff.toml` has its own settings. Your root `pyproject.toml` must keep both lint commands working (run both once after creating it and report the result); do not edit those two files.
- Multi-machine runs are not in scope, but nothing here may assume one process or one machine: the configuration object carries no process-local state and is safe to rebuild from the same files anywhere.

## Task brief

- **Task name:** T-005 profile schema and loader.
- **Responsible role:** implementer.
- **Task difficulty and assigned model:** moderately hard, multi-file, foundation of every stage; Claude Code CLI worker, Sonnet 5.5.
- **Reasoning effort and reason:** high; a build that every later task depends on.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** no pipeline code exists; the documents are the specification. The user started implementation on 2026-11-11 (decision 86).
- **What was already done:** the contracts and example profiles (documentation); tooling tests and lint run from the project `.venv` (Python 3.12 on this machine; CI also runs 3.11); PyYAML 6.0.3, pytest 9.2.0, hypothesis 6.170.15, ruff 0.17.4 and mypy 2.4.1 are installed there.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** read first: `AGENTS.md` sections 4 to 7, `contracts/README.md`, `contracts/vlm-request.md`, `docs/execution.md`, `docs/dependencies-and-environments.md`, `docs/test-plan.md`, the three example files, and the approach note (advice, not a decision). Windows and Linux both supported (no OS-specific separators in shared logic). Install only into the project `.venv` with `python -m pip`, only what Step 0 lists and the PM approves; record exact versions in the requirements file; never invent a lockfile. Never open `.secrets/`. Tests run through `tools/agent-workflow/test_slot.py`. Hypothesis property tests for the parser and validator use the derandomized `ci` profile. Mutation testing: about 3 to 10 mutants on the changed lines, recorded in this file. Scratch only under `.tmp/T-005/`; remove it before the report except small cited files.
- **What must not be repeated:** the tooling suite under `tools/agent-workflow/tests` (not yours); researching claims that already have a note in `docs/note/` (cite the note).
- **Ignored evidence paths:** `.tmp/T-005/` (approach note, mutation log).

### Research required before code

1. The YAML library at the installed version: safe loading, duplicate-key behaviour, how line numbers can be kept for error messages.
2. The validation approach (a schema library versus hand-written dataclasses): which one gives unknown-key refusal, typed sentinels, cross-field rules, all-errors reporting and JSON Schema export without a second definition; verify the API in the installed version, and the licence.
3. JSON Schema draft to target, and how the existing `contracts/schemas/*.v0.schema.json` files declare it.
4. Path resolution and containment on Windows and Linux in the standard library at Python 3.11 and 3.12 (links, junctions, drive letters, case, `..`), and how an object-store URI is told apart from a path without a hand-written rule list (a scheme registry in the profile contract).
5. Canonical serialisation for hashing (key order, numbers, Unicode normalisation of keys versus values: values such as keywords and folder names are kept verbatim).

### Configuration impact

Every profile block: `input`, `paths`, `runtime`, `storage`, `integrity`, `features`, `embedding`, `concepts`, `dedup`, `filters`, `router`, `vlm`, `review`, `decision`, `export`, `apply`, `ground_truth`, plus `schema_version`, `status`, `purpose`, `extends`. This task owns their schema, validation and the example profiles' agreement with it; the stages own their use.

## Step 0

(worker fills, then stops)

## Steps

## Completion report

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
