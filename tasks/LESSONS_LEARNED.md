# Lessons Learned

Read the Rules digest before every task (AGENTS.md section 9). Each line is a prevention rule; a recurring or multi-attempt mistake adds an entry under "Recent entries" (symptom, root cause, prevention, evidence); fold old entries into the digest and archive them verbatim.

## Rules digest

### Research and evidence

- A research agent's number is a lead. In the first round, agents misreported a pHash F1 (0.70, real 0.72), the captioning model (GPT-4.1, real GPT-4.1-nano) and a watermark model's accuracy filed under AI-generated detection ([N080](../docs/note/N080-research-report-audit.md)); open the primary source (PDF text or API) before a number enters a note or a threshold.
- A benchmark on a tiny or different domain proves a ranking at most, never a threshold ([N001](../docs/note/N001-institutional-books-ve.md): 376 book-illustration crops).
- Timing from FLOP counts is an estimate; label it and plan a measurement.

### Agents and process

- Files copied from another project carry its bindings (package name, paths, branches, runners, decision numbers, numeric start points such as `applied_from_decision`); put every project value in `.agents/project.json` and let `setup_project.py check` find leftovers (`foreign_bindings`).
- Two byte-identical rule files drift and double the context; keep one `AGENTS.md` and import it from `CLAUDE.md`.
- Tests that pin another project's text (hashes, verbatim rule wording) break on reuse; test structure and budgets instead.
- Prose rules are not enforced; a rule that must hold needs a hook or CI check (N060, N066).
- Generated text with escaped Unicode can garble Vietnamese; write raw UTF-8 and re-read the result.

## Recent entries

- **2026-11-10, condensing dropped a rule.** Symptom: the rewritten PM_POLICY lost the instruction to arm the 45-minute supervisor (it survived only as standing rule S26). Root cause: the policy was condensed from memory of its sections, not by checking every rule of the old text against the new one. Prevention: when condensing, list each rule of the old file and mark where it now lives (or that it was archived on purpose) before deleting the old text.
- **2026-11-11, supervisor armed at 28 minutes instead of 45.** Symptom: the PM started `pm-supervisor.ps1 -MaxMinutes 28` and the user corrected it ("super visor nên cho default là 45 phút"). Root cause: the Monitor tool ends a watch after 30 minutes, and the PM shortened the heartbeat to fit the tool instead of keeping rule S26. Prevention: the heartbeat is always 45 minutes; when the Monitor tool cannot hold it, run `pm-supervisor.ps1 -MaxMinutes 45 -ExitOnEvent` as a background job (its completion notice is the wake-up) and re-arm it after each wake.
- **2026-11-11, the PM's own reader cut a review and the tool was blamed.** Symptom: the Gemini review of T-CI looked truncated mid-sentence and was logged as a defect of `gemini-review.ps1`; its last finding (`gh_json` parses stdout plus stderr, `tools/ci/gh_ci.py:184`) and its verdict were never read, and the T-005 approach note lost half of its pre-mortem. Root cause: the PM's local helper printed only the first 6000 characters of a reply and nothing said so. Prevention: a reader of a worker or review result prints the whole text and its length; before reporting a tool defect, read the raw result file once; a reply that ends without the verdict the prompt asked for is re-read from the raw file, not relayed.
- **2026-11-11, an empty task note cost a scout run.** Symptom: an Antigravity scout returned an empty reply after a refused read. Root cause: `gemini-ws.ps1` takes the task file from the `-Head` commit and wrote an empty `notes/` file because the task file was uncommitted; the PM did not look at the workspace notes before launching. Prevention: check that `notes/<task>.md` is not empty before starting a job (the tool should refuse: tooling fix list), and name only files that exist in the workspace.
- **2026-11-11, a workflow edit pushed without its own tests turned a CI window red.** Symptom: CI window 6 failed on all four jobs in `tools/ci/tests` (CI-7). Root cause: the PM added a step to `.github/workflows/ci.yml` and ran only the pipeline tests; `tools/ci/tests` pins the workflow's content and was not run. Prevention: after any edit of `.github/workflows/` run `tools/ci/tests` locally before the push; a merge that adds a test tree to CI also runs that tree's lint.
- **2026-11-11, a behaviour change left a platform-skipped test of another tree asserting the old behaviour.** Symptom: CI window 10 was red on both Linux jobs in `tests/stages` (a Linux-only test still expected the name refusal that decision 108 removed) and on both Python 3.11 jobs in `tests/storage` (a guessed frame margin). Root cause: the PM's brief for T-005c changed input-name behaviour but kept `tests/stages/**` out of scope, and the dev machine (Windows, Python 3.12) skips or passes both tests. Prevention: a brief that changes behaviour lists every test tree that asserts it, and its class sweep covers tests skipped on the dev platform and margins tied to one interpreter; such tests are reasoned line by line before the merge, not left to CI.
- **2026-11-11, a decision marker pointed at a Git-ignored file.** Symptom: CI window 13 red on all four jobs in "Decision applied markers" only (decision 119: `applied: .tmp/pm-state/pm-continuation.md`). Root cause: the PM named its own scratch note as an applied location; the file exists on the dev machine, so the local check and the pre-push lint passed. Prevention: `applied:` names only tracked repository files; the checker is to verify that (T-TOOL-4 C11).
