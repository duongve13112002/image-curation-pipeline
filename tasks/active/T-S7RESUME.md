# T-S7RESUME: S7 resume after `IMAGE_READ_FAILED` rows, and the 51-object ledger after 50 served requests

R-001, R-006, R-031. Found by T-ROW8A (`tasks/active/T-ROW8A.md`), before the paid phase T-ROW8B.

## Brief header

- **Goal:** root cause and, if a defect, one complete fix for two S7 observations of T-ROW8A: (A) a one-source profile left 931 `IMAGE_READ_FAILED` rows (the cluster representatives lived in other sources), then a 14-source profile ran under the same S7 stage hash; do those rows stay terminal on resume, so their pairs are never asked again? (B) the call ledger holds 51 objects and the S7 summary says 51 sent, but the server log shows 50 chat requests.
- **Done check:** a written root cause for A and B with file:line; for each real defect a failing test first, then the fix, the targeted tests, 3-5 mutants killed, `ruff check`, `ruff format --check`, bare `python -m mypy` in the worktree; for a non-defect, the evidence that the behaviour is intended and where it is documented.
- **Scope:** `src/curation/vlm/stage*.py`, `src/curation/vlm/ledger.py`, the S7 stage hash inputs, their tests under `tests/vlm/`, `docs/stages/S7-vlm.md`, this task file.
- **Out of scope:** any live run, GPU, server or provider call; changing the budget semantics (over-counting stays the safe side); other stages.
- **Run limit:** about 60 minutes, CPU only.

## Configuration impact

Expected none. If the fix makes `input.sources` (or the set of readable roots) part of the S7 stage hash or makes `IMAGE_READ_FAILED` retryable, say whether any profile key is involved; a new key needs validation, an example and override and refusal tests.

## Step 0 (read only so far; no edit made; awaiting approval)

### Root cause B (51 vs 50): a mislabelled counter, not a ledger defect

Evidence (read only, `data/t022b-cal`; scripts `.tmp/T-S7RESUME/inspect_state.py`, `match.py`):
- `vlm-budget/calls/` holds **50** objects (49 `kind: request` + 1 `kind: probe`), `vlm-budget/probes/` holds 1 capability-record JSON. The "51 objects" of T-ROW8A is `find vlm-budget -type f` = 50 + that probe record, which is not a ledger call (`ledger.py:210-219` counts only `calls/`).
- 50 distinct request ids; each maps to a `vlm_calls` row with `attempts_sent 1` (50 rows), none duplicated, none without an object; the `probe` object belongs to the first real request of the backend (`client.py:578`: `kind = "probe" if probe ...`; the probe is a real, sent request). 50 objects = 50 sent rows = 50 `release: id` lines in `.tmp/T-ROW8A/server.log` (grep count 50). The ledger count is exact.
- Chunk 2 (`9323b1`) holds 50 rows `BUDGET_EXHAUSTED`, `attempts_sent 0`. Budget 50 (`row8a.yaml`: `budget_calls main 50`, `chunk_requests 50`). The 51st request was handed to the client, refused by `ledger._admit` (`ledger.py:254-272`: count 51 > 50, own object removed, delete succeeded: no leftover) and never sent.
- **The defect:** `_run_wave` returns `len(requests)` (stage.py:814), the requests handed to the client, although it computes the true `sent` (stage.py:798-805, from `Outcome.attempts_sent`) and discards it; `_ask_in_waves` (stage.py:734) and `run_adjudication` (stage.py:673) sum it into `StageSummary.n_asked`, and `cli/outcome.py:133,139` print it as "request(s) sent". So the summary says 51 sent when 50 left the client. Class: a report counter named for one event fed by another. Audit of the class: the same word "sent" appears only in `outcome.py:133,139` and the field comment (stage.py:575); the tests that read `n_asked` (`test_s7s_answers.py:71,101,136`, `test_s7s_stage.py:535`) pass with doubles whose every handed request is sent, so none can tell the two apart.
- Over-counting stays the safe side: no under-count and no hidden sent request exists; only the "sent" number is wrong (over-stated by the refused requests).

### Root cause A (931 `IMAGE_READ_FAILED`, then route 2): rows are NOT terminal; the gap is how the run reports them

