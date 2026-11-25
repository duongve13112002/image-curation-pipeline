# T-AESGATE: close the aesthetic VLM stage gap (decision 471)

R-IDs: R-006, R-031, R-040; decisions 466, 470, 471. Worktree `.tmp/worktrees/aesgate`, branch `aesgate`, base `a42b11ab`.

## Brief header

- **Goal:** the aesthetic VLM path (`S9 aesthetic_vlm`) refuses a bad wire setting before `Storage.open` (exit 1), stops cooperatively at its spend boundaries, keeps every paid answer, and a resume sends 0 requests for answered items.
- **Done check:** new regression tests fail on `a42b11ab` and pass here; importer suites green; 3-10 mutants killed; ruff, format, mypy clean.
- **Scope:** `src/curation/aesthetic/vlm_stage.py`, `src/curation/cli/compose.py`, `docs/execution.md` (Ctrl-C row), new tests, this file.
- **Out of scope:** `src/curation/cli/outcome.py` and teardown paths (branch `hang`), request semantics, prompts, budgets, ledger, answer layout, thresholds, profile keys.
- **Trivial:** no (user-approved scope, decision 471: build without stopping).

## Step 0

1. **Unknowns and failure modes:**
   - `cancel.check` raised from the request generator propagates out of `Dispatch._fill` (`vlm/client.py:1195-1205`) into the stage loop; the stage's `finally` (`aesthetic/vlm_stage.py:202-205`) must still drain and store the in-flight answers. Verified by reading: `drain()` calls `stop()` then waits every in-flight future (`client.py:1184-1192`).
   - A check placed after an outcome but before `take`/`flush` would lose the answer: the check must come after the outcome is counted (the `finally` flush stores the wave).
   - Zero pending items (everything already answered, or no decisions) pass no loop safe point: the step-level cutoff (`VLM_STEPS`) must cover it, as S7's empty queue (F2 of T-VLMGATE).
   - Building `VlmSettings` at composition duplicates the stage's build; both are pure functions of the same config, so they agree.
2. **Questions (proposed answers taken, PM decision pending review):**
   1. Does `S9 aesthetic_vlm` join `VLM_STEPS`? Proposed: yes (evidence below, "Decision: VLM_STEPS").
   2. Move the budget-sentinel refusal (`vlm_stage.py:283-287`) to composition too? Proposed: yes, inside the same pure pre-flight helper; it is a pure profile refusal that today also fires after `Storage.open` (exit 3). Message and condition unchanged.
   3. The pinned-file check (`load_source`, `vlm_stage.py:278`) also refuses after `Storage.open`; proposed: not moved (reads project files, not the request check of decision 471): `Noticed, not done`.
3. **Plan:** (a) tests first, shown failing on `a42b11ab`; (b) a pure `vlm_settings_of` helper in `vlm_stage.py` called by `_decide` at composition and by `run_from_profile`; (c) `cancel.check` before every request is admitted and after every outcome; (d) `AESTHETIC_STEP` in `VLM_STEPS`; (e) docs Ctrl-C row; (f) mutants, lint, mypy, importer suites.

### Research required before code

Project-owned code only (no external API): `aesthetic/vlm_stage.py`, `cli/compose.py`, `vlm/client.py` (`check_requests`, `Dispatch`), `vlm/stage.py` (S7 safe points), `cancel.py`, `tests/vlm/test_vlmgate_stop.py`, `tests/cli/test_vlm_request_gate.py`, `tests/aesthetic/test_aesthetic_sources_e2e.py`.

### Configuration impact

None new. Values read on this path, all existing and validated: `aesthetic.enabled`, `aesthetic.source`, `aesthetic.vlm.role` (`ExportSettings.from_config`), `vlm.roles.<role>`, `vlm.backends.<backend>` incl. `extra_body` and `max_concurrency` (`VlmSettings.from_config`, checked by `check_requests`), `vlm.budget_calls.<backend>` (sentinel refused), `vlm.stage.prefetch_requests` and `vlm.stage.commit_answers` (`_positive`). The fix changes only WHEN the existing checks run (composition, before `Storage.open`) and adds stop reads; no key, default or literal is added. `VLM_STEPS` membership is step identity (protocol-bound).

### Class audit (aesthetic VLM path, bytes of `a42b11ab`)

