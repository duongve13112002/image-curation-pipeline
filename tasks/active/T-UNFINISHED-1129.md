# T-UNFINISHED-1129: merged and verified list of unfinished work

Kind: docs (read-only merge; no runtime change). Decisions: 623 (scan the project, merge here, act on must-fix), 613 (only must-fix defects are fixed before the deadline), 574 (deadline 30/11 20:00). Date: 29/11/2026. Checkout: worktree `unf`, branch `unf`, main `67182049`. Role: PM-side merger (Claude Sonnet 5.5, effort not set by the brief).

## Step 0 (unknowns; none blocks, scope is user-approved by decision 623)

1. The scouts read older bytes (`66017e0c`, `91ec5a62`, `4660bf32`); T-R031GAP merged since (`4b3d4cab`). Every item below was re-read in this worktree; where a line number differs from a scout's, mine is the one cited.
2. `T-SCANFIX` (branch `scfx`) and `T-022P` (branch `pfit`) are in fix rounds and absent here: their items are tagged `IPE` (in progress elsewhere). I confirmed only that the defect text is still true on this main, not the fix.
3. `.tmp/` outside this worktree was not scanned (decision 614); cleanup items stay `cannot-tell`.
4. Whether the scouts' per-row claims for the 105 pending decision rows hold is checked by spot-check (10 cited commits exist, `git cat-file`; 3 marker files read), not row by row.

## Method

Sources: scouts `unfa1` (97 pending decisions), `unfb1` (task-file "next agent" items, 46), `unfb3` (queue, PM notes, STATUS next items, 64), `scan1` (task files and plan on `origin/main`, 42+59 rows), `scan2` (39 requirements). Duplicates merged into the IDs below. For each ID I re-read the cited file, line, decision row or task file here. Verdict: `VO` verified-open, `AD` already-done, `CT` cannot-tell. Class: `MF` must-fix defect, `PNB` plan item not built, `DOC` doc or bookkeeping gap, `USR` needs user decision, `LIM` accepted limit (decision 613). Size S under 1 h, M under 4 h, L longer. Tests, GPU and paid calls: `not_run` (read-only).

## Table

