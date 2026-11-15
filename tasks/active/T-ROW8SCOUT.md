# T-ROW8SCOUT: facts map for plan row 8 (S7 dev-GPU collection for T-022b, live `curate score`, T-014 pilot)

Kind: scout (read only). R-IDs: R-006, R-007, R-033, R-034, R-040. Date 2026-11-15. Read-only: no GPU, no server, no network, no pytest, no `.secrets/` access. Every point below is a fact with a file:line or decision number, or is labelled `unverified`.

## Step 0 (read-only role, atop the report)

- Unknowns: (1) what "S7 collection for T-022b" means now, given decisions 187 and 188 (later than the T-022 Step 0 of 2026-11-13); (2) what runs exist; (3) which prerequisites block; (4) exact flags; (5) what T-014 needs; (6) user-only questions.
- Plan (4 items): read STATUS and decisions 85-90, 139, 172, 185-232 and the archived index; read T-022 files, run guide, configs, VLM ledger, CLI sources; list models by name and size; write this map.
- Finish line: this file has the six sections and is at most about 120 lines; reply under 15 lines.

## Done

- **T-DEMO-2, live `score` (done, 2026-11-12/13):** `runs/demo-2/`. Smoke 63 images, full composed crawl 1124 images (exit 4 documented `not_run`), 167 s, peak 2974 MiB, resume `resumed` in 2 s, VRAM back to 0 (`tasks/active/T-DEMO-2-curate-score-live.md:26-31`). `not_run`: route, review, decide, fit, VLM, apply.
- **T-E2E-SMOKE (done, smoke only, not evidence):** S0 to S9, `review-export` and apply dry run on a 60-file simulated crawl; `runs/t-e2e-smoke-2026-11-15/`; no paid call (`tasks/STATUS.md:12`, decision 212).
- **T-022 fit-mode pieces (done):** phase 1 `t022b-p1-score-1` and fit `evidence/fit/t022b-p1-fit-1/`; option A `t022b-A-score-2` (CPU only), fit `evidence/fit/t022b-A-fit-1/`; cluster-limit fit `evidence/fit/t022b-clrun-fit-1/` (rescore `t022b-clrun-score-2`); composites S3 and router refit `runs/fit/t022b-p2-router-1|2`, `evidence/fit/t022b-p2-router-2/` (`tasks/active/T-022-fit-mode.md:603-740`).
- **Router v1 fit (done, 2026-11-15):** `evidence/fit/routerv1-fit-1/`, `runs/fit/routerv1-fit-1/`; `router.candidate_p_min` 0.0084 adopted into `configs/curation.dev.fitted.yaml`; `present_p_min`, `absent_p_max`, `absent_proto_cos_max` stay sentinels (`tasks/STATUS.md:15`).
- **Fitted file:** `configs/curation.dev.fitted.yaml` holds `concepts.health`, `dedup.near_dup`, `filters.*`, `router.candidate_p_min`, `fitted.evidence` pointer. No `vlm.*` value is fitted there (grep found none).
- **Calibration scenarios:** `data/t022b-cal/` rebuilt and re-scored (decisions 198, 220) (`tasks/STATUS.md:14`).

## Not done

- **S7 VLM collection on the dev GPU (the T-022b collection): not run.** No `t022b-*-route-*` run exists under `runs/`. T-022 phase 2 Step 0 defines a 20-call slice first, then the group runs (`tasks/active/T-022-fit-mode.md:700-705`); none recorded.
- **`vlm_calibration` artifact for `route`: not written.** Run guide route needs `collect-artifact` first (`docs/run-guide.md:73-81`). `data/` holds no `vlm_collect.json` (directory listing).
- **Live `curate score` on the fitted profile and the T-014 pilot input: not run.** T-DEMO-2 ran `score` once on the old profile; `route`, `decide`, `review`, `fit --vlm-calls` were not run there (`runs/demo-2`).
- **T-014 pilot: not run.** Plan row T-014 `run` (`tasks/IMPLEMENTATION_PLAN.md:32`). No pilot run id in `runs/`.
- **Budget ledger for the canonical root: absent.** `data/vlm-budget` does not exist (directory check). T-022 records "1904 of 1960" counted for `main` (`T-022-fit-mode.md:565`), in a worktree data root, not in the canonical `data/`. The count is therefore not a valid starting point for a canonical run (ledger path: `configs/curation.example.yaml:508`, `budget_ledger: vlm-budget` under data root).

## Prerequisites

**Binaries and models (names and sizes only; no secret read).**
- `models/llama.cpp-b12329-win-cuda/llama-server.exe` (9728 bytes, a launcher; the server code is in `llama-server-impl.dll`, 10324480 bytes; `ggml-cuda.dll` 167884288) — build tag b12329, pinned by `models/README.md` ("Dev test VLM and server build": release asset SHA-256 `acc68408…080be`, `llama-server.exe` SHA-256 `384981a0…713c1`, note N171).
- `models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf` 1940825248 bytes (revision `e87f1764…`, sha256 `79aa0b58…59463`) and `mmproj-F16.gguf` 672423616 bytes (sha256 `cd88edcf…1f864`). Pinned in `models/README.md`, same table.
- Qwen3-VL-Embedding-2B and SigLIP etc. are not VLM-chat models; not relevant to S7.
- **Server only:** `Qwen/Qwen3-VL-Embedding-8B` (decision 232): never on the dev machine.

