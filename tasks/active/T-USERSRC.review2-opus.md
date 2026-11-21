# T-USERSRC fix round 1: delta re-review (Opus)

Kind: review (delta `87edad9..ec87ac5`, high-risk: who may speak as the user). R-001, R-002, R-007, R-029, R-031, R-034; decisions 375, 387, 397, 398, 400.

**Step 0 (read-only role, continued without stopping).** Unknowns: whether every `verdicts-<n>` reader that must see the user folder now does, and whether the new ignored-file scan stays inside S8's own files. Plan: read the delta, the Fix round 1 section and the first review. Probe F1-F4, run the delta's tests and two mutants, then write this file. Finish line: this file ends with a verdict.

## Scope checks

| Check | Result |
|---|---|
| (1) F1 | **Fixed.** `export.py:467` takes `answered` from the shared `verdict_files` (`export.py:141-157`). That function covers the agent folder `review/<run>` and the exact folder `review/<run>/<user_folder>`. The first review's F1 probe (`.tmp/rvw-opus/test_probe_usersrc.py`, both marker variants) now passes. The stale re-send test is parametrized over both paths (`test_rvw_export.py`) and passes. Authority is unchanged: the export only uses file presence for the outstanding/sent split, and the importer still checks the source per path (`import_.py:101-123`). |
| (1) Readers changed | `ground_truth/{concept_review,keyword_judge,keyword_review,silver_judge,silver_review}.py`, `concepts/tree/{paths,review}.py`, `review/audit.py`: these only move existing constants into `review_paths.py` so the F3 reservation list comes from the writers' own names. Every regex and folder string is byte-identical to the old one (checked in the diff). This is in scope for F3 and correct. `review/run.py`: `DISPATCH` and `VERDICT_STEM` now come from the shared module. Agent dispatch still writes only `review/<run>/verdicts-<n>.parquet` (`run.py:821`), so it never writes into the user folder. The runner still counts agent completion only, which is correct for an agent runner (see Noticed). |
| (2) RX | `profile/reads.py:283` now has `("RI", "RX")`. The new pin is in `tests/profile/test_t012p3_profile.py`, where changing the folder moves exactly `{"RI", "RX"}`. No other pin file is in the delta, and only the `tests/profile` files listed below changed. |
| (3) F2 | `verdict_files` adds only listed keys to `ignored` and never reads them. Notes come after the import loop (`import_.py:265-268`). The case-variant and stale-default tests pass. See F6 for the over-broad match. |
| (4) F3 | `review_paths.is_review_artifact_stem` (`review_paths.py:51-54`) case-folds the name and checks it against the writers' constants. Both validators call it (`profile/model.py:115`, `review/settings.py:92`). Probe: 8 case variants across every fixed and numbered family are refused, and 6 ordinary names are allowed. |
| (5) F4 | `import_.py:118-121` reads the history, appends one row and replaces the file atomically. Nothing in `src/` deletes it. A successful import adds the note (`import_.py:269-271`) and keeps the bytes the same (test). `refused_at` is a UTC ISO 8601 string. That is the same type and convention as `decision/verdicts.py:42` (`reviewed_at`, string with offset), so the type change is consistent. |
| (6) Docs | `contracts/README.md` (verdict source, refusal history) and `docs/run-guide.md:134` match the code. |

## Findings

### F6 (P3): S8 import reports another workflow's verdicts as "ignored"

- **Where:** `src/curation/review/export.py:150-156` (`verdict_files`, `ignored` branch).
- **Reproduction:** `.tmp/rvw2-opus/test_probe2_usersrc.py::test_probe_concept_tree_verdicts_do_not_raise_s8_ignored_notes`. The probe writes a valid user verdict and the concept-tree review's own `review/run-a/concept-tree/src-0123/verdicts-1.parquet` (the tree's documented name, `concepts/tree/review.py:10,89`), then runs `import_verdicts`.
- **Observed:** the import commits, but `report.notes == ['ignored verdict file outside the submission paths or naming contract: review/run-a/concept-tree/src-0123/verdicts-1.parquet']`. Every S8 import of a run that also has a concept-tree review lists each tree verdict file as an ignored S8 submission. That tells the user their verdicts were dropped when they were not, and it hides real misplaced files among false ones.
- **Expected:** no note for files under another workflow's reserved folder. The scan is recursive (`list_pages(prefix)`, `shallow=False`), so it also reaches `concept-tree/`.
- **Minimal fix:** in the `ignored` branch, skip keys whose first segment below `prefix` is a reserved artifact folder (`is_review_artifact_stem(segment)`, which covers `concept-tree` and `dispatch*`), and add the probe as a regression test. No authority, data or pin impact, so this does not block.

## Tests and mutants

- Command (through `tools/agent-workflow/test_slot.py`, worktree `src` import origin asserted): `pytest -q --tb=line -p no:cacheprovider --basetemp .tmp/b -o pythonpath="src tests/review tests" -n 2` on the reviewer probes, the earlier probe, `tests/review/test_rvw_{import,export,second_judge}.py` and `tests/profile/{test_examples_and_modes,test_t012p3_profile}.py`. Result: `1 failed, 217 passed in 32.25s`. The one failure is the F6 probe.
- Mutants (`.tmp/rvw2-opus/mutants.py`, scratch copy of `src`, origin asserted):
  - m1 removes the case-fold in `is_review_artifact_stem`. Killed: 10 failed, 41 passed, including the F6 probe failure, which happens with or without the mutation.
  - m2 writes `refused_at` without UTC. Killed: 5 failed, 46 passed, including the same F6 probe failure.
- `not_run`: the whole suite, the config sweep, the digest-pin suites, Linux, GPU and live runs (outside the brief).

## Noticed, not done

- The agent runner (`run.py`) still dispatches a batch that only the user answered. That costs agent quota but has no correctness effect; it was outside this fix per the handoff.
- The refusal history is a read-modify-write. Two concurrent `review-import` calls on one run could lose a row, unless import is single-writer.

## Labels

- **Current status:** re-review done. F1-F4 fixed. One new P3 (F6), non-blocking.
- **What was already done:** delta read, probes, targeted tests, 2 mutants.
- **What the next agent must do:** optionally fix F6 with the probe as regression. PM owns Git.
- **What must not be repeated:** the source-binding, merge-key and reason-code checks of the first review, and these probes on the same bytes.

Verdict: PASS
