# T-ROUTE210: present-head auto-accept off (decision 210)

## Step 0

**Unknowns and failure modes:** S6 assigns `present` in `router/bands.py`; S8 accepts that band, while S7 queues `uncertain`. The change must preserve partial and candidate semantics, send budget overflow to review, and invalidate affected caches without changing fit evidence scope. Profile compatibility, digest pins, missing boolean validation and queue priority are hazards. The worktree `.venv` interpreter is unavailable; recall and test environment are unverified.

**Questions, ranked with proposed answers:**
1. Key and absence: use required boolean `router.present_auto_accept`; refuse missing or non-boolean values. Candidate auto-accept remains enabled.
2. Hashes and pins: include the value in the earliest affected stage hash; change revisions and digest pins only where source inspection proves necessary; preserve fit evidence scope.
3. Examples: set `false` in dev and server profiles per decision 210; select explicit values for other profiles based on their purpose and compatibility checks.

**Plan (R-001, R-002, R-004, R-006, R-034):**
1. In progress: after approval, map S6, S7 budget exhaustion, S8 and review, profile sources, hashes, revisions and fit evidence; record findings before code.
2. Add the required validated switch and smallest pure routing change; retain candidate behavior and send unverified overflow to review. Update contract, architecture and examples.
3. Verify off/on behavior, baseline byte identity, validation and override, hash scopes and 3–6 scratch-copy branch mutants. Run requested suites, import sweep, digest pins, bare mypy and both ruff checks.
4. Complete the configuration audit and handoff; finish only when the brief's checks pass. No fit, GPU, network or model work.

## Task brief

- **Task name:** T-ROUTE210
- **Responsible role:** assigned implementer
- **Task difficulty and assigned model:** feature; model not explicitly assigned
- **Reasoning effort and reason:** not explicitly assigned
- **Preloaded skills:** none
- **Current status:** Step 0 awaiting PM approval and explicit implementation command.
- **What was already done:** confirmed HEAD `b36bfb5`, decision 210 and initial routing path.
- **Expected output:** profile-controlled present auto-accept, tests, audit and documentation per brief.
- **Constraints and security cautions:** project environment only; no secrets, installs, GPU, network, fit runs, Git writes or PM-owned files.
- **What must not be repeated:** v1 router refit, query truncation work, paired bootstrap.
- **Ignored evidence paths:** None used for Step 0; the T-NOISE measurement is reported evidence, not newly verified here.

### Research required before code

Inspect `decision/policy.py`, `decision/settings.py`, `fit/router.py`, `profile/model.py`, `profile/rules.py`, S6 router modules, `vlm/stage.py`, `review/export.py`, routing contracts, architecture, call budget and overflow, stage hashes, revisions, digest pins and fit evidence scope. No external library API change is currently anticipated.

### Configuration impact

`router.present_auto_accept`: required `Bool` in `profile/model.py`, read by S6 `RouterSettings`, declared in base and dev examples; server inherits base. It controls present-band routing, S7 demand and review. S6 stage hash must distinguish disabled behavior; fit evidence excludes this non-fit value. Existing model, provider, path, device, resources, concurrency, inference, timeout and lifecycle settings are unchanged. S7 queue order: descending existing priority, cluster ID ties; own request before keyword and candidate requests, candidates in existing probability order.

## Steps

- Step 0: mapped initial routing and documented the approval gate; next: finish source and hash research after approval.
- Build research: S6 emits `uncertain` for disabled present acceptance; S7 queues own requests and S8 reviews unusable answers. Next: implement and verify hashes and test coverage.
- Build: implemented required boolean, S6 routing and hash scope, examples and docs; 195 targeted router, policy and queue tests passed. Full requested suites are running; bare mypy passed, bare ruff encountered an access error and format check crashed.
- Mutation attempt: scratch source copy created, but the write guard rejected the scratch mutation operation; no mutant has run. Next: finish independent tests and report this blocker.
- Profile suite has repeated failures; stopped further test attempts under the brief's two-failure limit. Process identification via `Get-CimInstance` was denied, so no PID-based termination was attempted.

## Completion report

