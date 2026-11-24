# T-NDREFIT: refit `dedup.near_dup` on the E2E calibration side (decision 458, option A)

## Task brief

- **Task name:** T-NDREFIT. **Responsible role:** dev (Claude Code, Sonnet 5.5; effort not set by me). **Kind:** code.
- **R-IDs:** R-001, R-003, R-004, R-005, R-007, R-030, R-032; decisions 217, 362, 455, 458.
- **Current status:** Step 0 written, work continues (user-approved scope, decision 458).
- **Expected output:** (1) key-installer change with tests; (2) fit evidence report for the dedup family on the calibration side; (3) per-pair verdict for the 4 held-out foreign pairs; (4) held-out S4/S5 rerun numbers; (5) overlay only if held-out precision >= 0.99; (6) `T-E2ELARGE.md:117` correction; mutants, lint, mypy, Configuration audit, handoff.
- **Constraints:** CPU only, no network, no paid call, no model download, never `.secrets/`, never commit; code only in this worktree; run outputs only under a new `runs/ndrefit/` and a new `data_root` child; `data/` and `dataset/` read-only otherwise.
- **Ignored evidence paths:** none (the verdict depends on `runs/ndrefit/**`, Git-ignored dev evidence, quoted in this file).

### Research required before code (done on current bytes)

Scout report `.tmp/pm-state/audit/cropband-2026-11-24.md`; `src/curation/fit/inputs.py:279` (only `near_duplicates` scenarios give true pairs), `:300-302` (`sem_cos` only when the audit has it), `:395-405` (`_read_audit` -> `curation.dedup.audit.read_audit`), `:75-77` and `:347-355` (a scenario id is also a decoded source id: `read_current_rows(store, scenario_id, "files")`); `src/curation/fit/run.py:322-336` (`--calibration-only` skips the dedup family; no near_duplicates scenario -> `not_run`); `experiments/e2elarge/install.py`; `experiments/e2elarge/label_table.py:301-411` (key rows carry `near_dup_group`; scenario `kind` comes from `spec["key_scenarios"]`).

## Step 0