| # | Kind | Site | Before `Storage.open`? | Stop read | Finding |
|---|---|---|---|---|---|
| A1 | settings build | `aesthetic/vlm_stage.py:281` `VlmSettings.from_config` | no (inside the step) | n/a | refusal exits 3; fixed: built at composition (`_decide`) |
| A2 | request check | `vlm_stage.py:289` `VlmClient(vlm, store)` runs `_checked` | no | n/a | fixed: `check_requests` at composition |
| A3 | budget sentinel | `vlm_stage.py:283-287` | no | n/a | fixed: same pre-flight helper |
| A4 | storage open | `cli/compose.py` plan `steps(store)` after `Storage.open` (`:538-559`) | is the open | `:538` before open | unchanged |
| A5 | request admission | `vlm_stage.py:112-125` `_requests` generator (pulled by `Dispatch._fill`, `vlm/client.py:1199`) | n/a | none | fixed: `cancel.check` before each request is read and yielded |
| A6 | after outcome | `vlm_stage.py:191-201` loop body | n/a | none | fixed: `cancel.check` after the outcome is counted and stored in the wave |
| A7 | exit salvage | `vlm_stage.py:202-205` `finally: drain(); flush()` | n/a | n/a | already stores every in-flight answer on any exit, an interrupt included; unchanged |
| A8 | step completion | `cli/compose.py:311-316` cutoff, `VLM_STEPS` `:210` | n/a | absent for S9 aesthetic | fixed: joins `VLM_STEPS` |
| A9 | pinned files | `vlm_stage.py:278` `load_source` | no | n/a | Noticed, not done (outside decision 471) |

### Decision: VLM_STEPS

`S9 aesthetic_vlm` joins `VLM_STEPS`. Evidence: the set is defined as "the steps that own a VLM client and spend paid requests (decision 466)" (`cli/compose.py:208-210`); the step owns one (`vlm_stage.py:289`, closed in `finally` `:303`, before `_guarded` returns to `_stage_result` `:310`); its outcomes are `done` or the partial `not_run` (`compose.py:875`) or `not_run` without decisions (`:873`), the shapes the cutoff converts. Without it a stop recorded with zero pending requests (no loop safe point is passed) or after the last outcome leaves `done`, and the step does not report its own `failed: interrupted` (the S7 empty-queue case, T-VLMGATE F2). A separate cutoff read would duplicate the same rule.

## Completion report

- **Work completed:** A1-A3, A5, A6 and A8 of the class audit fixed; A4 and A7 already correct; A9 noticed, not done.
- **Result and evidence:**
  - The new tests are `tests/cli/test_aesgate_gate.py` (3) and `tests/aesthetic/test_aesgate_stop.py` (5).
  - Against the `a42b11ab` src (`.tmp/aesgate/old/src`, `-o pythonpath=<old src>`): **7 failed, 1 passed**. The one that passes is `test_a_budget_sentinel...exits_1...`, a guard and not a reproduction: on base the profile's read-set refusal of the bound sentinel `vlm.budget_calls.*` (`profile/reads.py:268`) already stops `decide` before `Storage.open`. That cause is inferred from source and was not traced line by line.
  - Against the fixed src: 8 passed.
  - Mutants: 7 of 7 killed, each run on a scratch copy of `src` (`.tmp/aesgate/mutate.py`): m1 (no admission check), m2 (no after-outcome check), m3 (check before the outcome is counted), m4 (not in `VLM_STEPS`), m5 (no composition call), m6 (no `check_requests`), m7 (no budget refusal).
  - On the first pass m2 and m7 survived. That exposed two test gaps, now closed: the buffered-request test, and the direct `client_settings` test.
  - `ruff check`: "All checks passed!". `ruff format --check`: "4 files already formatted". `mypy --platform win32` and `--platform linux`: "Success: no issues found in 2 source files".
- **Important changes and reasons:**
  - `aesthetic/vlm_stage.py`:
    - New `client_settings` helper. It is pure and checks three things: the reference, the budget sentinel, and `check_requests`.
    - `run_from_profile` calls it first, so its refusal order changes: the budget or wire refusal now comes before the pinned-file check (`load_source`). Messages and conditions are unchanged.
    - `cancel.check` runs after the image read and before each request is yielded, the same placement as S7's feeder.
    - `cancel.check` also runs after each outcome has been counted and put in the wave. The existing `finally: drain(); flush()` stores what is in flight.
  - `cli/compose.py`: `_decide` calls `client_settings` at composition when the aesthetic source is `vlm`, and `AESTHETIC_STEP` joins `VLM_STEPS` (reason in "Decision: VLM_STEPS").
  - `docs/execution.md`: the Ctrl-C row now lists S9 `aesthetic_vlm`, with its safe points and the step-level cutoff.
  - `cli/outcome.py` and the teardown paths were not touched.
- **Problems, risks and remaining work:**
  - The stage still builds `VlmSettings` twice: once at composition and once in the stage. Both are pure and use the same config. The alternative, passing the settings through the runner, would change the `Runners.aesthetic_vlm` signature.
  - The stop tests use labelled dispatch doubles, not the real `Dispatch`. The buffered-request and in-flight doubles model `Dispatch.stop` and `Dispatch.drain` as written in `vlm/client.py:1177-1192`.
