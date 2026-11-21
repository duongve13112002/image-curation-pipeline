# T-USERSRC review (Opus, merge-gating)

## Step 0 (review role, continued without stopping)

- **Unknowns:** whether every reader of verdict files learned the new user path; whether refusal is atomic; whether the 5 Windows lifecycle failures belong to this change.
- **Questions:** none (decisions 387, 397, 398, 400 read verbatim at `tasks/DECISIONS_INDEX.md:145-158`).
- **Plan:** read the diff at `d1bd850..87edad9` and the named sources; probe the trust boundary, the folder validation and the callers of `VERDICT_FILE`; run the 5 lifecycle tests once in the main checkout. **Finish line:** this file ends with a verdict.

## Scope and evidence

- Diff `git diff d1bd850 87edad9` (24 files). Read: `src/curation/review/{import_,settings,export,run}.py`, `src/curation/decision/{policy,verdicts}.py`, `src/curation/storage/posix.py:269-305`, `contracts/README.md`, `docs/run-guide.md`, `docs/stages/S8-policy.md` and the new tests.
- Probe file (kept, small): `.tmp/rvw-opus/test_probe_usersrc.py`. Run through the canonical limiter `D:/Project_github/image-curation-pipeline/tools/agent-workflow/test_slot.py`, `.venv` Python, `-B -m pytest -q -s -p no:cacheprovider --basetemp .tmp/b -o "pythonpath=src tests/decision tests/stages tests/review"`. Results are quoted below. `.tmp/b` and `TEMP` scratch were removed afterwards.
- My own mutants: `not_run`. The implementer's six killed mutants cover the changed lines I would have mutated: the source check, the merge source, the user and joint reasons, the refusal record and the salt. I used the step budget for the probes below.

## Findings

| ID | Sev | File:line | Finding |
|---|---|---|---|
| F1 | P2 | `src/curation/review/export.py:447` (with `:474`, `:493`, `:506`) | A batch the user answers through the new user path still counts as **unanswered** in `review-export`. |
| F2 | P3 | `src/curation/review/import_.py:83-92` | `verdicts-<n>.parquet` files in any other folder are skipped without a warning. That covers a case variant of the folder, a stale default folder after an override, and a linked folder. |
| F3 | P3 | `src/curation/review/settings.py:84-90`, `src/curation/profile/model.py:1140` | `review.user_path.folder: dispatch` is accepted. That is the runner's own records folder (`review/run.py:57,166`). |
| F4 | P3 | `src/curation/review/import_.py:111-130` | `import-refusals.parquet` is never cleared or marked resolved after a later import succeeds. |
| F5 | P3 (PM question) | `contracts/README.md` ("Existing stored rows remain valid") | Stored `source: user` rows that entered through the agent path before this change keep the user's authority (`USER_REJECT`, final). |

### F1 (P2): a user-only answer leaves its batch "outstanding"

- **Observed:** `export.py:447` builds `answered = set(numbered(store, prefix, VERDICT_FILE))`. That lists only the agent path. Items of a batch answered only under `review/<run>/<user_folder>/` therefore go to `outstanding`. Line 493 then never sends their `second_judge` item to another judge, and line 506 never re-sends them on `STALE_VERDICT`. They stay that way until an agent also answers the batch. Before this change the same user file sat beside the batch and counted as answered, so this is a regression the change introduces. It contradicts `docs/stages/S8-policy.md` ("sends those items to a new batch once they have no unanswered batch") and decision 375 with `decision.user_reject_final: false` ("a lone user reject waits for a second judge").
- **Reproduction:** `test_probe_user_only_answer_counts_as_answered_for_second_judge`. Profile: `monitor_sample_max: 0`, `user_reject_final: false`. Steps: run S8, export, put a user `reject` of `dogs/2.jpg` in `review/run-a/user/verdicts-1.parquet`, import, rerun S8, export again.
  - Output: `marker=False: second 0 skipped 1 items 0 written []`.
  - Control: the same, plus the agent-path existence marker that `tests/review/test_rvw_second_judge.py:79` uses: `second 1 skipped 1 items 1 written ['review/run-a/batch-2.parquet']`.
- **Expected:** a batch answered through either submission path counts as answered.
- **Minimal fix:** in `export.py:447`, take the union of `numbered(store, prefix, VERDICT_FILE)` and the user folder's numbers. Pass `rs.user_folder`, which the export already receives as `rs`, and preferably share `import_._verdict_files`. Add the probe above as a regression test. The `RX` read rule then needs `review.user_path.folder` too (`profile/reads.py:283`). That moves the RX hash, so check the RX digest pins.

### F2 (P3): files outside the two exact folders are dropped silently

- **Observed:** `_verdict_files` keys on the exact listed folder string. With `folder: User` and the file on disk at `review/run-a/user/verdicts-1.parquet`, the probe printed `PROBE case files [] notes []`. That is a clean import that names nothing. A linked user folder is never listed (`posix.py:291-294`) and is skipped the same way.
- **Safety:** this does not breach the trust boundary. It fails closed: no user authority is granted.
- **Expected:** a note or a warning in `ImportReport.notes` for each `verdicts-*.parquet` that the importer found but did not read.
- **Minimal fix:** collect the unmatched keys in `_verdict_files` and append one note per key.

### F3 (P3): the user folder may equal the runner's `dispatch` folder

