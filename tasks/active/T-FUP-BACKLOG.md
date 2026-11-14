# T-FUP-BACKLOG: open P3 and follow-up items left by accepted reviews

Brief: `.tmp/pm-state/briefs/T-FUP-BACKLOG.md` (PM). Read-only scout: fill the table below; change no other file.

## Step 0 (read-only role, continued after writing)

- **Unknowns:** whether each recorded P3 still holds at `72ac79a`; which records sit outside the files I could read in the budget (about 30 calls).
- **Questions:** none blocking; the decision items below carry their own question.
- **Plan / finish line:** read `tasks/active/T-FUP-p3-follow-ups.md` and the "Noticed, not done" sections of the recent task files, open the cited code line per item, fill the table, group disjoint-file batches. Done when every row has a code line read or says "not verified".

## Backlog

Sources: `T-FUP-p3-follow-ups.md` (FU), `T-FUP-A`/`T-FUP-B` reviews (listed in FU), other task files by name. Rows marked "closed" are listed so nobody re-opens them.

| # | Item | Source (file:line of the record) | Code location (file:line) | Still open? (evidence) | Size | Proposed batch |
|---|---|---|---|---|---|---|
| 1 | Test gap: no test has a nested folder for the own-folder concept (mutant keying by the top folder segment survived) | FU:17 | `src/curation/review/export.py:255` (`rpartition("/")[0]`) | Open: code unchanged; `grep rpartition\|nested tests/review` finds no folder-path test | S | B3 |
| 2 | Test gap: no test asserts a real worker crash keeps the "died" text (mutant always using the timeout text survived) | FU:17 | `src/curation/gpu_pass/run.py:270`; `tests/gpu_pass/test_spawn.py:105,126-129` | Open: line 105 matches `"died\|not taken"` (either text passes); only the timeout path is pinned at 129 | S | B1 (Closed: fixed in T-FUP-B12) |
| 3 | No test pins the 45 s stream-wait bound of `Invoke-Bounded`; on PS 5.1 a timed-out poll whose grandchild holds the pipe keeps 2 handles and a thread; N164 labelled "source-verified" though read through a fetch summary | FU:21 | `tools/agent-workflow/pm-supervisor.ps1:83-84,101,117`; `docs/note/N164-*.md` | Open: 45000 still passed at 101 and 117; `grep Invoke-Bounded tools/agent-workflow/tests` empty; N164 label not re-checked | S | B2 (Closed: fixed in T-FUP-B12) |
| 4 | `READY_VALUES` hold values S6/S7 settings refuse (`router.calibrator.kind: isotonic`, `vlm.keyword_verification.form: subset_call`); CLI tests override them | `T-013a-curate-cli-and-run-guide.md:153` block (6th bullet) | `tests/profile/profile_helpers.py:122,137` | Open: both lines still hold the refused values | S | B1 (Closed: fixed in T-FUP-B12) |
| 5 | `docs/stages/S4-dedup.md` and the `fit` docstring still say `not_run` is exit 0 for their own entries | same block (5th bullet) | `docs/stages/S4-dedup.md:11` | Open: line 11 says "the run exits 0". Not checked against the CLI exit code (docs once, at acceptance) | S | B4 |
| 6 | `BoundedPool` keeps itself alive through worker threads (`initializer=self._mark_worker`), so an unclosed `Storage` leaks threads (~560 in a review-test worker) | `T-CIFIX-44-handle-count.md:79` | `src/curation/storage/pool.py:87,90,123` | Open: bound-method initializer at 87; only an explicit `close()` at 123, no finalizer. Design choice (finalizer, weakref, or fix tests) | M | B3 |
| 7 | `test_rvw_silver_judge.py` failed 3/3 with `StorageKeyError` under `.tmp/T-CIFIX-44` (hidden-folder path suspected), never investigated | `T-CIFIX-44-handle-count.md:79` block, 2nd bullet | `tests/review/test_rvw_silver_judge.py` | Not verified (no test run allowed); needs a run | S | B3 |
| 8 | `winjob.py` residuals: `int(duplicate.value or 0)`; the marker as a plain file (P3); read-only `prompt_id`/`verdict_schema` path strings | `T-013c-agent-review-stage.md:301` | `src/curation/review/winjob.py:303` | Open for the first (line unchanged); the other two not located in the budget | M | B3 |
| 9 | T-022b P3-1: evidence text says "an audit sample for agent review is exported" | `T-022-fit-mode.md:782` | `src/curation/fit/router.py:51`, `src/curation/fit/vlm.py:48` | Open: both strings unchanged. Not checked whether such an export exists (if not, the text is wrong) | S | B4 |
| 10 | T-022b P3-5: run id/`fit_id` `collect-identity` is a source constant | `T-022-fit-mode.md:782` | `src/curation/vlm/stage_calibration.py:24`, `src/curation/fit/collect.py:5` | Open: constant at 24, tagged "artifact-bound"; the finding's wish (a different id) not shown to matter | S | B4 |
| 11 | T-022b P3-4: two roles sharing one calibration key | `T-022-fit-mode.md:782` | not located (`fit/vlm.py:193`, `fit/router.py`) | Not verified: no line read that shows it | S | not batched |
| 12 | T-022b P3-e: `group_cosine_reader` loads the whole resident corpus for a few groups | `T-022-fit-mode.md:668` | not found | Not verified: `def group_cosine_reader` no longer exists in `src/curation/fit/*.py` (renamed or removed by the cluster-limit round); needs a read of `dedup/groups.py` | S | not batched |
| 13 | **Decision:** T-008c F4, ORT CUDA arena outside the VRAM budget check (`gpu_mem_limit` not passed) | FU:23 | `src/curation/gpu_pass/adapters/onnx_detector.py:13-14,63-72` | Open by PM decision (declaration kept); needs a GPU test. **Q: authorize a GPU task for `gpu_mem_limit` now?** | M | decision |
| 14 | **Decision:** the profile-SHA gate does not cover `extends` files; needs a loader binding in `.agents/project.json` that D7 withheld | FU:19 | `tools/agent-workflow/run_approval_gate.py:14` | Open (D7 unchanged in the file). **Q: allow the loader binding (chain hashes via `load_profile(...).files`)?** | M | decision |
| 15 | **Decision:** `scripts/gpu_preflight.py` is named by tooling but does not exist | `T-022a-teacher-run.md:104` | `tools/agent-workflow/brief_lint.py`, `README.md`, `run_approval_gate.py` (references); `scripts/` holds only `agy-runner` | Open. **Q: build it (as the VRAM baseline helper) or remove the references?** | M | decision |
| 16 | **Decision:** `score` and `fit_from_*` tolerance for S1/S3/S4/S5 thresholds (Pending PM question) | `docs/implementation-notes.md:364` | `src/curation/profile/reads.py:81` (`PENDING (PM)` text in the refusal) | Open: the refusal text still says PENDING. **Q: do S1/S3/S4/S5 tolerate sentinels in `score` as execution.md says, or refuse?** | S after answer | decision |
| 17 | **Decision:** `ground_truth.silver` discards a whole chunk when one request fails | `T-022a-teacher-run.md:86` | `src/curation/ground_truth/silver.py:9` | Open: documented behaviour at line 9. **Q: keep (chunk atomic) or commit the good answers of a chunk?** | M | decision |
| 18 | **Decision:** fitted overlay extends the dev example, not the smoke profile; `runtime.parallel_stages` only used by the command; no concept-tree mode (`relations=None`) | T-013a block (2nd to 4th bullets) | `src/curation/cli/compose.py` | Open (not individually re-read). **Q: which of the three to build?** | L | decision |
| 19 | **Decision:** `min_items_per_class` 30 unreachable for blur, compression, watermark, NudeNet on this gold | `T-022a-teacher-run.md:137` | profile fit keys | Open (data, not code). **Q: collect a candidate pool (F6) or lower the bound?** | L | decision |
| 20 | Closed (do not re-open): T-TOOL-5 conftest wall-clock limits (now 5 s, `tools/ci/tests/conftest.py:43`); T-CIFIX-39 `docs/execution.md` output_limit sentence (now says exited child ends as `exit`, line 57); `reads.MODES` `review-import` (now `compose.py:25-34`) | T-TOOL-5:123, CIFIX-39:84, T-013a block | as named | Fixed by later changes | n/a | none |

