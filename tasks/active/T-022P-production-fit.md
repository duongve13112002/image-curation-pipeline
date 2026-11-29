# T-022P Production-origin fit — Step 0 design

## Review 6 (Claude, delta `52c0acdf..ab8421e1`)

PASS, no P0-P2. The review-5 probe passes in all three cases: a label on the non-representative copy is skipped and counted `keyword_duplicate_excluded`, never a negative. The gold path is unchanged: every new line is under `if production:`, and no gold counter key was added. The direct-loader concept-label limit is not reachable: the only production caller of `load_cal_inputs` is `run_fit` (`src/curation/fit/run.py:458-481`), which calls `check_production_label_sources` first; `__main__.py:137` also calls it; `external_run.py:51` and `vlm_confirm.py:663` pass neither `production` nor labels. P3 (no fix): a skipped non-representative label bypasses the split and keyword-in-gold checks of `keyword_verdicts` (`cal_inputs.py:602-619`); the row is unused. Not run by the reviewer: pytest (slot held by the PM full suite); probes ran as direct scripts. Merge state: fix round 4 is beyond the three counted rounds (PM decision pending user review); not merged until the user agrees.

## Review 5 (Claude, delta)

PASS with findings: P2 keyword labels or exclusions on nonrepresentative duplicate copies can fail production calibration; P3 VLM counters include skipped duplicates or retain zero keys, and a sole null-outcome row is miscounted as a duplicate. Gold behavior and per-fit representative selection were confirmed. Concept-label input was not probed.

## Fix round 4

### Step 0

- **Unknowns:** Exact keyword/exclusion identities and refusal ordering; concept and other label inputs; which evidence hashes cover counters; VLM discarded-call counter semantics.
- **Questions:** None blocking; the PM-approved extra round is reversible and the branch cannot be merged without the user's agreement.
- **Plan:** (1) In progress: audit label joins and add red tests. (2) Filter production-only nonrepresentatives and correct counters. (3) Run scoped tests, mutants, static checks, hash audit and handoff.
- **Finish line:** Review reproductions pass without altering gold counters; evidence, review limitations and branch status are recorded (R-004, R-007, R-001, R-005).
- **Configuration impact:** No settings, profiles, model/provider, paths, resources, concurrency, timeouts or lifecycle changes; existing occurrence identities, label provenance and counter names are protocol inputs/outputs.
- **Classification:** P2 is a must-fix because it blocks the fit; P3 counters are explicitly assigned by the user. The extra round is PM decision pending user review, and the branch must not be merged until the user agrees.
- **Research:** Review and `test_probe2.py` are direct source-verified repros; `keyword_verdicts` validates the occurrence, content and keyword before assigning values. `concept_labels` validates against full-build `truth_of` before filtering and the top-level production gate refuses concept/keyword external labels; the direct loader accepts them. User verdict and VLM exclusion files are refused in production. `run.py` hashes pairs/rows and selected label provenance, not `calibration` counters; `evidence.py` embeds `info` in `fit_result.json` and hashes rendered markdown, so record/pin scope requires explicit validation.

**Progress 1:** Red on `52c0acdf`, `.tmp/pfitg3/run4.log`: keyword duplicate/exclusion cases fail at `test_fit_keyword_labels.py:648`; sole null counter fails at `:662`; VLM counter case fails at `:688` (5 failed, 1 passed). Next: apply production-only filtering with identity validation retained.

**Progress 2:** Production keyword labels and exclusions now skip verified nonrepresentative occurrences; VLM calls are counted after representative filtering; null outcomes use `unknown_or_partial`. Focused limiter run: 6 passed. Ruff `All checks passed!`; format `2 files already formatted`; mypy `Success: no issues found in 2 source files`. The green batch and mutants are running. Hash audit: calibration counters are not in the router/VLM input digests (`run.py:256-286`), and `report_sha256` hashes markdown, not JSON; however `FitResult.data` can embed `info` in the hashed shard output record (`run.py:183-191`, `result.py:103-120`), so digest-pin suites are required. The driver includes the S4 pin; remaining fit/ground-truth pin suites must also run.

**Progress 3:** Initial broad batch `575 passed`, two mutants killed. Self-review found that a keyword row without any elected representative was also being called a duplicate; it now falls through to the existing `keyword_without_gold_truth` exclusion counter, with a regression assertion. The same background script was invoked again because the runtime bytes changed; its final run adds the remaining digest-pin suites and repeats the two mutants. This second invocation is a deviation from the brief's one-invocation request. Ruff `All checks passed!`; format `2 files already formatted`; mypy `Success: no issues found in 2 source files`.

### Configuration audit — round 4

| Behavior | Configuration / validation / example | Override and refusal or exclusion evidence | Literal class |
|---|---|---|---|
| Keyword labels and exclusions | Existing occurrence/content identities and gold keyword truth; no profile key | `test_production_keyword_duplicate_occurrences_are_skipped` covers representative, duplicate, both and exclusion; stale identity remains subject to existing validation; keyword mutant killed | protocol-bound |
| Sole unlabelled occurrence | Existing manifest outcome and decoded content | `test_production_sole_null_outcome_is_not_a_duplicate` checks `unknown_or_partial` and `keyword_without_gold_truth`, with no duplicate count | protocol-bound |
| VLM counters | Existing call/occurrence identity and per-run counts | `test_production_vlm_counts_exclude_nonrepresentative_calls` checks no-raw, unknown, missing-concept and zero-key behavior; VLM mutant killed | protocol-bound |
| Gold path | Existing gold labels and calls | Filtering is guarded by `production`; gold tests in final batch and round-3 gold ordering regression passed | protocol-bound |
| Other label inputs | Production restrictions in `run.py:129-143,474-480` | Top-level production fit refuses external concept labels, keyword labels, silver and benchmarks; direct-loader concept limitation remains below | protocol-bound; direct-call limitation |

No profile, schema, model, provider, path, threshold, endpoint, resource, concurrency, timeout or lifecycle setting changed. New literals are existing protocol fields/counter names; fixtures are test-only. Configs sweep and profile-importer sweep were not triggered (no contract, schema, example or profile changed). Router/VLM input digests do not include these `info.calibration` counters (`run.py:256-286`), but `FitResult.data` can embed them in the checksummed shard output (`run.py:183-191`, `result.py:103-120`, `storage/base.py:38`); digest-pin suites were run. `report_sha256` covers markdown bytes, not the JSON record (`evidence.py:407`).

### Completion report and handoff — round 4

- **Work completed:** `cal_inputs.py` skips/counts verified nonrepresentative keyword labels and exclusions before joining, filters production VLM calls before counting, and uses existing unknown counters for content with no elected representative. The new tests reproduce both findings; gold branches remain unchanged.
- **Results (unit/synthetic):** `.tmp/pfitg3/run4.py` invoked `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest -p no:cacheprovider <tests> -q -rf --basetemp=.tmp/b`. Final-byte batch including all direct importers, named suites and digest pins: **630 passed in 106.25s**; two scratch-source mutants killed. Red on 52c0acdf: keyword duplicate/exclusion `test_fit_keyword_labels.py:648` (three cases), null counter `:662`, VLM counter `:688`; 5 failed, 1 passed. Full test list, origins and logs: `.tmp/pfitg3/run4.log`; mutant definitions `.tmp/pfitg3/mutations4.json`.
- **Static checks and cleanup:** Ruff `All checks passed!`; `ruff format --check` `2 files already formatted`; mypy `Success: no issues found in 2 source files`; `git diff --check` exit 0. Dev overlay SHA-256 `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`. Both owned drivers and awaited children exited; mutant copies and marker files removed; cited scripts/logs and prior test/mypy caches remain.
- **Label class audit:** Direct-loader `concept_labels` validation calls `truth_of` on the full build before checking each occurrence (`ground_truth/concept_pairs.py:153-179`); different-folder duplicate truth can be dropped and yield an identity refusal, the same class of direct-loader limitation. This is source-verified, not experimentally probed. The public production fit refuses concept and keyword external labels before the loader (`run.py:129-143,474-480`); production user-verdict and VLM-exclusion files are also refused. `router_pairs` only applies agent concept verdicts to candidate negatives, which production does not create. **Noticed, not done:** decide whether the unsupported direct-loader concept-label case should be guarded or made representative-aware; do not treat it as tested.
- **Risks / not_run:** Extra fix round is **PM decision pending user review**: no merge until the user agrees. Independent review, GPU, paid calls, user data, network and `apply --execute` `not_run`; no commit or push. The same background script was invoked twice because the no-representative counter edge was corrected after the first green; final-byte results and both mutants are from the second invocation. Prior implementation-note wording remains outside this task's scope.
- **Current status:** REVIEWING; direct-loader concept-label limitation pending PM review, branch not mergeable until user agreement.
- **What was already done:** Red tests, final-byte suite and digest pins, two killed mutants, static checks, overlay digest and class audit above.
- **What the next agent must do:** Review the delta, assess the direct-loader concept-label limitation and seek the user's agreement to the extra round before any merge.
- **What must not be repeated:** Do not turn excluded copies into negatives, drop stale-identity refusals, count a sole unlabelled item as a duplicate, or treat the first green as final-byte evidence.

## Review 4 (Claude, delta)

PASS with findings: P2 gold duplicate counting regressed; P3 calibration resolves conflicting duplicate truth before selection; P3 representative selection ignores each fit's eligibility. All three are explicitly assigned for this round; the P2 is a must-fix and the P3 fixes are user-directed.

## Fix round 3

### Turn 3 Step 0

- **Unknowns:** Verify first-run validation precedes opening the second; determine whether preliminary truth counts differ for gold; preserve production collection.
- **Questions:** None blocking; scope and gold compatibility are explicit.
- **Plan:** (1) In progress: red-first regression and source comparison. (2) Restore gold run-by-run processing. (3) Run tests, two mutants, static checks and audit.
- **Finish line:** First invalid call fails before the unreadable second run; checks, digest and audit recorded (R-004, R-007).
- **Configuration impact:** No profile, model, provider, path, resource, concurrency, inference, timeout or lifecycle settings change. Run lists, call identities and labels are existing protocol inputs; literals are protocol-bound or test-only.
- **Classification and research:** The failure-order defect blocks this brief and must be fixed. The `a9fe01b8` diff verifies the original per-run flow and that preliminary label filtering/count changes are guarded by `production`; no external API is added.

**Turn 3 progress 1:** Red `test_gold_vlm_rejects_first_run_before_reading_unreadable_second` at `test_fit_keyword_labels.py:847`: `KeyError: 'b'` from reading the second run before the invalid first call. `a9fe01b8` comparison shows preliminary truth filtering and count changes are production-only; the gold `truth_of` call receives the same labels and files. Next: restore lazy gold reading.

**Turn 3 progress 2:** `read_runs` now yields each run for gold and is materialized only for production. Ruff `All checks passed!`; format `2 files already formatted`; mypy `Success: no issues found in 2 source files`. The background driver is running the importer batch and two mutants; the dev overlay SHA-256 matches the brief.

### Turn 3 configuration audit and handoff

| Behavior | Configuration / validation / example | Override and refusal or exclusion test | Literal class |
|---|---|---|---|
| Gold VLM run order | Existing `fit.vlm_runs` settings and request identity; existing profiles | `test_gold_vlm_rejects_first_run_before_reading_unreadable_second` rejects the invalid first call before reading the second; eager-gold mutant killed | protocol-bound |
| Production VLM collection | Existing run list and manifest occurrence labels | `test_production_pairs_select_usable_occurrence[vlm]`; lazy-production mutant killed | protocol-bound |
| Preliminary truth counts | Existing label and file tables | Source comparison with `a9fe01b8`: selection/count changes apply only to production; gold uses the same `truth_of` inputs | protocol-bound |
| Other round-3 behaviors | Existing technical/health/router protocol inputs | Turn 2 audit rows and final-byte evidence above; no changes in this turn | protocol-bound |

No model, provider, profile, path, threshold, endpoint, resource, concurrency, timeout or lifecycle settings changed; no new operational default or runtime literal. Configs sweep and profile importers are not triggered (no contract, schema, example or profile changed); digest-pin suites are not triggered (no hashed input changed). This audit supersedes the turn-2 open failure-order row.

- **Work completed:** `cal_inputs.py` reads gold VLM runs lazily in their original order and materializes production runs for selection; the regression test demonstrates the first-run refusal. Preliminary truth-count differences are production-only.
- **Results (unit/synthetic):** `.tmp/pfitg3/run3.py` used `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest -p no:cacheprovider <tests> -q -rf --basetemp=.tmp/b`. The new test, all `tests/fit` importers, the two named fit suites and five outside importers: **500 passed in 72.02s**; eager-gold and lazy-production mutants killed. Red: `test_fit_keyword_labels.py:847`, `KeyError: 'b'`. Exact test list, scratch import origins and output: `.tmp/pfitg3/run3.log`.
- **Static checks:** Ruff `All checks passed!`; `ruff format --check` `2 files already formatted`; mypy `Success: no issues found in 2 source files`; `git diff --check` exit 0. Dev overlay SHA-256 `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`.
- **Cleanup / limits:** Driver PID 109508 and its awaited child exited; scratch mutant copies and markers removed. Cited driver/log and prior test/mypy caches remain. No paid calls, GPU, user data, network, apply execution, commit or push; independent review `not_run` and is next. **Noticed, not done:** `docs/implementation-notes.md` still says non-production failure ordering is under review; the brief excludes that file from this turn's scope.
- **Current status:** REVIEWING; ready for independent review.
- **What was already done:** Gold failure order restored and red/green/mutant evidence recorded; production collection preserved; gold truth counts unchanged.
- **What the next agent must do:** Review the final delta and resolve the now-stale implementation-note wording within an authorized scope.
- **What must not be repeated:** Do not eagerly read gold runs, make production collection lazy, or rerun checks on unchanged bytes.

### Turn 2 Step 0

- **Unknowns:** Router and VLM have distinct scored/call populations; representative selection must not merge their eligible sets or turn excluded labels into negatives. Health requires an own-folder score. Preserve gold behavior and request validation.
- **Questions:** None blocking; the brief specifies deterministic per-fit selection and the implementation is authorized.
- **Plan:** (1) In progress: add one red reproduction per path. (2) Select usable occurrences using each fit's actual inputs. (3) Format, run delta suites and three scratch mutants, then audit and hand off.
- **Finish line:** Each path retains its usable duplicate, scoped checks pass, and the unchanged overlay digest and audit are recorded. R-004, R-007, R-001, R-005.
- **Configuration impact:** No configuration, profile, model, provider, resource, path, timeout or lifecycle changes. Existing scenario labels, decoded identities, S3 scores and S7 calls are protocol inputs; literals are protocol-bound or test-only.
- **Classification:** These selection defects block the user's explicit done check and are must-fix for this task. Research: `inputs.py` folder items and representatives, `pairs.py` router/VLM pairs, and `cal_inputs.py` loader, source-verified in this worktree; no external API added.

**Turn 2 progress 1:** All three behavioral reds in `.tmp/pfitg3/run2.log`: health `test_fit_inputs.py:383`; router and VLM `test_fit_keyword_labels.py:560`; 3 failed. Next: elect independently from rows the corresponding builder actually accepts.

**Turn 2 progress 2:** Implemented health score-based election and independent router/VLM elections using their pair builders and stored inputs. The focused run passed the three new cases; an older fixture needed its expected occurrence's own score and was corrected. The required broad delta/importer batch and mutants are running in one driver; formatting, Ruff and mypy passed on four files. Remaining review: preserve gold loader ordering, audit selection counts, and check the completed run before handoff.

**Turn 2 research:** `router/run.py:920-958` verifies an own pair requires its ordinal in the score row; `pairs.py:326-334` rebuilds a concept map per call, so invoking it for every candidate scales as occurrences times concepts. This is a source-verified performance concern for arbitrary-size input (R-037); replace the candidate probe with indexed own-score and keyword eligibility while preserving `production_concept_label` semantics, then verify the delta.

