# T-P3BATCH5: residual P3s from T-P3BATCH4 and T-QJCLOUD reviews

Lite lane (decision 329); touches paid-call and evaluate code, so decision 347 applies: Gemini Flash plus Opus as merge gate.

## Findings (from `.tmp/pm-state/reviews/p3b4-rv.md` and `qjcloud-rv.md`, main checkout, read only)

| ID | File:line (at `a10d84e`) | Finding | Minimal fix |
|---|---|---|---|
| E-1 | `experiments/aesthetic/evaluate_cli.py:72-75` | No test rewrites the dataset table while `evaluate` reads it; removing the concurrent-change check passes every test | One test that rewrites the dataset during the run and expects a refusal |
| E-2 | `experiments/aesthetic/evaluate_cli.py:22`, `flag_fit_cli.py:67` | The split check does not refuse duplicate identities in the dataset table, so a tune-scored row passes when one identity sits in both splits | Reuse the uniqueness check of `score_cli.py:95-99` |
| Q-1 | `experiments/aesthetic/qjudger_client.py:206` | No test pins the retry bound; `<` to `<=` (one extra paid retry per unit) survives | A double that always returns 529 and an asserted attempt count |
| Q-2 | `experiments/aesthetic/qjudger_client.py:210` | 204 and 302 are not tested as non-transient non-success; "below 400" survives | Add 204 and 302 to the non-transient status test |
| Q-3 | `experiments/aesthetic/qjudger_anthropic.py:181-194` | A paid 200 body that is not JSON or has no `content` list is journaled `parse_failed` but the body is discarded | Keep the raw body text (bounded by an existing profile limit or the journal's raw-text rule) in the journal unit |
| Q-4 | `experiments/aesthetic/qjudger_anthropic.py:115-121` | A non-latin-1 header value passes profile validation and fails in the transport after the ledger counted the call | Refuse at load (header values must encode as latin-1, or the stricter RFC 9110 field-value grammar) |

## Invariants

- No answered paid call lost; an unsent item is always re-asked; the ledger counts only attempts that can be sent.
- Existing journals (local job 2, 60 units; cloud smoke and pilot, 4 and 60 units under `runs/t-aesthetic/state/cloud/`) still load unchanged.
- `evaluate` on the candidate 1-3 score tables and dataset still passes (no valid artifact newly refused).
- No new hidden constant or ignored profile value.

## Report (implementer; lite lane, Step 0 = the findings table)

Research evidence: re-read at `a10d84e` the files named in the brief (evaluate_cli, flag_fit_cli, score_cli:90-100, qjudger_client:190-230 and `_one_openai`, qjudger_anthropic:100-200, judge_pilot `_load_units` and journal writer); the two review files in the main checkout were not opened (the findings table in this file carries their file:line and fix). Classification: source-verified.

Configuration impact: none. No `configs/` or profile key changed, so the configs sweep and `tests/profile/test_config_key_effect.py` were not run (`not_run`, no key changed). No pinned digest input changed.

### Root cause per finding (S31) and fix

| ID | Why the gap existed | Fix | Test (fails without the fix) |
|---|---|---|---|
| E-1 | The re-hash after the read was written but no test rewrote an input mid-run | None needed in code; test added | `test_an_input_rewritten_while_evaluate_runs_is_refused_e1` (dataset and score table, via a wrapper on `build_evidence`); mutants M10, M11 killed |
| E-2 | The uniqueness check lived inline in `score_cli`; `evaluate` and `fit-flag` built a dict keyed by identity from the `split == ...` rows only, so a duplicate across splits was invisible | New `score_table.assert_dataset_identities_unique`, called by `assert_scores_in_test_split`, `assert_scores_cover_tune_split` and `score_cli` (inline copy removed) | `test_evaluate_refuses_a_dataset_that_repeats_an_identity_e2`, `test_both_split_checks_refuse_an_identity_in_two_splits_e2`; M7-M9 killed |
| Q-1 | Only the 529-then-200 path was tested, never a status that never clears | none (code was right) | `test_a_transient_status_that_never_clears_stops_after_exactly_retries_plus_one_attempts_q1` (retries 0 and 2: sends and ledger = retries + 1); M1 killed |
| Q-2 | Status test listed only 4xx | none (code was right) | 204 and 302 added to `test_non_transient_status_stops_the_run_...`; M2 killed |
| Q-3 | `parse_response` returned only the parsed pieces, so a body that yields no assistant text left nothing to journal | `CloudAnswer.body_text` (set only when no text was read); the cloud result's `raw_text` is the text, else the body decoded as UTF-8 with `errors="replace"` | `test_a_paid_body_without_assistant_text_is_kept_in_the_result_q3` (4 shapes); the pilot journal test now expects `"{}"`; M5, M6 killed |
| Q-4 | `_checked_headers` rejected control characters only; urllib3/http.client send header values as latin-1 | Refuse `ord(c) > 0xFF` at load, the same place as the other header checks (before any ledger change) | 3 new `BAD_HEADERS` rows in the load-refusal test (checked before ledger/request) plus `..._latin1_header_value_up_to_the_last_code_point_is_still_accepted_q4`; M3, M4 killed |

Q-3 size question (recorded, no limit invented): the stored body is bounded only by the transport's existing `MAX_RESPONSE_BYTES` (`src/curation/vlm/transport.py:50`), not by a profile value. The journal's `raw_text` rule is "string or null" and was not changed. Whether a profile value should bound the journaled body is open for the PM.

Sibling audit (same classes, changed modules):
- Unchecked uniqueness: `embed_cli.py:92` and `vlm_pipeline.py:185` already check dataset identities; `evaluate_cli`, `flag_fit_cli` were the two gaps (fixed). Score-table identity uniqueness was already checked in both asserts.
- HTTP status gaps: `_one_cloud` and `_one_openai` share the `!= 200` refusal; the two routes use different transient sets by design (cloud: `TRANSIENT_STATUSES`; local: 429 and 5xx). Left as is.
- Values validated after the ledger counts: the other header, endpoint and sampling checks are already at load (`validate_route`, `_endpoint`). Not probed: a non-ASCII endpoint host (urllib3 may IDNA-encode it). Not changed.
- Same raw-text class on the local route (`_one_openai`, a 200 with non-string content keeps `raw_text=None`): left unchanged. The local backend is not paid and decision 345 records None for that case; changing it is a PM call (one-line change, see `Noticed, not done`).

### Checks
- `experiments/aesthetic` whole directory through `test_slot.py`, `-n 2`, basetemp/TEMP/TMP under the worktree `.tmp/` (free RAM about 18 GB, free commit about 30 GB, checked first): `786 passed, 5 skipped, 1 warning`. First run had 6 failures, all mine, fixed (a dropped `names` variable in `score_cli`; three expectations of the old `raw_text=None`; one misplaced test tail).
- ruff check: `All checks passed!`; `ruff format --check`: `9 files already formatted`; mypy on the 9 changed files: `Success: no issues found in 9 source files`.
- Mutants (scratch copy, only the changed files, 11 on changed lines, run against the four touched test files): M1 `<`->`<=` retry bound, M2 `!= 200`->`>= 400`, M3/M4 latin-1 bound (`>=`, `0x1FF`), M5/M6 body kept (condition flipped / non-JSON branch dropped), M7 uniqueness `len(set)` dropped, M8/M9 uniqueness call removed from evaluate / fit-flag, M10/M11 dataset / score table re-check dropped. All 11 killed (each run shows exactly `1 failed`). The no-change control run showed `145 passed, 1 error`: the error is the scratch copy's session teardown sweep, not a test; a mutant counts as killed only by a failure.
- Read-only load check (journals copied to scratch first, since the loader unlinks `.tmp` leftovers): `runs/t-aesthetic/state/pilot/scores.parquet.journal` loads 60 units (20 items x 3 repeats); `runs/t-aesthetic/state/cloud/pilot-scores.parquet.journal` loads 60 units. `state/pilot-smoke/scores.parquet.journal` is refused by the loader, but `judge_pilot.py` is unchanged in this diff, so that refusal predates this task (it is not one of the journals the brief names; not investigated). The cloud smoke has no journal directory (only `smoke-scores.parquet`), so nothing to load there. Candidate 1-3: `dataset.parquet` has 66327 unique identities in each and `scores.parquet` (14079 rows each) passes `assert_scores_in_test_split`; full `evaluate` was not run (needs profiles and a write of evidence): `not_run`.
- The loader check used each unit's own recorded `identity_sha256` as the expected value because the run's identity digest needs the image bytes.

### Configuration audit delta
No profile value changed. Retained literals in the changed path: `0xFF` latin-1 bound (`protocol-bound`, HTTP/1.1 header encoding); `errors="replace"` decode (`protocol-bound`, no value); no new size constant.

### Changed files
`experiments/aesthetic/`: `score_table.py`, `evaluate_cli.py`, `flag_fit_cli.py`, `score_cli.py`, `qjudger_anthropic.py`, `qjudger_client.py` (one expression and a comment), tests `test_evaluate_cli.py`, `test_flag_fit_cli.py`, `test_qjudger_anthropic.py`. `ruff format` also reformatted one block I had added in the last test file.

### Noticed, not done
- Local route `raw_text` for a 200 with no string content (PM call, see above).
- `state/pilot-smoke` journal refusal (pre-existing, not in the brief's list).
- Non-ASCII endpoint host not probed.

### Handoff labels
- **Current status:** all six findings fixed with tests, suite green, lint and types clean, 11 of 11 mutants killed. Not committed (PM commits). Scratch under `.tmp/p3b5/` removed.
- **What was already done:** E-1..E-2, Q-1..Q-4, sibling audit, load check on journals and candidate inputs.
- **What the next agent must do:** decision-347 review (Gemini Flash, then Opus) on the diff; decide the two PM calls (journaled-body size bound; local-route raw text).
- **What must not be repeated:** do not re-add an inline identity-uniqueness copy; do not change the journal's `raw_text` rule or the loader; do not run the full suite again on the same bytes.