- **Observed:** the probe `test_probe_folder_names[dispatch]` printed `PROBE folder accepted 'dispatch'`. The review runner, a process that agents drive, writes attempt records into that folder. This defeats the run guide's "Reserve permission to write into or replace this folder for the user."
- **Other names were refused correctly:** `con`, `NUL` and `com1` (reserved device name), `''` (empty) and `'user '` (trailing space). The new tests already cover `.`, `/`, `\` and `:`.
- **Minimal fix:** refuse names that equal a protocol folder of `review/<run>/`, at least `run.DISPATCH`. Compare case-folded. Add a refusal test.

### F4 (P3): a stale refusal record

- **Observed:** the record is written at `import_.py:126-130` and nothing ever removes it. After the user moves the file and the import commits, `import-refusals.parquet` still describes a resolved mismatch.
- **Minimal fix:** delete or supersede the record on a successful import, or document that it is history.

### F5 (P3, PM question): legacy stored user rows

- **Observed:** this is deliberate and tested (`test_legacy_user_file_requires_move_and_preserves_an_already_stored_row`). Stored rows carry no record of their submission path, so the importer cannot re-check them.
- **Why it matters:** an agent-written `source: user` row imported before this change still counts as the user's own verdict. With `user_reject_final: true`, such a row alone removes the image.
- **Expected:** a user call. Either accept that pre-change rows are trusted, or have a one-off check list the stored `source: user` rows for the user to confirm.

## Check-by-check result

1. **Trust boundary:** holds within the path convention that decision 398 chose.
   - An agent-path file with any `source: user` row is refused, mixed files included. So is a user-path file with `source: agent`.
   - `verdicts-01` versus `verdicts-1`: both are read and source-checked before the duplicate check (`import_.py:257-261`). The test covers the bad alias sorting first. The reverse order is also refused, because the source check runs on every file before `seen`.
   - Links are never listed. Case variants are ignored (F2).
   - Atomic: only the refusal record is written before the raise. Both verdict tables, including `_import_audit`, are written after the loop. The test asserts that neither state exists.
   - A hand-edited file in the user folder is accepted by design. The guard is folder permission, which is documented, not authentication.
2. **Reason codes:** `policy.py:571` gives `USER_REJECT` iff the lead `reject` stands with no non-user `reject` in the panel. A panel without the user always yields `REVIEW_REJECT`, because the lead is then an agent reject. No other outcome changed. The salt moved from v8 to v9 (`decision/settings.py:20`), and that is the only pin change (`tests/decision/test_s8_settings.py`). `agent_reviews.stage.v2` is unchanged, which is correct because the row schema is unchanged.
3. **Merge key:** `stored_key` adds `source`, so one batch keeps one user slot and one agent slot. `panel` still dedupes by `judge_of` (`verdicts.py:154-158`), so one judge never counts twice. Two agent rows on one batch occurrence still collapse to one by rank, as before.
4. **Folder validation:**
   - Empty, `..`, separators and `:` are refused by the pattern and `component_problem`. So are reserved names and a trailing dot or space.
   - The example uses `user`. There is an override test (`owner`), a missing-key refusal at the profile and at runtime, and a Hypothesis refusal test.
   - Gaps: the agent-folder collision (F3), and no case-fold comparison (F2).
5. **Legacy files:** refused with an upgrade hint that names the destination and "split mixed files by source". Tested.
6. **Docs and contracts:** they match the code, except the S8-policy second-judge sentence, which F1 falsifies for user-only answers.
7. **Main checkout:** `D:/Project_github/image-curation-pipeline` at `ca47e6e`, which descends from `d1bd850`. Neither `review/run.py`, the process code nor the two test files changed between those commits. I ran the 5 named tests once through the canonical limiter, `-n 2 --basetemp .tmp/b`. Result: **`5 passed in 77.13s`**, and `.tmp/b` was removed afterwards.
   - They do not fail without the change.
   - The change does not touch `review/run.py` or process handling either. The implementer's failures therefore point to their session environment, where the sandboxed worker could not stop recorded PIDs. They do not point to this change. I did not rerun them in the worktree; the brief limits that run to the main checkout.
8. **Tooling:** yes, file this as a tooling defect (P2, tooling, outside this change).
   - The canonical limiter worked from this session ("waiting for one of 1 test slots").
   - The canonical limit file `.tmp/pm-state/test-slots/max` holds `1` (decision 403). The worktree copy has no limit file, so it defaults to 2 and keeps its own lock. The implementer's broad run of more than 30 minutes therefore ran outside the project-wide single slot.
   - Fix: give sandboxed Codex workers write access to the canonical `test-slots` directory, or make the limiter refuse to run from a non-canonical copy.

## Noticed, not done

- The review runner (`review/run.py:821`) still dispatches agents to batches the user already answered. This costs quota, but it is consistent with keeping both votes; it is a PM call.

## Handoff

- **Current status:** review complete. One P2 (F1) blocks.
- **What was already done:** the full diff review, 3 probe groups (10 cases), and the 5 lifecycle tests in the main checkout (all pass).
- **What the next agent must do:** fix F1 with its regression test and the RX read-rule and pin update. Optionally fix F2 to F4. The PM must answer F5 and file the tooling defect from item 8.
- **What must not be repeated:** the source-binding, merge-key and reason-code checks above. Rerunning the lifecycle tests to attribute them to this change.

Verdict: FAIL
