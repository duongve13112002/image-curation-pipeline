# N153 A4 statistics: the binomial interval, the paired group bootstrap and the verdict rule

- **Source:** Wilson, E. B. (1927), "Probable inference, the law of succession, and statistical inference", JASA 22(158); the formula below is the standard score interval (also in [G-ground-truth](../stages/G-ground-truth.md), `ground_truth.intervals`); the percentile bootstrap (Efron, 1979) resampling whole groups is a standard cluster bootstrap. Implementation: `src/curation/embedding_eval/stats.py`.
- **Class:** **documented** for the formulas; the code is checked against a hand value and properties in `tests/embedding_eval/test_a4_stats_retrieval.py` (**experiment**). Dependence note: **assumption**, stated below.
- **Checked:** 2026-11-12
- **Used in:** src/curation/embedding_eval/, docs/stages/G-ground-truth.md

## Facts

| Item | Result |
| --- | --- |
| Wilson interval | with p = k / n and z the normal quantile of (1 + confidence) / 2 (standard library `NormalDist`): centre = (p + z^2 / 2n) / (1 + z^2 / n), half-width = z * sqrt(p(1-p)/n + z^2 / 4n^2) / (1 + z^2 / n). Hand check k = 8, n = 10, 95 %: [0.4901, 0.9433] |
| Normal interval | p +- z * sqrt(p(1-p)/n), clipped to [0, 1]; selected by `ground_truth.intervals.method` |
| Independence | the units of one model (image-keyword pairs) are not independent: images of one folder share a concept and folders sharing a keyword share a `split_group`. The per-model Wilson interval ignores that clustering and is therefore **narrower than the data warrant**; it is reported as the PM's rule (Wilson per model) says, and the verdict does not rest on it |
| Paired difference | both models are scored on the SAME units; the difference of per-unit hit indicators is averaged; the interval is the percentile interval of the mean over `embedding.bakeoff.bootstrap.resamples` draws of whole `split_group`s with replacement (seeded by `bootstrap.seed`) |
| Verdict | a winner only if the dev interval of (A - B) excludes 0 AND the test difference has the same non-zero sign; otherwise "the gold set cannot separate them". Arms of one model are chosen on dev only and frozen for test |