**Dev profile keys that must hold values (`configs/curation.dev.example.yaml`).**
- `vlm.backends.main.base_urls: [deploy_required]` (line 104): a sentinel; route refuses until set (loopback URL, port is a deployment value).
- `vlm.backends.main.model.revision: pin_required` (line 112): sentinel; the dev model pin (`e87f1764…`) must be set in the scratch profile.
- `vlm.backends.main.model.file/mmproj_file` set (lines 110-111). `structured_max_tokens: 128` (line 115).
- `vlm.max_calls_per_cluster: 1` (line 117, dev); main example: `fit_from_pilot` (`configs/curation.example.yaml:504`).
- `vlm.budget_calls.main: 200` (line 118, dev); main: `fit_from_pilot` (example:506).
- `vlm.image_max_side: 1024` (dev line 116, decision 89); main example `null` (example:502).
- `vlm.stage.calibration_artifact` must name a file under data root (`docs/run-guide.md:75`); `collect-artifact` writes the identity map first.
- `router.precision_target: 0.99` in the dev example (line 94), `present_auto_accept: false` (line 89, decision 210).
- `vlm.roles.scorer` and `keyword_scorer`: temperature 0, max_tokens 1, thinking off (logprobs) — `docs/` and `configs/curation.dev.example.yaml:120-126`.

**Sentinels that refuse** (`docs/run-guide.md:45`, `configs/curation.dev.fitted.yaml:7`): the dev profile must extend the fitted file (one `purpose: smoke`). Any `fit_from_*`, `pin_required`, `deploy_required`, `design_required` the mode reads refuses it. The header of the fitted file carries the fit-only keys for `collect-artifact` (`docs/run-guide.md:81`).

**Data inputs.**
- Gold copy: `dataset/real_dataset/` (43 folders, 936 images per STATUS; read only; decision 90). `dataset/` exists.
- Scenario builder: `python -m curation.ground_truth build` (`src/curation/ground_truth/__main__.py:38-41`), scenarios in `configs/curation.example.yaml:677-724` (`near_duplicates`, `merged_folders`, `wrong_folder`, `composed_crawl` line 708 "decision 86: ONE shuffled, augmented copy"). Output root `ground_truth` under data root, `materialise: copies` (line 675).
- Concepts of the S7 collection: scenarios `data/t022b-cal` (14), `data/t022b` (none listed).

**Approval gate.** `tools/agent-workflow/run_approval_gate.py` (`record | approve | check`, `--approvals-dir` default `.tmp/pm-state/approvals`). Every T-022 run was refused by `check` ("no approval manifest … record it after the user approved the profile", decision 172) and run "on the PM's go"; not bypassed.

**Standing authorization.** Decision 225: every dev-GPU job of plan rows 6-8 may run while the user is away, one at a time, VRAM check, peer notices. Decision 187: local `llama-server`, 20-call smoke first, then the scoped collection, no paid call (superseded in part, see below). Decision 188: local about 50 calls; the rest to Haiku 5.5; 5000-request Haiku budget; 20-call paid smoke first; `image_max_side` 1024; expected paid count reported before each paid run. Decision 189: dev S7 verifier for `route` is Haiku 5.5, paid calls reported first, inside the 188 budget. Decision 190: Haiku calibration uses only gold and Codex-judged labels, never labels a Claude model judged.

## Command sequence (documented; flags read from source where marked)