| ID | Item | Scouts | Verification (primary source, this worktree) | Class | R-IDs | Proposed action | Size |
|---|---|---|---|---|---|---|---|
| U-01 | Monitoring cap `review.monitor_sample_max: null` is accepted (unbounded review) | scan2 | VO `src/curation/review/settings.py:129-136` (`None` returns no cap); example value 500 at `configs/curation.example.yaml:652`. IPE: T-SCANFIX C1 (decision 624) | MF, IPE | R-001, R-036 | Merge T-SCANFIX; refusal test for `null` | S |
| U-02 | Parent-child candidate dropped before S7 / own-parent tag displaces a confirmed child | scan2 | Not re-verified (IPE: T-SCANFIX C2, STATUS 29/11 21:56: fix round 3 running after a P1 non-termination) | MF, IPE | R-005, R-015, R-041 | Merge only if review 4 passes; else decision 627 (one bounded extra round) | M |
| U-03 | S5 reads one NSFW model (`NSFW_SIGNALS = ("nsfw_level",)`), the second detector's rows are ignored | scan2, scan1 (T-008c) | VO `src/curation/flags/filters.py:32,34`. IPE: T-SCANFIX C3 | MF, IPE | R-035, R-001, R-009 | Merge T-SCANFIX; the one-model review cap stays until then (safe side) | M |
| U-04 | Production-origin fit refused | unfa1 (619), scan2, scan1, unfb3 | VO `src/curation/profile/rules.py:1049-1056` ("origin 'production' is refused"), `src/curation/fit/overlay.py:39` `ORIGIN = "dev"`. IPE: T-022P (decisions 619, 621, 625-628) | PNB, IPE | R-004, R-006 | Merge T-022P (target 30/11 16:00); decision rows 621, 625-628 get markers at merge | L |
| U-05 | Eager S8 reads `flags` without a freshness check (G1) | scan1, scan2, unfb1, unfb3 | AD `4b3d4cab`: `src/curation/decision/inputs.py:259-261` checks `flags` in `_state` (`_lazy_check` and `_eager_check`) | closed | R-031 | None. Decision 622 already carries its marker | - |
| U-06 | S7 extent does not bind the routing identity (G2, `routing_digest`) | scan1, scan2, unfb1, unfb3 | AD `inputs.py:381-400` and `fit/cal_inputs.py:255-260` compare `ROUTING_PART`; legacy extents refused | closed | R-031 | None | - |
| U-07 | Docs for `vlm_label_exclusions.v1` (T-KWREFIT) | unfb1 | AD `contracts/README.md:263`, `docs/rules/VLM_VERIFIER_RULES.md:20` | closed | R-007 | None | - |
| U-08 | Enable the `agy-dev` `run_command` allowlist (decisions 557, 559) | unfb3 | Superseded by decision 620 (tests-file feedback, allowlist stays closed); `tools/agent-workflow/agy_profiles.json` `agy-dev` has `prefixes: []` by design | DOC | - | Mark 559 `applied:` with `agy_profiles.json` and a note "closed by 620" | S |
| U-09 | Decision 611: which Gemini 4 models work in agy | unfb3, unfa1, unfb1 | CT: `tasks/active/T-AGYVER4.md:57` logs one live probe on `gemini-4-neon-low`; `agy_profiles.json:2` header says the list was re-read on 1.5.20; no live run for carbon or argon found | LIM | - | Mark 611 applied for Neon; carbon and argon stay list-only (settles it: one live matrix row each) | S |
| U-10 | 105 decision rows with `applied: pending` (106 grep hits, one is the index preface, line 3) | unfa1 | VO count (`git grep -c "applied: pending" -- tasks/DECISIONS_INDEX.md` = 106). Breakdown below. Spot-checks pass (10 cited commits exist; `623` is applied by this file) | DOC | all | One PM edit of `tasks/DECISIONS_INDEX.md`: add markers for the done and superseded rows, see "Decision rows" | M |
| U-11 | Decisions not finished: 367 (five-row disposition), 373 (unwired-results inventory), 473 and 488 (close arm (b) void, reconcile merge gate), 477 and 503 (builder bake-off), 508 (H-1, H-2 hardening briefs) | unfa1 | VO per unfa1 evidence (`T-AESSCORE.md:8,97`, `T-032.md:704`, `T-AGYBUILD.md:102`); not re-read in full | LIM (473, 488: DOC) | R-004, R-007 | Record 473 and 488 as closed void in the decision rows; 367, 373, 477, 503, 508 stay limits | S |
| U-12 | S6 reads no committed tree: route passes `relations=None` | unfb1, scan1, scan2 | VO `src/curation/cli/compose.py:844` (comment: S6 does not read the tree). S8 does read it (`compose.py:1137`, `decision/run.py:119-125`, warning `RELATIONS_ABSENT` only when absent) | USR | R-015 | Recommendation: do not build; after T-SCANFIX C2 S6 keeps parent-child candidates and S8 applies the tree, so recall is safe. Default: accepted limit | M |
| U-13 | Apply refuses an object-store data root | scan2 | VO `src/curation/apply/readonly.py:75-85` (`ApplyRefused`); documented in `docs/implementation-notes.md:55` and `docs/execution.md:103` | USR | R-029, R-025 | Ask: is the Gate 3 `data_root` a posix path? Recommendation: document a staging path (copy the S9 export to a posix root) in `docs/run-guide.md` (b). Default: documented limit | S doc, L build |
| U-14 | S4 exact blocked search below `exact_below_occurrences`; R-032 reads "no brute force" | scan2 | VO `docs/stages/S4-dedup.md:18` (exact below the cutoff, FAISS above, refused when the engine is missing) | LIM | R-032 | Keep; add one line to R-032 that the bounded exact path below the cutoff is intended (needs user ok) | S |
| U-15 | S4 exact search and GPU pair blocks use one GPU | scan2 | VO `src/curation/dedup/search.py:239` (`settings.gpus[0]`); `docs/stages/S4-dedup.md:12` (one thread on `compute: gpu`) | LIM | R-033 | Measure at Gate 3; no change before | M |
| U-16 | Review rate not measured on the recall denominator (500 monitoring items only) | scan2 | CT: `docs/e2e-results.md:23` not re-read; settled by one table over the held-out rows (review plus kept doubt) | DOC | R-036 | Add that table to `docs/e2e-results.md` at the final refresh; production figure is Gate 3 | S |
| U-17 | R-030 wording: TAR thumbnails and JSON reports are not tabular | scan2 | CT: not re-read; settled by `docs/stages/S1-features.md:21` and `contracts/README.md` | USR | R-030 | Recommendation: state the two exceptions in R-030. Default: leave | S |
| U-18 | Parent-tag switch `add_parent_tag` exists although R-041 says no parent tag | scan2 | VO `configs/curation.example.yaml:427` (`add_parent_tag: false`, decision 68); default is off | LIM | R-041 | Keep; a profile that sets it is a user choice | - |
| U-19 | Keyword cut unconfirmed (637 rows < 1,000 floor) | unfa1, scan1, scan2 | AD as a closure: decision 617 closed T-KWHOLD `insufficient`; the cut stays unconfirmed | LIM | R-004, R-041 | None; Gate 3 data may confirm | - |
| U-20 | Gate 3: server benchmarks (A8, A11, A15, storage, FAISS CUDA, timeouts `runtime.teardown_timeout_s`, `storage.map_timeout_s`), real-crawl fit, S7 calibration, NSFW prevalence cut (412), soft fits (376), timed run, `apply --execute` | all five | VO, user-owned: `docs/run-guide.md:175-208`, decision 462 | USR | R-004, R-006, R-025, R-027, R-029, R-040 | Nothing before the deadline except the guide; sentinels stay `fit_from_*` | L |
| U-21 | Optional plan work: T-033 (density), T-035 (multi-node), T-008 pixel AI model, T-008b `text_heavy` cut, T-021 probes, T-020 A3 and A5, A7 possible-duplicate band, A16 | scan1, unfb3 | VO per `tasks/IMPLEMENTATION_PLAN.md:58-60` and STATUS; T-034 is out of scope (superseded) | USR | R-035, R-006, R-004 | Not before the deadline; each needs the user's model or data choice. Default: defer | L |
| U-22 | Dev near-dup cut `unconfirmed` (T-NDREFIT); A7 `not_run` | unfb1 | VO per `tasks/active/T-NDREFIT.md:112` | USR | R-004, R-005 | Recommendation: keep the dev cut for dev, production keeps the sentinel until Gate 3. Default as stated | S |
| U-23 | `brief_lint.py` demands the names `test_evidence_hash_scopes` and `test_json_depth`, which no test file has | unfb1 | VO `tools/agent-workflow/brief_lint.py:24,230-231`; `git ls-files` finds no such file; only `tools/agent-workflow/tests/test_brief_lint.py` and a docs note name them | DOC | - | Either remove the two patterns or keep them as checklist words; decide when tools are next touched (a tool edit needs Claude, decision 614) | S |
| U-24 | `run_decisions`, `replay_decisions` (and fit/apply pools) have no cooperative stop | unfb3 | VO `tests/unbounded_waits.json:11-12` class `defect`; `src/curation/decision/run.py` has no stop, cancel or teardown reference | LIM | R-031 | Local CPU only, no GPU or remote wait; keep. Impact: a Ctrl-C waits for the pool tasks | M |
| U-25 | agy: guard has no `list_dir`, `grep_search`, `find_by_name`, `view_file`, `search_web` (decisions 577, 578) | unfa1, unfb3 | VO `tools/agent-workflow/hooks/agy_guard.py:64-70` (`TOOL_ARGS` holds five tools). Decision 577 builds them "right after the `agy-dev` test grant is on"; decision 620 keeps that grant closed | PNB | - | Ask the user for an implementation command if still wanted. Default: defer past the deadline | M |
| U-26 | agy `command_slot` comparison (decision 569) | unfb1, unfb3 | VO `agy_profiles.json:30` is `"turn"`; no comparison run recorded | LIM | - | Keep `turn`; run the 3+3 experiment only if slot contention shows up | M |
| U-27 | `RegistryLock.break_stale` window between `os.replace` and `os.link` | unfb3 | VO by reading `tools/agent-workflow/cli_worker.py:812-838`: a third process can create `LOCK` in that window, then `os.link` fails and the restored lock is lost. Not reproduced; sequential cases covered by `tests/test_cli_worker_identity.py:475-492` | LIM | - | Tooling only, microsecond window; fix with an OS file lock only if a duplicate registry holder is ever seen | M |
| U-28 | Small P3s: N222 `OW` probe, `T-GPUSTART` notice-drain point (no decision row found), `T-TESTHYG2` load-sensitive timing test, T-030 RR5-1 and RR5-2, matrix Group B 5-in-20 re-measure, `agy-retest` matrix, S3 `concepts` kill-path probe | unfb1, unfb3, scan1 | VO or CT per task files (`N222:18`, `T-GPUSTART.md:722`, `T-TESTHYG2.md:94`, `T-030-final-report.md:52`); none breaks R-001 or R-031 | LIM | R-031 | List only (decision 613) | - |
| U-29 | Gate 2: four removals where the answer key and the tag key disagree | scan2 | VO as a recorded difference of definitions: `tasks/active/T-E2EREV2.md:34`; recall 7,787/7,791 is counted on the answer key | LIM | R-001, R-036 | State the definition once in `docs/e2e-results.md` at the final refresh | S |
| U-30 | Receipts not found (cannot-tell): A1, A3, A9, A13, A14 results; T-012a same-image sampling-invariance check (`contracts/vlm-request.md:10`); A6 data root disposal; S3-35, 37, 38, 39, 43, 46, 50, 51, 52 | scan1 | CT: no receipt in tracked files; each would be settled by a named test or run record. `tests/ground_truth/` has no invariance test | LIM | R-006, R-031 | The invariance check is the only one with a requirement behind it (R-006); ask for it at Gate 3 against the server backend | S |
| U-31 | Local cleanup: `.tmp/T-AGYVER4/B` decoy, `.tmp/worktrees/d3x`, `t023b`, `data/t-vlmlocal*`, 11 uncited `.tmp` trees | unfb1, unfb3 | CT: `.tmp` not scanned here (decision 614); protected subtrees are the user's to delete | USR | - | User deletes by hand; PM prunes worktrees and branches | S |
| U-32 | Final `tasks/STATUS.md` and `tasks/HANDOFF.md` refresh, 30/11 18:00 | unfb3 | VO: `tasks/STATUS.md` says the final refresh is the only open PM task | DOC | - | After T-SCANFIX and T-022P results; include U-10, U-16, U-29 | M |