- **Noticed, not done:** the pinned-file check (`load_source`) still refuses after `Storage.open` (A9).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does `check_requests` check? | `src/curation/vlm/client.py:117-130` @ a42b11ab | raw | `_checked`: adapters, schemas, dry build; no storage, transport or credential | source-verified |
| What do `Dispatch` stop and drain do with buffered and in-flight requests? | `vlm/client.py:1177-1205` | raw | `stop` drops the buffered requests; `drain` waits for every one in flight; `_fill` pulls the iterable, then `_submit` | source-verified |
| Where does S7 place its safe points? | `vlm/stage.py:994-996`, `:1086`, `:1088-1090` | raw | before yield, after each outcome; salvage on any exit | source-verified |
| What do `cancel.check` and `request` do? | `cancel.py:195-205`, `:269-272` | raw | `Cancelled` (a `KeyboardInterrupt`) when a stop was recorded | source-verified |
| How does the completion cutoff work? | `cli/compose.py:306-320` | raw | `VLM_STEPS` members that did not fail re-read the stop after the body returns | source-verified |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Wire settings of the aesthetic role's backend (`extra_body` and the rest of the dry build) | `vlm.backends.<b>.*`, `vlm.roles.<role>.*` | `VlmSettings.from_config` + `check_requests` (now at composition of `decide`) | `configs/curation.example.yaml` `vlm:` | override: `test_a_refused_wire_setting...` control profile (exit != 1, storage opened once); refusal: same test, `extra_body: {model: ...}` exit 1, no open | configurable (existing) |
| Call budget of that backend | `vlm.budget_calls.<b>` | sentinel refused (now at composition) | example `budget_calls` | override: the control run (`10`); refusal: `test_a_budget_sentinel...` (`fit_from_pilot`, exit 1, no open) | configurable (existing) |
| `vlm.stage.prefetch_requests`, `vlm.stage.commit_answers` | existing | `_positive` (unchanged) | example | existing tests (unchanged path) | configurable (existing, unchanged) |
| Safe-point labels `"aesthetic_vlm request"`, `"aesthetic_vlm dispatch"` | none | n/a | n/a | `test_aesgate_stop.py` | protocol-bound (text of the `Cancelled` message, as S7) |
| `AESTHETIC_STEP` in `VLM_STEPS` | none (step identity) | n/a | n/a | `test_a_stop_with_nothing_left_to_ask...` | protocol-bound |
| Test values (`DIGEST`, `URL`, `teardown_s=5.0`) | n/a | n/a | n/a | n/a | test-only |

No profile key, default or threshold was added or changed; no `configs/` file changed, so the configs sweep and `test_config_key_effect.py` were not required.

## Steps

1. Tests first: `tests/cli/test_aesgate_gate.py` (2), `tests/aesthetic/test_aesgate_stop.py` (4). Base src copied to `.tmp/aesgate/old/src` while `git diff --quiet a42b11ab -- src` held (no `git archive`: worker guard).
   Shared slot (max 1) held by worktree t032 since 15:57; the base run waits in the limiter.
2. Fix: `client_settings` (pure pre-flight: reference, budget sentinel, `check_requests`) in `aesthetic/vlm_stage.py`, called by `_decide` at composition and by `run_from_profile`; `cancel.check` before each request is yielded and after each outcome; `AESTHETIC_STEP` in `VLM_STEPS`; docs Ctrl-C row.
   ruff, mypy win32/linux clean on the first pass; one format fix in the new test. Mutants m1-m7 built under `.tmp/aesgate/mut`.
3. Base 7 failed / 1 passed (guard); fixed 8 passed; mutants 7/7 killed after two tests were added (m2, m7 first survived).
   Importer set (`.tmp/aesgate/importers.sh`: tests/aesthetic, tests/cli, tests/vlm and 15 importer files elsewhere), `-n 2`: **1457 passed, 2 skipped in 463 s**, rc 0. Scratch trees removed; logs kept in `.tmp/aesgate/` (63 KB).

### not_run

- configs sweep and `tests/profile/test_config_key_effect.py`: not required, because no `configs/` key or comment changed.
- digest-pin suites: not required, because no pinned digest input changed.
- the whole suite: not run, because worktrees never run it (AGENTS.md section 13).

## Handoff

- **Current status:** fix complete on branch `aesgate` and not committed. Tests, mutants, lint and the importer set are green.
- **What was already done:**
  - Class audit A1-A9.
  - `client_settings` pre-flight at `decide` composition.
  - Two stage safe points.
  - `S9 aesthetic_vlm` in `VLM_STEPS`.
  - Docs Ctrl-C row.
  - 8 new tests, 7 of them failing on `a42b11ab`.
  - 7 mutants killed.
- **What the next agent must do:**
  - A fresh reviewer reviews `git diff a42b11ab -- src docs tests`.
  - The PM confirms three proposals, each pending user review:
    - the `VLM_STEPS` membership;
    - moving the budget-sentinel refusal into the pre-flight;
    - leaving A9 (`load_source` after `Storage.open`) out of scope.
- **What must not be repeated:**
  - the importer set on these bytes;
  - an old-revision run without `-o pythonpath=<old src>`;
  - relative test paths through `.tmp/aesgate/t.sh`, which changes to the project root.
