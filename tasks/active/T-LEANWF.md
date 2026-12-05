# T-LEANWF: brief footer by reference (decision 721 B) and the small-fix lane marker (721 A)

## Task brief

- **Task name:** T-LEANWF. Kind: code. R-IDs: R-040; decisions 329, 721.
- **Responsible role:** builder (Claude Code, assigned agent).
- **Task difficulty and assigned model:** small tooling change; model as set by the PM (not self-claimed).
- **Reasoning effort and reason:** set by the PM.
- **Preloaded skills:** none.
- **Expected output:** `brief_lint` accepts the verbatim footer or a reference block (path + sha256 + the most-broken rules verbatim); `Lane: small-fix` is machine-checked.
- **Constraints and security cautions:** no commit, no `.secrets/`, CPU only, tests through `test_slot.py`.
- **Ignored evidence paths:** None: the verdict depends only on tracked files and the test output quoted here.

### Research required before code

`tools/agent-workflow/brief_lint.py` and `tests/test_brief_lint.py`, `cli_worker.py` `lint_gate`, `.agents/policy/AGENT_BRIEF_FOOTER.md`, `PM_POLICY.md` decision 721 bullet, `tasks/LESSONS_LEARNED.md`.

### Configuration impact

None: agent tooling only; no pipeline profile key, model, device, path or lifecycle setting changes. The new literals are header vocabulary and the evidence-chosen rule numbers (classified below).

## Step 0 (approved in the brief)

1. **Unknowns and failure modes:** CRLF checkouts change the footer bytes (hash must be taken over the normalized text); quoted rule text could trip the always-rules (git-write) lint; a footer renumbering could make the chosen rule numbers stale; `--require-footer` only knew the heading.
2. **Questions:** none open (brief settles the design; S36 forbids word lists, so the lane uses explicit header lines).
3. **Plan:** (a) reference form in `_brief_findings` plus `--footer-ref` printer; (b) `Lane:` header checks; (c) tests and mutants; (d) one sentence each in the footer heading and ORCHESTRATION section 8; (e) lint, format, mypy, report.

## Steps

- Step 1 (research, ~12 calls): read brief_lint, its tests, `cli_worker.lint_gate` (calls `lint_message(full=...)` with the footer text: no change needed there), footer, PM_POLICY 721 bullet. Rule choice counted by `.tmp/T-LEANWF/count_rules.py` (kept as evidence).
- Step 2 (code, ~10 calls): reference block (`footer_digest`, `footer_reference`, `_footer_ref_findings`, `--footer-ref`, `--require-footer` accepts it) and `_lane_findings`; 16 new tests; 1 heading edit, 1 ORCHESTRATION sentence, 1 agent-setup skill line synced with `setup_project.py apply`.
- Step 3 (checks, ~10 calls): tests, ruff, format, mypy, 7 mutants; next: report.

## Completion report

- **Work completed:** decision 721 B: a brief may end with the block `brief_lint.py --footer-ref` prints instead of the whole footer: `Footer: \`.agents/policy/AGENT_BRIEF_FOOTER.md\` sha256:<64 hex> (read the whole file ...)` then footer rules 1, 2, 7, 10, 18 verbatim. Refused: wrong path, stale/short hash (hash over `_clean(footer)`, so CRLF checkouts agree), any block line that is not a footer rule verbatim, a missing chosen rule, a block inside a fence. Decision 721 A: `Lane: small-fix` needs `Kind: code`, `Regression test:` and `Small-fix scope:` (>= 20 characters; the scope names a file-shaped token); an unknown lane is refused; no word list (S36).
- **Result and evidence:** the reference block is 6 lines / 1,907 characters against the footer's 24 lines / 4,989 (saves 18 lines, 3,082 characters, 62%; the brief's "about 35 lines" counted wrapped lines, this file holds one line per rule). `cli_worker.py start/send` lint unchanged (same `lint_message` call).
- **Rule choice evidence (84 lesson entries of `tasks/LESSONS_LEARNED.md`, topic markers per footer rule, `count_rules.py`):** rule 1 environment 16, rule 2 never-touch 10, rule 7 nothing running 9, rule 10 test slots 9, rule 18 limit or must-fix 7; next: 5 mutants 5, 8 cleanup 5, 9 configuration 4, 4 report 4. Explicit "rule N" citations are rare (17: 2; 6, 10, 15: 1 each). Class: experiment (keyword-marker count, approximate; markers were tightened once for 5, 9, 18 after reading the hits).
- **Commands and results** (venv python, `test_slot.py`, basetemp under `.tmp/T-LEANWF/`):
  - `pytest -q tools/agent-workflow/tests/test_brief_lint.py tools/agent-workflow/tests/test_audit_extract.py`: `200 passed, 3 skipped`. Only these two files (they import `brief_lint`; the cli_worker lint-gate tests live in `test_brief_lint.py`); the other agent-workflow tests are not isolated from the live ledger and were not run.
  - `ruff check` (2 files): `All checks passed!`; `ruff format --check`: `2 files already formatted`.
  - `mypy --platform win32` and `--platform linux`: `brief_lint.py` clean; `Found 6 errors in 1 file`, all in `test_brief_lint.py` lines 54, 424, 473, 509, 529, 721 (pre-existing: HEAD gives the same 6).
  - Mutants (scratch copy, 7/7 killed): path check off, hash check off, verbatim check off, lane kind check off, lane minimum 1, scope file check off, digest over raw text.