## Decision rows still `applied: pending` (U-10)

Verdicts are `unfa1`'s (evidence per row in `.tmp/cli-jobs/unfa1/001.result.md`, a lead until the PM applies a marker). Total 105 rows: 97 audited at `66017e0c` plus 8 since (620, 621, 623-628; 619 was already counted).

- **Done (63):** 315, 376, 405, 407, 414, 429, 434, 448, 451, 453, 455, 461, 465, 467, 468, 469, 474, 475, 486, 487, 498, 500, 501, 505, 506, 507, 515-524, 526, 563, 566-568, 570, 576, 582, 587, 589-593, 595, 596, 598, 600-604, 606, 609-612 (611 only for Neon, see U-09). Action: add `applied:` with the file or task named in the report.
- **Superseded (13):** 456, 459, 476, 478, 499, 514, 559, 564, 565, 575, 588, 594, 607. Action: mark with the superseding decision.
- **Standing (2):** 322, 449 (rules in `AGENTS.md`, `PM_POLICY.md`).
- **Not done (12):** 367, 373, 412, 462, 473, 477, 488, 503, 508, 577, 578, 619. Mapped to U-11, U-20, U-25, U-04.
- **Cannot tell (7):** 382, 406, 444, 447, 479, 597, 614. All process or user-action rows (quota use, credential rotation by the user, peer notices); keep pending, no code is involved. 406 conflicts with `AGENTS.md` section 13 (three counted rounds), so the PM should say which rule wins.
- **New since the audit:** 620 (applied by `agy_profiles.json` and the tests-file path), 623 (this file), 621 and 625-628 (T-022P, marker at merge), 624 and 627 (T-SCANFIX, marker at merge).

