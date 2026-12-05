# T-S2OVERLAP-ABAB: repeat of the S2 overlap measurement (decision 718)

Kind: run. R-IDs: R-030, R-040 (decisions 711, 717, 718). Dev GPU, smoke-only profile, 0 paid calls, no source change. Run by the PM 2026-12-05 22:39-22:52.

## Setup
Profiles `.tmp/T-S2OVERLAP-GPU/s2o-{a1,b1,a2,b2}.yaml` extend `s2o-collect.yaml` (the T-S2OVERLAP-GPU chain) and change only `gpu_pass.cpu_head_workers` (A = 0, B = 2) and a fresh `storage.data_root` per run. Script `.tmp/T-S2OVERLAP-GPU/run_abab.ps1`, order A1, B1, A2, B2, one at a time. Records: `runs/t-s2o-abab-2026-12-05/` (logs, `pids.txt`, nvidia-smi CSVs, hash lists).

## Result (S2 "elapsed this invocation", `run*.out.log` line 7)

| Run | `cpu_head_workers` | S2 elapsed | whole `score` wall |
|---|---|---|---|
| A1 | 0 | 159.4 s | 207.3 s |
| B1 | 2 | 116.8 s | 161.5 s |
| A2 | 0 | 126.0 s | 168.8 s |
| B2 | 2 | 112.5 s | 160.3 s |
| earlier pair (T-S2OVERLAP-GPU) | 0 / 2 | 142.5 / 133.4 s | 190.9 / 181.1 s |

- B is faster than the A run next to it in all three pairs: -42.6 s (A1 B1), -13.5 s (A2 B2), -9.1 s (earlier pair). Means of this session: A 142.7 s, B 114.7 s.
- A1 is the first run of the session and probably includes cold file and model caches (assumption, not measured). Comparing only warm runs, A2 126.0 s against B1 116.8 s and B2 112.5 s gives a gain of about 7-11%.
- A ranges from 126.0 to 159.4 s and B from 112.5 to 133.4 s. Every B run except the earlier one is faster than every A run.
- **Equality:** 35 of 35 S2 output files have equal SHA-256 for A1 vs B1, A2 vs B2 and A1 vs A2 (`hash_*.txt`). S2 rows are 10098 in every run.

## Verdict (decision 718)
The gain is consistent in direction (3 of 3 pairs) and about 7-11% on warm runs, with byte-equal outputs. The example profiles **keep `gpu_pass.cpu_head_workers: 2`**, so no config or pin change is needed. This is a dev-machine smoke measurement and makes no server timing claim. The size of the gain is not settled within ±10%, because run-to-run drift (A1 vs A2: 33 s) is larger than the warm-run gain.

## Teardown
- VRAM was 0 MiB before every run and 0 MiB at the end, with no compute app left.
- The `nvidia-smi` samplers of A1, A2 and B2 outlived the script's `Stop-Process`. They were found gone at the PID check (52216, 4740, 38052 not alive), and the pipeline's samplers are not alive either.
- Data roots `data/t-s2o-abab-*` were deleted: 93.6 MB. Records under `runs/` are about 1 MB. GB written: about 0.1 GB.
- "GPU free" was sent to both peer PMs at 22:5x.

Cost: about 15 PM tool calls, 13 min of GPU wall time, 0 review rounds (run task), 0 paid calls.