**Turn 2 progress 3:** Initial green: 1586 passed, 1 skipped; all three mutants killed, in `.tmp/pfitg3/run2.log`. Subsequent self-review found the per-candidate concept-map rebuild and gold loader read ordering; replaced the former with indexed own-score/keyword checks, preserved the latter, and corrected VLM duplicate counts. A second invocation of the same background driver is necessary because those bytes changed; it appends the final batch and three fresh mutants to the same log. Ruff `All checks passed!`; format `4 files already formatted`; mypy `Success: no issues found in 4 source files`.

**Turn 2 open check:** The VLM loader currently collects all listed runs before constructing rows, including gold runs; the prior gold loader validated and constructed each run in sequence. The successful output is expected to agree, but failure ordering has not been pinned. Do not claim unchanged gold failure behavior until this is resolved or reviewed.

### Turn 2 configuration audit

| Behavior | Configuration / validation / example | Override and exclusion or refusal evidence | Literal class |
|---|---|---|---|
| Gold duplicate counting | Existing label/file protocol; no profile key | `test_gold_images_preserves_duplicate_occurrences`; missing files and invalid split in `test_fit_inputs.py` | protocol-bound |
| Technical selection | Existing gold-exact user keep labels and decoded content | `test_technical_representative_selects_eligible_keep`; partial, non-user and null excluded | protocol-bound |
| Health selection | Existing decoded content and S3 own-folder rank | `test_production_health_selects_occurrence_with_own_score`; lower unscored occurrence excluded; mutant killed | protocol-bound |
| Router selection | Existing S3 own scores, keywords, and manifest labels | `test_production_pairs_select_usable_occurrence[router]`; unsupported own pair excluded; mutant killed | protocol-bound |
| VLM selection | Existing S7 calls, prompt identity and manifest labels | `test_production_pairs_select_usable_occurrence[vlm]`; unsupported occurrence excluded; mutant killed | protocol-bound |
| Non-production VLM failure order | Existing run list and request validation | **Open defect:** a later run is now read before an earlier run's invalid call is checked; behavior test `not_run` | defect |

No model, provider, path, profile, threshold, endpoint, resource, worker or lifecycle configuration changed. Runtime literals are existing protocol values; fixture literals are test-only. Configs sweep and profile importers were not triggered (no contract, schema, example or profile change). The audit remains incomplete because the non-production VLM failure-order change conflicts with the requested gold compatibility.

### Turn 2 completion report and handoff

- **Work completed:** `inputs.py` chooses health representatives with own-folder scores; `cal_inputs.py` elects router and VLM representatives separately from usable occurrence inputs. Indexed router checks avoid re-creating a concept map per candidate; production VLM duplicate counts follow retained rows. Tests cover each review path; `docs/implementation-notes.md` records the rule and compatibility issue.
- **Results (unit/synthetic):** The driver `.tmp/pfitg3/run2.py` ran `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest -p no:cacheprovider <tests> -q -rf --basetemp=.tmp/b`. On final bytes, `tests/fit` plus the five specified outside importers gave `1586 passed, 1 skipped in 386.64s`; three scratch-file mutants were killed. Full output, commands and import origins: `.tmp/pfitg3/run2.log`; mutant definitions: `.tmp/pfitg3/mutations.json`. The same background driver was invoked twice because self-review changed source after the first green; the second run is the final-byte evidence. Focused pre-green test had 4 passed, 1 failed due to a fixture missing its expected own score; the fixture was corrected before the green run.
- **Static checks:** Ruff `All checks passed!`; `ruff format --check` `4 files already formatted`; mypy `Success: no issues found in 4 source files`; `git diff --check` exit 0. Dev overlay SHA-256 `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`.
- **Remaining and risks:** Non-production VLM failure ordering differs in source: the loader now reads every run before processing any calls, whereas the earlier loader processed each run before reading the next. A reproducing test and fix are `not_run` because the brief's step budget was exhausted. The shared preliminary `calibration.truth` counts are computed before the per-fit elections and can identify a different selected occurrence across scenarios; audit that evidence separately. No paid call, GPU, user data, network, apply execution, commit, push or final review was performed. Scratch mutant file copies and marker files were removed; cited driver/log/definitions and test/mypy caches remain. Both owned drivers exited after waiting for their children.
- **Current status:** IMPLEMENTING; not ready for acceptance because gold VLM failure ordering remains unresolved.
- **What was already done:** Three behavioral red tests, final synthetic suite, three killed mutants, static checks and overlay digest above; source changes remain uncommitted.
- **What the next agent must do:** Pin and restore non-production VLM run-by-run validation order, assess per-fit truth-count evidence, rerun the affected tests and audit, then request the required review.
- **What must not be repeated:** Do not present the initial green as final-byte evidence, treat nonrepresentatives as negatives, or assert a gold failure-path equivalence that has not been verified.

### Step 0

- **Unknowns:** Eligibility differs between technical, folder health and calibration; selection must preserve missing-file refusals and split checks. Existing round-2 tests may encode the gold regression.
- **Questions:** None blocking; decisions 619, 625 and 628 authorize this scope.
- **Plan:** (1) In progress: add red regressions and identify eligible rows. (2) Select deterministic representatives per fit and filter before truth. (3) Run requested checks, audit and handoff.
- **Finish line:** Three regressions pass, gold behavior restored, checks and limitations recorded.

### Configuration impact

No model, provider, path, device, resource, concurrency, inference, timeout, lifecycle, profile or schema setting changes. Manifest labels, decoded content IDs, split and fit counts are existing protocol inputs. Audit selection, exclusions and all retained literals; no external API is introduced.

### Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Label eligibility and truth | `inputs.py`, `pairs.py`, `ground_truth/hooks.py`, `cal_inputs.py` at 7c7b6cf9 | Technical accepts user gold-exact keep; calibration accepts user gold with its certainty set; truth conflicts by content. | source-verified |
| Label preservation | `contracts/production-provenance.md` | Occurrence labels remain verbatim. | documented |
| Findings | `.tmp/pm-state/pfitrv4-review.md` | Three duplicate-selection defects. | source-verified |

**Progress 1:** Red on 7c7b6cf9 in `.tmp/pfitg3/run.log`: gold count `test_fit_inputs.py:36` (1 vs 2); technical eligibility `:46` (missing new eligibility API); calibration `test_fit_keyword_labels.py:526` (0 vs 1, both cases). Next: implement selection and rerun. The technical red identifies the missing selector interface rather than a behavioral assertion.

**Progress 2:** Gold deduplication now applies only to production; technical selection uses eligible gold-exact user keeps; calibration excludes null outcomes and filters before `truth_of`. A broad synthetic batch is running. Ruff check passed; initial format check requested formatting in three files; mypy passed on four files. Investigating score/concept eligibility before claiming complete selection.

**Progress 3:** Direct importer scan found exactly the five outside modules in the brief; all are included. At the first scheduled log read the green batch was at 86%, without reported failures. Remaining defect: health election can select a root or unscored occurrence; calibration election does not yet consider whether the own-concept keywords support a label. Thus per-fit eligibility is incomplete. The technical red was an interface failure rather than a behavioral red; this remains a test evidence limitation.

### Configuration audit — round 3 (incomplete)

| Behavior | Configuration / validation / example | Override and refusal or exclusion evidence | Literal class |
|---|---|---|---|
| Gold duplicate counting | No config; existing label and file protocol | `test_gold_images_preserves_duplicate_occurrences` passed; invalid split and missing file covered in `test_fit_inputs.py` | protocol-bound |
| Technical representative | No config; existing user gold-exact keep labels and decoded content | `test_technical_representative_selects_eligible_keep` passed for partial, non-user and null; red was missing selector API, not a behavioral assertion | protocol-bound |
| Calibration truth selection | No config; existing manifest outcome and gold certainty | `test_production_calibration_selects_before_truth` passed for keep and null duplicate; own-concept eligibility remains incomplete | protocol-bound |
| Folder-health selection | No config; existing decoded rows and S3 folder scores | Existing representative test passed; root and missing-score eligibility remain incomplete | protocol-bound; open defect |

No model, provider, profile, threshold, endpoint, path, resource, worker or lifecycle values changed. No contract, schema, example or profile changed, so the configs sweep and profile-importer sweep were not triggered. All changed runtime literals are existing protocol values; test values are test-only. Audit fails until the two open eligibility cases and their tests are addressed.

### Completion report — round 3 (partial)

- **Work completed:** Gold-only duplicate counting restored; technical candidates filter by label eligibility; calibration selects occurrence rows before content truth. `docs/implementation-notes.md` records the incomplete eligibility limit.
- **Evidence (unit/synthetic):** `.tmp/pfitg3/run.py` invoked `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest -p no:cacheprovider <tests> -q -rf --basetemp=.tmp/b`; the exact test list and red/green output are in `.tmp/pfitg3/run.log`: 2397 passed, 4 skipped in 700.98s. Red lines and limitation are in progress 1. The dev overlay SHA-256 is `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`.
- **Static checks:** Ruff `All checks passed!`; `ruff format --check` reported `3 files would be reformatted, 1 file already formatted`; mypy `Success: no issues found in 4 source files`. Formatting remains outstanding.
- **Problems and remaining work:** Per-fit selection remains incomplete as stated in progress 3. Mutants `not_run` (step budget exhausted; scratch driver prepared but not run); no GPU, paid calls, user data, network, apply execution, commit or push. The runner exited 0 and its awaited child completed. Review is `not_run`; this partial round is not ready for acceptance.
- **Limits:** Unsigned evidence and previously recorded production limits remain. **Noticed, not done:** Full score- and own-concept-aware representative selection and its red-first tests.

### Handoff — round 3

- **Current status:** IMPLEMENTING; incomplete and not ready for review.
- **What was already done:** Red and green evidence, partial code, audit and unchanged overlay hash are recorded above; the broad green applies to the present runtime/test bytes.
- **What the next agent must do:** Finish eligible selection for folder health and calibration, add behavioral red-first coverage including the original technical selector, format, rerun affected tests and the required three mutants, then complete the audit and review.
- **What must not be repeated:** Do not claim the technical interface failure as a behavioral red, turn excluded duplicates into negatives, or treat the current broad green as covering future code changes.

## Worker completion

- [x] **Changes:** Production keyword duplicate filtering and calibration counters corrected; non-production flow retained.
- [x] **Checks:** Final batch 630 passed; two mutants killed; Ruff, format and mypy passed; red lines and overlay digest above.
- [x] **Cleanup:** Drivers and awaited children exited; mutant copies and markers removed. Cited scripts, logs and prior test/mypy caches remain.
- [x] **Remaining:** Review the direct-loader concept-label limitation and final delta; user agreement required before merge. No commit was made.

## Review 3 (Claude, delta)

PASS, static review; probes `not_run` because the slot was busy. P3: technical fit counts duplicate kept occurrences twice, contrary to user decision 628. P3: `production_concept_label` treats `keep` as own-concept positive even when only other tags were labelled, contrary to decision 625. P3 accepted limit: the loader checks flat provenance digests, not the triples; this is within the unsigned-record limit of decision 621.

## Fix round 2

### Step 0

- **Unknowns:** Representative selection across duplicate occurrences and scenarios; every label input's use of content identity; calibration-path fixtures and dev digest stability.
- **Questions:** None blocking; decision 628 requires retaining occurrence labels but fitting only the content representative, and decision 625 requires explicit own-keyword evidence.
- **Plan:** (1) In progress: audit input joins and add red-first synthetic tests. (2) Apply the two label-path fixes and decision note. (3) Run one background red/green/mutant script, static checks and the configuration audit.
- **Finish line:** Duplicate kept content contributes once; unsupported own-concept pairs are excluded in router, VLM and calibration; requested checks and dev overlay hash are recorded.

### Configuration impact

No new profile, model, provider, path, resource, concurrency, device, inference, timeout or lifecycle setting is introduced. Existing production manifest labels, decoded content identity, split and fit result counts are protocol inputs; audit their overrides and refusal/exclusion tests. Retained literals are protocol-bound or test-only; the contract is unchanged.

### Research evidence and class audit

The v1 contract describes `expected_outcome` and `expected_tags` separately and states that tags can be empty; it does not define `keep` or an empty tag list as implicit folder-keyword support. `truth_of` keys calibration truth by `content_id` and drops conflicting labels; `folder_items` keys each folder's scores by content and `dup_data` uses content sets, while `gold_images` currently appends each qualifying occurrence. Production does not use external silver or benchmark label sources. Folder-level metadata and cross-scenario identity are being audited for duplicate effects before the fix.

**Progress 1:** The red tests and one red/green/mutant background script are started through the shared limiter; the worktree import origin is verified. Audit: `load_inputs` invokes `gold_images` separately per scenario; `folder_items` uses content-keyed ranks within each folder, but the same content can still appear in multiple folders; `load_cal_inputs` builds truth per scenario and concatenates router rows, so the same content can recur across sources. Production-only cross-source handling and folder representation need explicit coverage; dev construction scenarios intentionally replicate rows and must preserve their existing behavior. The duplicated production label class is a must-fix under decision 628; unsupported own-concept positives are a must-fix under decision 625.

**Progress 2:** Red at `a9fe01b8`: `test_gold_images_counts_kept_duplicate_content_once` failed at `test_fit_inputs.py:36` (`2 != 1`); `test_production_keep_without_own_tags_is_excluded` failed at `test_fit_cal_fits.py:169` for both empty and other tags. The calibration test initially failed on a missing candidate in its S3 double, not the target assertion; the fixture was corrected and its permitted focused red rerun also separates router and VLM assertions. Added tests for stable cross-source identity and production folder-health exclusion. The corrected rerun is queued separately; this is a deviation from one background invocation, limited to the brief's allowed corrected-test rerun.

**Progress 3:** The corrected red run failed as intended: router and VLM cases at `test_fit_cal_fits.py:174` (empty and `cat` tags) and calibration at `test_fit_keyword_labels.py:432` (one unsupported positive). Implemented deterministic production representatives across technical, folder-health and calibration inputs and explicit own-keyword positives; updated decision 628. Ruff `All checks passed!`; format `6 files already formatted`; mypy `Success: no issues found in 6 source files`. Source inspection found four additional outside-suite importers of the newly affected `cal_inputs.py` (`tests/vlm/test_t032_d1_bind.py`, `test_vlmcal_fix1.py`, `test_vlmcal_fix2.py`, `test_vlmfitext.py`) after the background script had started; its fixed green argument list omitted them, so their execution remains outstanding unless included in a subsequent check.

**Progress 4:** The green batch reached 76% at the first scheduled log check. The same background script will run the three scratch-copy mutants when the batch exits; no runtime or test file has changed during the batch.

**Progress 5:** Unit/synthetic green batch: `2453 passed, 4 skipped in 697.73s`; M1 duplicate-content guard, M2 unsupported-positive guard and M3 supported-positive guard were killed (each scratch import origin and failure is in `.tmp/pfitf/run4.log`). The corrected red fixture run is in `.tmp/pfitf/redfix4.log`. Both owned processes exited and waited for their children. Round-2 scratch copies, runners and mypy cache were removed with link-safe targeted cleanup; cited logs remain. The four outside-suite `cal_inputs.py` importers remain `not_run` because the sole green command omitted them; no second green run was authorized. The dev overlay SHA-256 remains `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`.

### Configuration audit — round 2

| Behavior | Validated input | Validation and example | Override and refusal/exclusion evidence | Literal class |
|---|---|---|---|---|
| Technical fit occurrence selection | Manifest labels and decoded content IDs; no profile key | Stable decoded source/path representative; `contracts/production-provenance.md` | `test_gold_images_counts_kept_duplicate_content_once`, `test_production_technical_fit_does_not_promote_nonrepresentative_keep` passed; M1 killed | protocol-bound |
| Folder-health and calibration representative | Production scenario identity and decoded content IDs | Shared representative map; conflicting truth remains excluded | `test_production_representatives_use_one_stable_occurrence_across_sources`, `test_production_folder_health_excludes_nonrepresentative_content`, `test_production_calibration_excludes_cross_source_duplicate` passed | protocol-bound |
| Own-concept labels | Manifest outcome, known and expected tags | Explicit own keywords, or explicit `no_match` negative; contract unchanged | `test_production_keep_without_own_tags_is_excluded`, `test_production_calibration_excludes_keep_without_own_tags`, `test_production_supported_tags_label_the_own_concept` passed; M2 and M3 killed | protocol-bound |

