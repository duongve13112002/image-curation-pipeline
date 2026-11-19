# T-P3BATCH8: residual P3 of the T-DEVPROV delta re-review

Test-only change; no runtime behaviour, profile key or digest input changes.

## Findings

| ID | Source | File | Finding |
|---|---|---|---|
| F-1 | T-DEVPROV Opus delta re-review R1 | `tests/fit/test_devprov_profile.py:347-350`, `src/curation/profile/rules.py:1067` | The containment test for a `source_overlay` resolved outside the project root matches text that the schema path problem (`paths.check_relative`) also carries, so removing the rule's own containment check in `_source_values` still passes (reviewer mutant m1: the rule's message became "does not load" and the test passed). The comment at `rules.py:1067` wrongly calls the check redundant. |

## Root cause and decision (S31, written before any fix)

Two checks emit the containment text: the schema `path`-code problem (`paths.check_relative`, rules.py ~1618) and the rule's `cross`-code problem in `_source_values`. First attempt (assert `[cross]` + text) still passed mutant m1 because, with the rule's check removed, the rule loads the outside file, the loader refuses it, and the `cross` message `the source overlay ... does not load: <loader's containment text>` quotes the same text. So code alone is not enough: the test now needs code `cross`, the text, and no `does not load` (`is_rule_containment`). The `..` case (`../elsewhere.yaml`) asserted only the key name, which any problem on that key carries; it now asserts the schema's `'..' segment` text. Comment at rules.py:1067 now says the check is reachable. No runtime behaviour change.

## Results

- Mutants on a scratch copy of `src` (import origin probed = the copy): m1 containment check removed -> FAIL (it passed before the tightening); m2 rule code `cross`->`path` -> FAIL; m3 rule message -> "does not load" -> FAIL; m4 missing-file message changed -> FAIL. All killed; not_run: further mutants (budget).
- Real bytes: `test_devprov_profile.py test_fit_profile.py test_fit_region_ownership.py` (-n 2, test_slot) = 80 passed, 1 skipped (symlink test, platform) before the last import-only edit; rerun below.
- ruff check clean; ruff format --check clean; mypy: the two pre-existing `profile_rules.fspath` attr-defined errors removed by importing `curation.fspath` directly.
- Not needed: configs sweep and `test_config_key_effect` (no `configs/` key change); digest-pin suites (no pinned digest input change).
- Changed: `tests/fit/test_devprov_profile.py`, comment in `src/curation/profile/rules.py`. Noticed, not done: none.

Current status: fix done, verified. What was already done: root cause, tests, comment, mutants. What the next agent must do: PM review and commit. What must not be repeated: asserting on containment text or code alone.