- **Work completed:** implemented the switch, documentation and targeted tests; acceptance remains blocked.
- **Result and evidence:** canonical interpreter imports the worktree; profile suite 1,913 passed and 2 skipped; 195 targeted tests passed, 3 mutants killed, mypy and explicit ruff passed. Broad suites encountered two reproduced baseline process failures.
- **Important changes and reasons:** disabled present auto-accept emits `uncertain`, reusing existing verifier and review paths; true preserves the prior S6 hash.
- **Problems, risks and remaining work:** byte identity remains unverified after baseline archive was rejected; two process tests reproduce on the unchanged baseline. Remaining suite coverage and independent review are pending. Scratch cleanup was rejected. Git reports a pre-existing deleted `.secrets/README.md`; not inspected or changed.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Current routing | `src/curation/router/bands.py`, `src/curation/decision/policy.py`, `src/curation/vlm/stage.py` at `b36bfb5` | selected lines | Present threshold produces the present band; S8 accepts it; S7 queues uncertain, and budget exhaustion is unadjudicated. | source-verified |
| Decision | `tasks/archive/DECISIONS_INDEX-2026-11-15.md`, decision 210 | raw | Disable present auto-accept when neither precision target is met. | documented |
| Fit hash scope | `src/curation/profile/reads.py`, `src/curation/fit/run.py` at `b36bfb5` | raw | The switch is S6-only; fit experiment revisions and fit-owned inputs do not change. | source-verified |
| Queue and overflow | `src/curation/vlm/stage.py`, `src/curation/decision/policy.py` at `b36bfb5` | raw | Descending priority, cluster ID ties, own request before candidates; budget exhaustion is unadjudicated and uncertain own state goes to review. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Present auto-accept | `router.present_auto_accept` | `Bool` and strict S6 boolean validation | Base and dev examples `false` | `test_present_auto_accept_off_routes_to_verifier`, `test_s6_a_non_default_value_reaches_the_settings`, `test_s6_a_missing_key_is_refused_with_its_name`, `test_s6_an_out_of_range_value_is_refused`: passed in targeted run | Configurable |
| Disabled S6 hash discriminator | `router.present_auto_accept` | Required boolean | Base and dev examples `false` | `test_s6_every_value_that_changes_a_result_changes_the_stage_hash`: passed; fit evidence scope verification pending | Configurable |

## Handoff

- **Current status:** fix round 1 incomplete; baseline byte identity and remaining test coverage prevent acceptance.
- **What was already done:** implemented the switch and docs, regenerated the profile schema, killed 3 mutants, and verified baseline reproduction of two process-test failures.
- **What the next agent must do:** complete byte identity against `b36bfb5`, remaining sweep and review coverage, and conduct independent review.
- **What must not be repeated:** no refit, query truncation fix or paired bootstrap.

## Worker completion

- [x] Changes: required profile switch, routing and S6 hash, generated profile schema, examples, documentation and targeted tests.
- [x] Checks: profile suite 1,913 passed, 2 skipped; 195 targeted tests passed; broad suite 1,879 passed, 2 skipped before baseline process failure; remaining sweep 253 passed, 1 skipped before another baseline process failure. Three mutants killed; mypy, explicit ruff checks and schema drift check passed.
- [x] Cleanup: task scratch remains under `.tmp/T-ROUTE210/`; previous removal was rejected by policy. Scratch mutations restored; launched test commands have completed.
- [x] Remaining: complete remaining sweep, byte identity comparison, final audit and independent review. `git archive` baseline setup was rejected by worker policy; no acceptance claimed.

## Fix round 1

- Regenerated the schema into task scratch with `curation.profile.export --write` and applied the generated diff; next verify generator drift, profile schema and remaining suites.
- Artifact sweep: profile schema and examples change; S6 stage hash distinguishes disabled routing while enabled preserves the old hash; fit rule revisions and FIT read scope are unchanged. Check digest pins, `test_config_key_effect` and generated documentation for drift.
- `curation.profile.export --check` passed; mypy and explicit ruff check passed, and format check passed after formatting one assertion. Running broad suites under test-slot PIDs 23856 and 12944; first scratch mutant is queued.
- Baseline setup was blocked: `git archive b36bfb5 src | tar -x -C .tmp/T-ROUTE210/baseline` was rejected because `git archive` is not on the worker read-only allowlist. Byte identity is not yet proven.
- Broad `-x` run: 1,879 passed, 2 skipped, then `tests/review/test_rvw_process.py::test_a_kill_needs_the_creation_time_that_was_recorded` timed out waiting for its sleeper. The same test failed identically against canonical `src`; the test and `curation/review/process.py` match `b36bfb5`, and canonical process.py has the same SHA-256. Remaining review and sweep tests are running.
- Scratch mutants killed 3/3: forcing present, accepting integer as boolean, and omitting the S6 hash discriminator; the scratch edits were restored. Profile suite continues.
- Remaining sweep `-x`: 253 passed, 1 skipped, 1 deselected before `test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger` returned `still_running`. The same test failed identically against canonical `src`, whose process module matches `b36bfb5`. Per the two-failure limit, no further sweep test command was started.
- Profile suite completed: 1,913 passed, 2 skipped in 847.44 seconds, including schema differential and `test_config_key_effect`.
