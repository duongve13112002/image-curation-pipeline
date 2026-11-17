# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: [PM_POLICY](../../.agents/policy/PM_POLICY.md) section 4). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

(The filled handoff of T-ROOTOVERLAP is at the end of this file.)

---

# T-ROOTOVERLAP (decision 284; R-029, R-011, R-001, R-031)

- **Task name:** refuse two `input.sources[]` whose roots overlap. Kind: code. Scope: `src/curation/profile/paths.py`, `profile/rules.py`, `decode/settings.py`, `decode/run.py`, `concepts/run.py`, tests, `docs/implementation-notes.md`, the generated profile schema rule index. Trivial: no.
- **Research required before code:** None: project-owned path code; `fspath.is_nested` and `paths.locations_overlap` read in this worktree (source-verified); no external API.

## Step 0

1. **Unknowns / failure modes:** (a) the message must name both source ids, while the profile path uses indexes and the runtime uses ids: the shared function takes (id, root) and returns (index of the later source, message). (b) The schema export lists every rule in `RULE_INDEX`: a new rule moves `contracts/schemas/profile.v0.schema.json` (a rule index, not a stage hash); regenerate and check no digest pin moves. (c) A fixture with overlapping roots. (d) Windows case folding is `normcase` in `fspath._key`; Linux keeps case. (e) Junction/symlink tests skip where neither is possible. (f) URIs: `locations_overlap` compares whole segments, so `a/b` vs `a/bc` is already disjoint.
2. **Questions:** none blocking. Proposed: label sources by id (`input.sources[crawl].root (...)`) in both callers so the text is identical.
3. **Plan:** (1) `source_root_conflicts` in `paths.py` reusing `locations_overlap`; (2) rule `source_roots_disjoint` in `rules.py`; (3) `check_source_roots` in `decode/settings.py`, called in `run_decode_pass` and S3 `prepare_source` next to `check_info_roots`; (4) tests (profile, decode, concepts, Hypothesis); (5) checks, lint, mypy, mutants, docs. Finish line = the brief's Finish check.

## Pre-mortem

- Fails if the rule compares unresolved text (a link into another root slips through): reuse `resolve_location`.
- Fails if profile and S0 diverge: one function, both call it.
- Fails if a pair is reported twice or a sentinel/non-text root crashes: pairs once (i<j); skip non-text/empty roots.
- Fails if an example profile or fixture already overlaps: run the configs sweep.
- Fails if the rule index change moves a hash: check the schema export test and digest pins.

## Configuration impact

None new: no key, default, literal or profile value is added; the rule reads the existing `input.sources[].root`. Retained literals in the changed path: the roots are `configurable`; the `scheme://` form is `protocol-bound` (already `paths._URI`).

## Steps

1. Read `paths.py`, `rules.py:59,1323`, `decode/settings.py`, `decode/run.py`, `concepts/run.py`, `fspath.py`; `locations_overlap` already resolves links, folds case via `normcase` and compares URI segments, so the new function only pairs sources.
2. Added `paths.py::source_root_conflicts`, rule `source_roots_disjoint`, `decode/settings.py::check_source_roots` (called in `run_decode_pass` and S3 `prepare_source`); regenerated `contracts/schemas/profile.v0.schema.json` (one rule-index entry).
3. Tests: `tests/profile/test_source_roots.py` (rule, links, case, URIs, 3 Hypothesis properties) and `tests/concepts/test_source_roots_runtime.py` (S0, S3, parity); ruff, ruff format, mypy bare and `--platform linux` clean.
4. Docs: `docs/implementation-notes.md` section, `docs/stages/S0-integrity.md` "Source roots".

