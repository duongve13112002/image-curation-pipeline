# N207: `nvidia-smi` loop query answers a field it could not read with a bracketed message

Task T-030PP (N-4). Measured on the dev machine on 2026-11-22: Windows 11, driver 616.92, NVIDIA GeForce RTX 5070 Laptop GPU, GPU idle (no GPU job; a read-only query). Command: `nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits --id=0 -lms=<ms>`, stdout read as bytes for 4 s, then the child was ended by its handle.

| Claim | Class | Source |
| --- | --- | --- |
| `-lms=100`, 4 s: 29 lines; 3 were `0, 0, 0` and 26 were `0, [Unknown Error], 0` (line end `\r\n`) | experiment | this note; raw lines kept in `tests/gpu_pass/test_t030pp.py` (`RECORDED`) |
| `-lms=1000`, 4 s: 4 lines; 1 was `0, 0, 0` and 3 were `0, [Unknown Error], 0` | experiment | same |
| In every such line the device index and `memory.used` stayed numeric: only the `utilization.gpu` field carried the message | experiment (29 + 4 lines) | same |
| At `-lms=100` the tool wrote 29 lines in 4 s (about 7 per second, not 10) | experiment | same |
| Root cause of the sampler's "line(s) were not numeric" count: `UtilizationSampler` parsed all three fields with one `try`, so one unreported field dropped the line and its memory sample | source-verified (`src/curation/timing.py` at `4df228e`, lines 232-238) | local |
| The 22-52 skipped lines per run of the PM benchmark (171-250 numeric rows per run) had this same form | unmeasured: `runs/b2/*.log` keeps the count, not the lines. Planned measurement: the next GPU benchmark reports skipped lines (`bad_lines`) and unreported values (`unavailable`) apart | - |
| Why the driver answers `[Unknown Error]` for utilization on this machine | unmeasured (not investigated; no GPU job was allowed) | - |

Fix (T-030PP): a field that is not a number becomes a null and the line stays a sample of the other value; a line with another field count, no device index or no numeric value is skipped and counted. The message text is never matched (structure only).
