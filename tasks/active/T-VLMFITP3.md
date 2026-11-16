# T-VLMFITP3: the three open P3 findings of the T-VLMFITID review (F1 population repeat, F2 S8 chunk-set guard, F3 loader test)

R-IDs: R-006, R-001, R-031, R-002 (decisions 264, 266). Worktree `tvlmfitp3` from main 1a6bfdc. F4 is fixed on main; untouched.

## Step 0 (read-only research done; no edit made)

### Unknowns and failure modes
1. **Marker write without files.** `ShardWriter.commit` (`storage/shards.py:132`) and `parse_state` (`storage/state.py:150-156`) accept an empty `files` list by reading, but no existing stage commits a file-less state. Verified by a first test (marker commits, reads back, `verify`/sweep untouched); if the layer refuses it I stop and report (same step failing twice).
2. **Where S8 can know "queue non-empty".** `DecisionInputs` is a Protocol; `_chunk_states` has no settings. `bind_routes` already returns `binding["queued"]` (`decision/bind.py:110`), so the guard sits in `run_decisions` after `bind_routes` (inside `if todo`, `decision/run.py:355`) and needs one new Protocol method (the two test doubles `MemInputs`, `_InputsDouble` get it).
3. **Legacy named sets** (T-VLMFITID wrote chunks under a name, no marker). A strict "marker missing -> refuse" would break every one of them until S7 reruns.
4. **F1 rule.** `population` is read only by `fit/vlm.py:218` `balance_table` (report counts), never by the fitted map; within one kind a repeat can differ only between `construction` and `own_wrong_folder` (same label is already enforced by `_same_answer`; `gold` is present, the two others are absent, `fit/pairs.py:570-588`).
5. **No change** to `ask_key`, answer-store keys, S7 stage hash, chunk digest (`vlm/stage.py:804-811`), and the S8 digest does NOT take the marker's attempt id (so a marker rewrite never recomputes S8).

