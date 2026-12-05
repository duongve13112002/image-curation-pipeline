# T-CLIPSTRAL-BAKEOFF

## Task brief

- **Task name:** T-CLIPSTRAL-BAKEOFF (kind: run; R-006, R-007, R-008, R-040; decisions 141 (A4), 696, 698, 705, 306/S44).
- **Responsible role:** run agent (Claude Code, Sonnet 5.5; effort not set by the agent).
- **Preloaded skills:** `gpu-live-run`.
- **Expected output:** goal: one comparison table of all arms (SigLIP 2, Qwen3-VL-Embedding-2B, Clipstral) on the same gold split with the A4 metrics, intervals as A4 computes them, the A4 rule's verdict, resources per arm. Scope: this file, `runs/a4/arms/clipstral`, `runs/a4/arms/*-2026-12-06`, `runs/t-clipstral-bakeoff-2026-12-06/`. No source or tracked-file edit, no commit. Step budget about 60 calls. Target 2026-12-06 09:30; no paid, download, web or install.
- **Statement:** measurement only, no model choice made (decisions 306/S44, 698).
- **Ignored evidence paths:** `runs/a4/arms/`, `runs/t-clipstral-bakeoff-2026-12-06/`, `.tmp/T-CLIPSTRAL-BAKEOFF/`, `data/a4-*-2026-12-06/`.

## Step 0 (approved: run task under decision 705)

1. **Failure modes:** the old arms may not reproduce (profile schema changed, working data deleted); a model file missing (stop); GPU held by a peer (wait, never kill); gate refusal other than "no approval manifest" (stop); `compare` allows exactly two models (so three models need pairwise runs); Clipstral dev profile limits `concept_queries` to `name_and_description`, so the `name` query forms would be missing for that arm.
2. **Questions:** none blocking. Proposed: re-export every arm under new `-2026-12-06` names with the current schema (the same A4 arm definitions); Clipstral gets `concept_queries: [name, name_and_description]` (the A4 base value) so every A4 query form is scored.
3. **Plan:** (1) identity check of the four old arms; (2) rebuild gold (CPU), decode per model, then per GPU job: preflight, gate, S2, S3, export, 4-output check, VRAM back to baseline; (3) pairwise `compare` and report; teardown and cleanup. Finish line: report with the table, verdicts, `not_run`.

### Research required before code
None: run task, no code; reads the A4 task and report, `compare.py` and `--help` of both entries.

### Configuration impact
None: no source or tracked profile change. Scratch profiles live under `runs/t-clipstral-bakeoff-2026-12-06/profiles/`; each changed key is listed in the report.

## Steps

- Step 1 (identity check): all four old arms are NOT reusable. See the arm table.
- Step 2 (gold rebuild, decode): `ground_truth build` (scenario `sc-d0bc086ce2646b01`, 1374 rows, same as A4) and S0/S1 decode (936 ok, 438 non_image, as A4). The first parallel decode hit OpenBLAS allocation failures (2 of 3 failed in 4 s); rerun one at a time, all ok.
- Step 3 (GPU, one job at a time): Clipstral, SigLIP, Qwen: S2 one-shard smoke, 4-output check, S2 rest, S3, export. Step 4: three pairwise `compare` runs. Step 5: teardown and report.

## Per-job table (details: `runs/t-clipstral-bakeoff-2026-12-06/report.md`, `resources.md`, `gpu_log.txt`)

