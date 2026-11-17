# T-VLMHELD

Held VLM cuts bound the VLM fit as held router cuts bound the router fit (follow-up noticed in T-ABSPOP; brief from the PM).

## Brief header
- **Kind:** code. R-004, R-006, R-031; decisions 247, 266, 287. Base: main `d7f93c5`, branch `vlmheld`.
- **Goal:** the VLM fit (`src/curation/fit/vlm.py`, `_kind_cuts` about :495-542) caps an absent cut only by this run's present cut, so an adopted absent cut can sit at or above a present cut the profile still holds (or an unconfirmed present value), and the profile rules (`profile/rules.py:574-596`, `_vlm_bands`, `_vlm_candidate_bands`) then refuse the adopted overlay. The router side already reads held cuts (`fit/cal_settings.py:73-78,179-191,288-295`).
- **Done check:** brief's list.
- **Scope:** `src/curation/fit/`, its tests, the docs that describe the VLM fit, this file.

## Step 0

### Unknowns and failure modes
- **Where the held value comes from.** `run.py:407-412` passes `held=overlay_view(...) if router else None`. A VLM-only run (`vlm_calls`, no `--router`) gets `held=None`, so a held value would be read from `--profile` itself. That is the T-ABSPOP R1 bug: the reload checks the overlay chain, not `--profile`. The VLM run needs the overlay view too. `_held_cut` is keyed on the `router` block with a `router.` prefix in its text, so the VLM `decision.*` keys need their own read.
- **Present cut not adopted this run:** `_limits` returns `not_run` for the absent cut when this run has no present cut (`vlm.py:517-525`), so a held present value is never consulted today. See Q2.
- **Opposite direction:** a present cut adopted this run at or below a held absent value. The router handles it in `keep_bands_ordered` (`router.py:708-739`); the VLM has no equivalent.
- **Merge side effect:** `merge` releases a held key whose experiment re-ran on the same scenarios without adopting it (`overlay.py:285-286`), so the held bound can be stricter than the merged profile needs. The router accepts this (errs toward not adopting); I propose the same and say so in the report.
- **Keyword kind:** its only key is `vlm.keyword_verification.p_min` (`vlm.py:474`), and `profile/rules.py` has only `_vlm_bands` and `_vlm_candidate_bands` for the VLM. I expect no pair for it; to be confirmed in the RCA table.
- **Held value shapes:** a sentinel or absent key is "not held"; a bool, string or number outside (0, 1] is a refusal with a reason.
- **Stage hash:** `CalSettings.view()` hashes every dataclass field (`cal_settings.py:239-273`), so new `held_*` fields change the stage hash of every fit shard. New fields must be excluded from `view()` when unset, or the digest-pin tests must be re-pinned. To check by test on the first run.

### Questions (ranked, each with my proposal)
1. **Held-value source for a VLM-only run.** Proposal: pass `overlay_view(overlay, project_root)` when `router or vlm_calls`, and read the `decision.*` keys from it for the VLM kinds. No new profile key.
2. **Present cut not adopted this run, a held present value exists.** Proposal: fit the absent cut under the held present value (the router does this, `router.py:641-651`); `not_run` only when no present bound exists at all (none adopted, none held). This matches the brief's "stricter of this run's adopted present cut and the held present value". Confirm it is acceptable when this run's present fit is `not_run` for an unrelated reason, such as an unconfirmed cut.
3. **Refusal text.** Proposal: the `not_run` reason names both keys and both values; an unreadable held value refuses the cut that needs it, with the reason (router wording).
4. **Home of the "new present at or below held absent" check.** Proposal: a small ordering pass in `fit/vlm.py` over the own and candidate result pairs, mirroring `router.keep_bands_ordered`. No edit to `router.py`.
5. **Sweep depth.** Proposal: table every paired cut (router, own, candidate, keyword, health, soft/noise, external/combine) with file:line, the profile rule and held-bounded yes/no; fix only the VLM rows; other gaps go under `Noticed, not done` with severity.