No new model, provider, profile, threshold, endpoint, path, resource, worker or lifecycle choice is introduced. All new source literals are existing protocol fields or evidence count names; tests contain test-only values. Config sweep and profile importer sweep are not triggered because no contract, schema, example or profile changed. The accepted unsigned-evidence limit and initial recheck limit remain unchanged. The audit is incomplete for the four outside-suite importers named in progress 3, which were omitted from the required green command.

### Completion report — round 2

- **Work completed:** Production technical and folder-health inputs and calibration use stable decoded-content representatives; own-concept positives require explicit own keywords. Scenario labels remain unchanged; decision 628 is recorded in `docs/implementation-notes.md`.
- **Result and evidence:** The green command in `.tmp/pfitf/run4.log` ran `tests/fit`, `tests/ground_truth`, outside direct importers selected before the additional audit and `tests/dedup/test_crop_off_path_pins.py` through `test_slot.py`: `2453 passed, 4 skipped`; 3/3 mutants killed. The corrected red run used the same limiter and is in `.tmp/pfitf/redfix4.log`. All evidence is synthetic unit/integration.
- **Static checks:** Ruff `All checks passed!`; `ruff format --check` `6 files already formatted`; mypy `Success: no issues found in 6 source files`.
- **Problems and remaining:** The four `cal_inputs.py` outside-suite importers in progress 3 are `not_run`; the one-green-run constraint precludes a further green invocation in this task. Unsigned evidence, unverified triples at load, no immediate pre-overlay source recheck and free-text labeller attestation remain accepted limits. No GPU, paid call, network, user data or apply execution. No commit.

### Handoff — round 2

- **Current status:** TESTING; requested importer coverage remains incomplete.
- **What was already done:** Red tests, representative and label fixes, green batch, three mutants, static checks and dev overlay digest are recorded above.
- **What the next agent must do:** Run the four omitted outside-suite importers under the limiter and review the delta, then close the audit only with that evidence.
- **What must not be repeated:** Do not infer positive own-concept labels from `keep`, count nonrepresentative duplicates as negatives, or rerun unchanged green suites.

Accepted limit: the profile loader validates flat provenance digests, not the new triples; the evidence record is unsigned and does not prevent deliberate forgery (decision 621).

## Review 1 (Claude)

Scope: `git diff 66017e0c..bc456d3c -- src contracts configs docs tests` (committed bytes, branch `pfit`). Read-only; no Git write; `cal_inputs.py` composition left to the parallel worker. R-IDs: R-001, R-004, R-006, R-007, R-031, R-040; decisions 619, 621, 625, 613.

## Step 0 unknowns (answered while reading)
1. Does the loader re-derive anything from manifest bytes? No: the loader cannot (it has no data root); it checks record origin, provenance-digest shape, `report_sha256` of the markdown, adopted-status. Digest-to-manifest binding is enforced at ingest and at each fit start (`production_provenance`), not by the loader.
2. Does resume key include manifests? Yes: fit shard input digest wraps `production_provenance_digests` (`run.py:636-641`); ingestion shard digest hashes the canonical manifests, snapshot and gold fingerprint (`production_ingestion.py:155-173`).
3. Parser limits: 16 MiB, depth 8, duplicate keys, floats/NaN, BOM, strict UTF-8, NUL, lone surrogates, bool-as-int, int64: all present (`production_provenance.py:148-170, 365-461`).

## Verdict: PASS with findings (no proven P0-P2)

## Findings

**P3-1 labeller is never enforced** (`production_provenance.py:351`, `production_ingestion.py:62,98`). `items[].labeller` is parsed and kept in the manifest bytes only; ingestion gates on `labels.annotator == "user"`. A manifest whose `labeller` names an AI system with `annotator: "user"` is accepted. Observed: only the user's attestation stands between AI labels and gold (R-007). Expected: either compare `labeller` with `attestation.who` for `annotator == user`, or state in the contract that `labeller` is informational. Minimal fix: one equality check, or one sentence in the contract. Not a proven defect: the attestation covers label accuracy.

**P3-2 ingestion rewrites a user label** (`production_ingestion.py:106-109`). For byte-duplicate occurrences `expected_outcome == keep` becomes `None` (conservative: positives are dropped, never added), while the contract (line 42) says labels are copied without semantic alteration. The fit-time recheck uses the same function, so it is self-consistent. Fix: document it in the contract and G-ground-truth, or keep `keep`.

**P3-3 contradictory manifest label accepted** (`production_provenance.py:307-343`, `pairs.py:108`). `expected_outcome: no_match` together with the concept's keywords in `known_present_tags` or `expected_tags` passes validation and becomes an explicit negative (`production_concept_label` returns False before reading `present`). Expected: refuse the contradiction at parse time (like the keep/forbidden check), or return None. Impact bounded (one user-made row; the user attests labels).

**P3-4 revalidation at the commit boundary is start-only for the fit** (`fit/run.py:452-486`, `fit/__main__.py:109`; contract line 50). `production_provenance` runs at CLI preflight and again at `run_fit` start (source hashed twice), but not just before `write_overlay`. Mitigation that keeps it P3: the fit statistics come from S0 `content_id` values that `production_provenance` already compared with the manifest hashes, so a later source edit cannot change the fitted rows, only make S0 stale. Fix: call it once more before `check_overlay`, or drop the double start-up validation and state the limit.

**P3-5 record is not signed** (`rules.py:857-876`). A hand-edited record plus overlay with `origin: production`, well-formed digests and a recomputed `report_sha256` loads as production. The check detects accidental relabelling (a dev record has no `report_sha256`/digests, so a relabelled dev overlay fails: covered by `test_production_record_refuses_missing_provenance_and_unconfirmed_result`) but not deliberate forgery. Accepted limit, already stated in the contract ("a digest detects mismatch, not fabrication"); keep it in the run guide.

**P3-6 misleading refusal text** (`fit/__main__.py:52-53`). A production profile with a non-production overlay raises through `_smoke(config...)`, whose message says the fit "refuses a production profile". Refusal is correct; wording is wrong. Fix: a dedicated message.

**P3-7 workflow trap in the run guide** (`docs/run-guide.md` (a) vs (g)). (a) tells the user to extend `curation.server.fitted.yaml` (dev `production_use` block) through the deploy example; the production fit refuses a profile that inherits dev-fitted values, and two chain files cannot both carry `fitted`. The user must re-root the local profile on the production overlay, which drops the 11 dev-tested values until refitted. Suggest one sentence in (g) saying so.

**P3-8 relative `--manifest` paths resolve against `--project-root`, not the cwd** (`production_provenance.py:593`; `__main__.py` production-import). The report stores `manifest_paths` as given; fit resolves them the same way, so it is consistent; it differs from other CLI paths (`against_cwd`). Document.

## Pre-mortem (most likely failures, tests that cover them)
1. Dev or relabelled overlay accepted as production. Guards: loader origin/purpose pairing, production record needs sorted unique digests plus matching report hash, `_production_use` refuses non-dev origin, CLI refuses a profile or overlay that inherits dev-fitted values, evidence target refuses a dev record. Tests: `test_production_origin_rejects_dev_production_use`, `test_production_evidence_checks_report_digest_and_adopted_status`, `test_production_record_refuses_missing_provenance_and_unconfirmed_result`, `test_production_cannot_overwrite_dev_fit_evidence`. Gap: deliberate forgery (P3-5).
2. Manifest not binding exact bytes or labels. Ingest compares per-run digest to the validated set, hashes every item, requires source image set == manifest set, requires builder split equality; fit recomputes rows and files and compares them with the stored scenario (`inputs.py:298-327`). Tests: `test_missing_wrong_or_duplicate_review_digest_refused`, `test_publication_revalidates_before_commit`, `test_scenario_rows_refuse_*`. Gaps: P3-1, P3-2, P3-4.
3. Construction negative leaking into a production pool. Router: only the own concept gets a label; keyword rows are positive-only; VLM keyword kind is positive-only; other concepts, unknown tags and null outcomes give None; construction/wrong-folder notes removed. Tests: `test_production_router_pairs_use_only_explicit_own_concept`, `..._excludes_unknown_keyword`, `test_production_vlm_rows_exclude_unlabelled_concepts`, `test_one_sided_vlm_pool_keeps_sentinel_and_reports_reason`. Technical fits read only `keep` rows; health and dedup have no negatives in a baseline-only run (not run here: `not_run`). Gap: P3-3.
4. Resume mixing manifests or snapshots. Covered by `test_production_digest_invalidates_fit_shards`, `test_manifest_to_calibration_overlay_resumes_after_interruption`, `test_publication_round_trips_and_resumes`. A re-import with a changed manifest replaces the scenario for the same source id by design; fit refuses stale S0 (content id mismatch).
5. Threshold from too little evidence. Existing minimums and one-sided checks apply per profile; production keeps the sentinel and says why (`test_one_sided_vlm_pool_...`, `test_too_few_items_or_an_all_null_feature_keep_the_sentinels`). Note: because only explicit `no_match` rows are negatives, most real manifests will leave router and VLM keys at the sentinel: by design (decision 625), worth a line in the run guide.
6. Path escape. Overlay, evidence report/record and manifest/source containment checked (`test_production_fit_rejects_overlay_outside_project`, validator tests). Not verified: the bulk `fit.report_root` is checked only for overlap with the source, not for project containment on the production path (the dev path is unchanged and presumably validates it in settings); `not_run`.

## Parsing limits, configuration audit, lifecycle
- Validator limits: OK (see Step 0). Depth is pre-checked on the text before `json.loads`; ints beyond 4300 digits raise ValueError and are caught; `_strict_production_record` bounds depth at 64 (protocol-bound literal, labelled).
- Configuration audit: no new deployment literal; new constants are protocol-bound and labelled; the example overlay loads at inspect level (`python -m curation.profile configs/curation.production.fitted.example.yaml --project-root .`: accepted, sentinels listed); schema rule text updated; dev overlay SHA-256 unchanged (`1b74e251...491e5`, checked).
- Lifecycle: read-only storage is closed in `finally`; no server or process is started by the change.

## Decisions A and B (pending user review)
- A (explicit per-run digest): does not block a legitimate workflow; it is friction, since the user prints the digest with the documented one-liner and pastes it back. It gives tamper evidence between review and import, not authentication. Question: accept it as is.
- B (annotator must be `user`): blocks a user whose labels were made by a team member or a tool under another annotator name: the whole input is refused, and the contract forbids relabelling to `user`. That follows the existing `concept_reference_rows` rule and R-007, so it is a policy choice rather than a defect (P3/question). Pair with P3-1.

## Mutants
One batched slot run (`.tmp/pfitrv1/run_mutants.py`, log `mut3.log`), scratch copies of `src` per mutant, `-o pythonpath` plus `PYTHONPATH` pointing at the copy; each run's import origin was recorded and is the mutated copy. Baseline on the same selection (production tests of `test_fit_cal_fits.py`, loader guard, ingestion CLI, ingestion): 43 passed. Two earlier driver attempts failed on harness errors (probe plugin not importable; basetemp parent missing), not on tests, and are not counted.

| Mutant | Change | Result |
|---|---|---|
| M1 | `pairs.py:106` drop `not own` guard (non-own concepts labelled) | killed (5 failed) |
| M2 | `pairs.py:106` drop unknown-tags exclusion | killed (`test_production_router_excludes_unknown_keyword`) |
| M3 | `rules.py` drop `report_sha256 == actual` | killed (`test_production_evidence_checks_report_digest_and_adopted_status`) |
| M5 | `production_ingestion.py:60` drop reviewed-digest comparison | killed (2 failed) |
| M6 | `inputs.py:307` drop stored-manifest-bytes comparison | **survived** (13 passed) |
| M8 | `run.py:625` drop dev-evidence origin refusal | killed (`test_production_cannot_overwrite_dev_fit_evidence`) |

Killed 5/6. Survivor M6 is a manifest-binding check with no test; it is largely redundant at run time (the recomputed digests are compared with `report["production_provenance_digests"]`, and `sc.labels != expected_rows` binds labels), so it is P3-9, not a hole.

**P3-9 untested manifest-bytes check** (`fit/inputs.py:307`). No test tampers the stored `manifests` text of a production scenario report while its digest list stays valid. Fix: one test that edits `report.json` `manifests`, expecting `scenario ... manifest bytes changed`; or delete the check if the digest and row comparisons are judged enough.

## not_run
Whole suites (per brief); health/dedup behaviour on a baseline-only production run (read, not executed); object-store and non-posix refusals (read only); live provenance of any real manifest (no user data).

## Review 2 (agy)

FAIL: P2 (`pairs.py:165,482-486,700-710`), an item in `dogs` (keyword `dog`) with `expected_outcome: no_match`, `expected_tags: [dog]`, `known_present_tags: []` and `unknown_tags: []` passes parsing and import; `truth_of` adds `dog` to present and the router/VLM builders derive a positive. Expected: no positive for own-folder keywords. P3 (`fit/__main__.py:130-131`): the production overlay refusal names `profile`. P3 (`fit/inputs.py:430` against contract): the provenance record omits source/snapshot identities.

## Fix round 1

**Turn 3 plan:** (1) In progress: run the omitted config-reference files, profile suite/key effect, direct importers and outside-suite digest pins in one slot-limited batch, excluding secret, GPU/model and loopback-network cases. (2) Verify mypy, Ruff and format on changed tests. (3) Record the results, close only supported audit rows and clean owned scratch without traversing links. Finish when evidence and any exclusions are explicit.

**Turn 3 research:** `git diff --name-only` shows no changed `configs/`, profile, schema or example file. `rg` is unavailable; scoped PowerShell `Select-String` found the config-reference files and outside fit/ground-truth importers. Prior turn-2 mypy already passed after targeted fixes to the two pre-existing lines. `tests/dedup/test_crop_off_path_pins.py` is the omitted outside-suite digest-pin test; fit and ground-truth pin suites ran in turn 2.

**Turn 3 progress 1:** Started one background batch through `test_slot.py` with output and owned PIDs in `.tmp/pfitf/run3.log`. Excluded `tests/vlm/test_vlm_secret.py` and `tests/profile/test_paths.py` (secret-path operations), `tests/gpu_pass/test_gpu_smoke.py` and `tests/gpu_pass/test_real_models.py` (real GPU/model files), and `tests/vlm/test_s7s_stage.py` (loopback network). The two other GPU-named configuration tests use synthetic CPU/pure-function paths and remain included. Changed-test static checks: Ruff `All checks passed!`; format `6 files already formatted`; mypy `Success: no issues found in 6 source files`.

**Turn 3 progress 2:** At the ten-minute check the batch had reached 36% with no failure marker. The existing row-by-row audit remains open until the batch finishes. The prior shell guard refused deletion of the mutant scratch paths; those paths will not be retried, and cleanup of unrelated owned cache/runner files is prepared with root and link checks.

**Turn 3 progress 3:** The second scheduled log check reached 81% without a failure marker; the process is still running. No tested file has changed during the batch.

**Turn 3 result:** The supplementary one-slot batch completed `2735 passed in 1418.62s`; exact command, owned runner and slot PIDs, and exit 0 are in `.tmp/pfitf/run3.log`. It covered the profile suite including `test_config_key_effect`, the CPU-safe configuration references, direct outside importers and `tests/dedup/test_crop_off_path_pins.py`. Fit/ground-truth pin tests were not repeated after their turn-2 pass. The runner and its waited child completed. Ruff `All checks passed!`; format `6 files already formatted`; mypy `Success: no issues found in 6 source files`.

**Turn 3 cleanup:** The Python cleanup removed the owned mypy cache and runner scripts without following links; the checked absolute target was this worktree's `.tmp/pfitf`. The earlier shell guard refusal covered the M1/M2/M3/M6 scratch paths, so those paths were not retried and remain, alongside cited `run.log` and `run3.log`. No other owned process remains: both background invocations returned, and the runner waited for its child.