## Ranked must-fix defects

All four open defects of the requirements scan are already being fixed; this merge found no new must-fix defect. Ranking by damage if shipped unfixed:

1. **U-02 (R-005, R-015, R-041), IPE.** Reproduction (scan2, not re-run by me): a duplicate cluster whose members sit in a parent folder and a child folder; S6 drops the related member's candidate before S7, and in S8 the own-parent tag displaces a confirmed child, so a correct child tag is lost. Fix: T-SCANFIX C2, in fix round 3 (P1: the selection scan never ends on a user-decided parent cycle inside a `same` class, `graph.py:129-130`, `tags.py:51`). Risk: highest, because the last review failed. If it fails again, decision 627 allows one bounded round before 30/11 14:00, else `scfx` stays unmerged and C2 is reported as an open defect.
2. **U-03 (R-035, R-001), IPE.** Reproduction: score an image with both NSFW detectors, the second saying explicit; `src/curation/flags/filters.py:32-34` reads only `nsfw_level`, so the second model never contributes and explicit is capped at `review`. Not a lost image (recall-safe); a missed rejection. Fix: T-SCANFIX C3.
3. **U-01 (R-001, R-036), IPE.** Reproduction: set `review.monitor_sample_max: null` in any profile; `review/settings.py:129-136` accepts it and review export is then unbounded, against decision 291. The shipped value is 500, so only an override triggers it. Fix: T-SCANFIX C1 (green, 98 passed per STATUS).
4. **U-04 (R-004), IPE.** Reproduction: a profile with `fitted.origin: production` fails at `profile/rules.py:1049-1056` ("no production fit exists yet"), and `fit/overlay.py:39` can only write `dev`. Without T-022P, Gate 3 cannot turn real-crawl labels into fitted values. Fix: T-022P, merge target 30/11 16:00 (decisions 621, 625-628).

