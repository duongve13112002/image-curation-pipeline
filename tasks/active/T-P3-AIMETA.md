# T-P3-AIMETA: the three P3 findings of the T-AIMETA Claude review

PM acceptance (2026-11-15): diff read in full (4 files, 12 insertions, 8 deletions): one YAML comment, the implementation-note entry in house format, two tests parametrized over `AI_MARKS`; worker runs 2167 passed / 2 skipped (`tests/flags`, `tests/profile`, `test_s8_policy.py`) and 329 passed / 1 skipped (other example-config readers); mutant on `_filter_keys` (png_prompt ignored) killed. Accepted without a separate reviewer (P3 tests, comment and docs only; no runtime code changed).

Kind: code (P3 follow-up). R-IDs: R-035, R-001, R-003. Source: `tasks/active/T-AIMETA.md`, section "Review (Claude)", findings F1 to F3 (T-AIMETA merged as `8027edb`).

- F1 `configs/curation.example.yaml:427`: the per-mark `ai_metadata` actions have no comment (presence only; why only `exif_software` is `flag`; a configured `reject` acts alone in S8).
- F2 `docs/implementation-notes.md:491`: the T-AIMETA entry is an H1 without date or R-IDs, unlike every other entry (H2 with date and R-IDs), and omits the rejected alternatives (all `reject` for one mark; one merged flag).
- F3 `tests/flags/test_s5_stage.py:197`: the stage-hash scope parametrization covers `c2pa` only; the other five marks are untested.

## Worker log