- **Important changes and reasons:** `brief_lint.py` (rules, CLI), `tests/test_brief_lint.py` (+16 tests), footer heading `(verbatim, or \`brief_lint.py --footer-ref\`)`, ORCHESTRATION section 8 one sentence, `.agents/skills/agent-setup/SKILL.md` one clause (+ synced `.claude/skills/`; `apply` also re-rendered the worktree's Git-ignored `.claude/settings.local.json`).
- **Problems, risks and remaining work:** (1) the footer is over its 4,600 budget before this change (4,978 at HEAD; now 4,989, +11). (2) PM_POLICY line 56 and `CLAUDE_CLI_SUBAGENTS.md`, `CODEX_JOBS.md` still say "verbatim footer" (outside scope; still true, now one of two forms). (3) Every footer edit makes old reference blocks stale until regenerated (intended). (4) The lane checks presence and shape only; qualification stays PM judgement.
- **Noticed, not done:** footer and LESSONS_LEARNED over budget; `settings_drift.py` footer-slot check not run (rule 10 text unchanged).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where workers' briefs are linted | `tools/agent-workflow/cli_worker.py` `lint_gate` (HEAD) | raw | `lint_message(full=..., footer=<file text>)`; no change needed | source-verified |
| `hashlib.sha256(...).hexdigest()` | CPython stdlib, installed venv | raw | 64 lowercase hex characters | documented |
| Which rules break most | `tasks/LESSONS_LEARNED.md` | raw, counted | see Rule choice evidence | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `FOOTER_PATH` | none (repository layout) | path compare after `\`/`./` folding | n/a | windows spelling accepted; other path refused | protocol-bound |
| `FOOTER_REF_RULES` (1, 2, 7, 10, 18) | none (evidence above) | each must exist in the footer | n/a | `test_every_most_broken_rule_exists_in_the_footer`; missing rule refused | protocol-bound |
| `LANES` (`small-fix` -> `code`) | none (header vocabulary, decision 721) | exact value, case-folded | n/a | other kinds and unknown lane refused | protocol-bound |
| `_LANE_MIN_CHARS` 20 | none (layout, as `_RCA_MIN_CHARS`) | length | n/a | short line refused; mutant to 1 killed | protocol-bound |

No pipeline profile value changed (Configuration impact: None).

## Handoff

- **Current status:** done, uncommitted in worktree `leanwf`; all checks above pass except the pre-existing test-file mypy errors.
- **What was already done:** reference form and lane in `brief_lint`, tests, 7 mutants, docs one-liners, skill sync.
- **What the next agent must do:** review the delta; the PM decides whether PM_POLICY line 56 and the CLI docs mention the reference form, and generates blocks with `brief_lint.py --footer-ref`.
- **What must not be repeated:** the rule-count analysis (numbers above) and the full agent-workflow suite in this worktree.

Cost: about 40 tool calls, about 35 minutes wall time, 0 review rounds, defects after merge: n/a (not merged).

## Review 1

Step 0 (read-only): diff and task file read; probes only on scratch under `.tmp/T-LEANWF-review/`; no source or test change.

**Verdict: PASS** (no P0-P2). Tests: `test_brief_lint.py` 189 passed, 3 skipped (through `test_slot.py`, `-n 2`). Skill copy: `cmp` of `.agents/skills` and `.claude/skills` agent-setup is identical; the three doc edits are one sentence or clause each and match the diff.

Probe 1 (`.tmp/T-LEANWF-review/probe.py`, `lint_message(full=True)` with the real footer): refused: truncated rule (lines 5 and 9), only 4 of 5 rules, stale/wrong hash and wrong path (covered by existing tests, read). Accepted: CRLF brief; the verbatim path is untouched (`_clean(footer) in _clean(text)` runs first, reference logic only in its `elif`). Hash: `_clean` folds CRLF and trailing blanks; the CLI reads the footer with `utf-8-sig` (`cli_worker.py:480`, `_read`), so BOM and line endings give the same bytes on Windows and Linux. A footer passed with a raw BOM to `footer_digest` differs, but no production caller does that.

Findings:
- **P3** `brief_lint.py:_footer_ref_findings` (block end) and `_brief_findings`: placement is not enforced. Observed: the block at the start, in the middle, or followed by more text after a blank line gives no footer finding. Expected (review brief check 1): refused unless last. Parity: the verbatim footer is not position-checked either, so no quality is lost against HEAD. Minimal fix: after the block, require no non-blank line (the footer is last in every brief the PM writes).
- **P3** same function: `quoted` is a set, so a rule quoted twice (adjacent, or later after a blank line) is accepted. Expected: refused. Minimal fix: a `rule in quoted` check adds a finding.
- **P3** `_lane_findings`: the scope "names a file" check is the loose `_APPROACH_READ_FILE` shape (any `word.ext`); presence and shape only, as the task file states. Accepted limit, qualification stays PM judgement.
- No keyword list is used for product logic; `count_rules.py` under `.tmp` is PM evidence only.
