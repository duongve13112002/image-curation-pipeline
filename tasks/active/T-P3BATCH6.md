# T-P3BATCH6: residual P3s of the T-P3BATCH5 and T-CIFIX5 reviews

Decision 347 applies (paid-call code): the invariants below are binding; Opus is the merge gate.

## Findings

| ID | Source | File | Finding |
|---|---|---|---|
| F-1 | T-CIFIX5 Opus review | `experiments/aesthetic/qjudger_client.py:79` (`read_ledger_calls_locked`) | Creating the lock file means a missing ledger directory now raises a bare `FileNotFoundError`; before T-CIFIX5 the read returned 0, so a fully resumed run with nothing pending reported 0/0. |
| F-2 | T-P3BATCH5 review | `experiments/aesthetic/qjudger_client.py:220` | No test pins the behaviour for an empty assistant text in a paid 200 answer. |
| F-3 | T-P3BATCH5 review | `experiments/aesthetic/score_cli.py:94` | No test pins `score_cli`'s duplicate-identity refusal. |

## Root cause and decision (S31, written before any fix)

- **F-1.** Root cause: T-CIFIX5 made `read_ledger_calls_locked` open `<ledger>.lock` with `O_CREAT` (`locking.owned_lock`), which needs the ledger's directory; `read_ledger_calls` itself returns 0 for a missing ledger file. Callers: `judge_pilot.py:276,301` (before/after counts around a run that may have nothing pending, so no client and no `_admit`), and test doubles. Decision: **return 0 without creating anything** when `ledger.parent` is not a directory, rather than reuse `_admit`'s message. Why: (1) the pre-T-CIFIX5 contract is 0 for a missing ledger and a fully resumed run with nothing pending must still report 0/0; (2) a reader is observational and must not fail a run that never admits a call; (3) no writer can be mid-admission without the directory, because `_admit` refuses a missing directory with its own message, so skipping the lock cannot let a reader race a writer; (4) when a client is built the refusal still comes from `_admit` before any request, so no paid call is lost or uncounted. The lock wait timeout path is unchanged: a held lock still raises `FileExistsError`, never 0. No new constant.
- **F-2.** Probed on current bytes: a 200 body with `content: [{"type": "text", "text": ""}]` (also `content: []`, or only non-text blocks) parses to `CloudAnswer(text="", stop_reason, usage, body_text=None)`, because the adapter yields `""`, not `None`. `_one_cloud` therefore returns `JudgeResult(score=None, parse_failed=True, attempts=n, raw_text="", checklist_json=None, stop_reason, usage)`; the call is counted by `_admit` before the send, the result is delivered to `on_result`, and the journal validator (`judge_pilot.py:131-137`) accepts `raw_text == ""` for a parse-failed row, so a resume does not re-ask. No invariant (count before send, answered call not lost, unsent item re-asked) breaks, so **no code change; pinned by a test**. Residual, not changed: non-text blocks (for example a `tool_use`) are not kept in `raw_text`; the stop reason and the billing counts are.
- **F-3.** `assert_dataset_identities_unique(rows)` at `score_cli.py:94` has unit coverage only through `score_table`; no test drives `score_profile` with a duplicated identity. Pinned by a test that must fail when the call is removed (without it a duplicate passes this check and fails later, or worse scores).
- **Sibling audit (`experiments/aesthetic/`).** Readers: `read_ledger_calls` (pure), `read_score_table`, `read_dataset`, `read_vectors`, `read_images`, `_load_partial`: no `mkdir`, `open("w|x")` or lock creation (grep of `mkdir|.open("x|write_*`; every hit is in a writer). `owned_lock`/`shard_lock` users: `dataset_fetch`, `judge_pilot`/`qjudger_client` writers, `score_cli`, `vlm_pipeline` (`work.mkdir` then `shard_lock`, writers). The only reader that created a file was `read_ledger_calls_locked` (the lock file, needed by design, now only when the directory exists). Untested `score_cli` refusals: see the list under Results.

## Results

**Changes.** `qjudger_client.py` (F-1: 4 lines + docstring). Tests: `test_qjudger_client.py` (+2 tests, F-1), `test_qjudger_anthropic.py` (+1 parametrized test, 3 cases, F-2), `test_score_split.py` (+2 tests, 12 cases, F-3 and the untested `score_cli` dataset refusals: duplicate identity across splits and within a split, blank identity, unknown split, blank group, extra column, missing or linked table; each with the split `test` and `tune`).

**Checks (run once on the final bytes).** `experiments/aesthetic` whole directory through `test_slot.py`, `-n 2`, TEMP/TMP/basetemp under `.tmp/p3b6/` (free RAM 18.4 GB, free commit 28.8 GB before): `845 passed, 5 skipped` (the skips are existing; the directory covers every importer of `qjudger_client` through `__main__`). `ruff check`: `All checks passed!`; `ruff format --check`: `4 files already formatted`; `mypy` (4 changed files): `Success: no issues found in 4 source files`.

**Mutants (8, scratch copy of `experiments/` plus `tests/protected_names.py`, 1 MB; all killed).** M1 drop the missing-directory guard; M2 return 1 instead of 0; M3 guard on `ledger.exists()` instead of the directory (first run survived: added the held-lock-without-ledger assertion, then killed); M4 drop `assert_dataset_identities_unique` in `score_cli`; M5 drop the duplicate test in `score_table`; M6 allow blank identity; M7 `answer.text or answer.body_text` (raw text of `""` becomes the body); M8 usage dropped from the result. An earlier M8 (`text is None` in `score_answer`) is equivalent because `parse_checklist("")` already fails, so it was replaced. The scratch run always ends with 1 sweep-fixture error (not a kill); kills were read from `failed`.

**Configuration audit.** No `configs/` key, profile field or default changed: no sweep and no `test_config_key_effect.py` run. Literals in the changed path: none added (`wait_seconds` still comes from `timeout_seconds`); the 0 for a missing ledger is `protocol-bound` (a ledger that does not exist has charged nothing). `not_run`: digest-pin suites (no pinned digest input changed), full repo suite (worktree rule).

**Noticed, not done.** (1) F-2 residual: a 200 body with only non-text blocks (for example `tool_use`) keeps no body in `raw_text` (`""`), only the stop reason and billing counts; the journal and the budget are correct, so no change. (2) The remaining `score_cli` refusals (embedding, head, image path, shard state lines 116-260, 345-450) are covered only in part by existing tests; not audited line by line.

**Current status.** F-1 fixed and pinned, F-2 and F-3 pinned; all checks above are green; nothing committed. **What was already done.** Root cause, fix, tests, mutants, lint, mypy. **What the next agent must do.** Review (Opus merge gate, decision 347) and commit. **What must not be repeated.** Do not make the reader raise `_admit`'s message (breaks 0/0 on a resumed run); do not create the ledger directory or lock from a reader.

## Invariants (paid-call code)

- The ledger counts every attempt before it is sent and is never exceeded under concurrency or restart; an answered paid call is never lost; an unsent item is re-asked.
- A reader of the ledger never blocks or breaks the admitting writer; a lock wait timeout raises, never reads 0.
- No new constant: any wait or limit comes from an existing validated profile value.
