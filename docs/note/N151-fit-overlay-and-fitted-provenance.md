# N151 The dev-fitted overlay and the `fitted` provenance block

- **Source:** this repository (`src/curation/fit/overlay.py`, `src/curation/profile/rules.py` rule `fitted_origin`, `configs/curation.dev.fitted.yaml`)
- **Class:** source-verified (code and tests); assumption for the design (PM decision pending user review)
- **Verified by:** T-022a piece 1 implementer, `tests/fit/test_fit_run.py`, `tests/fit/test_fit_profile.py`
- **Checked:** 2026-11-12
- **Used in:** `src/curation/fit/overlay.py`, `src/curation/profile/`

## Design

- The fit mode writes only `configs/curation.dev.fitted.yaml` (`extends: curation.dev.example.yaml`, `purpose: smoke`). The hand-written header sits above the marker line `# --- below this line: written by \`python -m curation.fit\` ---`; the generated values and the block `fitted: {origin: dev, evidence: [report paths], keys: [dotted keys]}` sit below it and are rewritten each run.
- After writing, the file is loaded again and every written key must read back equal; on failure the old bytes are restored. A header that already sets a key the fit owns is refused.
- `fitted_origin` (a cross rule, every mode): origin `dev` needs `purpose: smoke`, origin `production` needs `purpose: production`; every listed key must exist and be a non-sentinel value; every evidence file must exist under the project root. A production profile that extends the dev-fitted file is refused with "a production run never reads values fitted on the dev machine".
- `possible_dup_band` is the object `{phash_hamming_max, sscd_cosine_min}` (it was an opaque list), validated to lie inside `dedup.near_dup.start` and not tighter than `dedup.near_dup`.

## Limits

- **Hand-copy limit:** the refusal works through the `fitted` block. A value copied by hand into a production profile without the block cannot be detected by the loader; a test documents this (`test_a_production_profile_without_the_block_loads_which_is_the_documented_hand_copy_limit`). Review of a production profile must check the origin of its numbers against the evidence reports.
- A rerun that no longer adopts a value drops it from the generated region (the region is rewritten whole).
- Evidence reports go under `fit.report_root` (default `runs/fit`), which Git ignores: committing evidence needs `git add -f` or another root.
- `status: ready` in the fitted file means only that the fit mode accepts it; the file is for smoke runs.