**Excluded-test indexing:** A shell guard refused the attempt to enumerate individual test functions in the five excluded files; the attempt was not retried. The excluded files and reasons are listed in progress 1; individual function names remain unenumerated.

**Turn 2 authorization:** Main-checkout `tasks/DECISIONS_INDEX.md:293` records decision 619 as the implementation command; the user confirms this review fix is within that build. The earlier blocked checkpoint is superseded. Decision 626 requires `annotator == "user"`; `labeller` is free text and its human or system identity cannot be determined by a closed rule. User attestation remains the trust basis; this is an accepted limit. All other requested review items are explicitly in scope and must be fixed. Contract evidence identities are protocol data, not a profile key.

**Turn 2 progress 1:** Added red-first tests for no-match/present conflicts, expected/unknown overlap, contradictory pair input, duplicate keep and stored manifest tampering; existing non-user annotator refusal is included. The background test script is queued at the shared slot (one slot available); no runtime edits have started. Package origin resolves to this worktree's `src/curation/__init__.py`.

**Turn 2 progress 2:** Baseline `575d8371`, unit and synthetic integration: `5 failed, 2 passed` (`.tmp/pfitf/run.log`). Refusals did not raise at `test_production_provenance.py:114` (both present fields) and `:120` (expected/unknown); duplicate keep was null at `test_production_ingestion.py:209`; contradictory concept was false at `test_fit_cal_fits.py:178`. Annotator and stored-manifest tampering checks passed; M6 remains to be mutated. Implemented initial parser, pair, duplicate, CLI and evidence changes; verification pending.

**Turn 2 progress 3:** The green `tests/fit tests/ground_truth` run is active through the slot. Ruff: `All checks passed!`; format: `12 files already formatted`. Mypy found six test errors, including two existing in the unchanged provenance-test lines and four in new test code; fixes and final mypy are pending after the running tests finish. The runner as written does not yet include the required outside-suite configuration sweep or mutants; those remain outstanding and are not represented as passed.

**Turn 2 progress 4:** The combined batch finished `1 failed, 2338 passed, 4 skipped in 640.17s`: the pre-existing multilingual fixture placed `العربية` in both expected and unknown tags, and the new consistency rule correctly refused it. The fixture now uses a distinct Korean unknown tag and verifies its verbatim value; the narrow rerun and four scratch mutants are running. Corrected new test typing; final Ruff `All checks passed!`, format `12 files already formatted`. Mypy on six runtime files: `Success: no issues found in 6 source files`; all 12 files: two errors remain at pre-existing `test_production_provenance.py:441,496` (Hypothesis type and untyped call).

**Turn 2 progress 5:** Corrected multilingual fixture rerun: `1 passed in 7.62s`. M6 (stored-manifest comparison), M1 (no-match/present refusal), M2 (expected/unknown refusal) and M3 (pair inconsistency guard) were killed by their intended assertions, with scratch-module import origins recorded in `.tmp/pfitf/run.log`. Added targeted type ignores for the two pre-existing test typing issues; final Ruff `All checks passed!`, format `12 files already formatted`, mypy `Success: no issues found in 12 source files`. Both background script invocations completed; `subprocess.run` waited for each owned child. The runner was invoked twice (red/combined batch, then the focused rerun/mutants), an orchestration deviation from the requested single background invocation.

**Class audit:** `expected_outcome` intersecting `forbidden_outcomes` and `known_present_tags` intersecting `unknown_tags` were already rejected. `expected_tags` intersecting `unknown_tags`, and `no_match` with either present-tag field, were previously accepted; both are now refused. In production, `truth_of` merges both present fields; own-concept, router keyword and VLM own/keyword paths consume the result. All three selection paths now share an inconsistency guard covering present/unknown, no-match/present and expected/forbidden, including hand-constructed truth that bypasses parsing. Exact duplicate occurrences retain each manifest label verbatim; conflicting duplicate truth remains excluded by the existing content-level disagreement check in `truth_of`. Empty, unknown and unlabelled rows still do not create inferred negatives. Gold requires `annotator == "user"`; the free-text labeller identity is an attested limit, not classified by word matching.

### Step 0

- **Unknowns and failure modes:** The implementation authorization gate is not yet met; the contract leaves `labeller` free text and does not define a machine-readable human identity set; duplicate handling and all label consumers need a full class audit before any patch.
- **Questions:** 1. Implementation gate: request the literal implementation command required by AGENTS.md. 2. No other blocking product question identified; do not infer a human identity from free text.
- **Plan:** (1) In progress: complete class audit and research. (2) After implementation authorization, add red-first tests and fixes for the entire contradictory-label class and requested findings. (3) Run the requested bounded tests, mutants and static checks; document results and configuration audit.
- **Finish line:** Refusals occur before writes, pair builders reject contradictions, source/snapshot evidence and documentation agree, the requested checks pass, and the dev overlay digest remains unchanged.

### Configuration impact

No new profile key, model, provider, device, resource, concurrency, inference, timeout or lifecycle setting is planned. Existing manifest and project-root paths, source/snapshot identities, gold-label eligibility and production evidence are affected protocol inputs; their validation and existing profile/CLI examples require row-by-row audit. The contract change is not a profile key. New label and evidence literals must be classified protocol-bound; tests are test-only.

### Research evidence and initial class audit

At `575d8371`, `production_provenance.py:318-329` refuses an outcome also forbidden and known-present/unknown overlap, but does not reject `no_match` plus present tags or expected/unknown overlap. `pairs.py:165` unions expected and known-present tags, while keyword paths independently consume that union; `pairs.py:108` returns a negative for `no_match`. Thus one contradictory row can yield conflicting positive and negative labels. Audit all builder paths and cross-field combinations before implementation.

The contract defines `labeller` as the verbatim identity of a person or system, with no closed identity vocabulary or defined equality with the attester; `annotator` is `user` only if actually user-labelled. Consequently a system identity cannot be reliably inferred from a free-text name. R-007 distinguishes user gold from AI silver. `production_ingestion.py:108-110` rewrites duplicate `keep` to null although the contract requires labels copied without semantic alteration.

**Accepted limits:** P3-4 has no source recheck immediately before overlay publication; S0 content binding mitigates the risk. P3-5 production evidence is unsigned and a deliberate forgery may load; digests are not authentication.

**Progress:** Read the task file, both available reviews, contract, cited source paths, R-007 and skill instructions. `rg` is unavailable; PowerShell `Select-String` was used for scoped inspection. No test or runtime code was changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Literal class |
|---|---|---|---|---|---|
| Manifest outcome and tag consistency | Manifest v1 fields; no profile key | Parse-time cross-field refusal and production pair guards | `contracts/production-provenance.md` | Red tests `test_no_match_refuses_present_tags`, `test_expected_tags_cannot_also_be_unknown`, `test_production_contradictory_truth_is_never_labelled`; the combined batch passed these cases | protocol-bound |
| Gold provenance | Manifest `annotator`, `labeller` and attestation; no profile key | Ingestion requires `annotator == user`; labeller is attested free text | Same contract | `test_non_user_label_refused`, `test_real_validator_binds_reviewed_manifest_and_user_label` passed in the combined batch | protocol-bound; attestation is a trust limit |
| Duplicate source labels | Manifest labels and content hashes; no profile key | Preserve duplicate `keep` verbatim | Same contract | `test_duplicate_keep_is_preserved` passed in the combined batch; conflicting content truth is dropped by existing selector logic | protocol-bound |
| Evidence source and snapshot identities | Scenario report and validated source/snapshot; no profile key | Revalidation checks binding; sorted triples enter fit info | Same contract | Synthetic `test_manifest_to_calibration_overlay_resumes_after_interruption` checks stored bytes and output record; passed in the combined batch and killed M6 | artifact-bound and protocol-bound |
| CLI profile/overlay and manifest path | Existing CLI paths and profile purpose | Profile loader, purpose checks and project-root path resolution | `docs/run-guide.md` | `test_cli_purpose_refusal_names_overlay`, `test_production_import_help_explains_relative_manifest_paths`, `test_source_snapshot_containment_uris_and_non_default_roots` and `test_unsafe_relative_paths_refuse` passed in the combined batch | configurable paths; protocol-bound purpose and refusal text |

No model, endpoint, device, resource, worker, inference, timeout or lifecycle setting changed. The contract update introduces no profile key. The CPU-safe configuration sweep, profile/key-effect suite, outside importers and remaining digest-pin suite passed in turn 3. The listed secret-path, real GPU/model and network test files are `not_run` by scope; their individual function names could not be enumerated because the shell guard refused that action. **Configuration audit: complete for the changed paths and allowed tests**, subject to those exclusions and the attestation/signature/recheck limits above.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Implementation authorization | Main-checkout `tasks/DECISIONS_INDEX.md:293`, decision 619 | Raw | User authorized the T-022P build and review fixes | documented |
| Label and attestation semantics | `contracts/production-provenance.md`, `tasks/REQUIREMENTS.md` R-007 | Raw | Gold is user-labelled; labeller has no closed identity vocabulary; labels must be preserved | documented |
| Contradictions and consumers | `production_provenance.py`, `production_ingestion.py`, `pairs.py` at `575d8371` | Raw | Missing cross-field checks and independent keyword consumers caused inconsistent labels | source-verified |
| Evidence record and paths | `fit/inputs.py`, `fit/__main__.py`, `ground_truth/__main__.py`, contract and run guide | Raw | Fit info carries manifest binding; relative manifests use project root; purpose text named the wrong target | source-verified |

### Completion report

- **Work completed:** The scoped source, tests, contract and docs are updated as described in the audit. No profile or dev overlay was edited.
- **Commands and evidence:** `.tmp/pfitf/run.py` used `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest -p no:cacheprovider <tests> -q -rf --basetemp=.tmp/b`; results and mutant origin probes are in `.tmp/pfitf/run.log`. Ruff, format and mypy results are in progress 5. Evidence is synthetic unit/integration, not live-model evidence.
- **Limits and outstanding:** Unsigned evidence can be forged; no immediate pre-overlay source recheck (S0 binding mitigates); free-text labeller relies on attestation. The initial batch had one corrected fixture failure; its focused rerun and the separate supplementary batch passed. Excluded test files and the denied individual-name enumeration are recorded above; independent review remains.
- **Git and resources:** No commit or push. The initial Git status reported a pre-existing deletion in a restricted area, which was not inspected or changed. No GPU, paid call, model, user data, network call or apply execution. Owned background commands have completed.

### Handoff

- **Current status:** REVIEWING; implementation audit and allowed supplementary checks are complete.
- **What was already done:** Review fixes, class audit, red evidence, combined batch and corrected fixture, four killed mutants, static checks and `2735 passed` supplementary batch are recorded above.
- **What the next agent must do:** Review the fix-round delta and audit, and handle the retained guarded scratch through the authorized owner.
- **What must not be repeated:** Do not infer a human or system from a free-text `labeller`; do not call the initially failed combined run green or rerun unchanged passing tests.

## Worker completion

- [x] Changes: Round 2 adds stable production content representatives and explicit own-keyword selection, tests, decision 628 and the task audit.
- [x] Checks: Green `2453 passed, 4 skipped`; three mutants killed. Ruff `All checks passed!`; format `6 files already formatted`; mypy `Success: no issues found in 6 source files`; dev overlay hash unchanged.
- [x] Cleanup: All owned processes completed; round-2 scratch copies, runners and mypy cache removed; cited logs and prior guard-refused scratch remain. No commit.
- [x] Remaining: `tests/vlm/test_t032_d1_bind.py`, `test_vlmcal_fix1.py`, `test_vlmcal_fix2.py` and `test_vlmfitext.py` are `not_run`; the audit is incomplete and independent review remains. No GPU, paid call or user data.

## Turn 8: merge check

### Step 0

- **Unknowns:** Whether the merged production VLM path always reaches the routing-bound extent and chunk checks, and whether merged fixtures remain compatible.
- **Questions:** None blocking; decisions 619, 621, 622 and 625 define the authorized behavior.
- **Plan:** (1) In progress: inspect the merge and call paths. (2) Run the requested fit, ground-truth and VLM regression batch through the shared slot. (3) Record static checks and merge evidence; fix only a demonstrated composition defect.
- **Finish line:** Routing identity is enforced for production VLM collection runs, the requested batch has a recorded result and remaining limits are stated.

### Configuration impact

No runtime or configuration change is planned; this is a merge verification. A demonstrated runtime defect would require updating this impact and the audit before editing.

- **Progress 1:** `git diff bc456d3c f99715d4 -- src/curation/fit/cal_inputs.py` shows routing-bound extent and chunk checks in `_vlm_calls`; both local and external collection roots call `_vlm_calls` before `vlm_rows`, independent of production, and absent extents are refused. No runtime change is indicated by inspection. The merge changed `tests/fit/test_fit_vlm_runs.py`; no profile or digest-pin file appeared in the scoped diff.
- **Progress 2:** The requested single pytest batch is queued through `test_slot.py`; final static checks on `cal_inputs.py`: Ruff `All checks passed!`, format `1 file already formatted`, mypy `Success: no issues found in 1 source file`. No source edit was made.
- **Progress 3:** The requested merge batch completed `2346 passed, 4 skipped in 637.35s`; no runtime fix was needed. Synthetic tests are not live-model evidence. The config sweep, profile importers and digest pins were not rerun in this merge check; previous results are recorded in turns 5–7, and the scoped merge diff changed no profile or digest-pin file.

### Configuration audit

No runtime or configuration values changed in this verification. The existing production fit and routing-identity settings and refusal behavior remain covered by the earlier audits and the requested merge batch. No model, provider, device, resource or threshold default was introduced.

## Turn 7

### Step 0

- **Unknowns:** Whether the two corrected test fixtures reach their intended assertions and genuinely verify provenance, report evidence and resume behavior.
- **Questions:** None blocking; decisions 619, 621 and 625 authorize the scope.
- **Plan:** (1) In progress: run the two changed test files once through the shared slot. (2) Inspect failures and fix only the failing test if needed. (3) Verify assertions and record the final configuration audit and handoff.
- **Finish line:** Both tests pass for the stated behavior, the changed test files pass, and audit evidence and any limits are recorded.

### Configuration impact

No runtime changes or new configuration are planned; this turn verifies the existing production provenance and calibration audit rows.