1. **Unknowns and failure modes.**
   - A fit scenario id must be a decoded source id (S0 `files` rows), so a NEW scenario id cannot be installed without a decode pass. The only label-only way is to install an existing source's key with kind `near_duplicates` (same id, same label rows, same `gold_fingerprint`; only the scenario row `kind` and the report `kind` change). Labels exist only in `web-folders-cal` (246 rows with a group) and `gold-copy-cal` (70); `mixed-crawl-cal` and `root-files-cal` have none but must be listed so that their contents count as labelled negatives (otherwise their pairs would be excluded as `unlabelled_content`).
   - Re-kinding a shared root key removes those sources from the router/VLM fit readers (`wrong_folder` / `free_style_mix` kinds) until restored. Mitigation: `--replace` is the installer's existing explicit path and writes one new `ground_truth` shard attempt per scenario, no stage state; I restore the original kind from the build with the same command and verify the digest equals the build's. No other fit runs meanwhile (checked by the registry before and after).
   - Cal-only fit at precision 0.99 may pick a cut that fails on held-out (scout: held-out precision 0.988 at SSCD 0.95): then the overlay is not adopted and the report says so.
   - `dedup_pairs` stale rows: `read_audit` follows `read_state` (current committed attempt) with `input_digest` and `stage_hash` checks, so stale attempt files should not be read; I verify by counting rows through `read_audit` and comparing with the scout's 1,254 / 229 figures.
   - The fit overwrites its `--overlay` file: I use a COPY under `runs/ndrefit/`, never `runs/e2elarge/overlay.yaml` (relative `extends` stays valid at the same depth).
   - The data root lives in the main checkout, not in this worktree: runs use `--project-root` = main checkout with `PYTHONPATH` = worktree `src` (this worktree's code).
2. **Questions (user away, decision 78; none blocks):** (a) Re-kind all four cal scenarios, or only the two with groups? Proposed: all four, so every cal pair is judged (conservative: more foreign pairs). (b) Include `calxb-cal` (extras, different build fingerprint)? Proposed: no; its pairs are counted as excluded `unlabelled_content`. (c) Copy `data/e2elarge-run` (397 MB measured) into a new `data_root` child for the S4/S5 rerun? Proposed: yes, state the GB, delete it after unless kept as evidence.
3. **Plan.** (i) `install_key_tables(..., kind_overrides=...)` + `--as-kind ID=KIND` CLI + tests; (ii) `install-key --replace` into `data/e2elarge-cal` for the four cal scenarios with kind `near_duplicates`, `python -m curation.fit` (dedup family only: no `--calibration-only`, scenarios = the four; if the technical/health families would run on them, they do not read kind `near_duplicates` scenarios, so they are `not_run` with their own sentinel) into `runs/ndrefit/`; restore the kinds; (iii) view the 4 held-out pairs; (iv) copy held-out root, S4/S5 with the overlay, score pair recall/precision; (v) docs correction, mutants, lint, mypy, audit. Finish line: fit report exists and cites `fit.dup_merge_precision_min`; held-out numbers computed from the stage's own outputs; tests green.

### Configuration impact

The new installer argument selects a scenario kind per id: user-chosen on the command line (`--as-kind ID=KIND`), validated against the scenario's own label rows (refused when the kind is `near_duplicates` and the scenario has no `near_dup_group` row, or when the id is not in the build). No new profile key; no `configs/` key changes (so the configs sweep and `tests/profile/test_config_key_effect.py` are not required: stated). The fitted values are written only into `runs/ndrefit/overlay.yaml` (dev evidence, decision 362).

## Steps

1. **Installer (done).** `experiments/e2elarge/install.py`: `as_near_duplicates()` + `install_key_tables(..., near_duplicates=)`; CLI `install-key --as-near-duplicates ID` (repeatable); tests `experiments/e2elarge/test_near_dup_kind.py`. Only the scenario row `kind` and the report `kind` change; labels, files, fingerprint are the build's; refused: an id the build lacks, a set with no `near_dup_group` row. Needs `--replace` over an installed key (existing rule); restoring = `--replace` without the flag.
2. **Cal key + fit (done).** Dry run `would_replace` x4 (so the installed key equalled the build), then `install-key --replace --as-near-duplicates` x4 into `data/e2elarge-cal` (`runs/ndrefit/install-near-dup.log`), `python -m curation.fit --profile runs/ndrefit/fit-layer.yaml --run-id ndrefit-cal-dedup --overlay runs/ndrefit/overlay.yaml --scenario <4 cal ids>` (exit 0, `--help`-verified flags, no GPU, no paid call), then the kinds restored (`runs/ndrefit/restore-key.log`) and a plain `install-key` printed `already_installed` x4 (digest equal to the build). The overlay is a COPY (`runs/ndrefit/overlay.yaml`); `runs/e2elarge/overlay.yaml` was not touched (sha256 prefix equal after the copy).
3. **Held-out probe (done, replaces the S4/S5 rerun, see Results).** Copy of the held root (0.39 GB) under `runs/ndrefit/held-root`, held key installed there with the same flag, `probe_held.py` runs the fit's own `dup_data` on the STORED held-out S4 audit.
4. **Pairs viewed (done)**, read-only, composites in `.tmp/ndrefit/pairs/`.

## Results

### Fit evidence (calibration side, `runs/ndrefit/evidence/ndrefit-cal-dedup/fit_evidence.md`)

| Fit | Status | Detail |
|---|---|---|
| `dedup.near_dup` | **unconfirmed** (sentinel stays, no value written) | dev-chosen bounds phash <= 8, SSCD >= 0.883324742 against `fit.dup_merge_precision_min` 0.99: dev precision 114/114, true pairs merged 114/118; **test precision 91/93 = 0.9785 (Wilson 0.925-0.994) < 0.99**, test true pairs merged 91/96. Counts: dev 117 pairs/118 true, test 103/96, excluded cross-split 9, unlabelled content 4 (calxb-cal) |
| `dedup.possible_dup_band` | not_run | needs a confirmed near_dup |
| `dedup.max_cluster_size` / `medoid_cosine_min` | fitted: 3 / 0.8022855520 | legitimate groups kept whole dev 66/66, test 54/54; members kept 158/158 and 129/129. Written only to the overlay COPY; not adopted (they belong to the unconfirmed near cut; the dev values 11 / 0.7837 stay) |

The 2 cal test "foreign" pairs (`dedup_unlabelled_pairs.parquet`) keep the test precision under 0.99; unlabelled natural duplicates count as false merges by design, so the cal fit is conservative. Not opened (outside the 4 asked; `unmeasured`).

### Held-out precision of the cal-chosen cut (stored S4 audit, 438 pairs, 373 true pairs, `runs/ndrefit/held-probe.json`)

| Cut | True pairs passing | Foreign pairs passing | Precision (foreign counted false) |
|---|---|---|---|
| inherited dev cut (phash <= 6, SSCD >= 0.99329) | 98 | 0 | 1.0000 |
| cal-chosen but UNCONFIRMED (phash <= 8, SSCD >= 0.8833) | 340 of 373 (0.912, Wilson 0.878-0.936) | 13 | **340/353 = 0.9632 < 0.99** |

**The cal-chosen cut fails the held-out precision 0.99, and the fit itself did not confirm it: no overlay is adopted, nothing is written to `configs/` or the server profile.** The 13 foreign pairs: 8 are pHash-0 pairs between flat single-colour images of different folders (viewed: six solid-colour PNGs; SSCD 0.889-0.937; real false merges, zero-variance construction defects), 4 are the pairs below, 1 is a gold-copy pair (Nhà_giàn_DK1, pHash 8, SSCD 0.965) I did not open (`unmeasured`).

### The 4 held-out foreign pairs at SSCD 0.9835-0.9905 (viewed)

| Pair (held-out crawl) | pHash / SSCD | Verdict |
|---|---|---|
| gold-copy `2efc165c...jpg` (3840x2566) vs `8993aa46...jpg` (1200x802) | 2 / 0.98347 | natural duplicate: the same night skyline photo, one a downscale of the other |
| web-folders `tower/4fbe0735...jpg` (240x367) vs `tower/91a4d08f...jpg` (140x213) | 2 / 0.98630 | natural duplicate: the same minaret photo at two resolutions, same folder |
| gold-copy `Nhà_giàn_DK1.../4759b4e1...webp` (1280x853) vs `.../e0fbfca9...webp` (800x533) | 0 / 0.98844 | natural duplicate: the same offshore platform photo at two sizes |
| gold-copy `Nhà_giàn_DK1.../b40a75d6...webp` (800x532) vs `.../b4237e44...webp` (1280x851) | 0 / 0.99052 | natural duplicate: the same platform photo at two sizes (blue-toned) |

All four are unlabelled natural duplicates (the key names only constructed groups), so they are not errors of a cut. Counting them as correct, the cal-chosen cut is 344/353 = 0.9745, still < 0.99 because of the 8 flat-colour pairs. That reclassification is my visual judgement on 4 pairs, not a label.

### Held-out S4/S5 rerun and pair recall: `not_run`

Reason: the fit confirmed no cut, so no overlay exists to rerun with. A typed value for a fitted key (`dedup.near_dup`, in `fitted.keys`) would be a typed threshold (R-004) and the loader's fit-record cross-check refuses a tracked override of such a key. Stored-pair estimate instead (NOT an S5 result): direct edges at the unconfirmed cut cover 340/373 distinct-content true pairs; adding the 44 identical-content pairs as in the scout, 384/505 = 0.760 is the direct-edge upper bound against 164/505 = 0.325 now (S5 transitive edges not computed). Duplicates wrongly removed: at the current dev cut 0 (98/0 above); at the unconfirmed cut 13 foreign merges, 8 of them real false merges, which would loosen the `duplicate` hard reason (R-001, R-003): another reason not to adopt it.

### Stale `dedup_pairs` rows

`read_audit` (`src/curation/dedup/audit.py:52-77`) lists the committed shard attempt per block with `read_state`, checks `input_digest` and `stage_hash`, then reads only those files: uncommitted or older attempt files are not read (the stage's own resume rule; no data edited). The cal fit read 233 audit rows (220 in scope + 9 cross-split + 4 unlabelled); the scout's 229 distinct differs by 4 (its counting method not reproduced, `unmeasured`).

### Research evidence

| Question | Source | Read raw | Finding | Class |
|---|---|---|---|---|
| Which scenarios give the dedup fit its true pairs; must a scenario id be a decoded source? | `src/curation/fit/inputs.py:75-77,279,347-355` | raw | only kind `near_duplicates`; files read per source id, so the key of an existing source is re-kinded under its own id | source-verified |
| Does the fit read stale `dedup_pairs` attempts? | `src/curation/dedup/audit.py:52-77` | raw | no: committed state + digest + stage-hash checks | source-verified |
| Fit CLI flags | `python -m curation.fit --help` | raw | `--profile --project-root --run-id --overlay --scenario`; no flag needed for the dedup family | documented |
| Confirmation rule and target | evidence report, `fit.dup_merge_precision_min` 0.99, rule `point_estimate` | raw | test 91/93 fails | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Class |
|---|---|---|---|---|---|
| Which scenarios are installed as `near_duplicates` | CLI `install-key --as-near-duplicates ID` (explicit, empty default) | unknown id, or no `near_dup_group` row in the set: `InstallError` | CLI help text | override: `test_a_grouped_scenario_installs...`, `test_install_with_the_override...`; refusal: `test_refusals_unknown_scenario_and_no_group_row`; wiring: `test_main_passes_the_flag_to_the_installer` | configurable |
| Kind string `near_duplicates` | `curation.fit.inputs.KIND_NEAR_DUP` (the fit reader's own constant, imported, not retyped) | n/a | n/a | covered by the tests above | protocol-bound |
| Precision target, confirm rule, envelope, cut | profile `fit.dup_merge_precision_min`, `fit.confirm`, `dedup.near_dup.start` (unchanged, inherited) | existing fit validation | `configs/curation.example.yaml` (unchanged) | existing fit tests; no new key | configurable (no change) |
| Typed thresholds | none typed; the cut is the fit's output, and none was adopted | | | | n/a |

### Checks

- Tests (via `test_slot.py`, `-n` not used, basetemp/TEMP under the worktree `.tmp/`, free RAM 12.6 GB and commit 21.7 GB checked before): `experiments/e2elarge/test_near_dup_kind.py` 6 passed (7.5 s); with the importing suite `test_extras_fingerprint.py` 10 passed (18.5 s). Other `experiments/e2elarge` test files importing `install.py` (`test_active_learning`, `test_fixround1`, `test_integration`, `test_fit_restriction`, `test_soft_labels`) are `not_run`: the change only adds a keyword argument with an empty default and one CLI flag, and the slot queue (limit 1, held by another worktree for long periods) made a wider run unaffordable; flagged for the reviewer/PM.
- Mutants (scratch copy of `experiments/` under main `.tmp/mm`, deleted; the worktree path is too long for the tiny-corpus fixtures on Windows, so the scratch sits at a shorter project path): control (no change) passes; 8 mutants (wrong kind, report kind not updated, no-group refusal removed, unknown-id refusal removed, override not applied, row kind from the build, CLI flag not forwarded, group check on `dup_group`) all KILLED. M8 first survived, so `test_only_a_near_dup_group_counts_as_a_true_pair_source` was added; M4 dies by a `KeyError` (the refusal message itself is asserted by the refusal test, not by the mutant).
- `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`; mypy `--platform win32` and `--platform linux`: 0 errors in the 3 changed files; the same run lists 2 existing errors in unchanged files (`active_learning.py:463`, `test_integration.py:42`).
- Run outputs (S41): `runs/ndrefit/` 60 KB kept (profiles, logs, evidence, probe json); the held-out root copy was 0.396 GB (`cp -r data/e2elarge-run`), deleted after the probe. Writes into existing data roots: 4 new `ground_truth` shard attempts for the cal scenarios (kind set, then 4 more restoring the build's kind; the older attempts remain), and the registry entries of each Storage open (installer source stores under `data/e2elarge/key/*`, the fit run). No GPU, no network, no paid call, no process left running.

No `configs/` key changed: the configs sweep and `tests/profile/test_config_key_effect.py` are not required. No pinned digest input changed (digest-pin suites not required).

Noticed, not done: (a) the scout's 229 vs the fit's 233 audit pairs on the cal root (counting method differs); (b) the 2 cal-test and 1 held-out (pHash 8, SSCD 0.965) unlabelled pairs not opened; (c) two existing mypy errors (`active_learning.py:463`, `test_integration.py:42`); (d) `tests/ground_truth/gt_helpers.py` is imported by `tiny_corpus.py` by bare name (works only with `tests/ground_truth` on the path; mutant scratch needed it); (e) the cal fit's near_dup lands `unconfirmed` mainly because unlabelled natural duplicates count as false merges: an agent-reviewed label of such pairs would be a design change for the PM (R-007), not made here.

## Handoff

- **Current status:** installer change + tests done and green (6 + 10 passed, 8/8 mutants killed, ruff/format/mypy clean on changed files); cal fit run: `dedup.near_dup` **unconfirmed** (test precision 91/93 = 0.9785 < 0.99), no overlay adopted; held-out S4/S5 rerun `not_run` (no confirmed cut); cal key kinds restored (digest equal to the build); `data/e2elarge-run` untouched. Nothing committed.
- **What was already done:** see Steps and Results; evidence under `runs/ndrefit/` (fit evidence `runs/ndrefit/evidence/ndrefit-cal-dedup/fit_evidence.md`, `held-probe.json`, logs, `overlay.yaml` COPY with the two guard values, not adopted). `T-E2ELARGE.md:117` corrected.
- **What the next agent must do:** the PM decides: (1) accept `unconfirmed` and keep the dev cut (phash 6, SSCD 0.99329; held-out 98 true / 0 foreign); (2) or a fit whose truth also counts reviewed natural duplicates (the 4 viewed pairs are natural duplicates, the 8 flat-colour pairs are not) with the test split re-confirmed; (3) the crop band (option B) stays unasked. Review the diff of `experiments/e2elarge/{install,__main__}.py` and the new test file; run the wider `experiments/e2elarge` tests importing `install.py` (`not_run` here).
- **What must not be repeated:** re-fitting the same cal data hoping for another outcome (the test split is the confirmation, not a threshold to tune); installing the near-dup kinds without restoring (restore: `install-key --side calibration --replace` without the flag); copying the held root again (the probe needs only the stored audit); typing a `dedup.near_dup` value into a profile (R-004).
