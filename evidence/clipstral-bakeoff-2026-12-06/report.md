# Clipstral bake-off (2026-12-06): tracked summary

Source: `runs/t-clipstral-bakeoff-2026-12-06/report.md` (Git-ignored, full per-job tables, sha256 values, `a4_numbers.md` per pair). Task file: `tasks/active/T-CLIPSTRAL-BAKEOFF.md`.

**Measurement only, no model choice made** (decisions 306/S44, 698). `purpose: smoke` on the dev machine (one RTX 5070 Laptop, 8151 MiB): nothing here enters a threshold or a calibration (decision 705). Evidence class: experiment. Rule, metrics and intervals are those of A4 (`python -m curation.embedding_eval compare`), unchanged.

## Comparability

All arms were re-exported today on one gold split and one key (scenario `sc-d0bc086ce2646b01`, 936 decodable images, 1140 image-keyword pairs). The split differs from A4 (today 20 dev / 13 test `split_group`s against 19 / 15; 18 of 33 groups on the other side; `ground_truth.split.pinned` is null, cause not isolated). **Today's numbers must not be compared with `evidence/a4/report.md`.**

| model | repository @ revision | weights `model.safetensors` bytes |
|---|---|---|
| Clipstral | `mistralai/Mistral-Multimodal-Embed-1B` @ `bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff` | 2483290508 |
| SigLIP 2 | `google/siglip2-so400m-patch14-384` @ `e8e487298228002f3d8a82e0cd5c8ea9c567f57f` | 4544143072 |
| Qwen3-VL-Embedding-2B | `Qwen/Qwen3-VL-Embedding-2B` @ `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda` | 4255140312 |

## Results (percent; `[group-bootstrap 95%]` over `split_group`; dev 579 / test 561 keyword units)

| model (best dev arm) | `keyword@1` dev | `keyword@1` test | `keyword@5` dev / test | `keyword-nosib@1` dev / test | concept `@1` dev / test |
|---|---|---|---|---|---|
| Clipstral | 76.3 [55.6, 95.7] | 65.1 [48.3, 91.5] | 88.9 / 88.8 | 80.3 / 71.1 | 89.0 / 73.6 |
| SigLIP 2 | 65.3 [39.8, 92.7] | 57.0 [36.4, 86.1] | 80.7 / 90.0 | 65.3 / 61.9 | 79.8 / 68.8 |
| Qwen3-VL-Emb-2B (`qwen-cased`) | 53.4 [31.6, 79.7] | 41.0 [22.6, 70.2] | 73.9 / 75.6 | 53.4 / 41.5 | 74.0 / 65.1 |

Pre-registered A4 rule (winner only if the dev paired-difference interval excludes 0 and the test difference has the same non-zero sign; `keyword@1`, paired bootstrap over `split_group`, 2000 resamples, seed 0). `compare` accepts two models, so three pairs ran:

| pair (A minus B) | dev diff [95%] | test diff [95%] | verdict |
|---|---|---|---|
| Qwen minus SigLIP | -11.9 [-29.6, 0.2] | -16.0 [-35.5, -0.4] | no winner |
| Clipstral minus SigLIP | +11.1 [0.6, 18.6] | +8.0 [-1.5, 18.7] | Clipstral wins by the rule |
| Clipstral minus Qwen | +23.0 [10.4, 36.0] | +24.1 [9.7, 41.6] | Clipstral wins by the rule |

Reading, not a rule outcome: Clipstral over SigLIP is borderline (dev lower end 0.6; test interval includes 0; 13 test groups).

## Pinned-split rerun (A4-comparable; CPU only)

Same arm embeddings, key rebuilt with `ground_truth.split.pinned: evidence/a4/split_pin_run1.parquet` (`data/bake-gt-pinned-2026-12-06`; outputs `runs/t-clipstral-bakeoff-2026-12-06/pinned/`). Per-image split equals the A4 pin (0 of 936 differ; 472 / 464 images, 664 / 476 keyword units; 19 dev / 14 test groups, the content-linked block is one group). SigLIP and Qwen per-arm numbers equal `evidence/a4/report.md` to the printed decimal. Drift cause: `2067839d` content-identity linking (`.tmp/T-SPLITDRIFT-scout.md`, PM scout).

| model (dev / test) | `keyword@1` | `keyword@5` | `keyword-nosib@1` | concept `@1` |
|---|---|---|---|---|
| Clipstral | 66.4 / 76.9 | 85.5 / 93.5 | 74.7 / 77.3 | 86.7 / 78.0 |
| SigLIP 2 | 54.7 / 70.4 | 81.5 / 90.5 | 58.7 / 70.4 | 74.4 / 71.6 |
| Qwen `qwen-cased` | 44.7 / 50.8 | 64.2 / 89.5 | 45.2 / 50.8 | 71.4 / 67.9 |

| pair (A minus B) | dev diff [95%] | test diff [95%] | verdict |
|---|---|---|---|
| Qwen minus SigLIP | -9.9 [-25.3, 2.9] | -19.5 [-42.9, -4.1] | no winner |
| Clipstral minus SigLIP | +11.7 [2.7, 20.5] | +6.5 [-5.1, 16.1] | Clipstral wins by the rule |
| Clipstral minus Qwen | +21.7 [8.4, 34.6] | +26.1 [12.2, 45.4] | Clipstral wins by the rule |

Same verdict classes as the unpinned run; the test interval over SigLIP still includes 0.

## Resources (worker peak VRAM / process-tree peak RSS, sampled)

Clipstral 2964 MB / about 3.2 GiB; SigLIP 2 1804 MB / about 3.9 GiB; Qwen 5158 MB / about 5.0 GiB. VRAM returned to the 0 MiB baseline after every job. `run_approval_gate.py check` refused each job for a missing approval manifest; each ran under decision 705.

## Limits and `not_run`

The split changed since A4; few groups (wide intervals); the Clipstral arm queries `[name, name_and_description]` (its dev example lists only the second); the Qwen instruction sentence is an assumption from A4; no precision or batch tuning, second seed, per-language result or five-arm compare.