5. Checks (slot-limited, `-n 1`, own basetemps under `.tmp/ro/`): `tests/profile` 2175 passed, 2 skipped (includes `test_config_key_effect`, schema export drift); `tests/cli` 89 passed; `tests/stages` + `tests/concepts` 796 passed, 2 skipped, **1 failed once** (`tests/concepts/test_s3_adopt_pass.py::test_one_scoring_shard_of_another_identity_refuses_the_stage_and_keeps_nothing`) while two other jobs ran at the same time; **not reproduced**: passed alone and with its whole file (7 passed); the traceback of the failed run was not kept (output was filtered), cause unknown; the test does not read source roots beyond the new check, which passes. `tests/fit`, `tests/export/test_s9_settings.py`, `tests/gpu_pass/{test_gpu_smoke,test_real_models,test_s2_adopt_parts}.py`, `tests/ground_truth/test_gt_profile.py`, `tests/router/test_s6_settings.py`, `tests/vlm/test_vlm_secret.py` (configs sweep dirs and the digest-pin suite): 1191 passed, 6 skipped. New files: 28 passed, 0 skipped on this machine after the junction fallback (12 + 16). `tests/decode/`, `test_evidence_hash_scopes`, `test_json_depth`: absent. An early first run of group A shared one basetemp with my mutant runs (157 errors in `tests/cli`): a collision of my own making, rerun clean above; a leftover runner of that run (PID 5132) was stopped by PID.
6. Static: `ruff check` "All checks passed!"; `ruff format --check src tests` "643 files already formatted"; `mypy` and `mypy --platform linux` "Success: no issues found in 554 source files".
7. Mutants (scratch copy of `src`, `.tmp/ro/mut.py`), all KILLED by the two new test files: M1 pair loop includes itself; M2 overlap negated; M3 wrong index reported; M4 empty root not skipped; M5 rule path index fixed at 0; M6 S0 call removed; M7 S3 call removed; M8 runtime check never raises.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does the existing comparison resolve links, fold case and handle URIs? | `src/curation/fspath.py:46-58`, `src/curation/profile/paths.py:71-88` (this worktree) | raw | `resolve` follows links (`Path.resolve`), `_key` applies `os.path.normcase`; URIs compare scheme then whole segments | source-verified |
| Which callers relate two configured locations? | `rules.py:1287-1321` (`_paths`), `rules.py:1351` + `decode/settings.py:85` (`info_root_conflicts`), `apply/settings.py:82-101`, `ground_truth/build.py:98-109`, `ground_truth/benchmarks.py:188` | raw | see class sweep in `docs/implementation-notes.md` | source-verified |

### Class sweep (each place checked)

- `info_root` vs `root`/`data_root`/other `info_root`: `paths.py:91` (`info_root_conflicts`), `rules.py:1351`, `decode/settings.py:85`: exists.
- source `root` vs `data_root`: `rules.py:1312-1320`: only write-inside-input (`is_under(wloc, iloc)`); a source root inside `data_root` is accepted. Reported, not fixed.
- source `root` vs another source's `root`: missing; now `paths.py::source_root_conflicts`.
- `apply.*` roots vs every source root: `apply/settings.py:82-101`: exists.
- `ground_truth.output.root` vs gold root and data root: `ground_truth/build.py:98-109`: exists. Gold root and benchmark roots vs `input.sources[]`: no rule (`benchmarks.py:188` is project containment only). Reported, not fixed.
- URI scheme compared case-sensitively (`paths.py:83`): unreachable (object backends register lower-case schemes). Reported, not fixed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Source roots must be disjoint (no new key) | `input.sources[].root` (existing) | rule `source_roots_disjoint` in `profile/rules.py`; `check_source_roots` at S0 and S3 | all example profiles unchanged (they validate: `tests/profile`) | override: `test_siblings_with_a_shared_name_prefix_are_accepted`, `test_a_non_default_pair_of_disjoint_roots_passes_the_check`; refusal: `test_equal_and_nested_roots_are_refused_...`, `test_the_decode_pass_refuses_overlapping_sources_before_any_view`, `test_s3_refuses_overlap` | configurable (roots); no new literal. Error text is a message, not a value |

No new key, default or literal. `not_run`: whole suite (PM, decision 288); the non-reproduced S3 adopt failure above was not investigated further (no traceback kept).

### Noticed, not done

- A source root inside `data_root` is accepted (`rules.py::_paths` checks only write-inside-input); `ground_truth.gold_source.root` and benchmark roots are not related to `input.sources[]`; `locations_overlap` compares URI schemes case-sensitively (unreachable today).
- Scratch `.tmp/ro/` (pytest base temps, some holding junctions made by tests) remains: remove it with `tools/agent-workflow/purge_tmp.py` (link-safe), not a recursive shell delete.

### Handoff (T-ROOTOVERLAP)

- **Current status:** implemented and checked; nothing committed. Changed: `src/curation/profile/{paths,rules}.py`, `src/curation/decode/{settings,run}.py`, `src/curation/concepts/run.py`, `contracts/schemas/profile.v0.schema.json` (one rule-index entry), `docs/implementation-notes.md`, `docs/stages/S0-integrity.md`, tests `tests/profile/test_source_roots.py`, `tests/concepts/test_source_roots_runtime.py`, this file.
- **What was already done:** `source_root_conflicts` (one function) behind rule `source_roots_disjoint`, `check_source_roots` at S0 and S3; finish check covered by tests (equal, nested both ways, sibling prefix accepted, link/junction, case follows the OS, URI segments and schemes, runtime parity, 3 Hypothesis properties); 8 of 8 mutants killed; no example profile or fixture needed a change; no stage hash or digest pin moved.
- **What the next agent must do:** PM runs the whole suite after the group merge; decide on the three "noticed" items; look at the one unreproduced S3 adopt failure if it recurs.
- **What must not be repeated:** do not share one pytest basetemp between concurrent runs (it is wiped at start); do not run an `-n 1` profile group together with other jobs under a 2-slot limit (it took about 2 hours).

