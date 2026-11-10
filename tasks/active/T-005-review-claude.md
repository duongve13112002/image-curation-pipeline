# T-005 review (Claude family reviewer)

Kind: review
R-IDs: R-004, R-033, R-037, R-040
Task file: tasks/active/T-005-review-claude.md
Test sets: not applicable: the evidence-hash, JSON-depth and digest-pin suites do not exist yet (no stage code); the suites that do exist are in scope: the configs sweep (every shipped file under `configs/` loaded by a test), `test_config_key_effect`, the schema drift test, and every test importing a module you question, all under `tests/profile`

## Brief header

- **Goal:** one independent high-risk review of commit `09ad357` ("Add the profile schema and loader"), which you did not write. Every later pipeline stage reads its settings only through this loader, so a hole here becomes a hidden default or an accepted bad value everywhere.
- **Done check:** a findings list in this file under `## Review`, each with severity P0 to P3, file and line, a reproduction (a test you ran or the exact code path), observed versus expected and a minimal fix, then one line `PASS` or `FAIL` (FAIL only for a proven P0 to P2).
- **Scope (read):** `git show --stat 09ad357`; `src/curation/profile/`, `tests/profile/`, `pyproject.toml`, `requirements-cpu.txt`, `contracts/schemas/*.schema.json`, the diff of `configs/`, `contracts/README.md`, `contracts/vlm-request.md`, the notes `docs/note/N102` to `N105`, and the implementer's task file `tasks/active/T-005-profile-schema-loader.md` (brief, Step 0, the PM's approval is summarised under its Step 0, research evidence, configuration audit, `Noticed, not done`). You may write only this task file and probe tests under `.tmp/T-005-review/`.
- **Out of scope:** fixing anything; style-only remarks; `tools/`, `.github/` (another worker is changing them now); Git writes; network; `.secrets/`.
- **Output:** a reply under 15 lines (verdict, counts by severity, the three most severe in one line each); details in this file.
- **Step budget:** about 50 tool calls; past it, stop and report.
- **Run limit:** 75 minutes; CPU only; no GPU, no network, no paid calls.
- **Trivial:** no.

## What to check (in this order)

1. **Research evidence first:** every external behaviour the code relies on (PyYAML events and duplicate keys, jsonschema API and draft, path resolution on Windows and Linux, canonical JSON) has a row; verify two of them yourself in the installed versions.
2. **Refusal classes, by attack:** write probes (labelled, under `.tmp/T-005-review/`, run through `tools/agent-workflow/test_slot.py` with the project `.venv` interpreter by its absolute path) that try to get a bad profile accepted: an unknown key at every nesting level; a missing key hidden by a default in source (search the package for defaults: `.get(` with a fallback, `or <literal>`, default arguments, dataclass defaults); a sentinel as a quoted string, inside a list, inside a map value, in a key position, with different case or surrounding spaces; a sentinel reaching a numeric or enum check; YAML tricks (anchors and aliases, merge keys `<<`, tags such as `!!python/object`, duplicate keys at depth, multi-document files, a byte-order mark, tabs, very deep nesting, very large scalars); text that looks like a boolean, number, octal, date or null in keyword, folder and description values (it must stay the exact text); `extends` cycles, a parent outside the configs folder, an overlay touching a block it may not touch; list merge behaviour.
3. **Sentinels per mode:** for each run mode of `docs/execution.md`, the keys whose sentinels are refused match the stages that mode runs; a key with no owner stage fails a test; `inspect` never passes as a run level. Check the implementer's open point: stage documents S1, S3, S4 and S5 mention threshold keys while `execution.md` lets `score` run with `fit_from_*` thresholds; say what the code does and whether any value could be silently used while still a sentinel.
4. **Paths and credentials:** containment after resolving links (a link or junction that escapes the root, `..`, drive letters, UNC paths, case on Windows, a relative path with a different working directory); credential entries are never opened, listed or stat-ed, and a path outside `.secrets/` is refused; an object-store URI is told apart from a path only through the backend value and the scheme registry.
5. **One definition:** the JSON Schema files are generated from the same spec the validator uses and the drift test really fails when one changes (mutate one and run it); `vlm_role.v0` matches `contracts/vlm-request.md`; the note in the report that `profile.v0` rejects a sentinel inside a role while the loader accepts it at inspect level: is that a contradiction a user will hit?
6. **Determinism (decision 92, multi-machine later):** two loads from different working directories give byte-identical canonical output and the same per-stage hash input; no process-local state, no dependence on dictionary order, locale, platform path separators or line endings of the profile file (CRLF versus LF must give the same result).
7. **Configuration audit:** every retained literal is classified; look for a `defect` (a deployment choice typed in source, a single-value enum that pins a user choice, a cap constant). The implementer flags `ground_truth.gold_source.layout` as a single-value enum: judge it against AGENTS.md section 5.
8. **Decisions honoured without narrowing:** 79 (keyword separator is a profile value), 83 (keyword comparison key), 88 (call budgets are integers or `ask_user`), 89 (`vlm.image_max_side` null or a positive integer, one value for every provider), 56 (data root path or object-store URI).
9. **Tests:** real code paths; Hypothesis uses the derandomized profile; add at most 3 mutants of your own on lines you doubt.

## Task brief

- **Task name:** T-005 review, Claude family.
- **Responsible role:** reviewer (read-only; Step 0 at the top of `## Review`, then continue).
- **Task difficulty and assigned model:** high-risk review; Claude Code CLI worker, Sonnet 5.5, a fresh session that did not write the change.
- **Reasoning effort and reason:** high; the foundation of every stage's configuration.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** the change is committed locally as `09ad357`, not pushed. The implementer reports 611 passing tests and 10 killed mutants; the PM reran the suite once (611 passed, 1 skipped), ruff and mypy pass, and applied `ruff format` to the new files (no logic change).
- **What was already done:** an approach scout's hazard map (`.tmp/T-005/approach-note.md`); a parallel review by Gemini runs at the same time (you do not see it).
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never read `.secrets/`; the package is not installed, tests find it through the settings in `pyproject.toml`; scratch only under `.tmp/T-005-review/`, removed before the report except small cited files.
- **What must not be repeated:** rerunning the implementer's whole suite (run your probes and the tests of the lines you question); unproven or style-only findings.
- **Ignored evidence paths:** `.tmp/T-005/` (approach note, the implementer's probe script).

### Research required before code

None: a review; external claims are checked against the implementer's `Research evidence` table and the installed packages.

### Configuration impact

None: read-only review.

## Review

(reviewer fills)