- **Progress 1:** Both changed test files passed through `test_slot.py`: `13 passed in 8.62s`. The earlier failures were a synthetic calibration setting left as `design_required` and comparing a `Sentinel` to a string.
- **Progress 2:** The integration test's original resume assertion could pass with an empty router pool, so the test now also requires both manifest-labelled items in the router-pair evidence. The strengthened test passed: `1 passed in 5.00s`. S0/S3 scores, calibration settings and baseline inputs are labelled doubles; manifest validation, scenario publication, calibration, evidence, loader and resume use real code.
- **Checks:** Ruff `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy `Success: no issues found in 2 source files`. No GPU, paid call, user data or live model used. The secret-path and GPU/model cases were excluded under the brief; the turn-6 config/profile batch otherwise had `2745 passed, 2 skipped` and the source is unchanged.

### Configuration audit — final

| Operational value or behavior | Validation and example | Non-default override and refusal evidence | Literal class |
|---|---|---|---|
| Provenance and explicit-label selection | Existing manifest validator, source/split binding and `contracts/production-provenance.md`; decision 625 | `test_manifest_to_calibration_overlay_resumes_after_interruption` passes; its ingestion portion rejects a wrong digest and changed bytes; turn-5 explicit-label tests cover no-match, unknown and unlabelled concepts | protocol-bound |
| Fit calibration, sentinel and evidence | Existing profiles and calibrated per-class rules, `fit_from_gt` until evidence meets them | `test_one_sided_vlm_pool_keeps_sentinel_and_reports_reason` passes; turn-5 calibration tests exercise alternate settings and insufficient inputs | configurable; fixture settings test-only |
| Profile and operating-point settings | Existing profile validation and examples | `test_config_key_effect` and profile importer/config sweep cases passed in turn 6; `test_every_value_the_settings_read_changes_the_hashed_view` and production refusal tests passed in turn 5 | configurable |
| External verdicts, exclusions, silver and benchmarks | Existing settings; production manifest-only restriction | Turn-5 override/hash tests and `test_production_calibration_refuses_external_verdict_files` / `test_production_refuses_nonproduction_label_sources` passed | configurable and safety-bound |

No runtime setting, default or source literal changed in turns 6–7. Configuration audit is complete for the tested paths; high-risk independent review remains. Limits: the integration uses synthetic labelled doubles, and the secret-path and GPU/model tests are `not_run` as instructed.

## Turn 6

### Step 0

- **Unknowns:** Whether the existing synthetic ingestion and scoring fixtures can drive a real calibration fit and simulate interruption at overlay publication without replacing the provenance checks; whether the existing evidence writer records the one-sided reason and retains the sentinel.
- **Questions:** None blocking; decision 625 settles explicit-label semantics.
- **Plan:** (1) In progress: trace synthetic ingestion, calibration and storage fixtures. (2) Add integration and one-sided report tests, preserving real provenance and declaring any test doubles. (3) Run the requested single slot batch and static checks; finish the configuration audit and hand off for review.
- **Finish line:** Synthetic manifest-to-calibration overlay and interruption/resume evidence, one-sided sentinel/report assertion, configuration sweep and importer results are recorded; no user data or live inference.

### Configuration impact

Tests and decision wording only unless a test exposes a must-fix runtime defect; no new operational value, default or literal is planned. Existing turn-5 configuration rows require the two new assertions and the requested configuration sweep.

- **Progress 1:** Extended the real synthetic manifest ingestion test through production provenance validation, real router calibration, an injected overlay-write interruption, resumed shards, evidence-record loading and byte comparison. S0/S3 scores and the baseline technical input are explicitly labelled test doubles. Added a real one-sided VLM fit/report/overlay sentinel assertion. Both are unrun; they may pass immediately because the behavior already exists.
- **Progress 2:** Decision 625 is recorded in implementation notes. The configuration search found ten test files outside the already-passed fit/ground-truth/profile batch; one is the secret-path test and is excluded by the brief, and GPU/real-model cases are deselected. The requested one-slot batch will include the rest and the profile importer suite.
- **Progress 3:** The single batch has been issued through `test_slot.py` and is waiting for the shared slot; Ruff `All checks passed!`, Ruff format `2 files already formatted`, and mypy `Success: no issues found in 2 source files`. The test exercises existing behavior, so no pre-implementation red run is claimed. Scratch is retained for the PM.
- **Progress 4:** The combined slot batch is running and has reported two early failures; detailed tracebacks and the total are pending. No source was changed during the run.
- **Progress 5:** The sole requested slot batch completed `2 failed, 2745 passed, 2 skipped in 1339.49s`. The integration fixture supplied `design_required` where calibration needs a concrete synthetic setting; the one-sided test compared a `Sentinel` object to a string. Both test fixtures were corrected after the run; their corrected behavior is `not_run` because this turn was limited to one slot command. The source remains unchanged, so turn-5 source digest/importer coverage is still applicable. The secret-path config test and GPU/model tests were excluded under the brief.

### Turn 6 configuration audit — final result: incomplete

| Affected value or behavior | Validation and example | Override/refusal evidence | Result and literal class |
|---|---|---|---|
| Manifest pair eligibility and production provenance | Existing validator and `contracts/production-provenance.md`; decision 625 | Turn-5 explicit-label and invalid-provenance tests passed; new manifest-to-calibration test failed on its synthetic setting and was corrected | Incomplete until corrected integration test runs; protocol-bound |
| Calibration thresholds, model/mode and one-sided evidence | Existing validated fit profile, `fit_from_gt` example and per-class checks | Turn-5 calibration and one-sided result tests passed; new sentinel/report test failed on its assertion and was corrected | Incomplete until corrected report test runs; configurable and test-only synthetic settings |
| Profile keys and overrides | Existing config profiles and validators | Current config/profile batch's 2,745 passing tests include the profile importers and `test_config_key_effect`; excluded secret-path and GPU/model files are `not_run` under the brief | Partial; configurable |

No runtime configuration, default or production source literal changed this turn. Final Ruff: `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy: `Success: no issues found in 2 source files`. No model, GPU, paid call or user data was used.

## Turn 5

### Step 0

- **Unknowns:** The existing router and VLM pool joins, the exact label-to-concept identity, and existing insufficient-evidence reporting must be verified before choosing a production-only selector. Dev fit identity and bytes must remain unchanged.
- **Questions:** None blocking: the brief supplies the explicit-label-only PM decision pending user review and requires conservative exclusion of unknown labels.
- **Plan:** (1) In progress: trace pair selection, ingestion labels and existing family tests. (2) Add synthetic red-first selection and refusal tests, implement the production path, and retain current fit rules. (3) Update docs and the configuration audit; run a bounded final-bytes test batch, static checks and targeted mutants.
- **Finish line:** Explicit production positives and negatives reach router and VLM calibration without inferred negatives; insufficient pools retain sentinels with reasons, dev digest stays pinned, and final-byte evidence and audit are recorded.

### Configuration impact

No new user-configurable value is planned. Existing fit inputs, scenario identities, model bindings, split settings and calibration rules remain validated by their existing profiles and evidence checks; production pair eligibility is derived from manifest-bound labels. The configuration audit must identify tests for the affected existing settings and classify all added literals.

- **Progress 1:** `pairs.py` supplies both router and VLM labels from `ImageTruth`; production must preserve the manifest outcome and own-folder identity through `truth_of`, leaving the default dev selector unchanged. Added synthetic router and VLM selection tests; the red-first router test is waiting for the shared slot.
- **Progress 2:** The shared slot remained occupied, so the queued red test was bound to a scratch copy of the exact pre-change selector; implementation proceeded while it waits. Added production-only own-concept selection, source-table folder binding for VLM calls, explicit nonproduction label-source refusals, and refusal of external verdict/exclusion files. Red/green execution remains pending; do not treat this as tested.
- **Progress 3:** The report path also carried unconditional dev-construction notes; production reports now replace those notes with the explicit-label rule, without changing dev notes. Ruff and mypy passed on an earlier intermediate version; final-byte checks remain pending. Four isolated selector mutants are queued through the shared slot.
- **Progress 4:** A forbidden `keep` can describe rejection for reasons other than concept absence, so it is not a negative concept label. `no_match` is the explicit negative; supported tags and forbidden `no_match` can support a positive. This conservative mapping is reversible and remains pending test execution.
- **Progress 5:** Pre-change snapshot red: `3 failed, 92 deselected` with the expected missing production argument; it was executed after implementation began because the shared slot was occupied. Four scratch selector mutants were detected (`4 failed`, each an assertion on changed behavior). Final-byte batch is queued; final Ruff `All checks passed!`, Ruff format `5 files already formatted`, mypy `Success: no issues found in 5 source files`. Host guard denied deletion of the task's scratch copies; they remain for PM cleanup.
- **Progress 6:** Final-byte slot batch: `4934 passed, 6 skipped in 2080.32s`; it covered `tests/fit tests/ground_truth tests/profile` and direct importers of changed modules outside those directories. The separate configuration-reference sweep outside those directories was not run, to avoid repeating the complete prior wide sweep. The synthetic selector tests use label rows rather than exercising a manifest-to-fit integration; no live evidence was collected.

## Worker completion — turn 8

- [x] Changes: Verified merged production VLM collection path shares routing-identity and extent checks; no runtime source change was needed.
- [x] Checks: Merge batch `2346 passed, 4 skipped`; Ruff `All checks passed!`; format `1 file already formatted`; mypy `Success: no issues found in 1 source file`.
- [x] Cleanup: No processes or slot waiters remain, and no commit was made. Scratch remains for PM cleanup as previously instructed.
- [x] Remaining: Two independent high-risk reviews; secret-path and GPU/model work were not run. Config/profile/pin suites were not repeated because no related merge files changed.

- **Current status:** REVIEWING; merged calibration path and requested test batch pass.
- **What was already done:** Production VLM and routing identity composition inspected; merge regression and static checks passed.
- **What the next agent must do:** Obtain two independent high-risk reviews of provenance binding, fit selection, resume and audit.
- **What must not be repeated:** Do not rerun unchanged passing suites without a new reason; do not infer negative labels from absence.

### Turn 5 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Literal class |
|---|---|---|---|---|---|
| Production pair selection | Manifest fields `expected_outcome`, `forbidden_outcomes`, tags and split; scenario source provenance | Manifest validator and exact own-concept join; null and unknown excluded | `contracts/production-provenance.md` | `test_production_router_pairs_use_only_explicit_own_concept`, `test_production_vlm_rows_exclude_unlabelled_concepts`, `test_production_router_excludes_unknown_keyword` passed; manifest-to-fit integration outstanding | protocol-bound |
| Router and VLM family selection | Existing `--router`, `--vlm-calls` and validated model/mode profiles | Existing calibration and per-class rules; no new default | `docs/run-guide.md` (g), existing profile examples | `tests/fit` calibration suites and one-sided VLM test passed; production evidence-report assertion outstanding | configurable |
| Silver and benchmark sources | Existing `--silver-run`, `--benchmark-source` and fit source settings | Production refuses AI-labelled silver and public benchmark evidence | Existing profiles | `test_production_refuses_nonproduction_label_sources` passed | safety-bound |
| External verdicts and exclusions | Existing `fit.user_verdicts.file`, `fit.vlm_label_exclusions.file` | Non-null files refused for production calibration to enforce manifest-only labels | Existing example profile declares null | `test_every_value_the_settings_read_changes_the_hashed_view`, `test_production_calibration_refuses_external_verdict_files` passed | configurable |

No model, device, threshold, path or resource default is added. Outcome and tag names are protocol-bound; the production-only report wording is artifact-bound evidence text; fixture constants are test-only. Audit coverage remains incomplete where the table identifies outstanding integration assertions and the separate configuration-reference sweep.

## Turn 4

### Step 0

- **Unknowns:** Validator compatibility and actual split and occurrence binding need verification. The source snapshot, attestation, labels and committed scenario must remain bound across failures, fits and resumes; the current loader still refuses production.
- **Questions:** None blocking: decisions 619–621 and the assignment settle the authorized build and PM decisions A/B.
- **Plan:** (1) In progress: inspect validator and existing storage/fit paths and start the focused tests through the shared slot. (2) Implement ingestion and fail-closed evidence binding, then the production fit and digest-sensitive resume. (3) Complete synthetic tests, documentation, configuration audit and required checks; finish only when the production round trip and dev digest are verified.
- **Finish line:** production data ingest and fit round-trip with provenance checked; dev/forged/mixed inputs refuse; dev byte and digest pins remain unchanged; requested test and audit evidence recorded.

- **Progress 1:** Merged validator dataclasses and public signatures match the agreed interface. Through `test_slot.py`, `tests/ground_truth/test_production_ingestion.py tests/ground_truth/test_production_provenance.py -q` produced `71 passed, 2 skipped in 3.01s` (synthetic; no GPU). Next implement committed scenario binding without misrepresenting manifest-provided splits as a builder-assigned strategy.

- **Progress 2:** Added a red-first `_production_use` rejection (first run failed, subsequent batch `27 passed, 1 skipped`) and a production baseline ingestion path that checks manifest splits against the existing builder. The split and folder-layout restriction is material and must be tested and documented; fit and loader still refuse production.

- **Progress 3:** Added source-byte/label revalidation, production-only shard digest binding and report SHA-256 checking; the existing loader refusal remains. Focused batch: `44 passed, 1 failed`; the failure was the old smoke-overlay refusal text and its code path has been restored, pending rerun. Report-hash test was red before its guard was implemented.

- **Progress 4:** Production origin is now admitted only with per-record report hashes, digests and adopting statuses; production-use still refuses a relabelled dev overlay. The import writes an atomic baseline shard after repeated manifest/source/split validation. The baseline currently requires the builder's one-level layout and exact split, and disallows production router/VLM/silver/benchmark fitting; this is a functional limit, not completion of all requested fit families. Synthetic regression batch is running through the shared slot.

- **Progress 5:** The focused regression command completed `652 passed, 1 skipped` on the code collected at its start; later changes include source revalidation and new synthetic tests, so a current-bytes run is still needed. A new focused batch is queued; it includes actual validator/CLI ingestion and production fit round-trip tests.

- **Progress 6:** The current wide sweep reported two failures while running; inspection found two legacy tests explicitly expecting the removed unconditional production refusal. Updated those assertions to require per-record production evidence while retaining the dev-record mismatch refusal. Added source/write-root isolation and a guard against overwriting dev evidence. Rerun of the updated tests remains required.

- **Progress 7:** Production scenario resume now binds the complete source fingerprint, and the fit revalidates manifest, source labels, builder split and current S0 content. The real synthetic ingestion and record/overlay batch returned `22 passed`; further current-byte tests and eight scratch-only mutants are queued behind the wide sweep. Production router/VLM fitting remains refused because existing router pair code treats unlabelled concepts as construction negatives, while the manifest contract does not imply absence.

- **Progress 8:** Current changed Python files pass Ruff (`All checks passed!`), Ruff format (`12 files already formatted`) and mypy (`Success: no issues found in 12 source files`). The broad test sweep and queued follow-up tests remain running; production support is incomplete for router, VLM, silver and benchmark inputs.

- **Progress 9:** Wide sweep: `2 failed, 5041 passed, 6 skipped, 5 deselected in 2446.41s`; both failures were old unconditional-production-refusal assertions, updated after collection. Current-byte focused reruns: `27 passed` and `29 passed`, including both corrected assertions. Eight scratch mutations were detected: seven removed a required refusal; the eighth changed the required `GroundTruthError` to `IndexError`. The targeted mutants are test doubles, not live evidence.

### Turn 4 worker completion

- [x] Changes: Added attested scenario ingestion, production baseline fit/evidence and loader checks, production-only resume bindings, synthetic tests, run guide, stage documentation and example overlay. No commit. R-001, R-004, R-007, R-031, R-040.
- [x] Checks: Wide and focused results are in Progress 9; dev overlay SHA-256 remains `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`. Ruff: `All checks passed!`; `ruff format --check`: `12 files already formatted`; mypy: `Success: no issues found in 12 source files`. Mutants: 8/8 detected as described above. No live model, paid call, GPU or user data used.
- [x] Cleanup: All test-slot waiters and subprocesses started for checks have completed. Scratch `.tmp/t022p4` is retained for PM cleanup: the available recursive cleanup would inspect nested protected-name fixtures, and link-safe deletion under the task constraints was not established. No Git write.
- [x] Remaining: This is an incomplete checkpoint, not a green full build. Production router, VLM, silver and benchmark inputs are refused; source layout/split restrictions are documented. Finish those paths and all requested red-first cases and importer coverage, rerun the complete sweep on final bytes, complete the configuration audit and obtain two independent high-risk reviews. Process inspection was denied by the environment; it was not retried. Hashes detect mismatch, not forgery.

- **Current status:** Partial production baseline; full requested build and final audit remain open.
- **What was already done:** Validated manifest ingestion, baseline production fit and record-bound loader checks, synthetic round trip, selective resume digest binding and documented limits.
- **What the next agent must do:** Resolve production label semantics and implement the remaining fit families, then execute the outstanding coverage and review.
- **What must not be repeated:** Do not relax the review-digest or user-label gate, infer negative labels from absence, relabel dev evidence as production, or rerun the completed unchanged checks without a reason.