### Plan (one item in progress at a time)
1. **RCA and pre-mortem in this file, no code.** Sweep `rg -n "limit=|below=True|capped" src/curation/fit` and the 44 rules in `profile/rules.py` for pairs. Finish line: every row has file:line, rule, held-bounded yes/no.
2. **Configuration impact and regressions that fail on `d7f93c5`.** Tests: held present bounds absent (own and candidate); present not adopted plus held present; new present vs held absent; unreadable held value; overlay vs `--profile` source (the R1 bug); keyword has no pair. Run them on the unchanged code and show they fail.
3. **Implement.** Held VLM fields in `cal_settings.py` (shared read helper with the full key in its text), `held` passed for `vlm_calls` in `run.py`, cap in `vlm._limits`, ordering pass in `vlm.py`. Finish line: the new tests pass.
4. **Class sets and mutants.** `tests/fit`, `tests/profile` and importers of the changed modules through `test_slot.py -n 2` with base temp `.tmp/vhld/bt`; then 3-6 mutants (held bound dropped, `<` to `<=`, wrong profile, candidate kind skipped), all killed.
5. **Docs and gates.** Update the VLM-fit doc (`rg -ln "vlm_absent_p_max" docs`); `ruff check`, `ruff format --check`, mypy on `src` and `tests` (Windows and `--platform linux`), quoted; `purge-children` and GB written; Handoff with the four labels and the Configuration audit.

Finish line = the brief's Done check. Expected `not_run`: configs sweep and `test_config_key_effect.py` (no config key changes), digest-pin suites (unless a pin moves), `test_evidence_hash_scopes` and `test_json_depth` (do not exist).

### Configuration impact (draft)
None expected: no new key. The held values are `decision.vlm_present_p_min`, `decision.vlm_absent_p_max`, `decision.vlm_candidate_present_p_min`, `decision.vlm_candidate_absent_p_max`, all validated profile keys (`profile/rules.py:574-596`), read from the overlay the reload checks. If a key turns out to be needed, I stop and ask.

## Approval (PM, pending user review)
Q1-Q5 as proposed. Q2: a held present value bounds the absent fit even when this run's present cut is `not_run` or unconfirmed (a sentinel counts as not held); the reason shows which bound was used. Stage hash: held VLM values enter `view()` only when held; a test proves an unset field leaves today's hash byte-equal; if any digest pin moves, stop and report before re-pinning.

## RCA (item 1, written before any fix)
Cause class: a fit bounds one cut of a pair only by its own run's partner, not by the partner the merged profile will hold (the merge keeps an old key this run does not adopt, `overlay.py:270-290`; the reload then runs every profile rule, `write_overlay`).

| # | Pair | Fit writes it at | Profile rule | Held partner bounds the fit today? | Action |
|---|---|---|---|---|---|
| 1 | `router.absent_p_max` < `router.present_p_min` | `router.py:652` (cap list incl. held), `router.py:708-739` | `router_bands` `rules.py:519` | Yes (T-ABSPOP) | none |
| 2 | `decision.vlm_absent_p_max` < `decision.vlm_present_p_min` (own kind) | `vlm.py:517-526` (`limit=present_cut`, this run only; `not_run` if no present this run) | `vlm_decision_bands` `rules.py:576` | **No** (held never read; VLM-only run gets `held=None`, `run.py:411`) | **fix (VLM)** |
| 3 | `decision.vlm_candidate_absent_p_max` < `decision.vlm_candidate_present_p_min` | same `_limits` call, `vlm.py:451-460` | `vlm_candidate_bands` `rules.py:588` | **No** | **fix (VLM)** |
| 4 | keyword: `vlm.keyword_verification.p_min` only | `vlm.py:464-482` | none (single key; `rules.py` has no keyword pair) | n/a: no pair | none; say so |
| 5 | `filters.nsfw.nudenet_cuts.suggestive` <= `.explicit` | `soft.py:700-790`: order checked only when both adopted in this run (`len(adopted) == 2`, `soft.py:785`); each flag can be skipped on its own (`soft.py:748-782`) | `nudenet_cuts` `rules.py:1061` | **No** (one adopted, the other held: reload refuses) | Noticed, not done (P2, same class) |
| 6 | `filters.watermark.slight_min < medium_min < obvious_min` | `soft.py:461-525`: all three cuts from one result, rising by construction | `watermark_cuts` `rules.py:987` | Not needed: one result, three keys adopted together (`soft.py:523-525`) | none |
| 7 | `dedup.possible_dup_band` looser than `dedup.near_dup` (hamming, cosine) | band: `dedup.py:372-378` needs this run's adopted near, bounded by it; a near adopted alone is not checked against a held band | `possible_dup_band_bounds` `rules.py:644` | Band side: yes by construction (band needs this run's near). **Near side: No** (new near looser than held band) | Noticed, not done (P2) |
| 8 | `dedup.crop_copies.band.sscd_cosine_min` not tighter than `dedup.near_dup` | `dedup.py:618` | `crop_copies_band_bounds` `rules.py:662` | Not read here (crop fit does not take near); to verify in a follow-up | Noticed, not done (P3, unverified) |
| 9 | health `KEY_FRACTION`/`KEY_MIN` | `health.py:315` one result, two keys | none cross-key | n/a | none |
| 10 | external / combine | `external.py:339` `values={}`; `combine.py:187` one key | none | n/a | none |
| 11 | `fit.precision_min.watermark_*` order | settings (targets), not fit outputs | `fit_precision_order` `rules.py:1011` | n/a (typed by the user) | none |

