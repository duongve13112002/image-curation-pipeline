# T-SOFTSWEEP summary (decisions 224, 225; R-003, R-004, R-007)

Full report: `runs/softsweep/report.md` (Git-ignored run evidence; the S0-S2 tables stay in `data/softsweep/` for reruns). Task file: `tasks/active/T-SOFTSWEEP.md`.

**Nothing is adopted.** Every value is a sweep point written to scratch overlays and scratch evidence roots. The tracked overlay `configs/curation.dev.fitted.yaml` and `evidence/fit/` are unchanged, and the sentinels stay until a measured crawl sample gives the prevalence (decision 224).

## Inputs (S0-S2 on the dev GPU, 6,326 images)

- Synthetic `defect_positives`: 468 gold sources, each kept untouched plus 6 defect copies, giving 3,276 images and 4,212 `labels_defect` rows.
- Kwentar blur benchmark: 1,050 images.
- PITA watermark benchmark: 2,000 images (seeded sample, positives only).

GPU jobs, run one at a time:

| Job | Images | Time | Sampled peak VRAM | Note |
|---|---|---|---|---|
| Smoke | 200 | 59 s | 2,482 MiB | ok |
| Rest, attempt 1 | — | — | above 5,000 MiB | aborted by the 5,000 MiB guard |
| Rest, attempt 2 (batch 8) | 3,050 | 211 s | 4,572 MiB | ok |

VRAM was at 0 MiB with no compute process before and after every job.

## Sweep

- Prevalence levels: {0.01, 0.03, 0.10, 0.30}.
- Precision targets: 0.99 (the dev value) and 0.95.
- Blur decisive source: benchmark or synthetic.
- 16 CPU fit runs in all.

## Results

**Blur** (`filters.blur.threshold` is a share of a run's own scores):
- *Kwentar decisive:* fitted at every level.
  - share = 0.857 × prevalence;
  - recall 0.854;
  - test precision 299/299 (Wilson 95% interval [0.987, 1.0]).
- *Cross-check of that share on the synthetic set:* re-weighted precision only 0.46 to 0.56. The benchmark share does not transfer to the synthetic domain.
- *Synthetic decisive:* fitted only at prevalence 0.01, and at 0.30 with target 0.95; `unconfirmed` (no value written) elsewhere.
- The two sources' shares differ by 2.8 to 4.1 times.

**Compression:**
- `not_run` at all 4 levels and both targets: no cut reaches the re-weighted precision.
- Rank AUC of `bytes_per_pixel` is 0.94.

**Watermark:**
- `not_run` at all 4 levels and both targets.
- `watermark_p` rank AUC: 0.70 (slight) and 0.76 (obvious) on synthetic, 0.63 on PITA.
- Kwentar sharp images and the synthetic untouched negatives already differ in `watermark_p` (AUC 0.56), so the negatives are not comparable across domains.

## Open points

- The watermark signal is weak and compression has no precise cut. Both need another signal or design before any threshold.
- Domain shift (F3) stands.
- The prevalence still needs a measured crawl sample (decision 224).
- Approval-gate limitation: `run_approval_gate.py` accepts only profiles under `configs/`.
- Missing tool: `scripts/gpu_preflight.py` does not exist; the run's driver did the VRAM guard.