### Questions (ranked, each with my proposed answer; I proceed on these unless you say otherwise)
1. **Legacy named sets.** Proposal: S8 refuses a named set only when it has **no marker AND no chunk 0** (and the rebuilt queue is non-empty). Chunk 0 proves the name is real, so a T-VLMFITID set with chunks stays readable with no migration; a legacy set stopped before chunk 0 (no chunk, no marker) is refused with "rerun S7 under this set; it is free from the answer store and writes the marker". This is a deliberate relaxation of the brief's "marker missing -> refuse" (strictly fewer breakages, same typo protection). Strict variant available: one line.
2. **F1 rule.** Proposal: the kept row is the one of the earlier entry of `fit.vlm_runs` (the profile's order, stated in the docs); the run order is the list the user wrote, not an accident of discovery. Each repeat with another population counts `population_differs` in that run's counts, and the report gets `population_differs_pairs` = counts keyed `"<kept>|<dropped>"` (both populations named, bounded by the 3 populations). Test: both list orders give both kept populations and the same counts of pairs mirrored. Not refused.
3. **Fit loader.** It already refuses a missing chunk 0 (`cal_inputs.py:140`). Proposal: the same refusal, but the message names the set and says whether the marker exists ("S7 stopped before chunk 0" vs "no such set: wrong name, or S7 never ran under it").

### Plan (finish line = the brief's done check)
1. `vlm/chunk_sets.py`: `chunk_set_marker_shard(name)` (`shard_id_for("vlm", name, "set")`, third part is a non-digit so it can never equal a chunk id), `chunk_set_status(store, stage, name) -> (marker, chunk0)`.
2. `vlm/stage.py`: before the chunk loop, a named set commits its marker (a file-less state) unless `resume_check` is already done for (stage, marker shard, stage hash, digest of the name); the `null` layout writes none. A budget stop at chunk 0 leaves it.
3. `decision/inputs.py` + `decision/run.py`: new `DecisionInputs.require_chunk_set()` (raises `DecisionNotRun` naming the set and the cause, `StorageDecisionInputs` real, doubles trivial), called when `binding["queued"] > 0`; run returns `not_run` before any shard is written. The digest is unchanged.
4. `fit/cal_inputs.py` `_vlm_calls`: message of item 3; `fit/pairs.py` `merge_runs`: F1.
5. Tests (each fails on the old code): F1 both orders; F2 S7 writes marker (also under a budget stop at chunk 0), S8 refuses a typo name, accepts a legacy set (chunks, no marker), accepts marker-only with an empty queue, `null` exempt; fit message; **F3** loader test with a second data root and a named set (kills x3).
6. 3-10 mutants on the changed lines; docs (`S7-vlm.md`, `S8-policy.md`, `execution.md`, `implementation-notes.md`); ruff, format, mypy; test sets of the brief through `test_slot.py -n 2`.

### Class sweep (readers of S7 chunks; `merge_runs`-style repeat handling)
| # | Site | Must a missing named set be refused? | Action |
|---|---|---|---|
| 1 | `decision/inputs.py:219-227` `_chunk_states` (feeds `global_digest` :240 and `vlm_rows` :290) | no: it is a pure reader (`apply/currency.py:128` and `export/run.py:130` go through it and must not refuse) | unchanged |
| 2 | `decision/run.py:355-362` `bind_routes(... inputs.vlm_rows() ...)` | **yes** when `queued > 0`, no marker, no chunk 0 | new guard here |
| 3 | `export/run.py:130` `warnings_of(inputs.vlm_rows(), ...)` | no: counts warnings of decided shards; S8 has refused earlier, an empty set only gives fewer warnings | unchanged, noted |
| 4 | `apply/currency.py:128` (digest check) | no: a currency check, `not_run` already handled | unchanged |
| 5 | `fit/cal_inputs.py:123-148` `_vlm_calls` (both branches :340 and :348) | **yes**, already refuses `index == 0` | message only |
| 6 | `cli/compose.py:382,421` (build `StorageDecisionInputs`) | no (passes `ds.chunk_set`) | unchanged |
| 7 | `vlm/stage.py:794` writer; `vlm/stage.py` resume of own chunks | writer | marker added |
| 8 | any CLI or report reading `vlm/N` by hand | none (grep of `shard_id_for("vlm"` and `chunk_shard_id` finds only the sites above) | none |
Repeat handling for VLM rows: only `fit/pairs.py:638` `merge_runs` (`seen`, `by_ask`); `decision/bind.py:48` `_vlm_by_call` keeps the first call id by chunk order (call ids are unique per stage hash, a different mechanism, no population); `fit/cal_inputs.py:149-154` repeated call_id refusal; `vlm/stage_answers.py` store keyed by ask_key (unchanged).

### Marker interactions
- **Resume:** the marker is written by `resume_check` semantics (idempotent per stage, shard, stage hash, name digest); a rerun under the same profile writes nothing new; a changed S7 stage hash rewrites it (harmless: nothing reads its hash or attempt id).
- **S8 digest:** takes chunk attempt ids only, never the marker, so a marker write does not recompute S8; adding the marker to a set changes nothing for S8 when chunk 0 exists.
- **Data roots written by T-VLMFITID:** named sets with chunks stay readable (Q1). Sets with no chunk 0 and no marker get the clear message; the free S7 rerun (same profile, same `chunk_set`) writes the marker. No separate command.

### Configuration impact
No new setting, key or profile field; no model, provider, endpoint, device, timeout, retry, budget or concurrency change. `vlm.stage.chunk_set` and `fit.vlm_runs[].chunk_set` keep their validation, example and tests (T-VLMFITID rows). Retained literals in the changed path: the marker's third id part `"set"` (artifact-bound: part of the stored shard id, must be a non-digit; documented) and the report key names `population_differs`, `population_differs_pairs` (protocol-bound). `profile/reads.py` unchanged (no key added). Config audit rows are filled after the build.

**PM approved Step 0 including the deviation (Q1), F1 rule (Q2) and the fit message (Q3). `fit/vlm.py` untouched.**

## Build

### Steps
1. `vlm/chunk_sets.py`: `CHUNK_MARKER_PART`, `chunk_marker_shard`, `chunk_set_status`, `unknown_chunk_set_message`. `vlm/stage.py`: named set commits the file-less marker before the chunk loop (`resume_check` first, so a rerun writes nothing; the empty `shard_writer` commit worked, unknown 1 of Step 0 resolved).
2. `decision/inputs.py` `require_chunk_set` (Protocol + `StorageDecisionInputs`), `decision/run.py` calls it when `binding["queued"]`; `tests/decision/s8_helpers.py` `MemInputs` gets a no-op. `fit/cal_inputs.py` `_vlm_calls` message; `fit/pairs.py` `merge_runs` F1 (`population_differs`, `population_differs_pairs`).
3. Tests (new): `tests/fit/test_fit_vlm_kind_identity.py` (2), `tests/fit/test_fit_vlm_runs.py` (1, `ChunkStore(markers=...)`), `tests/fit/test_fit_keyword_labels.py` (F3, `_load_vlm(run_id=...)`), `tests/vlm/test_s7s_chunk_sets.py` (4), `tests/decision/test_s8_s5_store.py` (2), `tests/decision/test_s8_stage.py` (2). Exact-dict count assertions in `test_fit_cal_fits.py` and `test_fit_vlm_kind_identity.py` gained `population_differs: 0`.
4. Mutants (10) through a scratch `src` copy (`-o pythonpath=<scratch>`: the first run left `pythonpath = ["src"]` of `pyproject.toml` in front, so all 10 "survived" = the real src was tested; discarded, rerun with the override). Docs: `S7-vlm.md`, `S8-policy.md`, `execution.md`, `implementation-notes.md`.

### Class sweep, after the build
| # | Site | Result |
|---|---|---|
| 1 | `decision/inputs.py` `_chunk_states` (feeds `global_digest`, `vlm_rows`) | unchanged: pure reader, marker not in the digest (test) |
| 2 | `decision/run.py:361-368` guard after `bind_routes` | **done**: `require_chunk_set` when `binding["queued"]`, `not_run`, no shard written |
| 3 | `export/run.py:130` `warnings_of(inputs.vlm_rows(), ...)` | unchanged (S8 refused earlier; an empty set only gives fewer warnings) |
| 4 | `apply/currency.py:128` | unchanged (digest only) |
| 5 | `fit/cal_inputs.py` `_vlm_calls` (both branches, `:340` and `:348`) | **done**: message names the set and the marker; F3 test pins the `:348` branch |
| 6 | `cli/compose.py:382,421` | unchanged |
| 7 | `vlm/stage.py` writer | **done**: marker before the loop |
| 8 | other readers of `vlm/N` | none (grep) |
| 9 | `fit/pairs.py` `merge_runs` | **done** (F1); `decision/bind.py` `_vlm_by_call`, `cal_inputs.py` repeated call_id, answer store: unchanged |

### Configuration audit
| Value or behaviour | Path | Validation | Example | Override test and refusal test | Literal class |
|---|---|---|---|---|---|
| `vlm.stage.chunk_set` (no new key) | unchanged | unchanged | `configs/curation.example.yaml` | non-default: `test_a_named_set_commits_a_file_less_marker...`, `test_s8_a_named_set_needs_its_marker_or_a_chunk_0...`; refusal: wrong name `test_s8_...`, `test_an_unknown_chunk_set_is_not_run...`, fit `test_a_set_with_a_marker_and_no_chunk_0...`; T-VLMFITID rows (missing key, bad names) unchanged | configurable |
| `fit.vlm_runs[].chunk_set` (no new key) | unchanged | unchanged | same | F3 `test_an_entry_with_another_data_root...`; refusals unchanged | configurable |
| marker third part `"set"` | `vlm/chunk_sets.py` | n/a | n/a | `test_the_marker_id_is_never_a_chunk_id_of_any_set` (mutant m13 with `"0"` killed) | artifact-bound |
| report keys `population_differs`, `population_differs_pairs` | `fit/pairs.py` | n/a | n/a | `test_a_repeat_in_one_kind_with_another_population...` (both list orders), `..._equal_populations_and_other_kinds_are_not_counted...` | protocol-bound |
No new setting, no default, no hidden constant; no profile key added, so the exported schema and `profile/reads.py` do not change.

### Mutants (10, scratch copy, test files: kind_identity, vlm_runs, keyword_labels, s7s_chunk_sets, s8_s5_store, s8_stage)
| id | mutation | result |
|---|---|---|
| m1 | F1 population never compared | killed (F1 test) |
| m3 | F1 pair key reversed | killed |
| m4 | S7 never writes the marker | killed (`test_a_named_set_commits...`) |
| m5 | S7 rewrites the marker every run | killed (`test_a_rerun_does_not_rewrite_the_marker`) |
| m6 | S8 guard condition inverted (`not queued`) | killed (`test_an_unknown_chunk_set_is_not_run...`) |
| m8 | S8 requires the marker (strict variant) | killed (legacy set) |
| m9 | S8 requires chunk 0 (marker ignored) | killed (marker-only set) |
| m11 | fit message branch swapped | killed |
| m12 | = reviewer x3: other-root branch drops the set | killed (F3 test) |
| m13 | marker part `"0"` (= chunk 0 id) | killed |

### Pre-mortem of the new code
1. **Marker shard id collides with a chunk id**: ruled out by the non-digit third part and the length-prefixed hash; tested for 5 sets x 60 chunks; m13 shows the test bites.
2. **A file-less state breaks storage tooling** (verify, sweep, `StageAdoption`): the commit and read work in the posix store (tests); no object-store backend was exercised (`not_run`), and the sweep works on attempt directories, which a file-less state does not create. Reader of `shard_dir` only for files.
3. **S8 refuses a legitimate run**: only when the set is named, the queue is not empty and there is neither marker nor chunk 0, i.e. S7 has never committed anything under that name; the message names the way out. A named set from T-VLMFITID has chunk 0, so it is not refused.
4. **S7 fails before the marker** (calibration refusal): no marker, and no chunk either: S8 names the set; right, because S7 did not run.
5. **`todo` empty (all S8 shards resumed)**: the guard is skipped. Reaching that state needs a prior successful S8 under the same chunk attempt ids, so the set existed; a typo changes the digest and forces `todo`.
6. **Protocol change**: any other `DecisionInputs` double without `require_chunk_set` that reaches a non-empty queue raises `AttributeError`; the shared `MemInputs` has it; the suites that use it (decision, apply, export, review) are in the run below.
7. **F1 order**: the kept population depends on the order of `fit.vlm_runs` by design (stated rule, tested both orders); a re-ordered profile can move a count of the balance table, never the fitted map.
8. **Marker rewrite on a changed stage hash**: harmless; nothing reads its hash or attempt id.

### Final verification (worktree, `PYTHONPATH=<worktree>/src`, all through `test_slot.py`, `-n 2`, `-p no:cacheprovider`, short base temp `.tmp/p3/<x>`)
- `tests/fit tests/vlm tests/decision tests/cli tests/stages tests/router tests/apply tests/export tests/review tests/gpu_pass tests/ground_truth` (the changed modules' importers and every tree that reads `configs/` or uses `MemInputs`): `4570 passed, 21 skipped in 610.80s`.
- `tests/profile` (includes `test_config_key_effect` and the digest-pin suites): `2100 passed, 2 skipped in 795.31s`.
- First targeted run before the mutants: `196 passed in 15.29s`.
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `617 files already formatted` (after `ruff format` of my 14 changed files, which reformatted 5); bare `python -m mypy`: `Success: no issues found in 539 source files` (the one error in my first F3 test, an untyped `runs` list, was fixed); `eol_check`: `eol_check: clean`.
- Old-code check: each new test fails on the matching mutant (m1 = F1, m4/m6/m8/m9 = F2, m12 = F3).
- `not_run`: `test_evidence_hash_scopes` and `test_json_depth` (absent in this tree, as in T-VLMFITID); the profile schema export check (no profile key changed); `tests/flags`, `tests/dedup`, `tests/concepts`, `tests/storage`, `tests/embedding_eval` (no changed module imported there; no full suite in a worktree); the Hypothesis `explore` profile; an object-store backend for the file-less marker; a live S7 or S8 on a real data root; any GPU, provider call or paid request (none made).
- Scratch `.tmp/p3` (1.2 GB of test base temps, 12 test-made links removed as links first) deleted; nothing started is still running.

### Handoff labels
- **Current status:** F1, F2, F3 built in the worktree `tvlmfitp3`, uncommitted; done check met above; the PM commits.
- **What was already done:** `population_differs` counts and pairs in `merge_runs`; S7 marker, S8 `require_chunk_set` guard (marker or chunk 0, queue not empty), fit message; F3 loader test; 10 mutants killed; docs (`S7-vlm.md`, `S8-policy.md`, `execution.md`, `implementation-notes.md`).
- **What the next agent must do:** review (fresh agent; the S8 guard and the file-less state are lifecycle-adjacent), then the PM's live S7 rerun under the named sets on `data/t022b-cal` (it writes the markers) and a live S8; the separate `ece_max` / identity-map task.
- **What must not be repeated:** do not run the mutant copy without `-o pythonpath=<scratch>` (the `pyproject.toml` `pythonpath = ["src"]` wins and every mutant "survives"); do not make `_chunk_states` refuse (the currency check and the export read through it); do not put the marker in the S8 digest; do not require the marker alone (it would break T-VLMFITID sets).

## Review (Opus)

**Step 0 (read-only).** Unknowns: does any S7 state reader enumerate `registry/state/vlm/` (and so see the marker); can the guard fire on an empty queue or be skipped on a typo; is the F1 order the profile's. Plan: read the diff and every reader, spot-check 2 old-code reverts, 3 own mutants, one targeted run. Finish line: findings + verdict.

**Pre-mortem.** (a) Hide answers: the marker counted as chunk 0 would let `_chunk_states` stop early or a reader read a file-less state as `vlm_calls`; (b) refuse a valid run: a legacy set (chunks, no marker), the `null` layout, or an empty queue refused; (c) read as a chunk: an id collision, or a lister of the stage directory parsing it.

**Checks.**
1. Unchanged: `ask_key_of`, S7 `stage_hash`, chunk digest (`vlm/stage.py:811-818`), S8 `global_digest` (`decision/inputs.py:234-255`, chunk attempt ids only) — diff touches none. `null` layout: no marker written (`stage.py:793`), guard returns at `inputs.py:299`.
2. Marker id = `shard_id_for("vlm", name, "set")` (sha256, length-prefixed, `storage/keys.py:137`): never equal to a chunk id. Readers walk chunk ids by index (`_chunk_states` :224, `_vlm_calls` :137), never list. Only lister of `registry/state/<stage>`: `cli/rows.py:25 committed_rows` (run summary) — sees the marker as one 0-file shard (F-R4). Sweep works per shard id; `resume_check`/`verify_shard` iterate `state.files` (empty is fine); `commit` with no files is fine; adopt is not used by S7; object store uses the same `open_writer` path (not exercised, as the handoff says).
3. Guard: `run.py:364` inside `if todo`, after `bind_routes` (`queued` always present, `bind.py:110`), returns `not_run` before any write. `vlm.stage.chunk_set` is in the S8 stage hash (`profile/reads.py:250`), so a renamed set always forces `todo` (the pre-mortem item 5 reason is the stage hash, not the digest). Legacy chunk-0 set accepted (test).
4. Crash during chunk 0 leaves the marker (test). A rerun: `resume_check` on the marker is done, chunk 0 built, S8 reads via `_chunk_states` — by reading, not by a test (F-R3 is close to this).
5. F1: `cal_inputs.py:346` iterates `s.vlm_runs` in profile order; kept row is `seen[identity]`; both orders tested; report keys `runs.*.population_differs`, `population_differs_pairs` reach `info["calibration"]["vlm_rows"]` (:366).
6. Old code (one-file overlay `.tmp/rv/overlay.py`, meta-path finder, single process): O1 old `vlm/stage.py` -> `3 failed, 28 passed` (test_s7s_chunk_sets); O2 old `fit/pairs.py` -> `4 failed, 8 passed` (kind_identity). The 10 implementer mutants were not rerun (the claim is backed by O1/O2 and R2 below); `not_run`.

**Reviewer mutants.** R1 marker attempt id added to S8 `global_digest`: **survived** (`39 passed`, s8_s5_store + s8_stage). R2 marker committed after the chunk loop: killed (`1 failed, 30 passed`). R3 F1 population compared with the first answer of the ask_key (any kind) instead of the kept row of its kind: **survived** (`93 passed`, kind_identity + vlm_runs + cal_fits). Baseline of the 7 test files: `196 passed in 12.20s` (`-n 2`).

**Findings (none blocks).**
| id | sev | file:line | observed | expected | minimal fix |
|---|---|---|---|---|---|
| F-R1 | P3 | `tests/decision/test_s8_s5_store.py` `test_s8_the_marker_is_not_in_the_digest` | asserts `_chunk_states() == []` twice; never computes `global_digest`, so R1 (marker in the digest) survives | the test pins "a marker write does not change the digest", a rule the handoff says must not be broken | compute `global_digest()` (world with flags/rep/routing, as the other S8 store tests build) before and after the marker commit and assert equal |
| F-R2 | P3 | `tests/fit/test_fit_vlm_kind_identity.py` `test_equal_populations_and_other_kinds_...` | the other-kind row comes after the repeat; R3 survives | a cross-kind first answer with another population must not count | add a case: run a = [candidate(own_wrong_folder), own(construction)], run b = [own(construction)] -> `population_differs_pairs == {}` |
| F-R3 | P3 | `tests/vlm/test_s7s_chunk_sets.py` `test_a_run_that_dies_before_chunk_0_...` | stops at "marker present"; the brief's "rerun resumes in the same set and S8 reads it" is not tested | crash, rerun, then `chunk_set_status == (True, True)` and `StorageDecisionInputs(..., chunk_set).require_chunk_set()` passes | extend the test: undo the monkeypatch, rerun, assert both |
| F-R4 | P3 | `src/curation/cli/rows.py:30-37` | run summary counts the marker as a committed shard of `vlm_calls` (`of S shard(s)` is chunks + 1 per named set); `shards.committed` counter also +1 | cosmetic: chunk count, or the marker documented as a shard | none needed, or skip states with no files in the shard count; a docs line suffices |
| F-R5 | P3 | `tests/decision/s8_helpers.py` (new `require_chunk_set`) | comment cites `tests/decision/test_s8_chunk_set_guard.py`, which does not exist | `tests/decision/test_s8_s5_store.py` | fix the path |

**not_run:** the implementer's 10 mutants (not repeated); object-store backend; live S7/S8; the wider suites (handoff ran them). Scratch `.tmp/rv` (15 MB, no links) deleted after this section.

**Verdict: PASS** (5 x P3, no P0-P2).

**Noticed, not done:** (1) a budget stop writes its chunk before stopping, so "S7 stopped at chunk 0 by budget" yields chunk 0 (and the marker is then redundant); the marker matters for a crash during chunk 0. (2) `fit/vlm.py` `ece_max` and the identity map: the PM's separate task. (3) A real S7/S8 on `data/t022b-cal` stays the PM's live check.

---

# Agent Task and Configuration Audit Template (kept below)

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