Fixed in this task: rows 2 and 3 (both directions). Rows 5, 7, 8 go under `Noticed, not done`.

## Pre-mortem (3 ways the change goes wrong, and the test that catches each)
1. **Held value read from `--profile`, not the overlay the reload checks** (the T-ABSPOP R1 bug): a VLM-only run keeps `held=None`. Test: a temporary project whose overlay holds `decision.vlm_present_p_min` while the `--profile` values do not; the VLM absent cut is bounded by the overlay value and the real merge+reload accepts; plus a mutant reading the wrong mapping.
2. **A new field in `view()` moves every stage hash** (resume of finished shards breaks, digest pins move). Test: `view()` of a settings object with no held VLM values equals today's view dict byte-for-byte (compared to a literal key set), and one with a held value differs.
3. **Off-by-one on equality (`>=` vs `>`), or one kind skipped:** the profile rules refuse equality, so a cut equal to the held bound must be refused; the candidate kind could be left unbounded. Test: parametrised over own and candidate, with the cut equal to, just below and just above the held bound, in both directions; a mutant turns `>=` into `>` and one skips the candidate kind.

## Steps
1. RCA + pre-mortem written above (11 pairs; VLM rows 2 and 3 fixed, rows 5, 7, 8 noticed). Next: regressions on base.
2. `tests/fit/test_fit_vlmheld.py` (43 tests): 38 fail on `d7f93c5` (run through `.tmp/vhld/scratch/base_run.py`: the three changed files from `git show d7f93c5:`), 5 pass on both sides by design (unheld report bytes, unheld view digests, keyword has no pair, router fit does not read VLM keys, the old unbounded value is what the rule refuses).
3. Code: `cal_settings.py` (`VLM_BAND_KEYS`, `held_vlm`, `held_vlm_problems`, `held_vlm_cut`, `held_vlm_problem`, one `_held_cut(block, path, key)` shared with the router, view entries only when held), `vlm.py` (`_limits` bound = min(adopted, held) with the used bound named; `keep_vlm_bands_ordered`), `run.py` (overlay view handed to the VLM-only run too). Doc: `docs/stages/S7-vlm.md`.
4. Existing tests touched: `tests/fit/test_fit_round1.py` (`optional` view fields gain the two new names). Report-byte pin `test_noise_other_pins` and all stage-view digests are unchanged: the bound note is added only when a present key is held.
5. Mutants: 9 of 9 killed (below). Class sets, lint, mypy: see Handoff.

Slip, reported: one Edit call hit `tests/fit/test_fit_round1.py` of the main checkout instead of the worktree; I reverted it at once with the inverse Edit, and `git status` and `git diff` in the main checkout were empty afterwards. A Bash `cd` into the main root followed; I returned to the worktree.