## Not covered in the budget

`T-FITMERGE` five P3 (in `T-022-fit-mode.md` from line 817, not read), `T-013b` four P3, `T-TOOL-4 P2` three P3, `T-TOOL-2` P3 (`anchored_fs.open_root` handle close, ledger append), `T-FUP-A`'s other P3 lines, `tests/conftest.py:116`. They need a second pass.

## Batches (disjoint files)

- **B1 Codex** (tests): rows 2, 4. Files `tests/gpu_pass/test_spawn.py`, `tests/profile/profile_helpers.py` (and the CLI tests that override). Sets: `tests/gpu_pass`, `tests/profile`, `tests/cli`.
- **B2 Codex** (tooling): row 3. Files `tools/agent-workflow/pm-supervisor.ps1`, `tools/agent-workflow/tests/test_pm_supervisor.py`, `docs/note/N164-*.md`. Set: `tools/agent-workflow/tests`.
- **B3 Claude** (Windows/lifecycle): rows 1, 6, 7, 8. Files `src/curation/storage/pool.py`, `src/curation/review/winjob.py`, `tests/review/*`, `tests/storage`. Sets: `tests/review`, `tests/storage`.
- **B4 Codex** (fit wording and docs): rows 5, 9, 10. Files `src/curation/fit/router.py`, `src/curation/fit/vlm.py`, `src/curation/vlm/stage_calibration.py`, `docs/stages/S4-dedup.md`. Sets: `tests/fit`, `tests/vlm`.
- **Decisions (PM/user):** rows 13 to 19.

## Worker completion
- [x] Changes: this file only.
- [x] Checks: read-only greps and reads; no test run (`not_run`).
- [x] Cleanup: no scratch made.
- [ ] Remaining: the "Not covered" list; rows 7, 11, 12 need a read or a run.