### Turn 4 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Manifest file list | `production-import --manifest` (repeatable) | Required; validator checks local resolved containment, canonical JSON and source bytes; entire set validated before writable storage opens | `docs/run-guide.md` (g) | `test_real_validator_binds_reviewed_manifest_and_user_label`; validator multi-manifest/escape tests; current-byte rerun pending | configurable |
| Reviewed digest list | `production-import --reviewed-digest` (repeatable) | Required, unique, exact set from validated manifests | `docs/run-guide.md` (g) | `test_missing_wrong_or_duplicate_review_digest_refused`, CLI wrong-digest no-write test; current-byte rerun pending | configurable |
| Source / snapshot identity | `--source-id`, `--snapshot-id`; source root from `input.sources[]` | Source component and configured id, snapshot equality; local source bytes and user labels verified | `docs/run-guide.md` (g) | Source override/refusal and real CLI ingestion tests; current-byte rerun pending | configurable |
| Storage and source isolation | Existing `storage.{data_root,scratch.*}` and `input.sources[].root` | Local data root; resolved source never overlaps writable storage-owned paths or scratch | Existing profiles and run guide | `test_writable_storage_never_overlaps_the_source`; current-byte rerun pending | configurable |
| Production overlay and evidence roots | Existing `--overlay`, `fit.{evidence_root,report_root}` | Project containment, no source overlap, do not replace dev evidence | `configs/curation.production.fitted.example.yaml` | `test_production_fit_rejects_overlay_outside_project`, `test_production_cannot_overwrite_dev_fit_evidence`, writer round-trip; current-byte rerun pending | configurable |
| Manifest origin, evidence hash and record ownership | Derived `production_provenance_digests`, `report_sha256`, `fitted.{origin,records}` | Per-record origin, adopting status, valid digest set, report hash, duplicate-key/depth bound | Synthetic record and profile tests | Production writer/loader round-trip, relabel/hash/status/parser refusals; current-byte rerun pending | protocol-bound |
| Resume identity | `ground_truth` and `fit` stage/shard/input hashes | Includes source fingerprint and relevant production digests; legacy dev path unchanged | Synthetic fixture | `test_publication_round_trips_and_resumes`, `test_production_digest_invalidates_fit_shards`; current-byte rerun pending | artifact-bound |
| Other model/provider, device, resources, thresholds and operating points | Existing validated profile keys | No new choices; production router/VLM/silver/benchmark inputs refused | Existing profiles | Existing config sweep and importers running; no new override claimed | configurable |

New or changed retained literals: `production_scenario.v1` is artifact-bound; `gold_baseline`, `production`, `user`, JSON field names and SHA-256 prefix/shape are protocol-bound; record depth 64 is a bounded protocol parser limit. Test fixture values are test-only. No model, provider, device, concurrency, timeout, retry, threshold or lifecycle defaults were added. This audit is provisional until the queued tests and high-risk review finish.

## Turn 3: build

### Step 0

- **Unknowns and failure modes:** The validator is not yet available in this worktree; production scenarios must bind actual attested source bytes and labels to every fit input without confusing gold/dev, and loader and resume checks must not permit stale or mixed provenance. Publication and evidence hash changes must preserve legacy dev bytes and rollback.
- **Questions:** None blocking: decision 619 authorizes implementation; the assignment supplies PM decisions A and B pending user review.
- **Plan:** (1) In progress: trace scenario storage, fit, CLI, overlay and profile checks; record configuration impact and decisions A/B. (2) Add red-first synthetic ingestion and provenance tests, then build against the specified validator interface. (3) Add production fit/loader/resume only with complete evidence binding; document and audit. (4) Run scoped tests and required checks, reporting missing validator dependencies and all failures honestly.
- **Finish line:** An attested production sample can enter the existing fit and produce a validated production overlay, gold-only/dev/mixed inputs cannot, dev bytes and digest pins remain unchanged, and required tests, config audit and reviews have evidence.

### Configuration impact before runtime edits

| Value | Schema/source and validation | Example | Planned override and refusal test | Literal classification |
|---|---|---|---|---|
| Reviewed manifest digest(s) | Required repeated ingestion CLI argument; each exact `sha256:` manifest digest must match the validator's full set, no default | Ingestion guide command | Two manifests/digests and changed value; missing, duplicate or mismatch refused before writes | configurable |
| Manifest locations and source root | Ingestion CLI paths; resolved project/local data-root containment and configured source identity, validator contract | Ingestion guide command | Alternate valid paths; missing, escaped, incompatible URI refused | configurable |
| Source and snapshot identity | Ingestion CLI plus existing source config; must exactly match validated manifest and configured source | Ingestion guide command | Alternate matching ids; missing or mismatch refused | configurable |
| Fit output and evidence paths | Existing `--overlay`, `fit.evidence_root`, `fit.report_root`; profile schema and project containment | Production overlay example | Existing non-default paths and invalid/escape refusal | configurable |
| Production provenance and report hashes | Derived committed input/evidence records, never an origin flag; immutable SHA-256 comparisons | Synthetic fixtures | Changed manifest/report hash or source refuses; existing dev digest pin unchanged | protocol-bound |
| Other resources and models | Existing schemas and profiles; no new device, provider, concurrency, lifecycle or thresholds | Existing profiles | Existing config sweep and refusal tests | configurable |

- **Progress 1:** `Storage.open` precedes `run_fit` provenance reads; scenario rows contain only the gold fingerprint. Production must remain refused until a committed binding and pre-write validation exist. Next build the validator-backed ingestion preflight and red-first synthetic tests; the parallel validator has not been merged.

- **Progress 2:** Added an isolated, read-only ingestion preflight and synthetic validator-double tests for reviewed digest equality, configured source selection and user annotators. It is not connected to a command or fit; the existing production refusal remains. Two limiter attempts waited for the sole shared slot and were interrupted before pytest started.

### Turn 3 configuration audit and checkpoint

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Manifest paths / reviewed digests | `validate_production_input` arguments; CLI not implemented | Nonempty paths, nonempty unique exact digest set; delegated validator must read and validate files | Command example not yet written | Synthetic tests planned for digest mismatch, duplicates and empty list; not run | configurable |
| Source ID and root | Existing `input.sources[].{id,root}` | Exactly one configured source and local root; delegated validator binds expected ID and snapshot | Existing source profile | Synthetic source and root forwarding/refusal tests; not run | configurable |
| Snapshot identity and data root | Explicit function arguments; CLI not implemented | Passed to validator for equality and containment | No command example yet | Forwarding test planned; not run; validation awaits validator | configurable |
| User labels | Manifest `items[].labels.annotator` | Every returned item must say `user`; empty set refused | Synthetic fixtures | Non-user refusal test; not run | safety-bound |
| Other fit/profile/model settings | Existing schemas; fit/loader not changed | Existing production refusal remains | Existing examples | Build suites not run | configurable |

The audit is incomplete and blocks acceptance. Decisions A and B are recorded in `docs/implementation-notes.md` as PM decisions pending user review. No guide or stage documentation was changed because no ingestion command exists yet. `configs/curation.dev.fitted.yaml` SHA-256 remains `1B74E25198989C328486F9ABDE6A1E88F48994636CFBB4556882501134A491E5` (`Get-FileHash`).

**Checks actually performed:** `ruff check --no-cache` on the two new Python files: `All checks passed!`; `ruff format --check` on them: `2 files already formatted`. The first format check found one unformatted function signature, which was fixed. `mypy --no-incremental --cache-dir .tmp/codex-run/pfit1-8d2d69f652/tmp/mypy` on the two files: `src\\curation\\ground_truth\\production_ingestion.py:12: error: Skipping analyzing "curation.ground_truth.production_provenance": module is installed, but missing library stubs or py.typed marker  [import-untyped]`; `Found 1 error in 1 file (checked 2 source files)`. The validator file is absent, as expected until the parallel branch is merged. Import-origin check resolved to this worktree's `src/curation/__init__.py`.

**Tests and mutations:** `not_run`: two `test_slot.py` invocations waited for the single occupied slot and were interrupted; pytest never started, so no red-first or green result exists. Required configs sweep, profile importers, digest pins, full importing suites, evidence/hash probes and eight mutants are also `not_run`. GPU, paid calls and live data are `not_run` by scope. The initial test command did not explicitly set `TEMP`/`TMP`; no pytest process started. The second used project-local temporary paths.

**Cleanup:** Stopped both waiting test sessions and removed the empty `.tmp/b` directory. A mypy cache directory exists under `.tmp/codex-run/pfit1-8d2d69f652/tmp/mypy` and was not recursively inspected or removed because this task forbids recursive `.tmp` scans; PM may clean the owned scratch. No Git write. Scoped `git status --short`: modified `docs/implementation-notes.md`, this task file; untracked `src/curation/ground_truth/production_ingestion.py`, `tests/ground_truth/test_production_ingestion.py`.

**Remaining and risks:** Must connect an ingestion command, commit and revalidate source/label-to-scenario provenance, implement production fit/evidence/overlay/loader/resume and example profile, write all remaining tests and docs, complete the audit, obtain high-risk reviews and run the required checks. In particular, the existing builder records `split_strategy` from its own settings whereas the manifest supplies splits: the integration must establish their true correspondence without falsely labelling a manifest split as builder-generated. The user-provided digest is only an attestation aid, not identity authentication. The unfinished helper must not be treated as a working production feature.

### Turn 3 worker completion

- [x] **Changes:** Added a validator-backed preflight helper and synthetic tests; recorded the two pending PM decisions in implementation notes.
- [x] **Checks:** Ruff check and format pass; mypy fails on the absent parallel validator; pytest and mutation checks did not start because the test slot was occupied.
- [x] **Cleanup:** Stopped waiting test processes and removed the empty test directory; mypy scratch remains as noted above.
- [x] **Remaining:** Merge the validator, finish ingestion and production provenance binding end to end, then run tests, docs, configuration audit and high-risk reviews. Production fit remains refused.

## Turn 2: manifest contract

### Step 0

- **Unknowns and failure modes:** Existing label vocabulary, occurrence identity, split semantics, JSON bounds and data-root rules must be verified; mismatched bytes, ambiguous labels, duplicate keys, path escape, stale snapshots or mixed origins must fail closed. Provenance hashes cannot prove attestation truthfulness.
- **Questions:** None currently blocking: decision 621 supplies the provenance and attestation product meaning. If source evidence exposes a material ambiguity, report it rather than inventing semantics.
- **Plan:** (1) In progress: inspect current schemas, builders, readers, parser helpers and decisions. (2) Define an exact versioned manifest and validation interface, mapping fields to existing columns. (3) Add the contract index, synthetic red-first tests and configuration impact; verify the scoped files and stop for PM review.

- **Progress:** Existing scenario rows bind `(scenario_id, relative_path)` to `source_occurrence_id`; `gold_fingerprint` alone does not certify real-crawl origin. `storage/state.py:82-124` demonstrates canonical JSON, duplicate-key refusal and bounded parsing; next specify an independent versioned manifest and consumer boundary.

### Validator interface — implementation contract for both builders

The only public module is `curation.ground_truth.production_provenance`. These signatures are normative for the build; `Path` is `pathlib.Path`. Error class is the existing `curation.ground_truth.errors.GroundTruthError`; all parse, I/O and validation failures are translated into it with field/path context and no writes. Frozen classes use tuples rather than mutable collections, no default values, and all string values retain input code points. Type aliases: `Sha256 = str` (`sha256:` and 64 lowercase hex); `Outcome = Literal["keep", "reject", "no_match"]`; `Split = Literal["dev", "test"]`; `Certainty = Literal["gold_exact", "gold_partial"]`.

```python
@dataclass(frozen=True, slots=True)
class Labels:
    task: Literal["concept"]
    expected_outcome: Outcome | None
    forbidden_outcomes: tuple[Outcome, ...]
    expected_tags: tuple[str, ...]
    known_present_tags: tuple[str, ...]
    unknown_tags: tuple[str, ...]
    label_certainty: Certainty
    annotator: str

@dataclass(frozen=True, slots=True)
class Item:
    relative_path: str
    content_sha256: Sha256
    labeller: str
    split: Split
    split_group: str
    labels: Labels

@dataclass(frozen=True, slots=True)
class ProductionManifest:
    schema_version: Literal[1]
    source_id: str
    snapshot_id: str
    sampling_method: str
    population_count: int | None
    sample_count: int
    attestation_who: str
    attestation_when: str
    attestation_statement: str
    attestation_confirmed: Literal[True]
    items: tuple[Item, ...]
    canonical_bytes: bytes
    production_provenance_digest: Sha256

@dataclass(frozen=True, slots=True)
class ValidatedProductionInputs:
    source_id: str
    snapshot_id: str
    source_root: Path  # resolved absolute local directory
    manifests: tuple[ProductionManifest, ...]  # sorted by digest
    items: tuple[Item, ...]  # sorted by relative_path, Unicode code-point order
    provenance_digests: tuple[Sha256, ...]  # sorted, unique

def parse_manifest(data: bytes) -> ProductionManifest: ...

def validate_manifests(
    manifest_paths: tuple[Path, ...], *, project_root: Path, data_root: Path,
    source_root: Path, expected_source_id: str, expected_snapshot_id: str,
) -> ValidatedProductionInputs: ...
```

`parse_manifest` is pure: bounded strict UTF-8 JSON, field and within-document cross-field validation, canonical bytes and digest, but **does not** verify files, root containment, labeller independence or actual user identity; its return is not authority for production fitting. `validate_manifests` requires a nonempty set of unique local manifest paths; resolves project/data/source roots and all manifest and item paths, requires manifest and source roots inside project or configured local data root and items inside source root, compares every source byte hash, verifies expected source/snapshot, and validates duplicates, path collisions, group/content split consistency across the complete batch. It returns no mutable mappings and performs no writes. It opens files read-only, refuses URI roots, regular-file failures, malformed data, race-induced read errors or digest mismatches. Source byte changes during reading are detected by hashing the opened content and by the caller's mandatory revalidation at commit; the validator does not promise an atomic snapshot. Relative path arguments resolve against `project_root`, not the shell working directory; `data_root` and `source_root` must be explicit, never inferred from manifest strings. `source_root` must be associated with `expected_source_id`/snapshot by the caller's trusted configuration; the validator only compares the manifest's text. `source_root` and `data_root` may be the same directory. No class or digest is proof of attestor identity or gold quality.

**Ingestion boundary:** An ingestion caller independently verifies user attestation and gold-label eligibility, then calls `validate_manifests` on the entire input set and records the exact digests, source mapping and labels transactionally. It must re-read/revalidate at commit or use an immutable verified snapshot. A caller cannot authorize production merely from `parse_manifest`, a hand-constructed dataclass, the presence of a `confirmed` field, an `origin` profile value, or matching text in an evidence record. A production fit must validate committed scenario-to-source lineage and all inputs before writes, not assume a prior `ValidatedProductionInputs` remains fresh. Different production sources must be validated per source and jointly checked for content/split leakage; dev/unknown sources are never mixed. The parser cannot establish user identity or whether labels meet the existing gold standard; until ingestion can establish both, reject and leave affected fit keys unfitted.

### Consumers and configuration impact

| Consumer | Interface item and obligation |
|---|---|
| Ground-truth ingestion / `build.py`, `tables.py` | `validate_manifests`, `ValidatedProductionInputs.items` and each `Labels`: bind source occurrence, exact label, digest and scenario derivation; preserve actual annotator and construction-only transforms. |
| `fit/inputs.py`, `fit/run.py` (b, e) | Consume committed bindings and `provenance_digests`; reject missing, stale, dev/mixed or unsupported provenance per result before writes; hash affected production shard inputs without changing dev hashes. |
| `fit/evidence.py`, `fit/overlay.py`, `profile/rules.py` (c, d) | Bind each production record to its sorted digests and evidence hash; preserve per-record value, origin, model and artifact checks and decision-355 dev path. Record verification must not assert manifest digest proves a truthful crawl or gold. |
| CLI/profile and importers | Carry a source selected by existing configuration; no origin selector. Confirm attestation through the ingestion flow and refuse before writes when not established. |