Environment for every command: `.venv/Scripts/python`, project root as `--project-root`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src` (footer rule 1). Each run id is one path component (`cli/main.py:47-52`).

1. Profile check (no run): `python -m curation.profile <file> --project-root . --mode score` (`src/curation/profile/__main__.py:21-23`, `--mode` read by the parser; lists remaining sentinels; `docs/run-guide.md:45`).
2. Gate: `python tools/agent-workflow/run_approval_gate.py check --run <id> --profile <file>` (usage as recorded in T-022; `check` subcommand read from `--help`; the `--run`/`--profile` flags are `unverified` in its source).
3. VRAM before: `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv` (`docs/run-guide.md:85`).
4. Scenario build (T-014 pilot input and the calibration sets): `python -m curation.ground_truth build --profile <file> --project-root . --run-id <id>` (`ground_truth/__main__.py:38-41`).
5. Live score: `python -m curation score --profile <file> --project-root . --run-id <id>` (`cli/main.py:31-44` gives `--profile --project-root --run-id`; modes from `cli/compose.py`; `docs/run-guide.md:65`).
6. Start `llama-server` on loopback by recorded PID with the N171 flags (`docs/note/N171-llama-cpp-dev-build.md`; the script `.tmp/T-022a-teacher/start_server.py` is named in T-022 and was not read here).
7. S7 calibration identity map: `python -m curation.fit collect-artifact --profile <file> --project-root . --run-id <id> --name vlm_collect.json` (`src/curation/fit/collect.py:53-58` shows `--profile --project-root --run-id`; the fourth `add_argument`, the `--name`, was not shown in the grep; `--name` per `docs/run-guide.md:78`).
8. 20-call paid or local smoke: `python -m curation route --profile <file> --project-root . --run-id <id>` with `vlm.budget_calls.main: 20`, `vlm.stage.chunk_requests: 20` (`T-022-fit-mode.md:583`); read back `vlm_calls`; then the full group.
9. Decide: `python -m curation decide --profile … --project-root . --run-id …` (`docs/run-guide.md:68`).
10. Fit with VLM calls (after the collection): `python -m curation.fit --profile P --project-root R --run-id ID --overlay configs/curation.dev.fitted.yaml --scenario <id> --vlm-calls` (`src/curation/fit/__main__.py:42-90`; `--scenario` repeatable; `--vlm-calls` "from the committed raw answers of a collection run").
11. Stop the server by recorded PID; VRAM after: same two `nvidia-smi` commands; each device back to baseline.
- Never: `apply --execute` (decision 88, STATUS line 9).

## Blockers

1. **Budget ceiling for the S7 collection is not set.** Dev example says `cloud_claude: 2000` (`configs/curation.dev.example.yaml:118`), decision 188 says the total becomes 5000 (replaces 2000). The example is not updated: config drift to fix (a config change, audit required). The size of the Haiku collection is not stated (decision 188 gives only the 20-call smoke and "expected count reported before each paid run").
2. **Local ceiling 1500 is superseded.** STATUS row 23 and T-022 Step 0 ("1500 local calls", `T-022-fit-mode.md:706-717`) predate decision 188, which narrows the local part to about 50 calls and sends the rest to Haiku. The PM must re-state the collection plan on that basis.
3. **Canonical budget ledger is missing** (`data/vlm-budget` absent). A run now starts at zero for `main` and `cloud_claude`; the ceiling must be counted from the canonical root, not from the worktree's 1904.
4. **Gate:** no approval manifest exists for any new run id; `check` refuses until the profile is recorded.
5. **Silver labels vs decision 190:** the silver run `t022a-silver-dev-20261115-1` includes 179 sealed Claude Sonnet labels (`tasks/archive/status-2026-11-15-fifth-wave.md:14`). Decision 190 says a Haiku calibration never uses labels a Claude model judged. The same-family guard `silver_for_scorer` (T-022-fit-mode.md:238) must refuse them for the Haiku scorer. `unverified` that the router/VLM fit path applies it.
6. **Dev profile sentinels** `base_urls` and `revision` (above) must be set in a scratch profile before any `route`.
7. **VRAM:** dev GPU 8151 MiB total (`configs/curation.dev.example.yaml:19`). Peer sessions have held it (T-022 phase 2 G1, `T-022-fit-mode.md:733`); wait if held.
8. **T-014:** no pilot run exists; `composed_crawl` builder is enabled (example:708) and `materialise: copies` (675). Blocked only by the gate and by sequence (T-014 after S7 collection; plan row 8 order). Not verified by a run.

## Questions

1. **Gate recording (only the user can answer; decision 172 says "record after the user approved the profile"):** does the user's decision 225 ("every dev-GPU job of plan rows 6-8 may run while the user is away") count as approval of the profile, so the PM may run `run_approval_gate.py record` for the row-8 profiles? PM default in force: no recording until the user says yes; the run is refused by `check`.
2. **Haiku collection size (settled in part by decision 188; the number is not):** how many Haiku calls the scoped collection may use within the 5000 budget? Decision 188 does not give it. PM proposal, for the user to confirm: a 20-call paid smoke, then the count `n_queued` of the route report, expected count reported before the run, and nothing above 5000 in total.

Settled, no question needed: local-versus-Haiku split (188, 189), Haiku calibration excludes Claude-judged labels (190), `image_max_side` 1024 (89, 188), no apply `--execute` (88), T-014 input is a copy of the gold set (decision 86, IMPLEMENTATION_PLAN:32).

## Noticed, not done

- `configs/curation.dev.example.yaml:118` still shows `cloud_claude: 2000` against decision 188 (5000).
- The archived index text of decision 88 gives "haiku 5.5 at most 2000"; decision 188 supersedes it.
- STATUS line 9 quotes "5000 requests to the named Anthropic model" as decision 88 and 188; decision 88 itself says 2000 (superseded).
- `tasks/IMPLEMENTATION_PLAN.md:32` T-014 has no status column value.
- `docs/run-guide.md:65-68` shows `configs/curation.server.local.yaml` (a file not in `configs/` listing) as the command example.
