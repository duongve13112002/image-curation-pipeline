### Review of T-NSFWSIG (diff 11e7a9b..281404b)

#### Findings

##### Finding 1 (Blocking)
- **Severity:** P2
- **File:line:** [run.py:82](../../src/curation/fit/run.py#L82)
- **Reproduction:** Run `run_experiments` with benchmark labels under `soft.nsfw` against an existing store/run ID containing a committed shard from before this change with a profile lacking `filters.nsfw.safe_labels`. Because `RULE_REVISIONS["soft.nsfw"]` remains at `2`, and the profile `view` and `bench_digest` for a pair-less profile are identical to the pre-change digests, `store.resume_check(STAGE, shard, stage_hash, input_digest)` evaluates to `done=True`. `_experiment` reads `results.json` and returns the stale `soft.nsfw_nudenet` result instead of computing the new `soft.nsfw_safe_probability` `not_run` result.
- **Observed vs Expected:**
  - *Observed:* `RULE_REVISIONS["soft.nsfw"]` was left at `2`. The task author acknowledged in [T-NSFWSIG.md:582](T-NSFWSIG.md#L582) that *"A fit run directory written before this change resumes its old shard, which still holds `soft.nsfw_nudenet`: refit under a new run id."*
  - *Expected:* Per R-031 and the explicit contract of `RULE_REVISIONS` ([run.py:67-69](../../src/curation/fit/run.py#L67-L69): *"Advance the entry of every experiment whose algorithm, guard or evidence changes (a result committed under an older revision never resumes: it was computed by another rule)"*), `RULE_REVISIONS["soft.nsfw"]` must be bumped to `3` so that resumed fits under existing run IDs recompute and return the updated experiment set.
- **Minimal fix:** In [run.py:82](../../src/curation/fit/run.py#L82), change `"soft.nsfw": 2` to `"soft.nsfw": 3`.

---

##### Finding 2 (Advisory)
- **Severity:** P3
- **File:line:** [T-NSFWSIG.md:6](T-NSFWSIG.md#L6) and [T-NSFWSIG.md:96-100](T-NSFWSIG.md#L96-L100)
- **Reproduction:** Read the task brief header and handoff in [T-NSFWSIG.md](T-NSFWSIG.md).
- **Observed vs Expected:**
  - *Observed:* Line 6 states *"Current status: Step 0 written; no runtime edit made; stopped on two blockers"*, and lines 96-98 under `## Handoff` state *"blocked on questions 1 and 2; no file changed except this one"*, which contradicts the implementation recorded in Attempt 2 (lines 72-87).
  - *Expected:* Header status and handoff section should be updated to reflect the completion of Attempt 2.
- **Minimal fix:** Update `Current status` and `## Handoff` in [T-NSFWSIG.md](T-NSFWSIG.md) to reflect Attempt 2.

---

#### Checklist Verification Summary

1. **Removal Correctness:** Clean. `SIGNAL`, `_nudenet`, `NUDENET`, and `CUT_KEY` were completely removed from [soft_nsfw_sources.py](../../src/curation/fit/soft_nsfw_sources.py). No remaining callers exist in `src/`, `tests/`, or `configs/`. Caller `run_experiments` in [run.py:273](../../src/curation/fit/run.py#L273) and downstream reports remain consistent.
2. **Resume and Identity (R-031):** Failed due to unbumped `RULE_REVISIONS["soft.nsfw"]` (Finding 1).
3. **R-001 & R-009:** Clean. [filters.py:34](../../src/curation/flags/filters.py#L34) pins `NSFW_SIGNALS = ("nsfw_level",)`. With `reject_requires_two_models: true`, explicit rejects are capped to `review`. Documentation in [S5-soft-flags.md](../../docs/stages/S5-soft-flags.md), [contracts/README.md](../../contracts/README.md), and [G-ground-truth.md](../../docs/stages/G-ground-truth.md) accurately describes the one-model state and explicitly disclaims CSAM screening.
4. **R-004:** Clean. No threshold was hardcoded; sentinels in [curation.server.proposal.yaml:93](../../configs/curation.server.proposal.yaml#L93) remain intact pending measured prevalence.
5. **Tests & Audit:** Clean. New tests in [test_fit_nsfw_benchmark.py](../../tests/fit/test_fit_nsfw_benchmark.py), [test_fit_nsfw_safe_probability.py](../../tests/fit/test_fit_nsfw_safe_probability.py), and [test_s5_filters.py](../../tests/flags/test_s5_filters.py) pin the new behavior and fail without it. The configuration audit in [T-NSFWSIG.md:79-87](T-NSFWSIG.md#L79-L87) is complete.

*What could not be checked:* Live test execution and file creation were not run pursuant to the execution constraints of this review turn.

---

Verdict: FAIL
