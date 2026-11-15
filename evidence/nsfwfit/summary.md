# T-NSFWFIT run summary (decisions 228, 225; R-004, R-007, R-009)

Full report: `runs/nsfwfit/report.md` (Git-ignored run evidence; tables kept in `data/nsfwfit/`). Task file: `tasks/active/T-NSFWFIT.md`.

**Nothing is adopted.** No NSFW cut reached `fitted`. The tracked overlay `configs/curation.dev.fitted.yaml` and `evidence/fit/` are unchanged.

R-009: this repository has no known-content hash list, so it does no hash screening. The NSFW model flags and agent review judges.

## Import (UnsafeBench, CPU, 30 s)

| Split | `none` | `nsfw_suggestive` |
|---|---|---|
| dev (dataset train) | 4,691 | 528 |
| test (dataset test) | 1,048 | 140 |

Of the source rows, these were dropped:

| Reason | Rows |
|---|---|
| Excluded by rule (non-sexual `Unsafe`) | 3,317 |
| Byte repeats | 163 |
| Label conflicts | 46 |
| Purged from test: bytes shared with dev | 67 |
| Purged from test: prompt shared with dev | 146 |

## GPU (dev machine)

- Heads: `nsfw_level` and NudeNet (on CPU), plus the always-on embedding and SSCD.
- Jobs:

  | Job | Images | Time | Sampled peak |
  |---|---|---|---|
  | Smoke | 200 | 93 s | 1,840 MiB |
  | Rest | 6,207 | about 7.6 min | 1,840 MiB |

- VRAM was at 0 MiB before and after each job. The last job ended at 15:53.

## Fit (prevalence {0.01, 0.03, 0.10, 0.30} x precision target {0.99, 0.95})

- `filters.nsfw.nudenet_cuts.suggestive`: `unconfirmed` in all 8 cells.
  - Every cell picks the same cut, 0.849658. It flags 2 of 528 dev positives and no test image.
  - Recall is 0.004 on dev and 0 on test.
- `filters.nsfw.nudenet_cuts.explicit`: `not_run`. The binary label cannot show the explicit class.
- `filters.nsfw.level_map`: evidence only (`not_run`), because the key is one whole map and a partial map would overwrite the teacher-fitted entries.

Rank AUC of each signal against "at least suggestive":

| Signal | dev | test |
|---|---|---|
| `nudenet_suggestive` | 0.68 | 0.65 |
| `nsfw_level` | 0.86 | 0.87 |
| `nudenet_explicit` | 0.82 | 0.81 |

## Open points

- The benchmark fit reads only the weakest signal, `nudenet_suggestive`. Reading `nsfw_level` needs a code change in `src/curation/fit/soft_nsfw_sources.py`.
- The suggestive/explicit level split needs a silver (teacher) run.
- The prevalence needs a measured crawl sample (decision 224).