## Changed behaviour (one place each)
- `fit/cal_settings.py`: the held VLM values come from `held` (the overlay view) when given; `held=None` keeps "the profile itself", as for the router. A VLM fit is `vlm=True` only; the router read is guarded by `router` as before, and the held router block is no longer required when `router=False`.
- `fit/vlm.py` `_limits`: bound = min(this run's adopted present cut, held present value); `not_run` when none exists (reason: "not fitted in this run (status) and not held by the profile" naming both keys), when the held value is unreadable (reason names the full key), or when no dev value lies strictly below it (reason names both keys, the bound and its source). A note names the bound used only when a present key is held.
- `fit/vlm.py` `keep_vlm_bands_ordered`: both directions, per pair, only when this run does not replace the other key of the pair.
- `fit/run.py`: `overlay_view` is read for `router or vlm_calls` (it was router only).

## Mutants (scratch copy of `src`, 9 MB; `-o pythonpath=<copy>`; runner `.tmp/vhld/scratch/mutants.py`)
| # | Mutation | Result |
|---|---|---|
| M1 | held bound dropped (`held = None`) | killed |
| M2a | `held_absent >= new_present` to `>` | killed |
| M2b | `new_absent >= held_present` to `>` | killed |
| M2c | `min(caps)` to `max(caps)` | killed |
| M3 | held read from the profile values, not the overlay view | killed |
| M4 | candidate kind skipped in the held read | killed |
| M5 | held fields always in `view()` | killed |
| M6 | `run_fit` hands the overlay view to the router fit only | killed |
| M7 | unreadable held value treated as not held | killed |

## Research evidence
| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which profile rules order the VLM pairs | `src/curation/profile/rules.py:572-596` | raw | `vlm_decision_bands` and `vlm_candidate_bands`: absent < present, strict, only when both are numbers; the keyword key has no rule | source-verified |
| What the reload checks and the merge keeps | `src/curation/fit/overlay.py:220-299`, `cal_settings.py` `overlay_view` | raw | the merge keeps an old key not adopted unless released (same scenarios, replaced scale `owned.SCALE_BOUND`, user operating point); the reload runs every rule on `load_profile(overlay)` | source-verified |
| How the router holds cuts | `fit/router.py:641-651,708-739`, `tests/fit/test_abspop_fit.py:345-536` | raw | same two-direction scheme, reason wording | source-verified |
| Present result values when unconfirmed | `fit/cal_cuts.py:86-107` | raw | `values` only for FITTED; an unconfirmed present has no value | source-verified |
| External API | none used | n/a | no external library behaviour relied on | n/a |

## Configuration impact (final)
None: no new key, no changed default. The four band keys are existing validated profile keys (`profile/rules.py:572-596`). The held values are read from the overlay view the reload checks; no literal bounds a deployment choice.

## Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Own present cut held by the profile | `decision.vlm_present_p_min` | number in (0, 1] or a `fit_from_*` sentinel (held reader `_held_cut`); the profile rule `vlm_decision_bands` orders the pair | `configs/curation.example.yaml:661-665` holds `fit_from_gt` for all four (not held) | override: `test_a_held_present_cut_bounds_absent_when_this_run_does_not_adopt_present[own]`; refusal: `test_a_held_present_cut_that_is_not_a_number_in_0_1_refuses_absent_with_the_full_key[own]` | configurable |
| Own absent cut held by the profile | `decision.vlm_absent_p_max` | same | same | override/refusal: `test_a_new_present_cut_at_or_below_a_held_absent_cut_is_not_adopted[own]` (incl. unreadable value) | configurable |
| Candidate present cut held | `decision.vlm_candidate_present_p_min` | same; rule `vlm_candidate_bands` | same | override: `test_a_held_present_cut_below_the_unbounded_absent_cut_lowers_it_strictly_and_says_which_bound`; refusal: `..._full_key[candidate]` | configurable |
| Candidate absent cut held | `decision.vlm_candidate_absent_p_max` | same | same | `test_a_new_present_cut_at_or_below_a_held_absent_cut_is_not_adopted[candidate]` | configurable |
| Overlay that does not load | `overlay_view` reason | text refusal of every VLM absent cut | n/a | `test_an_overlay_that_does_not_load_refuses_every_vlm_absent_cut_with_its_reason` | protocol-bound (error path) |
| Strictness (`<`, not `<=`) | profile rules `vlm_decision_bands`, `vlm_candidate_bands` | the rule refuses equality | n/a | `test_a_held_present_cut_equal_to_the_absent_cut_is_an_overlap_and_a_looser_one_changes_nothing` and mutants M2a, M2b | safety-bound (the profile rule's own invariant) |
| Key names in `VLM_BAND_KEYS` | profile schema | n/a | `profiles` keys | test imports the same names through `NAMES`/literals | protocol-bound |
| Literals in the changed path: `1e-9`-style numbers appear only in tests; `.6g` is report formatting | n/a | n/a | n/a | n/a | test-only / protocol-bound |

## Noticed, not done
- **P2** `fit/soft.py:785` (`filters.nsfw.nudenet_cuts.suggestive <= .explicit`): the order is checked only when both cuts are adopted in this run, but each flag can be skipped on its own (`soft.py:748-782`); a held partner is not read, so the reload (`nudenet_cuts`, `rules.py:1061`) can refuse the overlay. Same cause class. Needs a held-cut read for the NSFW fit.
- **P2** `fit/dedup.py:365-378` and `rules.py:644`: the band fit is bounded by this run's near cut, but a near cut adopted alone is not checked against a held `dedup.possible_dup_band` (a new near looser than the held band is refused at reload).
- **P3, unverified** `fit/dedup.py:618` against `crop_copies_band_bounds` (`rules.py:662`): the crop fit does not read the near cut, held or fitted; check whether the rule can fire.
- **P3** `fit/overlay.py:283` releases a held VLM cut when the run writes another calibration file (`SCALE_BOUND`); the VLM fit writes that file every time, so the held bound often stands for a key the merge then releases. Conservative (errs toward not adopting), same as the router's; an exact answer needs the planned artifact hashes inside the fit.
- `tests/fit/test_abspop_fit.py:273`: `mypy` (run explicitly on that file) reports `Module "curation.fit.cv" does not explicitly export attribute "_absent"`. The file is outside the configured `files` pattern, so the default run does not see it; not changed here.
- The new test file was outside the configured mypy `files` (`tests/fit/test_fit_*.py`) under its first name; the PM renamed it to `tests/fit/test_fit_vlmheld.py` before the commit.

## Checks run (actual)
- New tests: `tests/fit/test_fit_vlmheld.py` 43 tests; on `d7f93c5` sources 38 failed, 5 passed (by design); on the fixed tree 43 passed.
- Class sets, one run through `test_slot.py -n 2`, base temp `.tmp/vhld/bt/set2`: `tests/fit tests/profile tests/cli/test_curate_modes.py tests/vlm/test_s7s_calibration_and_prompts.py tests/decision`: **3656 passed, 2 skipped**. An earlier run of the same set (before two fixes) had 2 failures, both caused by this change and fixed: the `view()` field-set test (`test_fit_round1`) and the VLM report-byte pin (`test_noise_other_pins`; fixed by adding the bound note only when a present key is held, not by re-pinning).
- Stage-view digests: unchanged for an unheld profile (pinned in `test_an_unheld_vlm_band_leaves_every_stage_view_byte_equal_to_the_base_commit`, digests computed on `d7f93c5`). No digest pin moved; nothing was re-pinned.
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `667 files already formatted`.
- `mypy` (configured `files`): Windows `Success: no issues found in 572 source files`; `--platform linux` `Success: no issues found in 572 source files`; `tests/fit/test_fit_vlmheld.py` run explicitly (it is outside the configured `files`): `Success: no issues found in 1 source file` on both platforms.
- Mutants: 9 of 9 killed.
- `not_run`: configs sweep (`rg -l "configs/" tests`) and `tests/profile/test_config_key_effect.py` as separate runs (no config key changed; `tests/profile` ran inside the class set); digest-pin suites (no pin moved); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); full suite (not asked); GPU, network, provider calls (none).
- Disk: about 2.4 GB written under `.tmp/vhld` in total (two class-set runs plus smaller runs and two mypy caches). Purged: mypy caches, scratch copies, six small base-temp children (0.27 GB + 0.03 GB). **Left, needing the PM:** `.tmp/vhld/bt/set1` and `bt/set2` (about 2.1 GB): `purge-children` refused them because test fixtures inside hold protected names (`runs`, `models`), and this worktree's `bt` is not a PM-verified base temp (the marker lives in the main checkout's `.tmp/pm-state`). Also kept: `.tmp/vhld/scratch/` (the three small scripts cited above) and `.tmp/vhld/set2.log`.

