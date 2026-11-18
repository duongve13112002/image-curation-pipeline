# T-HELDPAIRS

Two fit paths adopt one cut of an ordered pair without reading the held partner, so the merged overlay can be refused at reload (rows 5, 7, 8 of the T-VLMHELD sweep; decision 314).

## Brief header
- **Kind:** code. R-004, R-031, R-008; decision 314; same cause class as T-VLMHELD. Base: main `e32b843`, branch `heldpairs`.
- **Goal:** (1) NSFW NudeNet cuts, (2) `dedup.near_dup` vs a held `dedup.possible_dup_band`, (3) decide from code whether `crop_copies_band_bounds` can fire, (4) unheld results byte-equal to the base, (5) docs in the same change.
- **Done check:** brief's list (goals 1-5, ruff and format clean, tests pass with counts on final bytes, Configuration audit rows, Handoff with four labels).
- **Scope:** `src/curation/fit/`, its tests, the S2/S4 fit docs, `docs/implementation-notes.md`, this file. **Out of scope:** VLM cuts, any threshold value, fit or GPU runs.
- **Step budget:** about 60 tool calls. **Trivial:** no.
- **Research required before code:** none external (project-owned code). Read so far: `profile/rules.py:640-673,1061-1068`, `fit/soft.py:721-809`, `fit/dedup.py:213-271,365-444,465-620,791-801`, `fit/run.py:104-148,255-345,363-560`, `fit/cal_settings.py:336-357` (held read), `tasks/active/T-VLMHELD.md`.

## Step 0

### Unknowns and failure modes
- **The profile rules accept equality here.** `nudenet_cuts` errors only on `low > high` (`rules.py:1067`); `possible_dup_band_bounds` only on `ham < ham_n` and `cos > cos_n` (`rules.py:656-659`); `crop_copies_band_bounds` only on `cos > cos_n` (`rules.py:672`). The VLM rules were strict (`<`), these are not: a cut equal to its held partner is accepted, one step beyond is refused. Tests pin both sides of that boundary; the brief's "equality refused" applies to none of these three pairs.
- **Held values come from the overlay the reload checks, never `--profile`** (T-ABSPOP R1 bug). `overlay_view` is read today only for `router or vlm_calls` (`run.py:405-413`); the overlay file always exists in `run_fit` (`read_previous` reads it, `overlay.py:162`). The NSFW and dedup fits need it too.
- **Stage hash (R-031).** `soft.nsfw` hashes `soft_settings.view()` and `dedup` hashes `settings.view()` (shared with technical and health, `run.py:324-338`). A held value changes what is adopted, so it must enter the hash of its own job, only when held, so an unheld profile keeps every hash and every result byte.
- **Dropping `near` cascades.** The band and the crop band are fitted against this run's near (`dedup.py:372-378,523-526`). If a new near must be refused because of a held partner, an adopted band or crop of this run was fitted for that near and must not be adopted next to the held old near: they become `not_run` too.
- **Merge side effect:** `merge` can release a held key (`overlay.py:283-286`), so the held bound can be stricter than the merged profile needs; conservative (errs toward not adopting), same as the router and VLM; stated in the report.
- **Held value shapes:** sentinel or absent key = not held; a mapping missing a field or a wrong type = reason that names the full key (the loader has validated the overlay, so this is a defensive refusal, not a guess); an overlay that does not load (the `str` from `overlay_view`) refuses only when a bound is actually needed.

### RCA (written before any fix)
Cause class: a fit bounds one cut of an ordered pair only by this run's partner; the merge keeps the old partner when this run does not adopt it (`overlay.py:270-290`) and the reload runs every rule (`write_overlay`).