## Review (Opus)

**Step 0 (read-only, continued).** (1) Unknowns: link/junction behaviour on this Windows host, `Path.resolve` on an unreadable root, S3 caller order vs profile order, whether the rule index feeds a hash. (2) Questions: none. (3) Plan: read `git diff 658449f HEAD`; run the two new files once; one probe script (`.tmp/rr/probe.py`) for semantics, late link and failure paths; 3 runtime-patch mutants (`.tmp/rr/mutplug.py`, no source copy); findings here. Finish = verdict line.

**Checks run** (all via `test_slot.py`, base temps under `.tmp/rr/`): new files `-n 1`: 29 passed (handoff says 28; count only). Probe (Windows 11, Python 3.12.10): equal, nested both ways, `a/` vs `a`, `./a` vs `a`, absolute vs relative, `A/sub` vs `a` (Windows folds) and a missing root `nope/deep` vs `nope` all refused; `a` vs `ab`, `s3://b/a` vs `s3://b/ab` accepted; `s3://b` vs `s3://b/a` refused; three-way gives 3 problems, each pair once. Message: `input.sources[web].root (a/sub) overlaps input.sources[crawl].root (a): ...`, so both ids and both roots appear as configured. **Late link:** profile function before the link `[]`; after a junction `lnk -> a/sub` was made, `check_source_roots` raised `DecodeConfigError` (S0 raises before any view; S3 wraps it as `ConceptsInputError`). Link removed without recursion, target kept.
**Failure paths:** missing root: `resolve(strict=False)` keeps the tail and is compared lexically (probe). Unreadable root: source-verified, not run. Python 3.12 `ntpath._getfinalpathname_nonstrict` treats winerror 5 (access denied) as "stop resolving" (`ntpath.py:674`), and posix `realpath` non-strict ignores `lstat` errors, so the check falls back to the lexical path and never crashes. A link inside an unreadable root cannot be followed, and the listing could not read it either. Relative root: joined to `project_root` (`paths.py:73`).
**Hashes:** `check_source_roots` is not in `stage_hash_of` or any input digest; `RULE_INDEX` is used only by `profile/export.py:71` (the schema rule list). The schema diff is the one new entry.
**Mutants (mine, runtime patches):** R1 S3 drops its own source from the list: KILLED (`test_s3_refuses_overlap`); R2 only the first conflict reported: KILLED; R3 links not resolved (lexical abspath): KILLED.

| # | Sev | file:line | Finding | Reproduction | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|---|
| 1 | P3 | `src/curation/concepts/run.py:179` | S3 moves the current source to the end of the list, so its message can name the pair in the opposite order to S0 and the profile. The verdict is the same; only the text differs. | profile `[x: a, y: a/sub]`, `prepare_source(x)` lists `[y, x]` | S3: "sources[x].root (a) overlaps sources[y].root (a/sub)"; S0/profile: "sources[y] ... overlaps sources[x]". Expected the same text everywhere | pass `[(s.id, source.root if s.id == source.id else s.root) for s in settings.rules.sources]` (profile order) |
| 2 | P3 (not proven) | `src/curation/profile/rules.py:1312` | Noted gap 1: a source root inside `data_root` is accepted. Harm needs a source root at a key prefix the pipeline writes or deletes under; I found no shipped profile or layout that does this. | none built | not a proven defect | follow-up rule `is_nested(iloc, data_root)` if the PM wants it |
| 3 | P3 (not proven) | `src/curation/ground_truth/benchmarks.py:188` | Noted gap 2: gold and benchmark roots are not related to `input.sources[]`. Curating a folder that also holds gold images is not refused by any requirement (R-007 only forbids scoring a verifier on its own family's labels), so this is a policy question, not a defect. | n/a | not a proven defect | PM/user decision |

Probe note: `s3://b/a/./x` vs `s3://b/a/x` is accepted. That is correct for object keys, where `.` is a literal segment. `S3://` vs `s3://` is accepted (builder: unreachable, not re-verified).

Scratch: `.tmp/rr/` about 0.02 GB written, removed with `purge_tmp.py` (link-safe). Nothing left running.

**Verdict: PASS** (no P0-P2; 3 P3).