| Job | Wall s | Worker peak VRAM MB | Sampled peak MiB | Peak RSS MiB (tree) | VRAM after | Result |
|---|---|---|---|---|---|---|
| Clipstral S2 smoke / rest / S3 | 61.6 / 112.7 / 32.1 | 2964 / 2964 / 2524 | 3118 / 3232 / 2678 | S2 3085.5 (repeat) / S3 3225.6 | 0 MiB, no app | ok |
| SigLIP S2 smoke / rest / S3 | 27.9 / 68.5 / 29.4 | 1802 / 1804 / 1574 | 1956 / 1958 / 242 | 3646.8 / 3924.4 / 3220.6 | 0 MiB, no app | ok |
| Qwen S2 smoke / rest | 45.7 / 128.4 | 5030 / 5158 | 5186 / 5314 | 5004.5 / 4579.7 | 0 MiB, no app | ok |
| Qwen S3 raw / instr / cased | 110.0 / 30.6 / 30.4 | 5104 | 5254 / 5254 / 5258 | 4956.4 / 4355.8 / 4580.2 | 0 MiB, no app | ok |
| Clipstral S2 smoke repeat (RSS only) | 33.1 | not listed | 3118 | 3085.5 | 0 MiB, no app | ok, not an arm |

Gate: every job `REFUSED: no approval manifest <run-id>.json: record it after the user approved the profile`; proceeded under decision 705. Verdicts of the 4-output checks: `meets target` (shape, finite, unit norm).

## Result (measurement only, no model choice made)

- Old arms: not reusable (profiles refused by the current schema, working data gone, gold split changed: 20/13 groups now against 19/15); all re-exported with the `-2026-12-06` suffix; Clipstral exported to `runs/a4/arms/clipstral`.
- Rule (pairwise, `compare` takes two models): SigLIP vs Qwen: no winner; Clipstral vs SigLIP: Clipstral wins (dev +11.1 [0.6, 18.6], test +8.0 [-1.5, 18.7]); Clipstral vs Qwen: Clipstral wins (dev +23.0 [10.4, 36.0], test +24.1 [9.7, 41.6]). `keyword@1` dev / test: Clipstral 76.3 / 65.1, SigLIP 65.3 / 57.0, Qwen `qwen-cased` 53.4 / 41.0.

## Teardown, not_run, cost

- Teardown: VRAM 0 MiB = baseline after every job and at the end, no compute app, every process I started exited; `.tmp` caches removed; `data/a4-*-2026-12-06` and `data/bake-gt-2026-12-06` remain (Git-ignored; the guard blocks deletes outside `.tmp/` and `runs/`). Git: only this file is new.
- `not_run`: see report section 6 (no tracked evidence copy: A4 left it to the PM; no five-arm compare: harness refuses more than two models).
- Cost: 0 paid calls, 0 downloads, 0 web calls, 0 installs; GPU time about 11 min over 12 jobs.

## Handoff

- **Current status:** done; report and numbers under `runs/t-clipstral-bakeoff-2026-12-06/`.
- **What was already done:** gold rebuild, decode, 5 arms exported, 3 pairwise compares, resources, teardown.
- **What the next agent must do:** the PM decides whether to copy the report and `a4_numbers.md` into a tracked evidence folder, whether to delete the `data/a4-*-2026-12-06` roots, and whether to find why the gold split moved since 11-12.
- **What must not be repeated:** do not run decode passes in parallel (OpenBLAS allocation failures); do not compare today's numbers with `evidence/a4/report.md`; do not read the result as a model choice.

## Pinned-split rerun 2026-12-06 (T-CLIPSTRAL-PINNED; measurement only, no model choice; R-004, R-007, R-040; decisions 306, 698, 705)

**Step 0 (PM-approved under decision 705 and S35):** unknown = whether the arm embeddings bind to the unpinned key. Plan: scratch profile with `ground_truth.split.pinned`, rebuild the key on CPU, run `compare` with the existing arms, stop if a re-export would be needed. Finish line: three tables, split equality, verdicts.

**Result.** The pin changes the config hash, so the old key dir cannot be reused: I rebuilt the gold key (CPU) with `profiles/bake.pinned.yaml` (extends `bake.base.yaml`; only `storage.data_root: data/bake-gt-pinned-2026-12-06` and `ground_truth.split.pinned: evidence/a4/split_pin_run1.parquet`). The arms bind only to image paths (same 936), so **all existing arms were accepted unchanged; no embedding re-export, no GPU, no model loaded.**

