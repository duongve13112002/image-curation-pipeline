# Agent Task and Configuration Audit Template

## Post-merge fix

### Step 0
- Unknowns: subprocess imports depend on inherited paths and working directory; the shared test slot may delay verification. No questions: the brief specifies the correction.
- Plan: give the child an explicit checkout-root working directory and import environment, audit related tests, then run the policy test from a different directory with `PYTHONPATH` removed and run static checks. In progress: test fix. The failure blocks the requested test suite and is a must-fix (R-001/R-015, decision 613).
- Configuration impact: none; test-only change, no runtime, profile, schema or settings changes. Research: `pyproject.toml` declares pytest `pythonpath = ["src"]`; the child does not inherit pytest's in-process `sys.path`. Scoped search of all `tests/decision`, `tests/flags` and `tests/concepts` Python files found this one subprocess invocation and no other new subprocess test.
- Fix: derive checkout root from `__file__`, set the child `cwd`, and prepend checkout `src` and `tests/decision` to its copied environment's `PYTHONPATH`, preserving any existing value. The ten-second subprocess timeout is unchanged.
- Unit verification: 94 passed in 4.51s through `python -B tools/agent-workflow/test_slot.py -- python -B .tmp/scfxpost/run.py` (both interpreters the brief's project venv). The temporary wrapper asserted that `PYTHONPATH` was absent, changed cwd to `tests/decision`, and invoked pytest via `runpy` with `test_s8_policy.py -p no:cacheprovider -q -rf --basetemp=<checkout>/.tmp/b`; it was removed after the run. The limiter ran from the checkout root. Package import origin was separately asserted at checkout `src/curation/__init__.py` before clearing the environment. Recorded pytest PID 78340 and limiter PID 66316 exited.
- Static checks: Ruff `All checks passed!`; `ruff format --check` `1 file already formatted`; mypy `Success: no issues found in 1 source file`; scoped `git diff --check` passed. Git status: modified task file and `tests/decision/test_s8_policy.py`; no commit.
- **Configuration audit:** no runtime/configuration change or retained runtime literals. **not_run:** config sweep, profile importers, profile key-effect and digest pins (test-only scope); GPU, paid calls and `apply --execute` (prohibited). Existing previous-turn `.tmp/b` and scratch cleanup limitation remains; this turn's wrapper was deleted.
- **Current status:** REVIEWING. **What was already done:** fix, scoped subprocess audit, 94-pass environment-independent run and static checks. **What the next agent must do:** review and integrate. **What must not be repeated:** assume pytest's in-process `sys.path` is inherited by subprocesses or access denied scratch targets.

## Review 3 (Claude, delta)

- P1 `src/curation/decision/policy.py:447-459`: `_compose` does not terminate on `cycle_same`: source `a`, four concepts, user-decided 0 parent 1, 1 parent 2, 2 parent 0, and 3 `same` as each of 0/1/2; own 0, confirmed candidates 1/2. Reviewer probe timed out at 30 seconds (exit 124), with parents 0->[2], 1->[0], 2->[1]. `find_contradictions` skips intra-same-class edges in the class-level cycle graph and reports `same_conflict`; `RelationGraph._gives_constraint` retains user-decided labels in that conflict, so a concept-level cycle survives. The plain cycle without `same` is flagged and does not hang. The property generator lacked `same` and source mixes.
- P3 accepted limit (decision 41): one-model explicit with `actions.nsfw_explicit: flag` writes `flag` while the classifier alone writes `uncertain`; the configured action is the user's policy, with no recall loss. No NSFW change in this round.

## Fix round 3

### Step 0
- Unknowns: decided edges in `same_conflict` and `label_conflict` may jointly form cycles; mixed sources and multiple sources affect filtering; test slots and isolated mutant imports may affect evidence.
- Questions: none; decision 624 approves this fix. The P1 is a must-fix for termination and R-001; the NSFW P3 is the explicit accepted limit above.
- Plan: audit effective graph and consumers; write timeout-bounded regression and properties, record red; suppress every edge on an effective concept-level cycle and add a selection guard with a proof; run specified suites, mutants, static checks and document the audit. In progress: red tests.

### Configuration impact
- Existing `concepts.add_parent_tag`, `concepts.max_tags`, candidate ranks and confirmed states govern S8 selection; tree labels and their source determine constraints. No profile/schema/settings, model, provider, path, device, concurrency or lifecycle setting changes. Selection guard derives solely from eligible concept count and is safety-bound.

### Root cause and class audit
- `graph.find_contradictions` contracts `same` classes and excludes intra-class edges from its class graph; `tags.RelationGraph` suppresses model labels in any contradiction but user/agent labels only for class-level `cycle`. Thus decided parent edges inside `same_conflict`, and decided edges retained in `label_conflict` or combinations of those, must all be audited together after source filtering. Mixed model/user edges can participate if the model edges survive the existing filter; suppressing all concept-level cyclic edges after that filter covers every source mix. `TreeRelations` constructs one graph per source, so cross-source edges do not exist. Unlabelled/same/related edges are not parent edges; `same` may hide a cycle, and related constraints stay unchanged.
- Consumers: S8 `TreeRelations.parents` and `allowed_together`, and public `RelationGraph.keep_compatible`. S6 `router.run.related_pairs_from_table` consumes labelled tables directly, drops only `related`, and does not call `RelationGraph`; production CLI passes no tree provider. Therefore suppressing parent constraints changes S8 and `RelationGraph` consumers, not S6 routing. `router.v4`, `decisions.policy.v11` and `flags.v5` are already unmerged; retain them.
- Added timeout-bounded `cycle_same` regression, mixed-source `same`/parent/child Hypothesis inputs, and an independent effective-graph acyclicity property. Red batch PID 45416 and slot PID 108004 are waiting for the shared slot; runtime bytes remain at 234eedda. Next capture red before the fix.
- Red on 234eedda: `test_concept_cycle_hidden_by_same_returns` failed at `tests/decision/test_s8_policy.py:407` because its owned subprocess timed out after 10 seconds; 1 failed in 16.24s. Evidence `.tmp/scfxf3/run3.log`. The slot waiter exited. Next apply the graph fix and independent guard.
- `RelationGraph` now removes all effective parent edges internal to each concept-level strongly connected component after existing contradiction/source filtering, retaining non-cyclic edges. `_compose` checks repeated kept states and an input-derived bound. Graph/guard regression tests and S3/S8 rules updated. The green/mutant batch started as PID 104528, slot PID 67808; next inspect `.tmp/scfxf3/run3.log`. Preliminary Ruff and mypy passed; test formatting needs the recorded one-line correction after the run.
- Green batch progress: past 58% without failure markers at the latest short log read; the requested full concepts/router union is slow. Runtime and selected test bytes are unchanged while it runs. Next: await the union and three mutants, then final static checks.
- Later progress read: around 67%, still no failure markers; full union continues slowly. Batch PID 104528 and its recorded slot PID 67808 remain owned; no other worker's process or lock has been touched.
- Green union: **1,712 passed in 2,970.17s**. Three scratch mutants killed: cycle-edge deletion disabled, child-edge orientation omitted, and the repeated-state/size guard disabled. Each loaded its named scratch file; log `.tmp/scfxf3/run3.log`. Only a formatting-only test edit followed the union; no rerun was needed for that whitespace change. Final Ruff `All checks passed!`, format `5 files already formatted`, mypy `Success: no issues found in 5 source files`; scoped `git diff --check` passed. Recorded PIDs 45416, 108004, 104528, 67808, 94900, 74780 and 60916 exited.

### Fix round 3 configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Tag selection and parent inclusion | `concepts.add_parent_tag`, `concepts.max_tags` via decision settings | Existing boolean and optional bounded integer validation | `configs/curation.example.yaml` | `test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured`, `test_a_bad_value_is_refused_with_its_key`, `test_a_missing_key_is_refused_and_never_defaulted`, final-set Hypothesis property; all in 1,712-pass union | configurable; relation labels protocol-bound |
| Effective concept relations | Source-local relation table and source-priority verdict merge | Existing labelled-pair/decision validation; effective parent cycles suppressed after prior contradiction filtering | Concept-tree profiles | `test_hidden_cycle_drops_only_cycle_edges`, `test_effective_parent_edges_are_acyclic_for_any_label_source_mix`, `test_concept_cycle_hidden_by_same_returns`, existing tree settings refusal tests; union | relation labels protocol-bound; cycle suppression safety-bound |
| Selection termination guard | Derived from eligible concept count; no configuration key | Repeated set or more than `2**n` changed scans raises an internal error | Not applicable | `test_selection_rejects_repeating_provider_state`; guard mutant killed | input-derived state bound safety-bound |
| Digest identities | `router.v4`, `decisions.policy.v11`, `flags.v5` | Immutable code identity; all are unmerged | Router/S8/S5 pin suites | Selected router, decision and flags suites passed; S6 reads raw `related` table and output cannot change from this parent-edge filter | artifact-bound |

### Fix round 3 handoff
- **Work completed:** `RelationGraph` drops all concept-level cyclic effective parent edges after existing source/contradiction filtering. `_compose` has repeated-state and `2**n` changed-scan guards. S3 and S8 docs describe the rules; mixed-source/`same` properties and bounded regressions added. S6 raw-related router output is unaffected.
- **Proof:** with n eligible concepts, assign each concept weight `(n+1)**depth` for a topological parent depth. A candidate admission adds positive weight and, if it replaces blockers, each blocker is a direct parent with smaller depth; one admitted weight exceeds the sum of at most n removed parent weights. Each changed scan strictly increases the sum, so it cannot revisit one of the at most `2**n` kept sets. Repeated-state/size checks fail clearly if a provider violates the assumptions.
- **Evidence:** red 1 failed at `tests/decision/test_s8_policy.py:407` (owned subprocess timed out, 234eedda); CPU union 1,712 passed and all three mutants killed, with static outputs and log above. Test expectations concern synthetic fixtures, not live model evidence.
- **Limits and cleanup:** configured one-signal NSFW flag P3 is an accepted limit per decision 41. No model-quality or performance claim. Prior exact-file scratch cleanup was policy-rejected; no retry. `.tmp/scfxf3/` contains the batch scripts, scratch mutants and cited logs; `.tmp/b` retains a pre-existing access-denied item. No recorded process remains.
- **Current status:** REVIEWING. **What was already done:** class audit, red, fix, tests, mutants, configuration audit and docs. **What the next agent must do:** independent delta review and authorized scratch cleanup. **What must not be repeated:** retry rejected cleanup, claim a live/GPU result, touch secrets or another worker's process/lock, or rerun unchanged union.
- **not_run:** config sweep, profile importers and profile key-effect test (no profile/schema/settings changes); GPU, paid calls, `apply --execute`, model-quality and performance runs. No known-content hash or CSAM screening exists (R-009).

## Review 2 (agy)

P2-a `src/curation/decision/policy.py:446-458` (C2 `_compose`): a displaced parent still blocks compatible `related` candidates before `parents_of_kept` drops it. Reproduction: `own=("a",1)` (Dog), confirmed `extras=[("a",0,0.95), ("a",2,0.90)]`, relations `(0,1)="parent"`, `(0,2)="related"`, `(1,2)` compatible; observed `kept=[("a",1)]` (Dog), expected Dog and Bird. Reviewer fix: re-filter `[own, *eligible]` with `allowed_together` after excluding displaced parents. Class: every place where a concept that will be displaced still takes part in blocking, ranking or counting.
P2-b `src/curation/flags/filters.py:233-244` and `:286-294` (C3 `_nsfw`): with `fitted=True` and `reject_requires_two_models=True`, a one-model explicit uses `f.uncertain` unconditionally while incrementing `capped_to_review`, contradicting line 272 (`action="review"`) and `docs/stages/S5-soft-flags.md:27`. Reproduction: `configs/curation.example.yaml:459` (`actions.nsfw_explicit="reject"`, `uncertain="flag"`), `nudenet_cuts={suggestive:0.4, explicit:0.7}`, classifier `nsfw_explicit` with `nudenet_explicit=0.2`: observed `flag` (no review), expected `review`; and with `actions.nsfw_explicit="flag"`, `uncertain="review"`, one model gives `review` but two give `flag` (one signal must never be stricter than two). Reviewer fix: cap `reject` to `review` only when the configured action is `reject`, otherwise keep the configured action. Class: every action mapping in `_nsfw` must be monotone (two agreeing signals never milder than one) and the counters must match the action actually taken.
P3 `src/curation/decision/policy.py:458-461` and `:557-558` (C2 `_decide`): a PRESENT own displaced by one confirmed child gives `len(kept)==1` but `reasons=("MULTI_CONCEPT",)`; emit `MULTI_CONCEPT` only when more than one concept is kept.

## Fix round 2

### Turn 2 Step 0
- Unknowns: effective relation graph contradictions and parent chains may change the shrinking examples; shared slots and scratch-only mutant imports may limit test evidence. No questions: approved scope and existing direct-child precedence apply.
- Plan: state and test final-set invariants with derandomized Hypothesis, capture red example, implement a terminating selection and document it, then run the selected suites and scratch mutants. In progress: property tests. Both P2 classes are must-fix under R-001/R-035 and the brief.
- Configuration impact: existing `concepts.add_parent_tag`, `concepts.max_tags`, and NSFW `actions`, `uncertain`, `reject_requires_two_models`, `nudenet_cuts` as audited below; no settings, schema, resource, provider, path or lifecycle change.
- Research: `tests/decision/conftest.py` loads derandomized `ci` with 60 examples; `_compose`, `_route_rules`, `TreeRelations`, effective `RelationGraph`, turn-1 report and existing tests read. Parent/child and related are incompatible pairs; cycles/contradictions are handled by the relation provider. No external API claim.
- Red properties: 1 failed, 1 passed in 2.12s (`.tmp/scfxf3/run2.log`); Hypothesis shrank to four concepts, confirmed 0/1/3, equal ranks, direct edges `0 parent 1`, `1 parent 3`. With no other edge, concept 0 is absent with no kept blocker; adding `0 related 3` instead leaves child 3 blocked solely by parent 1. The NSFW property passed. Both are must-fix selection-class defects; next implement final-set selection.
- Implemented repeated ranked scans: a concept enters only when compatible or its blockers are direct parents, which it then replaces; rescan to maximality. S8 docs updated. Batch PID 100696 / slot PID 3508 waits for the shared slot; Ruff passed, formatting and mypy identified test-only fixes pending after the batch. Pins remain unmerged v11/v5.
- Green union: 829 passed in 546.43s. All three scratch mutants failed the targeted properties: the survivor loses the `uncertain:high` label, the replacement loses direct-child precedence, and the new-construction mutant skips rescanning. Log: `.tmp/scfxf3/run2.log`. Next: type/format fixes and a small property rerun with both parent directions.
- Expanded the generator to both parent directions and corrected test typing/formatting; the permitted individual property rerun through `test_slot.py` passed (1 passed in 1.15s). Final static output: Ruff `All checks passed!`; `ruff format --check` `5 files already formatted`; mypy `Success: no issues found in 5 source files`. Scoped `git diff --check` passed. Recorded PIDs 64352, 55600, 100696, 3508, 97628, 99156 and 22604 exited.

### Turn 2 configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Parent selection and tag cap | `concepts.add_parent_tag`, `concepts.max_tags` | Existing decision settings validation | `configs/curation.example.yaml` | `test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured`, `test_a_bad_value_is_refused_with_its_key`, `test_a_missing_key_is_refused_and_never_defaulted`, new final-set property; union and corrected property rerun | configurable; relation labels protocol-bound |
| Explicit action, uncertain, detector cuts and agreement | `filters.nsfw.actions`, `uncertain`, `nudenet_cuts`, `reject_requires_two_models` | Existing flags settings validation | `configs/curation.example.yaml` | `test_explicit_agreement_action_is_monotone`, `test_s5_an_out_of_range_value_is_refused_with_its_key`, `test_s5_an_absent_key_is_refused_never_defaulted`, `test_s5_nudenet_cuts_refuse_missing_or_invalid_values`; union | configurable; action/signal labels protocol-bound, two-model cap safety-bound |
| Digest identities | `decisions.policy.v11`, `flags.v5` | Immutable code identity; both versions unmerged | S8/S5 digest pins | S8 and S5 stage/settings suites in union | artifact-bound |

### Turn 2 handoff
- **Work completed:** `_compose` now scans candidates in rank order, admits compatible concepts and replaces direct-parent blockers, repeating until maximal; S8 docs describe this. Property tests cover effective relation pairs, confirmed state, ranks, both parent directions, final compatibility/maximality, direct precedence, order and reason counts; NSFW action/counter property covers the three one-signal paths and the uncertainty label.
- **Result and evidence:** CPU unit/contract evidence only: red counterexamples and 829-pass green union plus 1-pass corrected property rerun as above; survivor, replacement and construction mutants killed 3/3 with scratch origin in `.tmp/scfxf3/run2.log`. Final static outputs and PIDs above. Pins remain v11/v5 because both are unmerged.
- **Problems and limits:** this is bounded randomized property evidence over 2–6 concepts, not a proof of arbitrary relation sets. Exact-file cleanup was previously rejected by shell policy; no retry was made. Task scratch, scripts and cited logs remain, as does the pre-existing access-denied `.tmp/b` item. No recorded process remains.
- **Current status:** REVIEWING. **What was already done:** fixes, properties, union, mutants and audit. **What the next agent must do:** independent review and authorized scratch cleanup. **What must not be repeated:** claim a GPU or live-model result, touch secrets or another worker's locks, or retry the policy-rejected cleanup.
- **not_run:** config sweep, profile importers and profile key-effect suite (no profile, schema or settings edit); GPU, paid calls, `apply --execute`, model-quality and performance tests. No known-content hash or CSAM screening exists (R-009).

### Worker completion (fix round 2, turn 2)

- [x] **Changes:** Reworked concept selection and S8 documentation; added randomized selection and NSFW action properties. Existing S5 fixes and unmerged digest pins remain.
- [x] **Checks:** Red property exposed two shrunk counterexamples; green union 829 passed; expanded property 1 passed; three mutants killed; Ruff, format and mypy passed.
- [x] **Cleanup:** All recorded PIDs exited. Scratch and `.tmp/b` remain due to prior rejected cleanup and pre-existing access-denied evidence, as detailed above.
- [x] **Remaining:** Independent review and authorized cleanup; no configuration keys changed.

### Step 0
- Unknowns: overlapping parent chains and related blockers may interact; detector-only, classifier-only and safe-cut paths may map actions differently; shared test-slot availability and Windows scratch cleanup may affect evidence.
- Questions: none; decision 624 approves this scope. P2s are must-fix for R-001/R-035; the explicitly requested P3 is fixed in the same change.
- Plan: audit all affected branches, write red regressions, then fix the class and documentation; run the requested green union, isolated mutants and static checks. Finish with recorded evidence and configuration audit.
- In progress: class audit and red tests.

### Configuration impact
- Existing `concepts.add_parent_tag` and `concepts.max_tags` in decision settings control parent tags and caps. Existing `filters.nsfw.level_map`, `actions`, `uncertain`, `reject_requires_two_models`, `nudenet_cuts` and safe cuts in flags settings control action mapping. Profiles and validation are unchanged; no model, provider, path, device, resource or lifecycle setting changes.

### Research and class audit
- Source at bd80781d, prior rounds in this task, S5/S8 docs and R-001/R-035 reviewed. Project-owned logic only; no external API claims.
- C2: the first selection permits direct parent pairs but allows a subsequently displaced parent to block a related concept. Selection, displacement, tag generation, max-tag truncation and reason counting are audited together; only surviving concepts should block and count.
- C3: classifier-only, detector-only, both-model and safe-cut action branches audited. The two fitted explicit one-signal branches use `uncertain` and increment the cap regardless of action; the unfitted classifier path already caps only reject. Safe-cut cap counts only actual reject-to-review changes.
- Red on bd80781d: limiter command selected the two policy tests and action matrix; 17 failed, 3 passed. Policy assertions at `tests/decision/test_s8_policy.py:379,361`; action/counter assertion at `tests/flags/test_s5_filters.py:322`. Worktree package origin confirmed. Next: fix all affected paths.
- The runtime and regressions are edited; `ruff check` returned `All checks passed!`, `ruff format --check` returned `4 files already formatted`, and mypy returned `Success: no issues found in 4 source files`. The green union and three scratch mutants are running in batch PID 93844, slot PID 88104; next inspect `.tmp/scfxf3/run.log`.
- Union completed: 844 passed, 1 failed in 561.41s. The one failure was my test expecting `(Dog, Bird)` while Bird also contributes canonical `Cat`; corrected the assertion. Mutants: count mutant killed; policy-block mutant invalid because the uncorrected assertion also fails on unmutated code; flags branch-removal mutant survived because the later common cap handles that case. Scratch imports were printed in the log. Next: permitted corrected-test rerun and report the remaining class concern.
- Corrected-test rerun: `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider tests/decision/test_s8_policy.py::test_displaced_parent_does_not_block_related_candidate -q -rf --basetemp=.tmp/b`: 1 passed in 0.74s (both interpreter paths were the project venv named in the brief). Static checks after correction: `All checks passed!`; `4 files already formatted`; `Success: no issues found in 4 source files`. Scoped `git diff --check` passed; recorded PIDs 93844, 88104, 75180, 112448 and 17752 are no longer running.
- Class concern, not yet experimentally verified: a child newly unblocked in the second pass may encounter a kept parent, because `allowed_together` rejects parent-child pairs. Example ordering: own child A displaces parent P; P initially blocks C; a different parent D precedes C and is compatible with A/P; C is a child of D. The second pass keeps D then blocks C. Further work must reproduce and address this case before calling the full class closed.

### Configuration audit (fix round 2)
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Parent selection and cap | `concepts.add_parent_tag`, `concepts.max_tags` | Existing decision settings validation | `configs/curation.example.yaml` | `test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured`; `test_a_bad_value_is_refused_with_its_key`, `test_a_missing_key_is_refused_and_never_defaulted` (union: 844 passed, one unrelated test-expectation failure) | configurable; direct relation labels protocol-bound |
| Explicit action, uncertain and agreement | `filters.nsfw.actions`, `uncertain`, `reject_requires_two_models`, `nudenet_cuts` | Existing flags settings validation | `configs/curation.example.yaml` | `test_explicit_agreement_action_is_monotone`, `test_s5_an_out_of_range_value_is_refused_with_its_key`, `test_s5_an_absent_key_is_refused_never_defaulted`, `test_s5_nudenet_cuts_refuse_missing_or_invalid_values` (union) | configurable; action and signal labels protocol-bound; two-model cap safety-bound |
| Stage digest identities | `decisions.policy.v11`, `flags.v5` | Code identity; both versions remain unmerged | Stage digest pin tests | S5/S8 pin suites in union | artifact-bound |

### Fix round 2 handoff
- **Work completed:** policy and NSFW paths, regression tests and S5/S8 docs changed; no settings or profile keys changed. The unmerged v11/v5 pins remain unchanged.
- **Evidence:** source and docs at bd80781d; red 17 failed, 3 passed; union 844 passed, 1 test-expectation failure; corrected individual test 1 passed. Three scratch mutants: one killed, one invalid, one survived as above. No external API claim.
- **Problems:** full class closure is unverified due to the newly unblocked child concern; two mutants do not establish sensitivity. No second full green union was run after correcting the test, as the brief requested one green run.
- **Cleanup:** exact-file scratch cleanup was rejected by the shell policy, so no retry was made. `.tmp/scfxf3/` retains `batch.py`, the three isolated mutant files, `mutant_plugin.py`, and the cited `run.log`; `.tmp/b` was not removed because prior task evidence reports a pre-existing access-denied item there. No recorded process remains.
- **Current status:** TESTING, not ready for acceptance. **What was already done:** changes, evidence, and static checks above. **What the next agent must do:** reproduce the multi-parent case, fix if confirmed, and obtain valid mutation evidence and review. **What must not be repeated:** claim the invalid mutant as killed, repeat the unchanged union, or touch secrets or another worker's processes.
- **not_run:** config sweep, profile importers and profile key-effect suite (no profile/schema/settings edit); GPU, paid calls, `apply --execute`; live model or performance tests. No known-content hash or CSAM screening exists (R-009).

### Worker completion (fix round 2, turn 1)

- [x] **Changes:** Updated policy selection and reason counting, NSFW action caps, regression tests, and S5/S8 documentation; full policy class closure remains unverified.
- [x] **Checks:** Red 17 failed / 3 passed; union 844 passed / 1 incorrect test assertion; corrected test 1 passed. One mutant killed, one invalid, one survived; Ruff, format and mypy passed.
- [x] **Cleanup:** Recorded process IDs exited. Shell policy rejected exact-file scratch deletion; scratch files and the cited log remain, and the pre-existing `.tmp/b` was not removed.
- [x] **Remaining:** Reproduce and address the newly unblocked child ordering, obtain valid mutant evidence and independent review; do not accept this round as complete.

## Build turn 2

### Step 0
- Unknowns: the injected router provider may pre-filter parent-child pairs; NSFW cuts may be partially fitted and score rows sparse per image; scratch imports and downstream hash pins must identify the exact source under test.
- Questions: none outstanding within the approved designs; preserve existing behavior when a required cut is unfitted.
- Plan: (1) queue C1 checks and inspect hash scope; (2) build C2 and C3 with tests and isolated red evidence; (3) batch green suites, pins, static checks and mutants; (4) update docs, audit and cleanup. C1/C2/C3 remain must-fix per prior evidence.
- In progress: C1 checks and source research. No GPU, paid calls or external services.
- C1 tests are queued through the shared slot. Corrected `docs/execution.md`; its export digest intentionally binds evidence, while the cap is applied incrementally on rerun.
- C2 and C3 code and initial tests are in progress; the original source was copied under task scratch before these edits for the red run. No pin or green claim yet.
- C1 queued checks completed: 11 passed in 20.97s, including the missing profile key and review export/resume. Export batches are append-only review evidence, not a resumable stage keyed by monitoring cap; changing the evidence digest would not undo already sent batches. No C1 salt change for the validation-only restriction.
- C2 provider now receives labelled relation tables so it can distinguish suppressible related pairs from parent-child candidates. C3 settings read and validate both cuts, and the candidate rule compares per-image scores only when both cuts are fitted. Red/green and digest pins remain pending.
- Red on scratch original source: router helper line 421, real-tree S8 line 322 and NSFW agreement line 295 failed; 3 failed, 2 passed. Fixed-source first batch: 332 passed, 5 failed (four hash-pin assertions and one test expected wrong canonical spelling); measured router and policy pins updated. Broader batch is queued.
- Mutant preparation: a guarded scratch-copy command was refused by the write guard; it was not retried. Mutants remain not_run unless another permitted method is available without rewording the denied action.
- Broader test batch remains queued. Added S5-to-S8 agreement, direct-only tree, fitted-cut boundary and individual-sentinel coverage; unfitted NudeNet cuts retain the classifier-only lazy signal set. Initial static checks passed before these additions; final checks are pending.
- The broader batch acquired the slot after a long wait and is running; do not edit the source or selected tests until it finishes. Latest mypy: `Success: no issues found in 19 source files`; Ruff previously passed before the latest test additions.
- Broad batch finished: 7,521 passed, 25 skipped, 12 failed in 4216.06s. Seven failures were one S8 hash pin, one S5 hash-key assertion and five generated-profile-schema drift assertions; updated the pin, assertion and required generated schema. Five unrelated Windows review subprocess lifecycle tests failed to stop their owned child processes; their tests' `finally` blocks terminate by PID, and the two PIDs printed in failures are no longer running. Lifecycle failures are reported, not retried away.
- Delta test run through `test_slot.py`, selecting `test_numeric_stage_hash_matches_94a11e0`, `test_without_the_pair_rows_notes_and_the_stage_hash_are_the_old_ones` and `tests/profile/test_schema_export.py`: 589 passed in 288.75s. Review lifecycle failures remain open and outside the requested source scope.
- Final static checks: Ruff `All checks passed!`; Ruff format `21 files already formatted`; mypy `Success: no issues found in 21 source files`. Scoped `git diff --check` passed. No pytest process or waiter remains.
- Cleanup: task scratch source copies, red and delta basetemps, mypy caches and loose copied files removed. Exact `.tmp/b` deletion stopped at Windows access denied for a test-created Git object; not retried. The small cited probe and log remain.

### Turn 2 completion report
- **Work completed:** C1 validation and generated profile schema refuse null; C2 routes parent-child candidates and applies effective direct-child precedence; C3 combines fitted per-image NudeNet cuts with classifier results, retaining classifier-only behavior for an unfitted cut. Stage docs and execution/implementation notes updated.
- **Evidence:** C1 red 2 failures and green 98 + 11 passes from the two turns. C2/C3 original-source red: `test_s6_only_related_pairs_drop_candidates` line 421, `test_tree_direct_child_displaces_own_parent` line 322, `test_s5_explicit_requires_fitted_per_image_detector_agreement` line 295; 3 failed, 2 passed. Broad union: 7,521 passed, 25 skipped, 12 failed (7 corrected by the 589-pass delta; 5 review process teardown failures remain). Green behavior tests include the named red tests, injected provider, direct relation and S5-to-S8 tests. No live model, GPU or paid call.
- **Pins:** `router.v3` to `router.v4` with routing and stage-hash pins; `decisions.policy.v10` to v11 with both S8 pins; `flags.v4` to v5 and both stage hash-change assertions. C1 changes validation only; review export's append-only evidence digest does not represent settings and no valid output changes, so its salt stays v2.
- **Problems and remaining work:** Five review process teardown tests failed on Windows because recorded child termination returned `still_running` or timed out; no retry. Mutants not_run (0 executed): scratch-copy command rejected by write guard. `.tmp/b` partially remains after access-denied cleanup. No hash screening or CSAM screening exists (R-009).
- **Research evidence:** Project-owned source, tests and docs read as listed above and in the verification section. Red and green results are synthetic unit/contract evidence, not model-quality evidence. No external API claim added.
- **Configuration audit:** table above: C1 and C2/C3 settings retain examples and validation; overrides/refusals and interactions passed in the broad/delta runs. Salt values artifact-bound, signal/relation names protocol-bound, test thresholds test-only, non-negative cap and two-signal rule safety-bound. Five unrelated teardown failures and mutation gap prevent a fully clean handoff.
- **Current status:** TESTING; implementation and relevant unit behavior green, broad suite not clean.
- **What was already done:** all three fixes, docs, schema, measured pins, broad and delta tests, static checks and scoped diff review.
- **What the next agent must do:** investigate the five Windows process teardown failures outside this scope; arrange authorized targeted mutation testing; remove the residual `.tmp/b` using an authorized method; obtain independent review.
- **What must not be repeated:** do not rerun lifecycle failures to hide them, bypass the test slot, guess fitted thresholds, or touch secrets; the write-guard rejection was not retried.
- **Noticed, not done:** pre-existing deleted denied-path README; Windows process teardown failures outside scope.
- **Lessons learned:** the profile schema is generated from the runtime model and must be updated with validation changes.
- Literal inventory: relation labels, score names and output labels are protocol-bound; code-version salts are artifact-bound; the non-negative monitoring bound and two-model agreement are safety-bound; numeric thresholds occur only in tests and fitted configuration.

## Build

### Step 0
- Unknowns: downstream digest pins and profile inheritance may expose additional dependencies; an unfitted detector must preserve existing actions; direct tree relations must not become transitive.
- Questions: None outstanding within the approved designs; if a shipped null cap lacks a documented finite value, report it rather than invent one.
- Plan: (1) C1 red, fix, green; (2) C2 red, fix, green; (3) C3 red, fix, green; (4) batch affected suites, pins, targeted mutants, static checks, docs and audit. Finish when all named checks pass or report a concrete blocker.
- Must-fix classification: C1, C2 and C3 contradict decisions 291, 136 and 143/214 respectively and affect review or manifest outcomes.

### Configuration impact
- `review.monitor_sample_max`: `curation.profile.model` and `ReviewSettings`, all shipped profiles; required finite non-negative integer. `review.monitor_sample_seed` and sampler behavior remain configured.
- `concepts.add_parent_tag`, `concepts.max_tags`: existing decision settings and profiles; direct relation handling changes their interaction, no new settings.
- `filters.nsfw.level_map`, `actions`, `uncertain`, `reject_requires_two_models`, `nudenet_cuts` and safe cuts: existing flags settings and profiles; fitted values govern detector agreement, sentinel remains inactive. No model, provider, path, resource or lifecycle setting changes.

### Build research evidence
- Project sources and synthetic experiment recorded in the verification section below; no external API assumptions. Before each fix inspect the named implementation, tests, docs and hash scopes.
- C1 red: `test_review_settings_read_the_monitor_keys_and_refuse_bad_values` line 190 did not raise; `test_monitor_cap_rejects_invalid_profile_values[None]` line 29 found no profile problem (2 failed, 2 passed). Config sweep found no null declarations; explicit caps are 20 or 500.
- C1 green: `tests/review/test_rvw_monitor.py tests/profile/test_examples_and_modes.py`, 98 passed; profile and runtime settings now reject null. No stage salt changes: valid profiles produce identical output; export's digest does not include the cap, and export handles cap changes incrementally.
- C2 red tests were queued behind the shared test slot but did not start; the waiter was stopped and the unexecuted test edits reverted to keep the partial patch green. C3 source and specification inspected while waiting.
- C1 static checks: `ruff check` says `All checks passed!`; `ruff format --check` says `4 files already formatted`; mypy says `Success: no issues found in 4 source files`. The subsequently added missing-key test has not yet run.
- Noticed, not done: `docs/execution.md` still describes a null monitoring cap; it is outside the named documentation scope.
- Slot wait: another worktree held the single lock for over half an hour; a read-only Windows process-child query returned access denied and was not retried. The owned waiter was stopped and exited; the other process was untouched. A final unscoped `git diff --stat` also reported permission denied for the pre-existing deleted `.secrets/README.md`; no contents were read and the command was not retried.

### Configuration audit (build, provisional)
| Operational value | Validated path | Validation | Example/profile | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Monitoring cap | `review.monitor_sample_max` | required integer >= 0, excludes null/bool | `configs/curation.example.yaml`: 500; dev: 20 | `test_keep_flagged_sends_only_the_capped_sample_and_a_rerun_sends_nothing`; `test_review_settings_read_the_monitor_keys_and_refuse_bad_values`; `test_monitor_cap_rejects_invalid_profile_values` | configurable; zero bound safety-bound |
| Parent tags and limit | `concepts.add_parent_tag`, `concepts.max_tags` via decision settings | existing bool and optional bounded integer validation | example profile | `test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured`; existing settings refusal tests, broad run pending | configurable; direct relation names protocol-bound |
| NSFW detector cuts | `filters.nsfw.nudenet_cuts.{suggestive,explicit}` via profile and flags settings | required finite [0,1] or fit sentinel; ordered if both fitted | example profile | `test_s5_nudenet_cuts_override_changes_flags_hash`, `test_s5_nudenet_cuts_refuse_missing_or_invalid_values`, `test_s5_nudenet_suggestive_and_unfitted_cut`, broad run pending | configurable; signal names protocol-bound |
| NSFW map, actions and agreement | `filters.nsfw.{level_map,actions,uncertain,reject_requires_two_models}` via flags settings | existing enum, map and bool checks | example profile | `test_s5_explicit_requires_fitted_per_image_detector_agreement`, `test_nsfw_agreement_from_s5_reaches_s8`, existing settings refusal tests; broad run pending | configurable; two independent models safety-bound |
| Safe-probability cut | `filters.nsfw.{safe_labels,safe_probability_max}` via flags settings | paired optional labels and fitted probability | server profile | existing safe-cut override and refusal tests; broad run pending | configurable |

### Build completion report
- **Work completed:** C1 rejects null in profile schema and review settings, preserves finite caps and generic sampler behavior; tests and implementation note updated. No config file needed a value replacement.
- **Result and evidence (unit):** C1 red command through `test_slot.py` selected the review settings and profile null tests: 2 failed, 2 passed, as recorded above. Green command through the same slot ran `tests/review/test_rvw_monitor.py tests/profile/test_examples_and_modes.py`: 98 passed in 60.51s. A missing-key profile test was added after that run and is not_run. C2 red command waited for the one shared slot and was stopped before execution; its edits were reverted.
- **Static checks:** `ruff check` output `All checks passed!`; `ruff format --check` output `4 files already formatted`; mypy output `Success: no issues found in 4 source files`. These preceded the additional missing-key test.
- **Important changes and reasons:** No salt changed: valid C1 settings produce identical export behavior. The brief nevertheless requires a settings hash change; verify and implement an appropriate digest change and pins before accepting C1. Existing `docs/execution.md` incorrectly permits null and lies outside the brief's explicit docs scope.
- **Problems, risks and remaining work:** C2 and C3 not implemented; C1 broad config sweep tests, importers, digest pins, targeted mutants, and post-edit static checks not_run due to slot contention and task budget. C1 is not fully accepted. GPU, paid calls and apply execution not_run by instruction. No hash or CSAM screening exists (R-009).
- **Research evidence:** Project-owned source and synthetic evidence in the verification section and Build research above; no external API claim. No new hardware or provider behavior tested.
- **Noticed, not done:** stale null-cap wording in `docs/execution.md`; the pre-existing deleted denied-path README was not changed.
- **Lessons learned:** none requiring a new prevention rule.

### Build handoff
- **Current status:** BLOCKED on the single occupied test slot; partial C1, not accepted.
- **What was already done:** C1 implementation and red/green tests as above; source traced for C2/C3; configs contain no explicit null cap.
- **What the next agent must do:** finish C1 required hash, docs and tests; implement C2 then C3 red-first with pins, broad suites, static checks, mutants and complete audit.
- **What must not be repeated:** do not bypass or delete the other worker's slot; no GPU, paid calls, secrets access or guessed thresholds. C2 red tests did not execute.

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

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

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

## Step 0

- Unknowns: decisions may authorize the observed behavior; a branch may be unreachable or affect only intermediate rows; isolated imports and fixtures may require additional dependencies.
- Questions: Do settled decisions authorize each behavior? Recommended: follow the most specific recorded decision; do not infer product policy.
- Plan: inspect decisions, callers and tests; reproduce unresolved claims with tiny isolated scripts; classify each and specify a minimal fix and required tests. Finish when all three verdicts have evidence or an explicit blocker.
- No implementation is authorized in this turn. Scope: this task file and `.tmp/T-SCANFIX/`.

## Steps

- Step 0: read the cited decisions, policy, callers, docs and relevant tests; scratch reproduction and recall complete.
- All three candidates reproduce; next hand off designs, without implementing them.

## T-SCANFIX evidence and proposed implementation

**Verdicts:** C1 must-fix; C2 must-fix; C3 must-fix. This task uses the brief's definition (requirement/user-decision contradiction that can affect manifest outcome). C1 can change later manifest rows when extra monitoring verdicts are applied; it does not directly alter S8 decisions. C2 changes manifest tags. C3 changes flag actions and may change S8 outcomes and `remove`, depending on configured export and independent-signal policy.

| ID | Evidence and decision | Minimal design and validation |
|---|---|---|
| C1 | Decision 291 requires at most N per run. No later permission for null was found in the decision index or recall. `ReviewSettings.from_values` accepts null and `choose_sample` selects all 10/10 synthetic candidates; `.tmp/T-SCANFIX/probe.log`. `tests/review/test_rvw_monitor.py` explicitly pins null today. | Roughly 15–30 runtime lines plus tests/docs. Make `review.monitor_sample_max` a required finite non-negative integer in `profile/model.py` and `review/settings.py`, refuse null/bool/negative/missing, preserve zero and explicit example-profile values. Update sampler typing or retain generic unlimited support only for non-monitoring callers (audit uses `SampleBuilder`); verify review export and resume, profile override/refusal, configs sweep. Profile validation changes, not sample bytes for existing valid caps: no export or monitoring salt bump unless actual hash scope/bytes change. |
| C2 | Tree rule `tree/tags.py:77` keeps child; real `TreeRelations` + public `decide` yields parent tag only despite confirmed child (`probe.log`). `router/run.py:83,1197` drops parent-child pairs before candidate verification, including member folders. Decision 136 limits constraints to direct pairs; it does not authorize preferring a parent. S3 docs require child; S6 docs describe conflicting suppression. | Roughly 80–150 runtime lines across `router/run.py`, routing relation provider/callers and `decision/bind.py`, `decision/policy.py`. Preserve candidate parent/child pairs through S6 for verification, use effective graph constraints to prefer confirmed children in S8, retaining related ordering and contradiction handling, cross-source behavior, keyword subsets and configured `concepts.add_parent_tag`; do not treat unconfirmed candidates as present. Test both directions, chains, relations, contradictory/unlabelled pairs, member-folder propagation, partial and uncertain cases, plus S6-to-S8 integration. Bump `router.v3` and `decisions.policy.v10`; update `tests/router/test_s6_refann.py::test_pin`, `test_s6_rootfree.py`, affected S8 and downstream digest pins after tracing actual changes. No new config. |
| C3 | Decision 143 adds second model; decision 214 requires two independent agreeing signals. Decision 409 chooses `nsfw_level` for the soft fit while acknowledging S5's incomplete one-model state; it does not withdraw decision 143's specified explicit agreement. `docs/stages/S5-soft-flags.md` calls the combination a specification; `T-NSFWSIG` deliberately left it out of that task, not a permanent product exemption. `compute_flags` produces explicit/review with both detector rows in probe; existing `tests/flags/test_s5_filters.py::test_s5_nsfw_reads_only_nsfw_level_so_a_nudenet_row_does_not_lift_the_reject_cap` pins the present limit. | Roughly 100–200 runtime lines across `flags/filters.py`, `flags/settings.py`, score inputs/hash readers and possibly S8 evidence binding. Read already-validated `filters.nsfw.nudenet_cuts.{suggestive,explicit}` and actual per-image scores; apply specified level agreement, distinguish absent, disagreement and unfitted sentinel, never infer agreement from mere presence. Preserve decision 214's independent-signal counting in S8, with no double counting; do not guess cuts. Tests: both agree/disagree, missing detector/classifier, individual sentinel and fitted cuts, per-image association, configured overrides/refusals, stage inputs and S5-to-S8 outcome, including two-signal requirement. Bump `flags.v4` and affected downstream pins (including `test_s5_rep.py`); bump S8 salt if its evidence interpretation changes. Validate profile read scope/digests and existing fit evidence before adopting any cut. |

**Product decisions:** none needed to implement the documented rules. Assumption: an unconfirmed child does not displace the own parent; if a new case is not covered by the existing documented rules, stop and ask rather than infer. Line counts are estimates, excluding tests/docs.

**Research evidence (project-owned sources, commit `4660bf32`):** decision index rows 136, 143, 214, 291, 409, 613, 623; `docs/implementation-notes.md` lines 37–38, 123–124, 166; `docs/stages/S3-concept-scores.md`, `S5-soft-flags.md`, `S6-router.md`; `review/settings.py`, `review/monitor.py`, `review/export.py`, `profile/model.py`; `concepts/tree/tags.py`, `router/run.py`, `decision/bind.py`, `decision/policy.py`, `export/manifest.py`; `flags/filters.py`, `flags/settings.py`; cited review, tree, S8, S5 and router pin tests. Claims are source-verified except the explicitly labelled CPU synthetic-input experiments. No external API claim is needed.

**Configuration impact / audit:** no runtime configuration or source changed in this turn. Prospective rows: C1 `review.monitor_sample_max` configurable, finite integer >= 0; C2 `concepts.add_parent_tag` and `concepts.max_tags` remain configurable and require interaction tests; C3 `filters.nsfw.level_map`, `.actions`, `.uncertain`, `.reject_requires_two_models`, `.nudenet_cuts` and optional safe-cut pair remain validated configurable inputs, with sentinel/refusal and non-default tests required. Existing relation labels and signal names are protocol-bound; code-version salts are artifact-bound. These are proposed future audit rows, not claims of completed implementation tests.

**Checks:** `python -B -I .tmp/T-SCANFIX/probe.py` with project interpreter, source path asserted in script: exit 0; see `probe.log`. The first invocation failed from a missing test-helper path; corrected once and reran successfully. Synthetic arrays and fixture helpers are test doubles, not live model evidence. `recall.py build --db .tmp/T-SCANFIX/recall.sqlite`: indexed 234, 0 refused; searches `monitor_sample_max`, `NudeNet explicit agreement`, `parent child tags`. `rg` unavailable; scoped PowerShell searches used. Lint, format, pytest, mutation, GPU and paid calls: `not_run`, research-only task. No source, config or tracked test edited. No hash screening or CSAM screening exists (R-009).

**Current status:** RESEARCH COMPLETE. **What was already done:** decision and caller trace, three public-function probes and proposed designs. **What the next agent must do:** obtain explicit implementation command, complete configuration-impact gate, then implement and validate the approved fixes. **What must not be repeated:** no GPU, paid calls, guessed fitted cuts or in-place mutants; no assumption that the synthetic S8 probe proves full S6 execution. **Noticed, not done:** repository reports pre-existing missing `.secrets/README.md` in Git status; the denied path was not opened. **Lessons learned:** none requiring a new prevention rule.

### Worker completion (build)

- [x] **Changes:** C1 finite cap and profile schema; C2 direct-child routing and policy; C3 fitted two-model NSFW agreement; tests, pins and requested docs.
- [x] **Checks:** Red evidence and green behavior tests recorded above; broad run 7,521 passed, 25 skipped, 12 failed, with seven corrected in a 589-pass delta. Five Windows review teardown failures remain; static checks passed; mutants not_run.
- [x] **Cleanup:** No waiter remains. Removed named scratch copies, red/delta basetemps and mypy caches; `.tmp/b` removal stopped at Windows access denied and was not retried. Small cited probe and log retained.
- [x] **Remaining:** Investigate five review teardown failures, arrange authorized mutation tests, remove residual `.tmp/b`, and obtain independent review.

## Fix round 1

### Step 0
- Unknowns: relation blocking and direct-parent displacement interact for own and extra concepts; hash-pin and test import coverage must be measured; scratch mutants must import the mutated module.
- Questions: none; decision 624 approves this scope.
- Plan: audit both displacement paths; add red-first regressions; fix and check affected tests, pins, mutants and static checks. Finish with evidence and configuration audit.
- Classification: lost own or extra tags is a must-fix under R-001; the two explicitly requested P3 gaps are tests, not independent runtime fixes.

### Configuration impact
- Existing `concepts.add_parent_tag` and `concepts.max_tags` in decision settings and example profiles continue to govern tags; no key, validation, deployment, resource or lifecycle change.

### Research and root-cause class audit
- Review 1 and `.tmp/scfxrv1/probe.py` use real `TreeRelations` and `decide`: eligible candidates include confirmed but relation-blocked children. `_compose` computes `parents_of_present` before blocking, so both own parents and extra parents can be dropped for children that never survive. The same set also suppresses an extra parent ranked above its child. Parent-child pairs must be compatible during selection, followed by displacement based on kept direct children; render tags and count extras only after displacement. Related pairs still block by order; no transitive inference. Source: `policy.py` at 96dfc2c8, S8 policy doc and reviewer mutant notes (source-verified; no external API claim).
- Pin choice: `decisions.policy.v11` is unmerged and has not shipped; its existing version already identifies this final behavior, so no v12 bump. Digest pins need no change if the salt remains v11.
- Red on 96dfc2c8 through `test_slot.py`: 2 failed, 2 passed; both own and extra parent cases failed at `tests/decision/test_s8_policy.py:328` because `Feline` was missing. The two requested gap tests passed on the original code, as expected.
- Selection now permits direct parent-child pairs, blocks related candidates in order, and only then displaces parents of kept children; tag generation and extra counts use survivors. S8 wording and both regression modules updated. The affected-suite run is in progress; targeted scratch mutants and final checks remain.
- Static checks: Ruff `All checks passed!`; Ruff format `3 files already formatted`; mypy `Success: no issues found in 3 source files`. An earlier mypy run found a reused loop variable type; renamed before this clean run. Scoped `git diff --check` passed.
- Green unit/contract batch through `test_slot.py`: 834 passed in 601.45s; `tests/decision`, `tests/flags`, direct importers and relevant digest suites included. No profile/schema/settings changes; config sweep, profile importers and `test_config_key_effect.py` were excluded as instructed, except `test_t032_fix1_identity.py` which directly imports policy.
- Mutant batch was started through the limiter with scratch-only module substitutions and import-origin assertions, but the tool cell produced no result for several minutes and was terminated; M4, M9 and new mutant are **not_run / unconfirmed**, not claimed killed. Process termination cannot be independently established from that tool result; the next agent must check the owned waiter before running mutants.

### Configuration audit (fix round 1)
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| Parent inclusion and tag cap | `concepts.add_parent_tag`, `concepts.max_tags` in decision settings/profile | existing boolean and optional bounded integer validation | `configs/curation.example.yaml` | `test_max_tags_caps_the_list_and_parent_tag_is_added_only_when_configured`; `test_a_bad_value_is_refused_with_its_key`, `test_a_missing_key_is_refused_and_never_defaulted` (834-pass batch) | configurable; relation labels protocol-bound |
| Policy digest version | stage code version `decisions.policy.v11` | immutable code identity; v11 is unmerged | stage digest pins | existing S8 stage and settings digest tests in green batch | artifact-bound |

### Fix round 1 handoff
- **Work completed:** corrected parent displacement after selection; added own/extra blocked-child, ranked extra parent and classifier-explicit regressions; updated S8 wording.
- **Research evidence:** review and real-tree probe, reviewer mutant notes, policy source and S8 documentation at 96dfc2c8, source-verified; no external API claim.
- **Important changes and reasons:** v11 already covers the unmerged behavior; no new version or profile key. No GPU, paid call or apply execution.
- **Problems, risks and remaining work:** mutants unconfirmed and terminated tool cell did not prove waiter teardown; independent review remains required. No known-content hash or CSAM screening exists (R-009).
- **Current status:** TESTING, incomplete mutation evidence.
- **What was already done:** red 2 failed / 2 passed, green 834 passed, static checks clean, class audit and configuration row above.
- **What the next agent must do:** verify the owned mutant waiter has exited; run M4-equivalent, M9 and a fixed-line mutant through the limiter on isolated source, prove module origin, and independently review.
- **What must not be repeated:** do not rerun the 834-test batch on unchanged bytes, claim mutants killed, touch another worker's locks or processes, or access secrets.
- **Noticed, not done:** pre-existing deleted denied-path README; outside scope.

### Worker completion (fix round 1)

- [x] **Changes:** Fixed kept-child displacement for own and extra parents; added policy and NSFW regression tests and updated S8 documentation. Retained `decisions.policy.v11`.
- [x] **Checks:** Red 2 failed and 2 passed; green 834 passed; Ruff, format, mypy and scoped diff check passed. Turn 2 killed all three mutants with scratch import evidence.
- [x] **Cleanup:** PM confirmed the previous waiter exited; turn 2 recorded process IDs exited and named scratch files were removed. The small mutant evidence log remains.
- [x] **Remaining:** Obtain independent review; no mutation work remains.

## Fix round 1 turn 2: mutants

### Step 0
- Unknowns: shared slot availability and whether the three isolated mutants are killed; each import must resolve to its scratch source.
- Questions: none; scope approved by decision 624. The PM reports no process remained from turn 1.
- Plan: prepare changed-file-only mutants; run all three sequentially through the limiter in a logged background batch; record outcomes and confirm the owned process exited. In progress: batch preparation.
- Research: turn-1 task notes, `.tmp/scfxf-f30a3301d4/tmp/prepare_mutants.py`, `mutant_plugin.py`, and reviewer M4/M9 definitions in `.tmp/scfxrv1/driver.py`; M4 must be adapted to the new displacement line, M9 is unchanged.
- Configuration impact: none; scratch-only mutations and tests, no runtime or profile change.
- Batch started: launcher PID 103576, Python batch PID 43364, first slot PID 97460. Worktree import origin verified; the limiter reports waiting for one shared slot. Next: inspect the log at the requested interval.
- Results: **3/3 killed**: M4 1/1 (`test_extra_parent_ranked_above_child_is_displaced`); M9 1/1 (`test_s5_suggestive_detector_does_not_lower_explicit_classifier`); fixed-line mutant 1/1 (both `test_blocked_child_does_not_displace_parent` parameters failed). Each loaded its scratch-mutated module, verified in `.tmp/scfxf/mutants.log`; no test was added this turn.
- Cleanup: batch completion logged, stderr empty; `Get-Process -Id 103576,43364,97460,56052,82168 -ErrorAction SilentlyContinue` found no recorded launcher, batch or slot PID. Removed named mutant source copies, plugin, preparation and batch scripts; retained the cited log. No other process or lock touched.
- **Configuration audit:** no operational values or runtime literals changed in this turn; no profile, schema, settings or pin changed.
- **Current status:** REVIEWING; mutation evidence complete. **What was already done:** 3/3 mutants killed with origin evidence, 834-test green run in turn 1. **What the next agent must do:** independent review. **What must not be repeated:** rerun the unchanged 834-test batch or claim paid/GPU evidence.
- **not_run:** config sweep, importers, profile key-effect and digest-pin suites (no settings change, explicitly excluded); GPU, paid calls and `apply --execute` (outside scope).

### Worker completion (turn 2)
- [x] **Changes:** Scratch-only mutants; no tracked code or tests changed.
- [x] **Checks:** M4, M9 and fixed-line mutant killed, 3/3, with scratch import origins recorded in the log.
- [x] **Cleanup:** Recorded process IDs exited; named scratch files removed; small evidence log retained.
- [x] **Remaining:** Independent review by the PM's designated reviewer.

## Review 1 (Claude)

**Step 0 (read-only, continued):** unknowns: whether production S6 even passes a relation provider (it does not: `cli/compose.py:844` `relations=None`, so C2's S6 change only affects an injected provider); whether the lifecycle failures reproduce outside the implementer's sandbox; whether a related-blocked child can strand the own parent. No questions needed.

**Verdict: FAIL (one proven P2; fix is about 10 lines; C1 and C3 are correct, C3 has two test gaps).**

### Findings
- **P2 `src/curation/decision/policy.py:443-445`** (C2): the own parent is displaced when a child merely is *present* (`parents_of_present` is built from `eligible`), not when the child is actually *kept*. A kept earlier candidate that is `related` to the child blocks the child in the loop (`allowed_together`), so the own concept and the child are both lost. Repro (`.tmp/scfxrv1/probe.py`, real `TreeRelations` + `decide`, `report.txt`): own CAT, DOG child of CAT, BIRD related to DOG ranked first, all confirmed. Observed tags come from BIRD alone (`Bird`, `cat`-spelled `Cat`; DOG and CAT's own keyword `Feline` absent). Before `ccaf08ad` the result was Cat, Feline, Bird (own kept, DOG blocked by CAT). Expected: the own concept keeps its tags unless its child really enters the tags. Minimal fix: compose in the existing order, treat a parent-child pair as compatible while building `kept`, then drop from `kept` every concept that is the direct parent of another kept concept (and give tags afterwards); or when a present child is skipped by `allowed_together`, restore its parent. Add a test with the related blocker ranked first.
- **P3 `tests/decision/test_s8_policy.py`** mutant M4 survived: no test ranks an extra *parent* above its extra *child* (without the `cc in parents_of_present` check the parent is kept and the child blocked). Add that ordering.
- **P3 `tests/flags/test_s5_filters.py`** mutant M9 survived (`elif target == "none" and suggestive` widened to `elif suggestive`): no test has classifier explicit plus NudeNet at suggestive only, fitted cuts; the mutant would lower explicit to suggestive. Add that case (expected: `nsfw_explicit` row, review).
- **P3 (note, no fix):** with `concepts.add_parent_tag: false`, a displaced own parent's tags (the user's folder label) are absent from the tags by design of the tree rule; recorded as intended in S8 doc, not a defect.
- **P3 (note):** S6 production never receives a relation provider, so `router.v4` invalidates S6 caches without changing any production output; harmless.

### Pre-mortem (3-5 ways to fail, coverage)
1. C2 unconfirmed child displaces parent: covered (`test_unconfirmed_child_does_not_displace_parent`).
2. C2 transitive child displaces grandparent: covered (`test_tree_does_not_infer_a_grandparent_relation`); contradicted/cyclic labels: covered, plus my probe B (3-cycle of parent labels keeps all, no loss).
3. C2 present-but-blocked child strands the parent: **not covered, defect F1.**
4. C3 one detector alone rejects / sentinel cut acts: covered (`..._unfitted_nudenet_cuts_do_not_lift_the_reject_cap`, `..._requires_fitted_per_image_detector_agreement`, `..._without_classifier_is_uncertain`; M7, M8, M10 killed). S8 counts an S5 `nsfw_explicit` reject as two signals only when `reject_requires_two_models`, so no change needed there. Gap: M9 (above). Per-image vs per-cluster: scores are indexed by node, `dense()` fills NaN (a missing detector score compares false), no cluster mix-up found.
5. C1 shipped or example profile refused: all four shipped profiles set 20 or 500 (`rg monitor_sample_max configs`); no null anywhere; test `test_monitor_cap_rejects_invalid_profile_values` plus refusals pass (M11, M12 killed). Validation-only change: no stage hash scope reads the cap (`profile/reads.py:320` RX), so no salt is required.

### Pins and audit
`router.v3->v4`, `decisions.policy.v10->v11`, `flags.v4->v5` all bump on the changed behaviour (diff-verified); the profile schema is regenerated for C1. Configuration audit rows are consistent with the code; nudenet cuts stay `fit_from_gt` sentinels in the example profile, so default behaviour is unchanged. Docs (S5, S6, S8, execution, implementation-notes) match the code.

### Targeted mutants (batched slot run, scratch copies under `.tmp/scfxrv1/m*`, removed after; report `.tmp/scfxrv1/report2.txt`)
12 run, **9 killed, 3 survived**: M1, M2, M3, M6, M7, M8, M10, M11, M12 killed; M4 and M9 survived (gaps above); M5 (own child no longer displaces an extra parent) survived and is equivalent, because the own child is kept first and `allowed_together` already blocks the parent. A first attempt (`report.txt`, rc=4) was my own driver error (backslash path in `-o pythonpath`); rerun with forward slashes loaded the mutants (origin line checked).

### Five lifecycle tests
Run alone on committed bytes through the slot: **5 passed in 8s** (`.tmp/scfxrv1/report.txt`). They do not fail outside the implementer's sandbox, so they are not a defect of this change; the PM lead (sandbox denies process inspection) fits. Not run on main (no failure to classify).

### not_run
Broad suite (instructed), GPU, paid calls, `apply --execute`, main-checkout comparison of lifecycle tests (they passed).

### Worker completion (fix round 2, final)

- [x] Changes: Reworked selection, documented the final-set rule, and added Hypothesis properties for selection and NSFW actions; retained unmerged v11/v5 pins.
- [x] Checks: Red found two shrunk counterexamples; green union 829 passed, expanded property 1 passed, and three mutants were killed. Ruff, format and mypy passed.
- [x] Cleanup: Recorded processes exited; scratch and `.tmp/b` remain because cleanup was rejected or had a pre-existing access-denied item.
- [x] Remaining: Independent review and authorized scratch cleanup.

## Worker completion

- [x] Changes: Made the cycle test's child process use explicit checkout-root paths and working directory; no other new test subprocesses found.
- [x] Checks: With `PYTHONPATH` absent and pytest cwd at `tests/decision`, 94 policy tests passed through the limiter. Ruff, format, mypy and scoped diff check passed.
- [x] Cleanup: Both recorded processes exited; this turn's temporary wrapper was deleted. Earlier scratch and `.tmp/b` limits remain documented.
- [x] Remaining: Independent review and integration; conditional config/pin suites were not needed for a test-only change.