## Needs user decision (batch, with defaults)

| ID | Question | Recommendation | Default if no answer |
|---|---|---|---|
| U-13 | Is the Gate 3 `data_root` posix? If object store, how does `apply --execute` read the manifest? | Document a posix staging copy of the S9 export | Documented limit |
| U-12 | Should S6 read the committed tree? | No, S8 and C2 cover it | Accepted limit |
| U-14, U-17 | Amend R-032 (bounded exact path) and R-030 (TAR and JSON exceptions) | Yes, both | Leave unchanged |
| U-25 | Build agy search and web tools (577, 578)? | After the deadline | Defer |
| U-21, U-22 | Optional experiments and the near-dup cut | Defer to Gate 3 | Defer |
| U-10 | Decision 406 versus `AGENTS.md` section 13 extra-round rule | PM states which applies | Current text of `AGENTS.md` |

## Limits (accepted, with measured impact)

U-14, U-15, U-18, U-19, U-24, U-26, U-27, U-28, U-29, U-30 as stated in the table. None breaks R-001 or R-031 on this main. Impact numbers exist only for U-19 (633/637 precision at the cut, floor 1,000 unmet) and U-29 (7,787/7,791); the others are unmeasured (`not_run`).

## Counts

Table rows 32: closed (already done) 3 (U-05, U-06, U-07); MF 3 (U-01, U-02, U-03, all IPE); PNB 2 (U-04 IPE, U-25); DOC 5 (U-08, U-10, U-16, U-23, U-32); USR 7 (U-12, U-13, U-17, U-20, U-21, U-22, U-31); LIM 12 (U-09, U-11, U-14, U-15, U-18, U-19, U-24, U-26, U-27, U-28, U-29, U-30). Cannot-tell verdicts: U-09, U-16, U-17, U-30, U-31. `not_run`: tests, GPU, paid calls, any re-run of a scout's reproduction.

## Handoff

- **Current status:** DONE for the merge; no runtime file touched.
- **What was already done:** five reports merged and re-read; G1 and G2 confirmed closed; four open defects traced to T-SCANFIX and T-022P.
- **What the next agent must do:** PM applies the markers of U-10 in one edit; merges T-SCANFIX and T-022P; asks the batch above; refreshes STATUS and HANDOFF.
- **What must not be repeated:** re-auditing the 63 done decision rows, G1 and G2, or the scouts' 43+23 done items.

## U-08 record: decision-row markers (the PM's "U-08"; table row U-10 above)