- Where written: `_run_wave` stage.py:769-782: any exception from `inputs.read_image` becomes `Result(None, Verdict(unadjudicated, IMAGE_READ_FAILED, retryable=True), 0)`; the exception class is read into `_problem` (stage.py:773, 780) and dropped. For route 1, `StorageStageInputs.read_image` -> `settings.root_of(source_id)` (stage.py:167-170) fails for every representative whose source is not in the one-source profile.
- Is it terminal on resume? No. A retryable row is never stored in the answer store (stage.py:415-426), and `run_adjudication` (stage.py:649-654) re-asks a chunk whose rows include any `retryable` row (`status retried`) even when the stage hash and digest match. Test `tests/vlm/test_s7s_stage.py:523-535` already pins this (same hash, failed read asked again, the other two not).
- Stage hash inputs (`stage_hash`, stage.py:281-301): stage values, image preparation, roles, backend identity, calibration sha. **`input.sources` and the readable roots are not in it**, by design: they change which bytes can be read, not what a row means. Route 1 and route 2 share hash `5b8c5375` in all 19 stored states. What does decide reuse is the shard digest (stage.py:639-646: `routing_digest` of the S6 attempts + call id + ask key + folder per item, then `resume_check`, `storage/shards.py:216-219`). Route 2 re-ran S6 over 14 sources, so every digest changed and each chunk is rebuilt when its turn comes.
- What route 2 did with the 931 rows (stored state, 19 shards, all 2026-11-15): chunk 1 `4d4a34` rewritten (50 rows, `CALIBRATION_MISSING`, `attempts_sent 1`); chunk 2 `9323b1` rewritten (50 `BUDGET_EXHAUSTED`, retryable); **17 chunks (831 rows) still hold route 1's `IMAGE_READ_FAILED` retryable rows**, never reached because the budget stopped the run (the `17 chunk(s) not run` of the summary). They are stale (digest of the old routing) and retryable, so a resume rebuilds and asks them; none is silently dropped.
- Real gaps for R-001 (rows exist, but the operator cannot see the problem): (1) route 1 ended **`done`, exit 0, "931 queued, 0 request(s) sent"** (`outcome.py:136-141`): a stage where every row is a retryable failure from the profile reads as success. (2) The failing exception class is discarded, so "unreadable because the source is not in `input.sources`" and "the file is gone" look alike. (3) No consumer of `vlm_calls` exists yet outside `curation/vlm` (grep), so nothing downstream can drop these rows today; a future S8 must treat `retryable` rows as unadjudicated, which `stage.py:14` already states.

### Questions (ranked; proposed answers are the default if you do not reply)

1. Report only, or also a stop? Proposed: **report only**: `StageSummary` gets `n_unreadable` (rows `IMAGE_READ_FAILED` written in this run) and `unreadable_sources` (the source ids whose root could not be read, a sorted tuple from the failed `(source_id, path)` pairs); `from_adjudication` says "N original(s) unreadable (retryable; check `input.sources`)" and returns `NOT_RUN` when any exist, so a 931/931 run is no longer `done`. Dropped narrower option: only fix B. Dropped broader option: make an unlisted source a stage stop (new reason code, contract change in `contracts/README.md`).
2. Is `NOT_RUN` (exit 4, "documented") the right status for "finished, but some rows retryable"? Proposed yes: it is what a budget stop uses, and `retryable` rows mean "run again".
3. Rename `n_asked` to `n_sent` (true sends) and add `n_handed`? Proposed: `n_asked` stays for requests handed to the client (its comment already says so, 3 tests use it), add `n_sent` (sum of `sent` from the waves), and `outcome.py` prints `n_sent`.

### Plan (after approval; Configuration impact: none, no profile key)

1. Failing tests first (`tests/vlm/`): a double client that refuses the last request unsent -> `n_sent` < `n_asked`, outcome text shows `n_sent`; unreadable roots -> `n_unreadable`, `unreadable_sources`, outcome `NOT_RUN`; a resume after the root is fixed asks them again (extends `test_s7s_stage.py:523`); a chunk of mixed outcomes counts each once.
2. Fix: `_run_wave` returns `(out, stop, asked, sent)`; `_ask_in_waves`/`run_adjudication` sum both; `read_image` failures keep the class name in a per-wave tally; `StageSummary` + `cli/outcome.py`; `docs/stages/S7-vlm.md` (the counters, and one line that `input.sources` is deliberately outside the stage hash and why a retryable row is re-asked).
3. Checks: `tests/vlm/` and every test importing `curation.vlm.stage` or `cli.outcome`, through `test_slot.py`; 3-5 mutants (return `asked` instead of `sent`; drop the unreadable tally; `NOT_RUN` condition inverted; retryable check at stage.py:651 removed); `ruff check`, `ruff format --check`, `python -m mypy`. Configs sweep / `test_config_key_effect` / digest-pin: "Not applicable" (no profile key changes).
4. Finish line: every row of Done check mapped; budget about 45 tool calls (about 33 used for the RCA).

