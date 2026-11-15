# T-ABSPATH

## Brief header

- **Goal:** Remove the machine's absolute checkout path from tracked live task files, so tests and lint behave the same in every checkout and in CI.
- **Done check:** `git grep -n -e "D:/Project""_github" -e "D:\\Project""_github" -- tasks/active` prints nothing (the pattern is split so this line does not match itself); only `.agents/project.json` (foreign_bindings), `tools/agent-workflow/tests/test_agy_lib.py` (fixture) and verbatim `tasks/archive/` files still match.
- **Scope:** the 24 files under `tasks/active/` that match.
- **Out of scope:** `tasks/archive/` (verbatim history), `.agents/project.json`, tests, tools.
- **Trivial:** yes (mechanical text replacement, no runtime code).

## Steps

1. Listed matches in `tasks/active` (case-insensitive, both slash styles): 197 occurrences in 24 files, plus the Done-check line of this file.
2. Rewrote the root with one byte-preserving script under `.tmp/T-ABSPATH/` (since deleted): `<root>\.venv\...` became `<project>\.venv\...`, `<root>\<relative>` became the project-relative path, bare root became `<project>`. Changed 24 files; no other edits. Reason: 197 Edit calls exceeded the budget; the rule set is the brief's.
3. Split the pattern in this file's Done-check line so the file does not match itself.
4. Re-grep: no matches in `tasks/active`.
5. Ran `test_setup_project.py` through `test_slot.py`: 12 passed.

## Handoff

- **Current status:** done. Grep clean; `test_setup_project.py` 12 passed.
- **What was already done:** the rewrite above; `tasks/archive/`, `.agents/project.json`, tests and tools untouched.
- **What the next agent must do:** commit the 24 modified files plus `tasks/active/T-ABSPATH.md` (PM).
- **What must not be repeated:** do not re-add the checkout root to `tasks/active`; the Done-check line keeps its pattern split.
- **Noticed, not done:** `tools/agent-workflow/tests/test_doc_budgets.py` does not exist in this tree, so it was not run.
- **Configuration audit:** not applicable (docs only, no runtime change).
- **Result / not_run:** `test_doc_budgets.py` not run (missing). No Git writes.