## Handoff
- **Current status:** done against the brief's Done check; nothing committed; changed files: `src/curation/fit/cal_settings.py`, `fit/vlm.py`, `fit/run.py`, `tests/fit/test_fit_vlmheld.py` (new), `tests/fit/test_fit_round1.py` (one set entry), `docs/stages/S7-vlm.md`, this file. Open: the PM decisions pending user review (Q1-Q5 as approved) and the leftover `bt/set1`, `bt/set2` trees.
- **What was already done:** RCA of 11 pairs; the VLM rows (own and candidate, both directions) bounded by the held value read from the overlay view; refusals with reasons that name the full keys; the stage hash carries held values only when held; 43 regression tests, 9 killed mutants, class sets green, lint and types clean on both platforms.
- **What the next agent must do:** the PM decides on the `Noticed, not done` items (NSFW cuts P2, near vs held band P2, crop band P3, release-aware bound P3) and may rename the test file to `test_fit_vlmheld.py` so mypy's configured `files` covers it; clear `.tmp/vhld/bt` through the PM's `base-temp` commands; commit.
- **What must not be repeated:** do not re-pin the VLM report bytes or the view digests (they are unchanged); do not read the held value from the `--profile` file (mutant M3 and the run-level test catch it); do not edit paths of the main checkout from the worktree (one slip, reverted, reported above); do not add a clamp: an absent cut that cannot sit strictly below its bound is `not_run`.