| # | Pair | Fit writes it at | Profile rule | Held partner read today? | Action |
|---|---|---|---|---|---|
| 5 | `filters.nsfw.nudenet_cuts.suggestive` <= `.explicit` | `soft.py:783` adopts a flag on its own (flags skip at `soft.py:740-782`); order checked only `len(adopted) == 2` at `soft.py:785` | `nudenet_cuts` `rules.py:1065-1068` | No. One adopted alone against a held other is never checked: reload refuses | **fix**: held partner bounds the lone cut in both directions; `not_run` naming both keys |
| 7 | `dedup.near_dup` (hamming, cosine) vs held `dedup.possible_dup_band` (looser on both) | `dedup.py:271` (near); `dedup.py:372-378,443` (band needs this run's near) | `possible_dup_band_bounds` `rules.py:644-659` | Band side: bounded by this run's near by construction. **Near side: No** (new near looser than a held band while the band is not adopted this run) | **fix**: ordering pass in `fit_dedup` |
| 8 | `dedup.crop_copies.band.sscd_cosine_min` <= `dedup.near_dup.sscd_cosine_min` | `dedup.py:488` `min(cos, c_n)`, `dedup.py:523-526` near must be adopted, `dedup.py:618` | `crop_copies_band_bounds` `rules.py:666-673` | See answer to goal 3 | crop side: cannot fire (record why); near side vs held crop: **can fire**, same pass as row 7 (Q1) |

### Answer to goal 3
`crop_copies_band_bounds` cannot fire for a crop cut fitted alone against a held or fitted near cut: `fit_crop` returns `not_run` unless this run adopted a near (`dedup.py:523-526`), and `_best_crop` caps every SSCD cut at that near's cosine (`min(float(x.cos[i]), c_n)`, `dedup.py:488`; equality is accepted by the rule); the lower envelope is `settings.start_sscd_cosine_min` (`dedup.py:483`), which the overlay does not change. A held near can never be a crop's partner, because a crop needs a near of this run, which replaces the held one. **The opposite direction can fire**: a new near adopted with a cosine below a *held* crop SSCD cut while the crop is not adopted this run (unconfirmed, `not_run`, or no semantic cosine). That is the same near-side check as row 7, so I propose one pass for both (Q1).

### Questions (ranked, each with my proposal)
1. **Include the near-vs-held-crop direction (row 8's real case)?** Proposal: yes, same pass and tests as row 7 (adds one held key, `dedup.crop_copies.band`). If refused, the crop key is dropped from the pass and recorded under `Noticed, not done`.
2. **Home of the held read.** Proposal: new `fit/held_pairs.py` (value ranges differ from `cal_settings._held_cut`: nudenet cuts in [0, 1], band cosine in (-1, 1], hamming an int); it reuses the sentinel test and the "names the full key" wording. No edit to `cal_settings.py`, `router.py`, `vlm.py`.
3. **Cascade when the near is refused.** Proposal: an adopted band or crop of this run also becomes `not_run`, with a reason naming the near and the held key (none adopted next to a held old near).
4. **Boundary.** Proposal: follow the rules exactly (equality accepted, one step beyond refused); no clamp, no nudging a value.
5. **`overlay_view` for every run that is not `router_only`.** Proposal: yes, computed once in `run_fit` and passed to `run_experiments` as a new keyword `held` (default `None`: the callers and tests that do not pass it are unchanged).

### Plan (one item in progress)
1. **Regressions that fail on `e32b843`** (task-file progress lines): per pair each held direction, equality accepted, one step beyond refused, partner sentinel/absent, unreadable held value, overlay that does not load, unheld byte equality (per-result `to_json(full=True)` digests and view dicts pinned from base), real overlay `merge` + reload accepting the result (the `write_overlay` path, as in `test_fit_vlmheld.py`). Run them on a copy of base sources and show the failures.
2. **Implement:** `fit/held_pairs.py` (held read, `view` entries only when held, pure helpers), `soft.py` `fit_nsfw_nudenet(..., held=None)`, `dedup.py` `fit_dedup(..., held=None)` ordering pass, `run.py` (held view passed, held entries added to the `soft.nsfw` view when its job calls the NudeNet fit and to the `dedup` job's own view).
3. **Class sets:** every test importing a changed module (`tests/fit`, `tests/profile`), `rg -l "configs/" tests` sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` (check they exist), digest-pin suites, via `test_slot.py -n 2`, base temp `.tmp/hp/bt`. 3-8 mutants on a scratch copy.
4. **Docs and gates:** S2 NSFW and S4 dedup fit docs (`rg -ln "nudenet_cuts|possible_dup_band" docs`), `docs/implementation-notes.md` if a choice is mine; `ruff check`, `ruff format --check`, whole-repo `python -m mypy` and `--platform linux`; delete `.tmp/hp/bt`, state GB written.
5. **Handoff** with the four labels and the Configuration audit.

New tests (`tests/fit/test_fit_heldpairs.py`, named to sit inside mypy's configured `files`): NudeNet (adopted S vs held E and adopted E vs held S; equal accepted; one step beyond refused; both adopted unchanged; partner sentinel; unreadable; overlay not loading), dedup (new near vs held band on hamming and on cosine; vs held crop; band/crop cascade; band adopted this run lifts the held band's bound; equality accepted), view digests and result bytes unheld = base, run-level merge + reload accepting.

Files I will change: `src/curation/fit/held_pairs.py` (new), `src/curation/fit/soft.py`, `src/curation/fit/dedup.py`, `src/curation/fit/run.py`, `tests/fit/test_fit_heldpairs.py` (new), the S2/S4 docs found by the `rg` above, `docs/implementation-notes.md` (if needed), this file. Existing tests are touched only if one pins a changed signature (checked first).

Finish line = the brief's Done check. Expected `not_run`: GPU, network, provider calls, full suite.

### Configuration impact (final)
None: no new key, no changed default, no typed threshold. The held values are existing validated profile keys (`filters.nsfw.nudenet_cuts.{suggestive,explicit}`, `dedup.possible_dup_band.{phash_hamming_max,sscd_cosine_min}`, `dedup.crop_copies.band.sscd_cosine_min`), read from the overlay view the reload checks; the example profiles hold `fit_from_*` sentinels for all of them (not held), so nothing changes for them.

### Configuration impact (draft, as approved)
None expected: no new key, no changed default. Held values are existing validated keys: `filters.nsfw.nudenet_cuts.{suggestive,explicit}` (`profile/model.py:963`), `dedup.possible_dup_band.{phash_hamming_max,sscd_cosine_min}` (`model.py:892-899`), `dedup.crop_copies.band.sscd_cosine_min` (`model.py:878-886`), read from the overlay view. No threshold value is typed. If a key turns out to be needed I stop and ask.

## Approval (PM, pending user review)
Step 0 approved as written; Q1-Q5 as proposed (include near vs held crop; new `fit/held_pairs.py`; band/crop of a refused near become `not_run`; rules followed exactly, no clamp; one `overlay_view` per run, keyword `held` default `None`). Record in `docs/implementation-notes.md`.

## Steps
1. Step 0 written, approved.
2. Code: `fit/held_pairs.py` (new: `HeldCuts`, `held_cuts`, `held_nudenet`, `held_dedup`, `nudenet_refusal`), `fit/soft.py` (`fit_nsfw_nudenet(..., held=None)`), `fit/dedup.py` (`keep_near_ordered`, `fit_dedup(..., held=None)`), `fit/run.py` (`held_view = overlay_view(...)` once, `run_experiments(held=)`, held entries in the `soft.nsfw` and `dedup` job views only when held).
3. Tests: `tests/fit/test_fit_heldpairs.py` (102 tests). Byte pins computed on a base-source copy (`.tmp/hp/base_src`, `scratch/pins.py`), identical on base and new. Shim run (base logic, `held` accepted and ignored, `-o pythonpath=` the copy): **40 failed, 62 passed** (the 62: unheld byte equality, the reader, and the reload-refuses-the-unbounded-value checks that show the defect). New code: 102 passed.
4. Mutants (scratch copy, `scratch/mutants.py`): 11 of 11 killed (equality refused on three pairs, nudenet direction swapped, crop check dropped, cascade dropped, `held` not passed to `run_experiments`, empty held view in the hash, band-adopted still checked, sentinel parent read as a problem, lone-cut guard widened).
5. Docs: `docs/stages/S4-dedup.md`, `docs/stages/S5-soft-flags.md`, `docs/implementation-notes.md`. Next: class sets, configs sweep, mypy (both platforms), ruff, cleanup, handoff.

6. First class-set run (before the fix below): 8 failed, 4059 passed, 37 errors. The 8 failures: four test doubles of `run_experiments` (`test_fit_run`, `test_fit_merge`, `test_external_cut`) take no `held` keyword, because `run_fit` passes its optional keywords only when they differ from the default. Fix (code, not the doubles): `run_fit` passes `held` only when `held_pairs.holds_any(view)` (a held NudeNet or dedup cut, or an overlay that cannot be read), so a run with nothing held calls `run_experiments` exactly as before; two tests added (`held` absent over an empty overlay and over an overlay with other keys only), mutants M7 and M12 cover it. The 37 errors: `test_rvw_silver_judge.py` refuses a basetemp path over 93 characters (mine was 95); rerun with basetemp `.tmp/hp/bt/s`.

Finding while testing: the merge releases a held key whose experiment re-ran on the same scenarios without adopting it (`overlay.py:285-286`), so a real-merge test needs the second run on other scenarios (`["sc-b"]`); on the same scenarios the held bound is stricter than the merged profile needs (conservative, noted in the docs).

7. Final bytes (no source edit after step 6), one command at a time through `test_slot.py -n 2`, base temp `.tmp/hp/bt/s`:
   - Set 1 `tests/fit tests/profile` (includes `test_fit_heldpairs.py` (102 tests at step 3 plus the 2 of step 6), `test_config_key_effect.py`, `test_noise_other_pins.py`, the configs-sweep files in both trees): **3465 passed, 2 skipped, 0 failed** (741 s).
   - Set 2 (configs sweep and importers outside those trees: `tests/cli`, `export/test_s9_settings`, `router/test_s6_settings`, `gpu_pass/test_gpu_smoke` + `test_real_models`, `ground_truth/test_gt_profile` + `test_noise_cli_audit`, `vlm/test_vlm_secret` + `test_vlm_settings` + `test_s7s_settings`, `flags/test_s5_settings`, `review/test_rvw_silver_judge` + `test_noise_cli_settings` + `test_rvw_settings`): **675 passed, 6 skipped, 0 failed** (70 s). The skips are in this set (hardware-dependent GPU/real-model tests are `not_run`; I did not itemise which test skipped).
   - `ruff check`: `All checks passed!`
   - `ruff format --check`: `1 file would be reformatted, 1213 files already formatted`; the file is `docs/dependencies-and-environments.md:72` (a Python code block inside a Markdown doc), not touched by this task (absent from `git status`); not fixed (out of scope; I did not run it on base, it is untouched by this change).
   - `python -m mypy`: `Success: no issues found in 578 source files`; `python -m mypy --platform linux`: same.
   - `test_evidence_hash_scopes`, `test_json_depth`: do not exist (per the brief).
8. Cleanup: `.tmp/hp/base_src`, `scratch`, logs and `run.sh` removed. `purge_tmp.py purge-children .tmp hp` **refused** `hp` ("protected tree ... `.tmp/hp/bt/s/popen-gw0/r11/project/.secrets`": a test fixture's dummy `.secrets` folder inside the base temp), so `.tmp/hp/bt` (about 0.27 GB, test fixtures only) remains for the PM (`base-temp` flow or `archive-remove`). Written by this continuation: about 0.3 GB of test temp.

## Configuration audit
None: no new key, no changed default, no typed threshold, no retained literal added. Held keys read (existing validated keys, read from the overlay view the reload checks, never `--profile`):

| Key | Config | Example profile | Override test | Refusal test |
|---|---|---|---|---|
| `filters.nsfw.nudenet_cuts.suggestive` / `.explicit` | existing `model.py:963`, rule `rules.py:1065-1068` | `fit_from_*` sentinel (not held) | `test_fit_heldpairs.py` NudeNet held-partner cases (both directions, equality accepted) | one step beyond refused (`not_run` naming both keys); unreadable held value; overlay that does not load |
| `dedup.possible_dup_band.{phash_hamming_max,sscd_cosine_min}` vs this run's `dedup.near_dup` | existing `model.py:892-899`, rule `rules.py:644-659` | sentinel | held-band cases on hamming and cosine; equality accepted | one step beyond refused; cascade of band/crop to `not_run` |
| `dedup.crop_copies.band.sscd_cosine_min` vs this run's `dedup.near_dup.sscd_cosine_min` | existing `model.py:878-886`, rule `rules.py:666-673` | sentinel | held-crop case | one step beyond refused |

Goal 3 (Step 0, from code): `crop_copies_band_bounds` cannot fire for a crop cut fitted this run (`dedup.py:488,523-526`); the real case is a new near vs a held crop, covered. Unheld results are byte-equal to base (pinned digests, step 3).

## Noticed, not done
- `docs/dependencies-and-environments.md:72` fails `ruff format --check` (Markdown code block); outside this change.
- `.tmp/hp/bt` not removable by `purge_tmp.py` (dummy `.secrets` fixture inside a base temp); PM to adopt or remove.
- `merge` can release a held key (`overlay.py:285-286`), so the held bound can be stricter than the merged profile needs (conservative, documented in the docs).

## Handoff
- **Current status:** T-HELDPAIRS built and verified on the final bytes: class sets green (3465 + 675 passed, 8 skipped, 0 failed), `ruff check` clean, mypy clean on both platforms; one `ruff format` finding outside scope. Uncommitted in worktree `.tmp/worktrees/heldpairs` (branch `heldpairs`, base `e32b843`).
- **What was already done:** `fit/held_pairs.py`, `soft.py`, `dedup.py`, `run.py` changes (`held` passed only when something is held, so unheld runs call `run_experiments` as before); `tests/fit/test_fit_heldpairs.py`; 11 of 11 mutants killed; S4/S5 docs and `docs/implementation-notes.md`; the step-6 `held` fix.
- **What the next agent must do:** the PM has a fresh reviewer check the diff (AGENTS.md section 13), then commits and merges; then removes the worktree, branch and `.tmp/hp/bt`.
- **What must not be repeated:** steps 1-6 and the two class-set runs; do not nudge or clamp cut values (rules followed exactly, per the approval); do not use a base temp path over 93 characters.

## Worker completion
Behaviour: NudeNet cuts and the dedup near vs a held band or crop are bounded by the held partner from the reload overlay; a refused cut becomes `not_run` naming both keys, and a refused near drops this run's band and crop. Commands: the two `test_slot.py -n 2` runs, ruff, mypy twice (step 7). `not_run`: GPU/real-model tests, network, provider calls, the full suite. Changed files: the nine in `git status` (`held_pairs.py` new). Open issues: the three under `Noticed, not done`. Git: nothing committed.