| Value | Proposed schema / validation | Example | Override and refusal tests |
|---|---|---|---|
| Manifest location | No new profile key specified in this contract; an ingestion input path is passed to the validator by the caller, resolved inside project/local data root. Exact CLI or key and its existing source-profile mapping are deferred to the ingestion design, not guessed here. | Synthetic project-local manifest fixture; future example profile only if a profile key is introduced. | Ingestion builder must test a non-default path with a changed digest and reject missing, escape, bad link, inaccessible and unsupported URI paths. |
| Source root / id and snapshot | Existing configured source selection must bind explicit source id and root; snapshot id and manifest content are user evidence. Source root is confined to project or local data root in v1. | Synthetic source fixture. | Override id/root/snapshot and observe actual validated item; refuse mismatch, missing and escapes. |
| Parser constants | `schema_version=1`, maximum 16 MiB per manifest, depth 8: bounded protocol/parser values, not configurable deployment choices. Multiple documents allow larger sets. | Contract v1. | Boundary, over-limit and multi-document tests below. |
| Fit settings, output paths, resources | No new choices specified; retain existing validated schemas and profiles. | Existing examples. | Existing config sweep, key-effect and refusal tests; none run in this turn. |

No new configurable profile key is introduced in this turn. If build requires one, its exact schema, requiredness, example profile, override and missing/invalid refusal tests must be added to configuration impact before runtime code. No network, GPU or model configuration is affected by this contract.

### Red-first validator tests (synthetic only)

1. Valid manifest produces the exact immutable structures and independently computed canonical SHA-256; alternate JSON whitespace/key order has the same digest, changed ordered list/item/attestation changes it.
2. Missing/extra/duplicate fields at every level, malformed UTF-8/JSON, BOM, trailing input, unpaired surrogates, nonfinite and floating values, invalid timestamps, schema versions, hashes and types all raise `GroundTruthError`.
3. Exact per-document 16 MiB and depth 8 boundaries, over-limit and deeply nested parser inputs fail safely; use duplicate-key / nonfinite strategy analogous to `storage/state.py:82-124` and `review/answer.py:40-79`.
4. Hypothesis, derandomized `ci` profile: arbitrary bounded bytes and nested JSON either yield a valid round-tripping canonical result or `GroundTruthError`, never an unexpected exception or write.
5. Missing/unconfirmed attestation, empty identifiers, invalid counts, unknown outcomes/certainty, duplicate tags, forbidden expected outcome and contradictory known/unknown tags refuse; multilingual labels round-trip verbatim.
6. Hash changes, missing/unreadable/nonregular images, paths containing traversal/absolute/drive/UNC/backslash and links escaping root refuse; inside-root links resolve according to contract.
7. Duplicate manifest paths/digests, duplicate occurrences including case collisions and unequal counts refuse; two distinct manifest documents for one snapshot validate as a batch.
8. Same bytes or same split group across dev/test, including across manifests, refuse; duplicate bytes on the same side with different occurrences remain valid.
9. Different expected source id/snapshot, manifest/source outside approved roots, and object URI refuse; independent non-default roots and source identities work.
10. `parse_manifest` performs no file I/O and cannot itself authorize production; `validate_manifests` never writes and detects a changed source on revalidation.
11. Gold-only, dev-plus-production, an unverified user attestation or uncertified label set and T-025 review-truth are refused by the integration caller before any output; fitting rows cannot silently change `annotator` to `user`.

### Turn 2 handoff

- **Current status:** REVIEWING. Contract and interface written; no runtime code or tests run. Build test sets from turn 1 remain required.
- **What was already done:** Compared `ground_truth/tables.py`, `build.py`, `fit/inputs.py`, `hooks.py`, `storage/state.py`, `review/answer.py` and `contracts/README.md`; documented parser and lineage boundaries. Decisions 620 and 621 are supplied in the assignment but were not found in the current `DECISIONS_INDEX.md`; treat the assignment as the source for 621.
- **What the next agent must do:** PM reads contract; validator builder implements the exact interface and red-first tests, and fit builder implements ingestion/lineage, binding and resume against it. Resolve concrete gold eligibility and user attestation verification in ingestion before enabling production, and add any necessary source path key to the audit before code.
- **What must not be repeated:** Treat a parser result, digest, self-asserted snapshot or `confirmed` boolean as verified identity or proof of production origin; mix development data or fit review-truth; overwrite the dev byte path.
- **Checks / cleanup:** Contract and task-file inspection only; tests, lint, `ruff format --check`, mutations, recall build/search are `not_run` (documentation-only turn; recall build writes outside scope). No scratch or processes created. No Git write. No test results claimed.
- **Noticed, not done:** No single shared bounded JSON helper was found; `storage.state.parse_state` and `review.answer` are existing patterns, not a reusable general-purpose manifest validator. `git grep -n test_json_depth -- tests tools/agent-workflow` found only brief-lint references, not a test definition; locate its actual owner before the build suite.

### Turn 2 worker completion

- **Changes:** Added `contracts/production-provenance.md`, one index line in `contracts/README.md`, and this interface and handoff.
- **Checks:** Read the cited schemas and parsers; counted 28 manifest field rows and checked the task section headings. Tests and lint are `not_run` for this contract-only turn.
- **Cleanup:** No scratch files or background processes created; no Git write.
- **Remaining:** PM review, validator implementation and tests, and an ingestion workflow that establishes user attestation and gold eligibility before a production fit.

## Step 0

**Unknowns and failure modes.** Existing ground-truth scenario provenance identifies a gold build, not whether its images originated in a real crawl. There is no existing fit-readable field that proves production origin. A label, configured path, fingerprint or `purpose: production` alone cannot establish this. Unverified or mixed sources, stale content/labels, improperly inherited dev records, a non-atomic publication or a stale resume could falsely release thresholds. Authenticating an externally supplied provenance assertion is a trust limitation, not something a hash can solve. Review-truth is evaluation-only (decision 402).

**Ranked product question (recommended default):** What evidence should establish that a labelled sample is from the real production crawl? Recommend a user-supplied, content-bound crawl-sampling and labelling manifest, linked to the actual source snapshot and labelled rows, with sample selection and labeler recorded; require explicit user attestation of its source at ingestion, never a fit origin switch. Do not assume the existing gold folder satisfies it. PM review is required before implementation of this unresolved contract.

**Plan (2–5 items).**
1. Done: trace fit, loader, input schemas and current evidence limits; map R-001, R-004, R-006, R-007, R-031 and R-040.
2. In progress: PM reviews the design and resolves the provenance contract and input construction feasibility.
3. Build turn only: create/import the agreed evidence-bound production inputs through the existing ground-truth and fit flow, implement strict production bindings and retain dev behavior.
4. Red-first synthetic tests, required config/digest/import suites, two independent high-risk reviews, delta fixes; finish when a production fit round-trips and all refusal, resume, audit and dev digest checks pass.

## Findings and proposed design

**(a) Provenance.** `ground_truth/tables.py:21-43,46-58` contains `source_occurrence_id`, `tier`, `annotator`, `split_group`, `config_hash` and `gold_fingerprint`, but no production-origin field; `ground_truth/build.py:293-302,409-414` writes a gold source and fingerprint; `fit/inputs.py:216-226,425-463` checks matching gold fingerprints and records them. None proves real-crawl provenance. Today CLI `fit/__main__.py:27-33,123-124` refuses *all* production profiles, including gold-only, and `overlay.py:39` writes dev. Proposed field read by fit: versioned committed scenario metadata `production_provenance_digest`, referencing a validated manifest with source snapshot/content identities, sample selection, label set and attribution, split/group and producer attestation; the builder/importer must derive it from validated source records, not a fit flag. Until a verified real-crawl source and labels are bound, refuse production and mixed/unverifiable inputs before writes. This is a proposed contract, not an existing field; its producer, user attestation and source-root identity require the ranked answer. Hashes prevent accidental mismatch, not deliberate fabrication. Synthetic transformations/benchmarks and silver cannot be promoted just by attachment to a production scenario; each adopted result must depend on qualifying source provenance and the existing family/label checks. Never fit T-025 `review_truth` (G-ground-truth.md:141-149).

**(b) Values.** Existing experiments can conditionally adopt `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below` (technical.py:158-166); `concepts.health.{coherence_rank_fraction,min_coherence}` (health.py:44-46,315); `dedup.near_dup.{phash_hamming_max,sscd_cosine_min}`, `dedup.possible_dup_band`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min`, `dedup.crop_copies.band` (dedup.py:73-81,273,445,620,727,790); router calibrator and cuts `router.{present_p_min,absent_p_max,absent_proto_cos_max,candidate_p_min,keyword_present_p_min}` and applicable reference keys (router.py:430-527,684-792); soft blur/compression/watermark/NSFW only with their own eligible, sufficiently labelled inputs and prevalence where required (soft.py:419-447,525-540,711; G-ground-truth.md:105-113). This is eligibility, not a promise of confirmation: existing dev/test split, confirmation, ownership, operating points and R-001 gates still apply. `router.candidate_strong_p_min` requires separately confirmed external and gold cuts on the same scale (fit/combine.py:1-12,148-187), not the standard fit alone. `integrity.min_side_px` is not produced (run-guide.md:52-54). S7 calibration and VLM cuts require labelled production-backend collection and independent calibration (gaps C/D; run-guide.md:190-196); no transfer from dev. `fit_from_bench` and gap H remain until server benchmarks; `fit_from_pilot` and unconfirmed/inapplicable GT/audit values remain sentinels (proposal.md:63-74). The run itself must not accidentally promote bench, constructed labels, or review-truth to production truth.

**(c) Overlay.** Existing CLI requires `--overlay` (fit/__main__.py:53,123-124). Proposed production chain: a separate generated `configs/curation.production.fitted.yaml` extends `curation.server.proposal.yaml`; a user's local deployment profile extends that overlay. Preserve the existing decision-355 dev-tested `curation.server.fitted.yaml` as a separate path: do not merge dev and production `fitted` blocks or silently inherit the `production_use` source. Require explicit, validated project-contained output file and production purpose, preserve header/marker, atomic writes, rollback and reload (N151:11-12,20-25; fit/run.py:564-618). No default output destination or automatic profile rewrite.

**(d) Loader.** `profile/model.py:1446-1456` already accepts the origin enum; remove only the unconditional production refusal (`rules.py:1049-1056`) after implementing the production checks. For either origin retain key validation, evidence existence, same origin and exact record values, embedding/dedup/VLM bindings, per-key one-to-one records and evidence ordering (`rules.py:835-885,1030-1048,1057-1112,1319-1375`). `_production_use` (`rules.py:1153-1185`) remains exact for dev-origin and must reject its use on production-origin records explicitly. Existing loader verifies evidence *existence*, not report bytes/hash (`rules.py:1319-1335`); do not claim otherwise. Proposed production records additionally bind a SHA-256 of the report bytes and canonical provenance manifest; verify each record, adopted status, manifest and source/label hashes without downgrading legacy dev. Persist compact, project-contained evidence sufficient for loading without access to private data; cross-check production eligibility per record on merge so a dev record cannot be retained under production. Hashes are integrity checks, not signatures; coordinated forgery remains a stated limitation (N151:17-23).

**(e) Resume.** `fit/run.py:132-150` computes each experiment shard's stage hash from format, experiment, rule revision and relevant settings view, and input digest from extracted inputs; `resume_check(STAGE, shard, stage_hash, input_digest)` gates reuse. Include production provenance manifest digest, validated source/label snapshots and any changed eligibility rules in each affected production shard's relevant digest; changing them invalidates only affected shards. Preserve the exact dev digest and serialization path. Test unchanged resume, changed provenance/labels/config recompute, partial-failure recovery, and independent shard reuse. Ground-truth scenario states also bind origin metadata and upstream content; never reuse dev shards as production.

### Planned build files

`src/curation/ground_truth/{tables,build, ...}.py` and appropriate import/CLI modules for the agreed provenance producer and versioned input contract; `src/curation/fit/{inputs,run,evidence,overlay,__main__}.py`; `src/curation/profile/{rules,model}.py` only if schema needs change; focused `tests/ground_truth/`, `tests/fit/`, `tests/profile/`, CLI tests; example production overlay and affected `docs/run-guide.md`, `docs/stages/G-ground-truth.md`, `docs/note/N151-fit-overlay-and-fitted-provenance.md`, contracts as needed. Exact producer/files depend on the answer; feasibility must be verified before editing. Narrow rejected alternative: allow a profile or CLI origin flag and copy a dev record; it cannot establish input origin.

### Research required before code

Read the chosen existing ground-truth import/build, storage state and schema versioning paths in full; determine whether they can consume an independently labelled real-crawl sample without treating gold-only rows as production. Verify sample/source/label joins, every experiment's actual input lineage, all producer-specific scenario and source classes, evidence publication/rollback, hash canonicalization and resolved path checks, dev/production inheritance and `production_use`, held cuts, `combine`, model/artifact provenance and storage resume. Verify installed external APIs only if newly used; no external API assumed in this design. Map every output key to its true input class and leave unsupported experiments at sentinels. Obtain the question's answer before claiming the proposed manifest establishes origin.

### Configuration impact

Existing `purpose`, `--overlay`, `fit.evidence_root`, `fit.report_root`, `storage.data_root`, scenario IDs, fit settings, `fit.operating_points`, source and model/artifact choices remain validated in their existing profile/CLI schemas; their values and effects must be inventoried against `curation.profile.model` and existing settings before code. No new origin flag or default. Proposed new *artifact schema* field `production_provenance_digest` is derived, not user-set configuration; its strict digest and reference validation, canonical serialization and missing/changed refusal need tests. A user-selected manifest/input path may be needed in the existing ground-truth import interface: exact key/CLI form is unresolved; if introduced, require strict project/data-root path validation, a synthetic example profile, a non-default override effect test and missing/invalid/traversal refusal tests. No new model, provider, device, GPU, concurrency, cost, retry, timeout or lifecycle choice is proposed. `fitted.origin` is an existing generated schema key, not user configuration. Do not approve runtime work until all affected configuration rows and literals are inventoried.

### Pre-mortem

| Failure | Consequence | Guard and red-first probe |
|---|---|---|
| Dev scenario relabelled production | False evidence | Recompute lineage and reject changed origin and forged/missing manifest binding |
| Gold-only input | Dev set masquerades as crawl | Reject before overlay/report write |
| Mixed dev and real inputs | Contaminated cut | Per-result lineage and source eligibility, reject unsupported mixes |
| Source or labels change | Stale result resumes | Hash source/labels/manifest into relevant shard state, mutate each |
| Wrong backend/family | Miscalibrated S7 or self-label | Preserve backend and scorer-family checks; missing production calls leave sentinel |
| Production and dev records merged | Origin laundering | Validate every retained record and origin; preserve decision-355 separate chain |
| Interrupted write | Overlay points to stale evidence | Atomic publication/rollback, failure injection |
| Hash treated as authentication | Fabricated origin accepted | Record trust/attestation and limitations; no claim of cryptographic proof |
| Partial experiment confirmation | Unsafe cutoff | Preserve fit ownership, holdouts and status checks; sentinel on unconfirmed |
| Changing dev serialization | Existing fits or pins break | Pin original overlay bytes and shard digest suites |

### Red-first tests (12; synthetic fixtures only)

1. Dev overlay origin relabelled production is refused.
2. Production fit on gold-only inputs is refused before writes.
3. Production fit with valid synthetic representation of eligible lineage writes and loads identical values.
4. Pin and compare the pre-change existing dev overlay byte SHA-256 `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5` (`configs/curation.dev.fitted.yaml`, measured this turn); additionally exercise a generated dev overlay byte comparison using a stable fixture.
5. Missing, mismatched, mixed, stale or tampered provenance/source/label identities are refused.
6. Changed production record origin, value, report bytes, keys, evidence ordering, missing report or non-adopted result is refused.
7. Multiple production records merge only with compatible per-key lineage; dev `production_use` remains exact.
8. Backend/model/scale/family mismatch and review-truth input never adopt a VLM or other cutoff.
9. Unconfirmed, missing inputs, benchmark and pilot keys remain sentinel, and existing operating points remain respected.
10. Unchanged production stage/shard/config/input resumes; changed lineage, label or relevant config reruns affected shards only.
11. Interrupted report/overlay publication rolls back and no partially bound profile loads.
12. Manifest path non-default override takes effect and missing, invalid, outside-root and traversal paths are refused, if a new configurable path is needed.

Build test sets touched: configs sweep and profile importers (new profile/schema/rules); `test_config_key_effect` (any new configurable source); `test_evidence_hash_scopes` (new production-only lineage and evidence hash scope); `test_json_depth` (new bounded manifest/record parser); digest-pin suites (dev unchanged and production selective invalidation). Run all requested sets, focused suites, linters and required mutation tests through the prescribed test slot in the build turn.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Existing origin input | ground_truth/tables.py:21-58; fit/inputs.py:216-226,425-463 | raw | Gold fingerprint and labels carry no real-crawl origin proof | source-verified |
| Existing binding | profile/rules.py:835-885,1026-1056,1319-1375; N151:11-23 | raw | Same origin, values and per-record keys; report exists, its bytes are not hashed | source-verified |
| Scope and excluded truth | proposal.md:63-74; G-ground-truth.md:105-113,141-149; run-guide.md:184-196 | raw | Production origin, backend calibration and server benchmarks are separate; review truth is evaluation-only | documented |
| Decisions 55, 61, 71 | tasks/archive/DECISIONS_INDEX-2026-11-15.md:61,67,77 | raw | Silver is checked against gold and paid calls require a user budget; dev first and user runs server; thresholds require experiments and committed evidence | documented |
| Existing resumption | fit/run.py:132-150 | raw | Experiment shard hash and extracted input digest control reuse | source-verified |
| Proposed manifest | No existing producer shown | design | Attestation and bound provenance need a product decision and implementation | assumption |

### Configuration audit (design only; build must complete and run tests)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Production provenance source | Proposed manifest path, form pending | Must resolve within permitted root; verify digest, source, labels, attestation | Planned synthetic example | Test 12 planned; not_run | configurable |
| Origin | Existing generated `fitted.origin`, scenario provenance | Enum and per-record lineage, no user origin flag | Planned production overlay | Tests 1–3, 5–7 planned; not_run | protocol-bound |
| Overlay and evidence paths | Existing `--overlay`, `fit.evidence_root`, `fit.report_root` | Existing path/schema rules plus project containment | Planned production overlay | Existing path override/refusal plus test 11; not_run | configurable |
| Fit resource/model/settings | Existing profile and settings | Existing validators and model bindings preserved | Existing profiles | Existing config sweep and override/refusal; not_run | configurable |
| Resume identity | Existing stage and shard hash | Production lineage bound, dev digest unchanged | Synthetic fixture | Tests 4 and 10; not_run | protocol-bound |

## Completion report

- **Work completed:** Step 0 and design in this task file only; no runtime changes.
- **Result and evidence:** read-only source/document inspection; SHA-256 of existing dev overlay via `Get-FileHash configs/curation.dev.fitted.yaml -Algorithm SHA256`. No tests, lint, format, mutants, GPU, network or live data: not_run, design-only scope.
- **Important changes and reasons:** No existing field proves production origin; manifest is an unapproved proposed contract, not a working source.
- **Problems, risks and remaining work:** Product question and PM review pending; `recall.py build/search` not_run because build writes outside the sole authorized task file. Exact full config inventory and experiment-by-experiment origin map remain for build. Git status reported inaccessible `.secrets/` and a deleted README entry; no secret was intentionally opened and no Git write occurred.
- **Noticed, not done:** the current evidence report itself is not hash-verified by the loader; the production proposal addresses this only for new records.

## Handoff

- **Current status:** REVIEWING — Step 0 complete; implementation not started.
- **What was already done:** Source-backed design, 12 planned synthetic tests, 9 pre-mortem rows and baseline overlay digest.
- **What the next agent must do:** PM resolves provenance question, reads Step 0 and approves build; complete research/configuration audit, then implement and obtain high-risk reviews.
- **What must not be repeated:** Never relabel dev/gold inputs as production, use review-truth for fitting, treat a hash as independent proof, or change dev checks/digests.

### Turn 1 worker completion

- **Changes:** Wrote the Step 0 design, provenance question, configuration impact, pre-mortem and planned synthetic tests in this task file only.
- **Checks:** Inspected the cited source and documents and measured the existing dev overlay SHA-256. Tests, lint, format, mutations and recall build/search are `not_run` for this design-only scope.
- **Cleanup:** No scratch files or processes were created; no Git write was performed.
- **Remaining:** PM review and a product decision on production provenance precede implementation; complete the detailed build research and configuration audit, tests and high-risk reviews.

---

## Copied task template

# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `../../.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