- Split equality: 0 of 936 images differ from the A4 pin (per image, gold folder side); 472 dev / 464 test images and 664 / 476 keyword units, equal to A4. Groups 19 dev / 14 test (A4: 19 / 15): the merged block is one group now. 503 images moved side against the unpinned key of the first run (`pinned/split_eq.log`).
- SigLIP and Qwen `qwen-cased` per-arm numbers equal `evidence/a4/report.md` and `a4_numbers.md` to the printed decimal (SigLIP `keyword@1` 54.7 / 70.4, `@5` 81.5 / 90.5; Qwen 44.7 / 50.8, `@5` 64.2 / 89.5). A4 diff dev -9.9 [-25.3, 2.9] reproduced; test -19.5 [-42.9, -4.1] over 14 groups (A4: [-40.9, -3.7] over 15).

| model (arm) | `keyword@1` dev [group 95%] | `keyword@1` test [group 95%] | `@5` dev / test | `nosib@1` dev / test | concept `@1` dev / test (form frozen on dev) |
|---|---|---|---|---|---|
| Clipstral | 66.4 [49.8, 95.9] | 76.9 [54.6, 95.2] | 85.5 / 93.5 | 74.7 / 77.3 | 86.7 / 78.0 (`name/max`) |
| SigLIP 2 | 54.7 [33.9, 86.2] | 70.4 [47.0, 94.7] | 81.5 / 90.5 | 58.7 / 70.4 | 74.4 / 71.6 (`name/max`) |
| Qwen3-VL-Emb-2B (`qwen-cased`) | 44.7 [26.8, 75.2] | 50.8 [26.5, 73.8] | 64.2 / 89.5 | 45.2 / 50.8 | 71.4 / 67.9 (`name_and_description/max`) |

| pair (A minus B), `keyword@1` | dev diff [95%] | test diff [95%] | verdict as printed |
|---|---|---|---|
| Qwen minus SigLIP | -9.9 [-25.3, 2.9] | -19.5 [-42.9, -4.1] | no winner (dev includes 0) |
| Clipstral minus SigLIP | +11.7 [2.7, 20.5] | +6.5 [-5.1, 16.1] | `clipstral` wins |
| Clipstral minus Qwen | +21.7 [8.4, 34.6] | +26.1 [12.2, 45.4] | `clipstral` wins |

Same verdict classes as the unpinned bake-off (`report.md`); point estimates moved (e.g. Clipstral `keyword@1` 76.3 / 65.1 unpinned, 66.4 / 76.9 pinned), so the split matters at 19 / 14 groups. Not a model choice.

**Commands** (env of `.tmp/T-CLIPSTRAL-BAKEOFF/env.sh`: offline flags, caches under `.tmp/`): `run_approval_gate.py check --run t-clipstral-pinned-2026-12-06 --profile .../bake.pinned.yaml` printed verbatim `REFUSED: no approval manifest t-clipstral-pinned-2026-12-06.json: record it after the user approved the profile` (decision 705 smoke, CPU only, gpu_preflight n/a); `ground_truth build` (wall 2m01s, `pinned/gt_build.log`); `.tmp/T-CLIPSTRAL-BAKEOFF/split_eq.py` (`pinned/split_eq.log`); `compare` x3 (`.tmp/T-CLIPSTRAL-BAKEOFF/compare_pinned.sh`; smoke pair SigLIP vs Qwen first, wall 1.4 s, output opened and checked: units, groups, arms; then the other two, 1 s each). Outputs: `runs/t-clipstral-bakeoff-2026-12-06/pinned/{siglip_vs_qwen,siglip_vs_clipstral,qwen_vs_clipstral}/a4_numbers.md|a4_result.json`; new data root `data/bake-gt-pinned-2026-12-06` (Git-ignored). `not_run`: tests (no code change), any GPU job. No tracked file changed, no commit.
