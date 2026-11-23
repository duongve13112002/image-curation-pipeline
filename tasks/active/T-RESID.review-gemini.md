# Review Report: T-RESID (diff `2ad33a7..6db4aa55`)

Reviewer: Gemini Flash (Antigravity job gem-tresid), read only, no tests run.

## Checks
- (a) Bypass: an overlay cannot bypass the rule, because `root_fit_sentinels` reads the root of the chain and the check runs on the merged leaf. Renamed keys are refused by schema validation. A one-file production profile is not checked (P3 1). The three exempt keys are start inputs read by fit runs, not fitted outputs.
- (b) Refusal messages name the key, value, sentinel and remediation (`profile/rules.py:542-548`). The dedup mismatch names the keys and both descriptors (`rules.py:506-509`). The aesthetic head refuses a claims digest mismatch (`head_binding.py:220`).
- (c) Old records without `dedup_model` or the claims column stay readable (`rules.py:502-503`; `head_binding.py:217`), and a mismatch is refused.
- (d) `raw_text` holds only the response body. No request or response headers are stored.
- (e) Retained literals (`FIT_WRITTEN_SENTINELS`, `FIT_START_INPUTS`, `DEDUP_FITTED_PREFIXES`, `CLAIMS_COLUMN`) are protocol-bound.
- (f) Tests assert exact problem paths and messages. The implementer reports 8/8 mutants killed.

## Findings
- P3 1: a one-file production profile (`len(chain) == 1`) skips the hand-copy check (`profile/load.py:401-402`, `rules.py:525-527`). Documented in N151:44; PM decision pending user review.
- P3 2: `fit/evidence.py:387-388` omits `dedup_model` when `info["dedup_model"]` is not a mapping. This keeps test doubles working; production fit runs set the mapping.

## Not checked
Test execution, quoted from the implementer: the profile and fit sets passed 2486 with the configs sweep and `test_config_key_effect`, and the aesthetic tests passed 170.

Verdict: PASS