---

## Part V: validator (agy)

### Step 0

- **Unknowns and failure modes:**
  - JSON parser hazards: UTF-8 BOM, trailing data, duplicate keys at nested levels, floats/NaN/Infinity, unpaired surrogates, NUL bytes, depth > 8 causing recursion errors, and >16 MiB inputs causing unbounded memory allocation.
  - Path and filesystem hazards: Windows vs POSIX path handling (`C:`, `\\`, UNC paths, case-insensitive collisions on Windows/macOS vs case-sensitive Linux), URI-like `Path` objects (`s3://...` normalized by `pathlib` to `s3:/...`), relative paths resolved against `cwd` instead of `project_root`, symlinks escaping approved roots, non-regular files (directories/FIFOs/devices), and mid-read byte changes.
  - Contract ambiguities:
    1. `relative_path` case collisions on case-sensitive host filesystems (e.g. Linux): stricter reading always rejects case-folded collisions (`casefold()`) across the snapshot (matching `curation/storage/keys.py:check_case_collisions`), plus resolved host-path collisions.
    2. `data_root` when passed as a relative path: must resolve inside `project_root` (per `AGENTS.md` section 6), whereas an absolute local `data_root` may lie outside `project_root`. `data_root` need not pre-exist if unused, unless it exists as a non-directory.
    3. `expected_tags` uniqueness: checked by exact code-point spelling (matching contract line 40 for `known_present_tags`/`unknown_tags` disjointness and verbatim preservation), rather than folded comparison.
    4. JSON depth 8 bound: root object is depth 1, each nested `{` or `[` adds 1 (ignoring brackets inside JSON strings); valid v1 manifests reach depth 5, and depth 8 is accepted by the depth bound before schema validation while depth 9+ fails the depth check immediately.
- **Questions:** None blocking (decision 619 approves implementation; decision 621 and `contracts/production-provenance.md` define the v1 contract; strict readings chosen above are reversible and documented).
- **Plan:**
  1. Inspect `contracts/production-provenance.md`, `tasks/active/T-022P-production-fit.md` interface, `errors.py`, `tables.py`, `plan.py`, `split.py`, `fspath.py`, `storage/state.py`, `review/answer.py`, and `tests/ground_truth/conftest.py`.
  2. Write `tests/ground_truth/test_production_provenance.py` covering items 1–10 and the validator-enforceable subset of item 11 (including Hypothesis `ci` profile property tests).
  3. Implement `src/curation/ground_truth/production_provenance.py` with the exact normative dataclasses, `parse_manifest`, and `validate_manifests`, reusing `curation.fspath` and the duplicate-key/non-finite patterns.
  4. Document literal classifications, configuration impact/audit, and truthful `not_run` status for commands/mutants in this section; fix any issues reported by backend `pytest`/`ruff`/`mypy`.
- **Finish line:** `src/curation/ground_truth/production_provenance.py` and `tests/ground_truth/test_production_provenance.py` pass backend `pytest`, `ruff`, and `mypy`, and this section records all literal classifications, ambiguity readings, and results.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Contract & 28 fields | `contracts/production-provenance.md:1-54` | raw | 28 required fields, 16 MiB, depth 8, canonical JSON SHA-256, read-only & containment rules | documented |
| Normative signatures | `tasks/active/T-022P-production-fit.md:13-73` | raw | Exact frozen dataclasses, types, `parse_manifest`, `validate_manifests`, `GroundTruthError` | documented |
| Label vocabularies | `src/curation/ground_truth/tables.py:1-96`; `plan.py:25-33`; `split.py:18` | raw | `tables.py` defines schemas only (no vocab constants); `plan.py` and `split.py` define `TASK_CONCEPT`, `KEEP`, `REJECT_NO_MATCH`, `GOLD_EXACT`, `GOLD_PARTIAL`, `DEV`, `TEST` | source-verified |
| Duplicate-key & non-finite JSON | `src/curation/storage/state.py:82-124`; `src/curation/review/answer.py:40-79` | raw | `object_pairs_hook` raises on duplicate keys, `parse_constant` rejects `NaN`/`Infinity`/`-Infinity`, size checked before decode | source-verified |
| Path resolution & containment | `src/curation/fspath.py:1-58`; `src/curation/ground_truth/build.py:68-80` | raw | `fspath.resolve` strips `\\?\` prefix; `fspath.is_under` checks containment using `normcase` | source-verified |
| Hypothesis profile | `tests/ground_truth/conftest.py:23-37` | raw | Loads derandomized `ci` profile (`max_examples=60`, `deadline=None`, `HealthCheck.function_scoped_fixture` suppressed) | source-verified |

### Configuration impact

None: this validator module introduces no profile key, schema, model, provider, device, resource, concurrency, timeout, or lifecycle setting. Protocol bounds (`schema_version=1`, `16 MiB`, depth `8`, `sha256:`) are fixed by `contracts/production-provenance.md`.

### Steps

- **Step 1 (research & Step 0):** Read contract, normative interface, `errors.py`, `tables.py`, `plan.py`, `split.py`, `fspath.py`, `storage/state.py`, `review/answer.py`, and `tests/ground_truth/conftest.py`; wrote Step 0 and chose stricter readings for case collisions, relative `data_root` containment, exact-spelling tag uniqueness, and depth-8 boundary.
- **Step 2 (red-first tests):** Created `tests/ground_truth/test_production_provenance.py` (1139 lines, 15 test functions covering red-first items 1–10 and validator-enforceable item 11, including 3 Hypothesis `@given` tests on the `ci` profile).
- **Step 3 (implementation):** Created `src/curation/ground_truth/production_provenance.py` (693 lines) implementing `Labels`, `Item`, `ProductionManifest`, `ValidatedProductionInputs`, `parse_manifest`, and `validate_manifests` with strict UTF-8/depth/size/duplicate-key/non-finite parsing, canonical JSON SHA-256, `fspath` containment, and read-only streaming verification.
- **Step 4 (audit & handoff):** Recorded literal classifications, configuration audit, and truthful `not_run` status for commands/mutants below.

### Retained literal classification

| Literal / Symbol | Value | Class | Reason |
|---|---|---|---|
| `SCHEMA_VERSION` | `1` | `protocol-bound` | Contract v1 `schema_version` (`contracts/production-provenance.md`) |
| `MAX_MANIFEST_BYTES` | `16 * 1024 * 1024` | `protocol-bound` | Per-document 16 MiB parser bound (`contracts/production-provenance.md`) |
| `MAX_JSON_DEPTH` | `8` | `protocol-bound` | Per-document nesting depth bound (`contracts/production-provenance.md`) |
| `MAX_INT64` | `9223372036854775807` | `protocol-bound` | Signed 64-bit integer upper bound (`contracts/production-provenance.md`) |
| `SHA256_PREFIX` / `_SHA256_RE` | `"sha256:"`, `\Asha256:[0-9a-f]{64}\Z` | `protocol-bound` | Content hash and digest wire format (`contracts/production-provenance.md`) |
| `_UTF8_BOM`, `_WHEN_RE`, `_URI_PATH_RE` | `b"\xef\xbb\xbf"`, ISO-UTC pattern, scheme regex | `protocol-bound` | UTF-8 no-BOM, Gregorian UTC timestamp, and object-URI refusal rules |
| Field sets (`_ROOT_KEYS`..`_LABEL_KEYS`) & enum literals | 28 field names, `"keep"`, `"reject"`, `"no_match"`, `"dev"`, `"test"`, `"gold_exact"`, `"gold_partial"`, `"concept"` | `protocol-bound` | Exact v1 manifest schema and `labels_gt` vocabularies (reusing `.plan` and `.split` constants where defined) |
| `_HASH_CHUNK_BYTES` | `1 << 20` (1 MiB) | `artifact-bound` | Streaming SHA-256 read buffer size (matches `curation/ground_truth/gold.py:_CHUNK`) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Parser limits & v1 schema (`schema_version=1`, 16 MiB, depth 8, `sha256:`) | N/A (fixed contract constants; no profile key) | Strict size/depth/BOM/UTF-8/duplicate-key/float/type/schema checks | Synthetic fixtures in `test_production_provenance.py` | Boundary + over-limit/refusal tests written (`not_run` by agent; backend runner executes) | `protocol-bound` |
| Snapshot roots & manifest paths (`project_root`, `data_root`, `source_root`, `manifest_paths`) | Caller-supplied `Path` arguments | URI refusal, link-resolved `fspath.is_under` containment, regular-file & streamed hash checks | Non-default external `data_root` + `source_root == data_root` fixture in test 9 | Non-default root override + outside-root/URI/traversal/hash-mismatch refusal tests written (`not_run` by agent) | `configurable` (caller-passed) |

### Checks and mutations

- **Agent command execution:** `not_run` (forbidden by task constraints; backend executes `pytest`, `ruff`, and `mypy` on the two files after turn completion).
- **Mutation checks (5 targets):** `not_run` (command execution disabled in this runner). The 5 required conditions are explicitly covered by tests in `tests/ground_truth/test_production_provenance.py`:
  1. Depth bound (`MAX_JSON_DEPTH = 8`): `test_size_16mib_and_depth_8_boundaries` (depth 8 passes depth check, depth 9 and 2000 fail with `"depth"`).
  2. Size bound (`MAX_MANIFEST_BYTES = 16 * 1024 * 1024`): `test_size_16mib_and_depth_8_boundaries` (exact 16 MiB passes, 16 MiB + 1 byte fails in both `parse_manifest` and `validate_manifests`).
  3. Cross-split check (`content_sha256` & `split_group`): `test_cross_split_bytes_or_group_refuse_and_same_side_dups_allowed`.
  4. Containment check (`fspath.is_under` on manifests, `source_root`, `data_root`, items): `test_symlinks_inside_and_escaping_roots`, `test_source_snapshot_containment_uris_and_non_default_roots`.
  5. `attestation.confirmed is True` check: `test_attestation_counts_tags_and_multilingual_verbatim`.

### Completion report

- **Work completed:** Implemented `src/curation/ground_truth/production_provenance.py` and `tests/ground_truth/test_production_provenance.py` to the normative contract and interface, and recorded Step 0, research evidence, literal classifications, and configuration audit in this section.
- **Result and evidence:** Files written and reviewed statically against `contracts/production-provenance.md`, `tasks/active/T-022P-production-fit.md`, `curation/fspath.py`, `curation/storage/state.py`, and `curation/review/answer.py`. Runtime `pytest`/`ruff`/`mypy` and the 5 mutation probes are `not_run` by this agent (pending backend runner).
- **Important changes and reasons:** Reused `curation.fspath.{resolve,is_under}` for cross-platform path containment and `.plan`/`.split` constants for label/split vocabularies (`tables.py` defines schemas only). Chose stricter readings for case-folding collisions across all OSes, relative `data_root` containment inside `project_root`, exact code-point uniqueness in `expected_tags`, and depth-8 acceptance before schema checks.
- **Problems, risks and remaining work:** Backend runner must verify `pytest`, `ruff`, and `mypy`; 5 mutation probes and Test 11 ingestion-caller refusals remain for the integrator/ingestion builder.

### Handoff

- **Current status:** IMPLEMENTED (pending backend `pytest`/`ruff`/`mypy` verification and integration).
- **What was already done:** Normative dataclasses, `parse_manifest`, `validate_manifests`, and synthetic red-first tests (1–10 + validator-enforceable 11) written.
- **What the next agent must do:** Run `pytest tests/ground_truth/test_production_provenance.py`, `ruff`, `mypy`, and the 5 mutation probes; wire ingestion caller checks (Test 11: gold-only, dev-plus-production, unverified attestation, uncertified label set, T-025 review-truth refusal).
- **What must not be repeated:** Do not change normative signatures/field order, rewrite `annotator` to `user`, accept `parse_manifest` alone as production authority, or weaken URI/containment/depth/size bounds.




