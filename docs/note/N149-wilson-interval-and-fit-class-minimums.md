# N149 Wilson score interval, its closed forms, and why the fit minimums are 30 images and 8 folders

- **Source:** Wilson, E. B. (1927), "Probable inference, the law of succession, and statistical inference", J. Amer. Statist. Assoc. 22(158). Not re-read: no network in this task, so the citation is a lead. The formulas below were derived from the score equation and are tested in `tests/fit/test_fit_intervals.py`.
- **Class:** assumption (citation); experiment (the closed forms and the widths, run in the project `.venv`); source-verified for `statistics.NormalDist` (Python 3.11 stdlib: `inv_cdf(p)` is the standard normal quantile)
- **Verified by:** T-022a piece 1 implementer: Hypothesis property test that the two bounds solve `(p - x)^2 = z^2 x (1 - x) / n`; closed-form tests at k = 0 and k = n; widths below computed by script
- **Checked:** 2026-11-12
- **Used in:** `src/curation/fit/intervals.py`, `settings.py`, `configs/curation.dev.fitted.yaml`

## What this project relies on

- **z** comes from the profile: `z = NormalDist().inv_cdf(0.5 + confidence / 2)`, `confidence = ground_truth.intervals.confidence`. No z is typed in source.
- **Wilson** (`ground_truth.intervals.method: wilson`, the default): with p = k / n, centre `(p + z^2 / 2n) / (1 + z^2 / n)`, half-width `z * sqrt(p (1 - p) / n + z^2 / 4n^2) / (1 + z^2 / n)`. Closed forms: k = 0 gives `[0, z^2 / (n + z^2)]`; k = n gives `[n / (n + z^2), 1]`. The interval is never empty and never leaves [0, 1].
- **Normal (Wald)** (`method: normal`): `p +- z sqrt(p (1 - p) / n)` clipped to [0, 1]; it collapses to a point at k = 0 and k = n, which is why Wilson is the default and the evidence report names the method.

## Why 30 images and 8 folders (a design choice, not a measurement)

At confidence 0.95 (the recall target of the example profile is 0.98) the Wilson interval of an observed share is:

| observed | lower | upper |
|---|---|---|
| 29 / 30 | 0.833 | 0.994 |
| 14 / 15 | 0.702 | 0.988 |
| 8 / 8 | 0.676 | 1.000 |
| 7 / 8 | 0.529 | 0.978 |

- 30 images per class keeps the interval of an almost-perfect share about 0.16 wide; 15 would be about 0.29 wide.
- Folders are the unit of the health fit and the gold has few of them (43 folders in the pilot), so 30 is out of reach there; 8 folders is the smallest count at which "all 8 healthy" still has a lower bound above 0.67. Below it the health fit is `not_run` with the counts.
- Both numbers are set only in `curation.dev.fitted.yaml` (PM decision pending user review); the main example keeps `design_required`, so a production run must choose its own.

## Caveats

- A Wilson interval assumes independent items. Copies of one source image and folders of one scenario are correlated; the interval is a floor on the real uncertainty, which is why the report prints the counts next to it.
- The split (`dev`/`test`) is by gold group; the intervals describe the sample, not the whole crawl.