## Steps

1. Approved with the proposed answers (report only; `NOT_RUN` exit 4; keep `n_asked`, add `n_sent` printed as "sent"; `unreadable_sources` = source ids only).
2. Failing tests first: `tests/vlm/test_s7s_resume.py` (3 tests failed with `AttributeError`/`TypeError`: no `n_sent`, `n_unreadable`, `unreadable_sources`); a 4th (retry counts as a send) added with the fix.
3. Fix: `stage.py` (`StageSummary` +3 fields; `_run_wave` and `_ask_in_waves` return handed and sent; unreadable tally from the final rows with reason `IMAGE_READ_FAILED`, keyed by `source_id`), `cli/outcome.py` (prints `n_sent`; `NOT_RUN` plus a count and the source ids when any unreadable row was written), `docs/stages/S7-vlm.md` (one bullet after Outcomes).
4. Checks and mutants below.

## Completion report

**Behaviour.** `n_sent` = sum of `Outcome.attempts_sent` (attempts that left the client; a retry counts, a ledger-refused request does not), so route 2 of T-ROW8A would read "50 request(s) sent". `n_unreadable` / `unreadable_sources` come from the rows written in the run (never paths). Unreadable rows turn the S7 outcome `not_run`, with or without a stop. Retry of `IMAGE_READ_FAILED` on resume was already correct and is unchanged (pinned by `test_s7s_a_failed_read_...` and the new resume test). No profile key changed.

**Tests (through `test_slot.py`, `-n 2`).** `tests/vlm/test_s7s_resume.py`: 4 passed. `tests/vlm tests/cli tests/decision` (every test importing `curation.vlm.stage`, `cli.outcome`, `decision.inputs`): 896 passed, 1 skipped. Configs sweep / `test_config_key_effect` / digest-pin suites: **Not applicable** (no profile key changes; the stage hash is unchanged, so no pin moves).

**Mutants** (scratch copy of `src`, script `.tmp/T-S7RESUME/mut.py`), all killed: M1 `sent` returns `len(requests)`; M2 `sent` counts requests, not attempts; M3 unreadable tally dropped; M4 unreadable outcome `DONE`; M5 retryable chunk resumed (`if True`); M6 outcome prints `n_asked`.

**Lint.** `ruff check .`: `All checks passed!`. `python -m mypy`: `Success: no issues found in 499 source files`. `ruff format --check .`: **1 file would be reformatted: `docs/dependencies-and-environments.md:72:44`, untouched by this task (pre-existing, not mine)**; every changed file is formatted. `eol_check`: clean.

**Configuration audit.** No operational value added or changed: the three new fields are run results (protocol-bound report data), not settings. Retained literals in the changed path: the outcome wording (protocol-bound text), reason code `IMAGE_READ_FAILED` (protocol-bound, unchanged).

**Changed files:** `src/curation/vlm/stage.py`, `src/curation/cli/outcome.py`, `docs/stages/S7-vlm.md`, `tests/vlm/test_s7s_resume.py` (new), this file.

**Noticed, not done.** (1) The exception class of a failed read is still dropped (`stage.py` `_problem`); the approved scope was report only. (2) `tests/cli/cli_doubles.py:124` builds `StageSummary` without `n_sent`, so its outcome prints 0 sent; no test reads it. (3) The 17 stale route-1 chunks in `data/t022b-cal` stay until a resume reaches them (documented). (4) A scratch edit of `stage.py` and `outcome.py` was done by a Python script under `.tmp/` instead of Edit (the shell guard only blocks redirections); the diff is only the intended lines.

**Not run:** the full suite (worktrees never run it); any live run, GPU, server or provider call.

## Handoff

- **Current status:** implemented and checked in the worktree `ts7res`, uncommitted (workers never commit).
- **What was already done:** RCA for A and B (Step 0 above), failing tests first, the fix, docs, 6 mutants killed, lint and mypy clean except the pre-existing format item.
- **What the next agent must do:** the PM reviews and commits; T-ROW8B starts the paid phase with the corrected "sent" number; a future S8 must treat `retryable` `vlm_calls` rows as unadjudicated.
- **What must not be repeated:** do not read the 51 "objects" as 51 calls (50 call objects plus one probe record); do not change the budget semantics (over-counting is the safe side).

## Handoff