Progress 30/11 (worktree already at main `faaac322`; `git merge --ff-only` is blocked for workers and not needed). Lint before: `rows from 1: 528; applied 423; pending 105; bad 0`. Accepted marker forms (`tools/agent-workflow/decisions_applied.py`): `applied: <tracked path>[, <path>...]` or `applied: pending`; there is no "superseded" form, so a superseded row takes the existing precedent of decision 439, `applied: tasks/DECISIONS_INDEX.md` (the superseding row is in the same index). Evidence re-read: 78 file-and-token probes (`.tmp/unfw2/verify.py`, 75 hit; the 3 misses were re-checked by hand: 429 is recorded in `tasks/STATUS.md:74`, 589 and 598 see below), key lines of STATUS and T-KWHOLD read. Edits: one Edit call per row, only the `applied:` cell. Check: `.tmp/unfw2/audit.py` compared `git show HEAD:tasks/DECISIONS_INDEX.md` with the file: 74 lines changed, each differs from HEAD only in the marker (no row text touched), none missing, none extra. Marker for 589 and 598: 598 is marked (`tasks/STATUS.md`, `T-AGYMATRIX.md` record the redesign, review PASS and the later real-gate run); 589 stays pending (its before/during/after record exists only in an older STATUS revision, not in a tracked file now).

**Lint after:** `rows from 1: 528; applied 497; pending 31; bad 0`, exit 0 (before: applied 423, pending 105, bad 0).

**Marked applied (62), file named in the row:** 315, 376, 405, 407, 414, 429, 434, 448, 451, 453, 455, 461, 465, 467, 468, 469, 474, 475, 486, 487, 498, 500, 501, 505, 506, 507, 515, 516, 517, 518, 519, 520, 521, 522, 523, 524, 526, 563, 566, 567, 568, 570, 576, 582, 587, 590, 591, 592, 593, 595, 596, 598, 600, 601, 602, 603, 604, 606, 609, 610, 612, 623 (623: this file). Proof per row: the named tracked file holds the behaviour or record (keys in `configs/curation.example.yaml`, `agy_profiles.json`, `docs/stages/S6-router.md`, `win32_only_tests.json` with its `conftest.py` loader, or the task file's result lines).

**Marked with the superseded form `applied: tasks/DECISIONS_INDEX.md` (12), by what:** 456 by 592 (text says it supersedes 456), 594 by 595 (text says so), 565 by 570 (text "Refines decision 565", public only), 459 by 465 (zero S7, no llama-server), 476 by 483 (reuse and re-probe the peer's backend), 478 by 558, 576 and 611 (role models replaced), 499 by 505 (conditional development evidence replaces the untouched-test confirmation), 514 by 535 (D1 closed, moved to D3), 559 by 560 (merge with the grant off; closed allowlist kept by 620), 575 by 583 and 585 (new agy deadline) and 595, 588 by 590 (option C1 replaces option C), 607 by 615 and 616 (calk cohort replaced by calk3). The index text states the replacement only for 456, 594 and 565; for the other nine it is the content of the replacing row, read in the index, so these nine are the PM's to confirm.

**Left pending (31):** unmerged branches `scfx`/`pfit`: 619, 621, 624, 625, 626, 627, 628 (decision 620 also: its Gemini-model check is not finished). Work not done or user-owned: 412 (needs measured prevalence), 462 (Gate 3), 473 and 488 (arm closure not recorded), 477 and 503 (bake-off not run), 508 (H-1 and H-2 briefs not opened), 577 and 578 (agy search and web tools not built), 367 and 373 (no consolidated record or inventory). Cannot prove from tracked files: 382, 406 (conflicts with `AGENTS.md` section 13), 444, 447, 479 (user-side action), 589, 597, 611 (only Neon live-probed), 614, 322 and 449 (standing rules with no file that applies them), 564 (moot after decision 617 closed T-KWHOLD, not stated).

Noticed, not done: the lint has no "superseded" marker form; the decision-439 precedent was reused. The table row U-10 above still says "105 rows"; the numbers here replace it.

## User answers 30/11 06:2x

- U-04 (T-022P): merge (decision 629).
- U-13: the Gate 3 `data_root` is an ordinary filesystem path; no staging copy (decision 630, `docs/run-guide.md`).
- U-12: S6 does not read the committed tree; accepted limit (decision 631).
- U-14, U-17: R-032 and R-030 amended (decision 632, `tasks/REQUIREMENTS.md`).
- U-31: leftovers deleted by the user, the rest by the PM (decision 633).
- U-20, U-21, U-22: not deferred; the PM does all of them, Step 0 first (decision 635).
- U-08 (the nine inferred superseded rows 459, 476, 478, 499, 514, 559, 575, 588, 607): confirmed superseded (decision 634).
- agy matrix worktrees (`mx*`, `agymatrix`): the user asked why the PM did not act; clarification asked; open.