## Fix round 1 (CDX-01, P2; QA feedback)

### RCA (written before the fix)
Cause class: an output that changes on a code path whose stage identity does not change. `view()` gains entries only when a VLM band key is held (or has a held-value problem), so with nothing held the stage hash is the base's; any branch whose serialized result still differs then lets a resumed shard keep evidence the current code would not write (R-031). Reproduced in `.tmp/vlmheld-cdx-review.md` (first byte difference at 7503 of the rendered report).

Sweep of every branch I touched (line numbers of build `57e5164`; "unheld" = no held VLM band key and no held-value problem for that pair):

| # | Branch | File:line | Unheld result byte-equal to `d7f93c5`? (status, reason, values, target, notes, order) | Does a held input change the stage hash? |
|---|---|---|---|---|
| 1 | kind has no calibration entry | `vlm.py:504-505` | Yes, untouched | n/a (no held read) |
| 2 | present cut (`precision_cut`) | `vlm.py:508-517` | Yes, untouched | n/a |
| 3 | too few items for the absent cut | `vlm.py:518-520` | Yes, untouched | n/a |
| 4 | held present value is unreadable | `vlm.py:521-522` | Reached only with a held-value problem (no unheld case) | Yes: `held_vlm_problems` in `view()` |
| 5 | **no present bound: nothing adopted, nothing held** | `vlm.py:533-541` | **No.** Reason text is new (`... not fitted in this run (...) and not held by the profile: ... has no present bound to stay below`); base: `... is not fitted (<status>): ... is capped below it` | The branch is reached only with the present key unheld, so no held input of this pair reaches it: a text change here is unheld output under an unchanged hash. **Defect** |
| 6 | **no observed dev value below the bound / recall cut has a reason** | `vlm.py:544-552` | **No.** Early return skips `recall_result`: `target` is `{}` (base: `recall_target`, `confirm`, `min_items_per_class`), the S8 two-signal note is dropped, and the reason text is new | Reachable unheld: the bound is this run's adopted present cut. **Defect** |
| 7 | success | `vlm.py:553-577` | Yes: the bound note is added only `if held is not None`; verified by the successful-report byte equality (Codex check, this task's `test_nothing_held_...`) | Held present: yes (`held_vlm`) |
| 8 | ordering pass | `vlm.py:580-618` | Yes: it changes a result only through a held key or a held-value problem; with none the input list is returned in the same order | Yes (`held_vlm`, `held_vlm_problems`) |
| 9 | result order and names in `fit_vlm` | `vlm.py:438-461` | Yes: same list order, wrapped by the pass of row 8 | n/a |
| 10 | `CalSettings.view()` | `cal_settings.py` | Yes (digests pinned on base for the three settings kinds) | n/a |
| 11 | `run_fit` hands the overlay view to a VLM-only run | `run.py:406-413` | A held key in the overlay changes `view()`; a sentinel or absent key does not | Yes |

Fix: rows 5 and 6 only. Row 5 returns the base text; row 6 goes through `recall_result` again (so `target` and all notes are the base's), and the held-bound diagnostics (bound, source, both keys) are added only when the present key is held, through the reason of the `RecallCut` and one extra note, never otherwise.

### Change (`src/curation/fit/vlm.py` `_limits`, `from dataclasses import replace`)
- `if not caps:` returns `not_run(absent_name, f"{keys[0]} is not fitted ({present.status}): {keys[1]} is capped below it")`, the base text (a held key never reaches it: a held value is a cap, an unreadable one returns earlier).
- The early return on `cut.reason` is gone. `recall_cut(..., limit=)` runs as before; `if cut.reason and held is not None` extends its reason with `(strictly below <limit>, <source>; <present key>)`; the result always goes through `recall_result`, so `target` (`recall_target`, `confirm`, `min_items_per_class`) and the S8 two-signal note are the base's.
- The "bounded strictly below ..." note is appended only `if held is not None` (unchanged from round 0).

### Tests (`tests/fit/test_fit_vlmheld.py`, 53 tests; round 1 added 10 cases, changed 1)
- `test_with_nothing_held_every_result_and_the_report_are_byte_equal_to_the_base_commit[success|unconfirmed|no_cut]`: sha256 of every `FitResult.to_json(full=True)` and of the rendered report, pinned from the `d7f93c5` sources (`.tmp/vhld/scratch/pins_base.py` builds a copy of `src` with `git show d7f93c5:` files); run for `held` = None, an empty held view and sentinel-held keys.
- `test_the_unconfirmed_and_no_cut_branches_keep_the_base_text_target_and_notes`: the readable facts behind the digests (reason, target, three notes with the S8 note last).
- Held cases: `test_a_held_value_problem_adds_its_diagnostic_and_moves_the_hash` (branch 4), `test_a_held_present_value_with_no_cut_keeps_the_result_shape_and_adds_the_bound_diagnostic` (branch 6: both keys, bound, "held by the overlay", target and base notes kept, extra note, hash moves), `test_a_held_present_value_adds_the_bound_note_to_a_successful_absent_cut_and_moves_the_hash` (success), each for own and candidate.
- Changed: `test_no_present_bound_at_all_...` asserts the exact base reason.
- On the round-0 sources (`git show 57e5164:src/curation/fit/vlm.py` in a copy, `-o pythonpath=`; `.tmp/vhld/scratch/r0_run.py`): **11 failed, 42 passed** (unconfirmed and no_cut byte tests, the readable-facts test, the no-bound test, the held no-cut and success tests). On the fix: 53 passed.

### Mutants (scratch copy, `.tmp/vhld/scratch/mutants2.py`): 5 of 5 killed
| Mutant | First failing test |
|---|---|
| N1 held diagnostics always on (`if cut.reason:`) | byte test `[no_cut]` |
| N2 early return restored | `test_an_absent_cut_that_cannot_sit_below_the_held_present_cut_is_not_run_naming_both_keys[own]` (and the held-no-cut shape test) |
| N3 `target` dropped | byte test `[success]` |
| N4 no-bound text changed | `test_no_present_bound_at_all_...[not_run-own]` |
| N5 S8 note dropped | byte test `[success]` |

### Checks run (actual)
- Digests: the three unheld scenarios are byte-equal per result and per report to `d7f93c5` (scratch `cmp.py`); no pin re-pinned or bumped (`test_noise_other_pins` and the view-digest pins untouched).
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `667 files already formatted`.
- `mypy` (configured `files`): Windows `Success: no issues found in 573 source files`; `--platform linux` `Success: no issues found in 573 source files`; `tests/fit/test_fit_vlmheld.py` explicitly, both platforms: `Success: no issues found in 1 source file`. (`mypy src tests` as one command stops on a duplicate `conftest` module name in `tests/concepts`, not touched here; the configured run is the gate.)
- Docs: `docs/stages/S7-vlm.md` line 47 describes the no-bound case generically ("none adopted, none held; a sentinel is not held") and quotes no reason text: no change needed.
- Class sets, one run through `test_slot.py -n 2`, base temp `<project root>/.tmp/vhld/bt/cdx1set`: `tests/fit tests/profile tests/cli/test_curate_modes.py tests/vlm/test_s7s_calibration_and_prompts.py tests/decision tests/ground_truth/test_noise_cli_audit.py` → `3668 passed, 2 skipped in 675.08s (0:11:15)`. After it started, one typing-only edit (`s: Any` for the report double) was made to the new test file; the file alone was re-run afterwards: `53 passed`.
- Disk: the main base temp `.tmp/vhld/bt` is about 1.1 GB in total; round 1 wrote the children `cdx1b`, `cdx1c`, `cdx1r0`, `cdx1set` (about 0.4 GB, the class set being almost all of it; the rest of the 1.1 GB is round 0's children). Scratch copies of `src` were deleted.
- `not_run`: `configs` sweep and `test_config_key_effect` (no key added or changed).

### Handoff (fix round 1)
- **Current status:** CDX-01 fixed in the worktree, nothing committed. With nothing held every VLM-fit branch serializes as on `d7f93c5` (per-result and report digests pinned); held diagnostics appear only with a held value or a held-value problem, and those already move the stage hash. Gates: lint, mypy (both platforms) and class sets green; 5 of 5 mutants killed; new byte tests fail on `57e5164` (11 failed) and pass now.
- **What was already done:** round 0 (feature, committed by the PM as `57e5164`) and this round (`vlm.py` rows 5 and 6, `tests/fit/test_fit_vlmheld.py`, this file). No pin re-pinned, no key added, no doc change needed.
- **What the next agent must do:** review the delta only (`vlm.py` `_limits`, the 10 new tests); the PM commits. Purge `.tmp/vhld/bt/cdx1b`, `cdx1c`, `cdx1r0`, `cdx1set` and round 0's children through the PM's base-temp commands (`purge_tmp.py purge-children` refused `bt/set1` and `bt/set2` in the worktree: protected fixture dirs, the worktree `bt` is not a PM-verified base temp).
- **What must not be repeated:** a held-only diagnostic must not leak into an unheld branch (same stage hash, same bytes); an early return that skips `recall_result` drops `target` and notes; do not use `mypy src tests` as one command (duplicate `conftest` name in `tests/concepts`), use the configured `files` run; use worktree paths only for edits.

## AUTO PROGRESS [vlmheld] 2026-11-18T06:05:42+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## vlmheld`
  - `M src/curation/fit/vlm.py`
  - `M tasks/active/T-VLMHELD.md`
  - `M tests/fit/test_fit_vlmheld.py`
- last changed files: `tests/fit/test_fit_vlmheld.py`; `src/curation/fit/vlm.py`; `.tmp/vhld/scratch/pins_base.py`; `.tmp/vhld/scratch/pins.py`; `tasks/active/T-VLMHELD.md`; `.tmp/vhld/scratch/base_run.py`; `.tmp/vhld/scratch/mutants.py`; `tests/fit/test_vlmheld_fit.py`; `tests/fit/test_fit_round1.py`; `<outside-root>/test_fit_round1.py`
- last assistant text: Updating the no-bound test to the base text, then appending the byte tests.
