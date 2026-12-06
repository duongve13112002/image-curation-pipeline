# Run guide

How to run the pipeline with `python -m curation <mode>` on the dev machine or on your server. Design: [execution](execution.md); the stages: [stages](stages/README.md). The apply script is separate (T-013b) and is not a mode of this command.

Run every command from the project root with the project environment's Python: `.venv/Scripts/python` on Windows, `.venv/bin/python` on Linux (the commands below write it as `python`). The command line has no shell syntax, so the same line works in `cmd`, PowerShell and a POSIX shell. Once the project is installed into its own `.venv` (`python -m pip install -e .` there), `curate` is the same command as `python -m curation`.

```
python -m curation <mode> --profile <file> --project-root <dir> --run-id <id>
```

The mode is always the first argument (a mode after the options is refused with exit 2). `--project-root` is the project root (use `.` from the root), `--run-id` is one path component that names this run in the registry (`registry/storage/<run id>/`) and in the review folder. Use one id per working session and reuse it across modes; an id with another character (letters, digits, `-`, `_`, `.`, not starting with `.`) or a name the storage layer refuses (ending in `.` or a space, a Windows device name such as `CON` or `nul.txt`, over 255 bytes) is refused at once with exit 2. A relative `--profile` is read against the current directory; every other relative path of the profile (input roots, `data_root`, scratch, model and key paths) is read against `--project-root`, never the current directory, and an input root that is not an existing directory is refused with its key path. The summary adds one line per stage: `committed rows N in F Parquet file(s) of S shard(s)` (read from the footers of the committed files) and `elapsed this invocation X s` (measured by this command run, so a resumed stage shows only its check: not a stage duration and not a benchmark). S3 also prints where its keywords came from (`keywords from text_file N, csv N, folder_name N`) and a `warning:` when the profile reads concept text files and none was read.

## Modes in order

| Step | Command | Stages | Needs |
| --- | --- | --- | --- |
| 1 | `score` | S0/S1 decode, S2 GPU pass, S3 concepts and S4 dedup (together when `runtime.parallel_stages: true`), S5 flags | paths, resources and model pins set; thresholds may still be `fit_from_*`, but set `integrity.min_side_px` before the first `score` you keep ([below](#before-the-first-score-integritymin_side_px)) |
| 2 | `fit` | experiments on ground truth, writes fitted values and an evidence report; the overlay keeps the values of earlier runs and replaces only the keys this run fitted (N151) | finished `score` tables of the ground-truth scenarios; arguments of `python -m curation.fit` (`--overlay`, `--scenario`, `--silver-run`) |
| 2a | `tree` | S3T concept tree for folder-mode sources | finished `score`, tree settings and a text-only VLM role with a call budget ([below](#commands)) |
| 3 | `route` | S6 router, S7 VLM verifier | every router and VLM value fitted, a backend, a call budget, and a VLM calibration file ([below](#before-route-the-s7-calibration-file)) |
| 4 | `decide` | S8 decisions, S9 manifest | every value fitted |
| 5 | `review-export`, agent jobs, `review-import`, `decide` again | review hand-off | a current `decisions` table |
| 6 | apply script | copy or move kept files by tag | the manifest; dry-run by default (T-013b) |

Each mode refuses, with the key paths named, only the sentinels in keys its own stages read. A mode before its turn therefore refuses by design: on the dev smoke profile `route` and `decide` name the router, filter and VLM keys that `fit` must produce. Check without running anything:

```
python -m curation.profile configs/curation.dev.smoke.yaml --project-root . --mode route
```

## Profile for your server

Start from the shipped dev smoke profile, [configs/curation.dev.smoke.yaml](../configs/curation.dev.smoke.yaml): it extends the dev example, fills only resource, path and runtime keys (each line says where its value comes from: smoke values, not measured) and keeps every outcome threshold a sentinel. Copy it to `configs/curation.server.local.yaml` (`*.local.yaml` stays out of Git), keep `extends:` pointing at the file you copied from, and set the values below (a production run starts from the deploy example instead: [Production server run](#production-server-run-proposal)):

| You set | Keys | Notes |
| --- | --- | --- |
| Input | `input.sources[].root`, `id`, `mode`, `info_root` | never `dataset/`; a folder under the project root or `data_root` (input roots are read only); `info_root` is required: `null` for no info tree, else a read-only tree beside the source ([upgrade](#upgrading-an-existing-profile-inputsourcesinfo_root)) |
| Storage | `storage.data_root`, `storage.scratch.path` (not inside `data_root`, and not the reverse), `storage.read.*`, `storage.write.*` | an object store needs the `storage.object.*` block; the production server run uses an ordinary filesystem path, as on the dev machine (decision 630), because the apply script refuses an object-store data root |
| Compute | `runtime.gpus`, `runtime.vram_budget_gb`, `runtime.cpu_workers`, `runtime.shard_size`, `runtime.parallel_stages`, `dedup.candidate_search.compute` | `compute: gpu` needs the GPU faiss build; the CPU build refuses a GPU search, it never falls back; `runtime.parallel_stages` has no code default and is required (the example profile sets `true`) |
| Sizes | `paths.thumb_long_side`, `paths.thumb_jpeg_quality`, `features.working_size_long_side`, `dedup.candidate_search.*` | the smoke values are not measured; replace them from your benchmark |
| VLM backend | `vlm.backends.main.base_urls`, `model.revision`, `timeout_s`, `retries`, `vlm.budget_calls`, `vlm.stage.calibration_artifact` (a collection file for a first run: [below](#before-route-the-s7-calibration-file)) | the smoke profile's values are load-only placeholders (`rev-test`, loopback URL); `route` needs yours and a call budget you decided |
| Models | `models.*`, `model_store.*`, `paths.models_dir` | pinned in the example; a missing file is acquired only as `model_store` permits |

Not typed by hand, never: the values `fit` produces (`router.*`, `filters.*` thresholds, `dedup.near_dup.*` and `dedup.possible_dup_band`, `concepts.health.*`, `decision.vlm_*`, `vlm.keyword_verification.*`; `fit_from_*` keys are written by `fit`, and the smoke profile types `features.working_size_long_side: 512` as a load-only value, not measured) and the review values from a pilot (`review.batch_size`, `review.contact_sheet.*`, `review.cross_family_check_fraction`, `fit_from_pilot` keys). Dev fits write `configs/curation.dev.fitted.yaml`; production fits need attested production-origin scenarios and a separate production overlay, as in (g).

Load a profile alone with `python -m curation.profile <file> --project-root . --mode score`; it lists every remaining sentinel with its hint.

### Upgrading an existing profile: `input.sources[].info_root`

Every source of an existing profile needs one new key, or the profile is refused with `input.sources[0].info_root: missing key 'info_root' (add `info_root: null` to this source for no info tree, or the tree's path)`. Add `info_root: null` after `concept_csv` to keep today's behaviour (no info tree; nothing else changes, no stage reruns). To use an info tree, set it to a read-only folder or `s3://` location of a folder-mode source that mirrors the source's folders and holds concept text files and reference folders only; it must not be, hold or lie inside any source's `root`, another source's `info_root` or `storage.data_root`, and `free_style` sources must keep `null` (decision 274; [S0](stages/S0-integrity.md), [S3](stages/S3-concept-scores.md)). The S0 and S3 outcomes print what the info tree overrode or could not give as `warning:` lines with a count and up to three examples.

### Before the first `score`: `integrity.min_side_px`

`fit` does **not** produce `integrity.min_side_px`, although its example value is `fit_from_gt`: no mode of `fit` reads or writes it today (a known gap; this guide makes no promise about when a fit will exist), so it is set by hand. The production profile `configs/curation.server.proposal.yaml` sets it to **32**, the user's design value (decision 374; not fitted, not tuned on any answer key), and the fitted and deploy profiles inherit it; the dev profiles still hold the sentinel or a smoke value. `score` accepts its `fit_from_gt` sentinel and then writes `features.below_min_side` as null. `decide` refuses such a table (`features.below_min_side ... is null ... run S1 again`), and the rerun re-decodes every shard and, today, redoes S2 (GPU) and every stage after it. Set the value before the first `score` you want to keep. On the dev machine a smoke-only value may be typed in a scratch overlay, commented "smoke only, uncalibrated" and approved by the PM for that run; it is never a production value, and no result of such a run enters a threshold, a calibration or evidence (R-004).

## Server only: the A4 arm with `Qwen/Qwen3-VL-Embedding-8B`

The 8B checkpoint (15.2 GiB of BF16 weights in four shards, [N010](note/N010-qwen3-vl-embedding.md)) never runs on the dev machine (decision 232). Its pinned entries, `models.qwen3-vl-embedding-8b` (image side) and `models.qwen3-vl-embedding-8b-text` (query side, the same folder), are in the server-only profile [configs/curation.server.qwen8b.example.yaml](../configs/curation.server.qwen8b.example.yaml) (it extends the production example; no dev profile extends it; the example's `embedding.main_model.candidates` already names the 8B). Run the comparison through `python -m curation.embedding_eval` (A4) as the experiment's own documents describe; this section only covers the server side of the 8B arm.

1. **Files.** Copy the 15 listed files (config, preprocessor, tokenizer files, chat template, `model.safetensors.index.json` and the four `model-0000N-of-00004.safetensors` shards) into `models/qwen3-vl-embedding-8b/` under the server's project root. The sizes and SHA-256 values in the profile are checked before the load; a missing or altered file is refused, never replaced by another revision.
2. **Keys to switch together.** Copy `configs/curation.server.qwen8b.example.yaml` to `configs/curation.server.local.yaml` and keep its `extends:` line (it already sets the four keys; a half switch is refused at load): `embedding.main_model.chosen: qwen3-vl-embedding-8b`, `concepts.text_model: qwen3-vl-embedding-8b-text`, `embedding.query_instruction: null` (the checkpoint's default system prompt), `concepts.query_text.lowercase: false` (T-020b; [configs/curation.dev.qwen3vl.example.yaml](../configs/curation.dev.qwen3vl.example.yaml) shows the same four keys for the 2B). Set the server keys of the table above in that local file as well.
3. **S2 reruns for every slot.** A different main model changes the S2 and S3 stage hashes, so both stages recompute from scratch for every slot; no shard of another model is resumed.
4. **Sizing.** `batch_size` and `vram_gb` of both entries stay `fit_from_bench` until you measure them on the server's GPU; the registry refuses the sentinel, so type the measured values in your local profile and note their source. No speed or quality figure for the 8B exists in this repository.
5. **VRAM check.** Before the run record the VRAM in use per device and the processes holding it (`nvidia-smi`); after the run VRAM must return to that baseline with none of your processes on the GPU. A difference is a defect to report.
6. **Results.** Send the run's report files (the `embedding_eval` outputs and the run summary) to the PM; the PM records them as evidence.

## Commands

```
python -m curation score --profile configs/curation.server.local.yaml --project-root . --run-id run-001
python -m curation fit --profile configs/curation.server.local.yaml --project-root . --run-id fit-001 --overlay configs/curation.dev.fitted.yaml --scenario <scenario id>
python -m curation tree --profile configs/curation.server.local.yaml --project-root . --run-id run-001
python -m curation route --profile configs/curation.server.local.yaml --project-root . --run-id run-001
python -m curation decide --profile configs/curation.server.local.yaml --project-root . --run-id run-001
python -m curation timings --profile configs/curation.server.local.yaml --project-root . --run-id run-001
```

`timings` runs no stage: it reads the timing files the passes of run `run-001` wrote at their end, one per pass (listing committed shards with no timing as missing), writes `data_root/timings/run-001/timings.parquet` and prints items/s, the S2 decode-bound share and the lazy-scoring bound per model ([gpu-execution](gpu-execution.md)).

`tree` (T-023) builds the S3T concept tree of every folder-mode source over a finished `score` run. It needs `concepts.tree.*` and the text-only `relation_labeler` role on a backend with a call budget; image-only VLM keys are not required for text-only roles ([S7](stages/S7-vlm.md)). It reports one line per source (pairs, blocks, requests, contradictions and review batches); resume and exit details are in [S3](stages/S3-concept-scores.md).

`route` reads the concept tree as absent (S6 does not read the tree the `tree` mode writes yet): candidates stay unfiltered, which costs calls, never a concept (the router prints the `relations_absent` warning).

### `fit` and folder health: when `concepts.health.*` stays a sentinel

The health experiment refuses a boundary value: with gold folders that are all perfectly coherent (the usual case, gold is hand-sorted) the clean-recall target never binds, the best setting is the largest `min_coherence`, and the experiment reports `unconfirmed`, reason `edge_value`, instead of writing it. Read `curve_concepts.health.parquet` in the fit evidence: each candidate carries `dev_clean_false_flag_share` (A, bounded by `fit.false_flag_budget.folder_health`; vacuous while `1 - decision.recall_target` is below it) and `dev_flagged_share_all_folders` (B). `route` stops on the null `healthy` until you record an operating point as a decision with that curve as evidence, or fit on data whose clean folders are not all perfectly coherent. The answer key must carry `split_group` (the intervals resample whole groups); a build without it is refused.

**Recording that operating point (T-CANDKEYS, decision 245), and what a refit does with it.** Put the two values in the profile and name them in `fit.operating_points` (`keys`, `decision`, `source`; the dev example does this for `concepts.health.*`; only the keys of the folder-health fit may be named, any other key is refused with the reason, and while the overlay still lists a named key as fitted, loading the profile logs a warning with the key, your value and the effective fitted one). `python -m curation fit` needs no option for it: the health experiment still runs and writes its curve (status `operating_point`), adopts nothing for those keys and removes any fitted value the overlay holds for them, so the value you chose stands after the run (check `released` in the run output and that the keys are gone from `fitted.keys`). `--router-only` is not a way around it: it skips the health experiment but leaves an older fitted value in the overlay, which shadows the profile. The overlay itself is never edited by hand.

### Before `route`: the S7 calibration file

`route` refuses (`CalibrationError: vlm.stage.calibration_artifact: no file 'vlm_calibration.json' under the data root`) until the file named by `vlm.stage.calibration_artifact` exists. The fitted file comes from `fit --vlm-calls` ([S7](stages/S7-vlm.md)). For a first collection run, or a dev smoke that claims no calibration, write the identity map instead:

```
python -m curation.fit collect-artifact --profile <profile> --project-root . --run-id <id> --name vlm_collect.json
```

then set `vlm.stage.calibration_artifact: vlm_collect.json` in the profile of `route` (it stays `vlm.stage.calibration_use: collect` with the digest `fit_from_gt`, the shipped values; `decide`, review, export and `apply` refuse such a profile, and the fit overlay sets name, digest and `adjudicate` later: [S7](stages/S7-vlm.md), "Calibration binding"). The name must differ from the profile's `fit.vlm_artifact` (the file the fit writes). The file holds one identity entry per request kind group (`vlm.stage.calibration_kinds`: own, candidate, keyword; `vlm_calibration.v1`; an older `v0` file is refused: write it again). S7 keeps the raw answers and gives no probability: the rows stay `unadjudicated`, the rows carry the warning `CALIBRATION_COLLECT`, and no decision can read a probability from them. `collect-artifact` loads the profile in `fit` mode, so six fit-only keys must hold values (`fit.min_folders_per_class`, `fit.calibration.ece_max`, `fit.vlm_precision_min.present`, `fit.vlm_precision_min.keyword`, `fit.vlm_precision_min.candidate`, `ground_truth.min_items_per_class`); the header of [configs/curation.dev.fitted.yaml](../configs/curation.dev.fitted.yaml) has them for the dev machine.

### Validating `router.candidate_strong_p_min` on an external labelled set (T-CANDEXT, not yet run)

One run, in this order; every command stops at its own refusal. **Not run yet:** it needs the user's go-ahead for the download and the GPU `score`.

1. Download the dataset archive into its own empty folder under `data/datasets/`, record its SHA-256 and size (note [N187](note/N187-voc-devkit-format.md): none is published), extract it with a safe extractor into another empty folder (members that leave the folder are refused; nothing is executed).
2. Profile with `ground_truth.voc_import` (counts, seed and multi-label share are the run's choice; the example shows the shape), then `python -m curation.ground_truth import-voc --profile <profile> --project-root .`. It prints a JSON report (classes, images and multi-label images per folder, label counts, copied or kept files). Then delete the archive and the extraction (decision 165); the copied subset and the sidecar stay.
3. Build and score the external gold set as for gold, with a **second profile** (the importer refuses a `target_root` inside or around the profile's own `gold_source.root` or an input root, so the import profile keeps the user's gold): profile with `ground_truth.gold_source.root` = the importer's `target_root`, `ground_truth.gold_labels.file` = its `labels_file`, only `gold_baseline` enabled; `python -m curation.ground_truth build ...`, then `score` (GPU: VRAM before and after, [gpu-live-run](../.agents/skills/gpu-live-run/SKILL.md)).
4. In the fit profile set `fit.confirm_scope: folds`, `fit.folds`, `fit.replicated_rows: once`, `fit.external_validation.calibrator: <the adopted calibrator file>`, then `python -m curation.fit external --profile <profile> --project-root . --run-id <ext-run> --scenario <external scenario id>` (CPU; evidence only).
5. `python -m curation.fit combine --profile <profile> --project-root . --run-id <comb-run> --overlay configs/curation.dev.fitted.yaml --gold-run <gold fit run> --external-run <ext-run>`. The overlay changes only when both cuts are fitted and confirmed on the same calibrator; read `evidence/fit/<ext-run>/fit_evidence.md` (per-pair table in `runs/fit/<ext-run>/external_pairs_candidate_strong.parquet`) before deciding anything.

### VRAM check around a GPU mode

`score` (S2, S3 and a GPU S4) and `route` against a local VLM server use the GPU. Before: `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv`; if another session holds the GPU, wait. After the command ends: the same two commands; each device must be back at the first reading and no process of yours may hold one. A difference is a defect to report, not to clear. The stages also check this themselves (`runtime.vram_check`), and S2 refuses a busy device instead of switching to the CPU ([GPU execution](gpu-execution.md#vram-discipline)).

**Measuring the worker lifecycle bounds (T-GPUSTART, [N217](note/N217-gpustart-worker-lifecycle-dev-measurement.md)).** The four `worker_start_timeout_s` and `worker_exit_timeout_s` keys of `gpu_pass` and `concepts.run` are `deploy_required` in the base and server profiles; a mode that reads one refuses the profile. Measure on the target machine with generous bounds (the overlay `configs/curation.dev.gpustart.measure.yaml` sets 30 s and `runtime.resume: false`, so S2 and S3 start fresh workers): run `python -m curation score --profile <overlay> --project-root . --run-id <id>` about ten times, one at a time, with the two `nvidia-smi` queries before and after, and read the `worker lifecycle durations (s)` line of each S2 and S3 outcome (`start_s`, `ready_s`, `graceful_exit_s`, `reap_s`, `vram_return_s`). Value rule (decision 445): the maximum plus one observed range, rounded up to 0.1 s; an exit key must also hold one `runtime.vram_check.poll_s`. Measure the kill path too (one Ctrl-C while S2 holds a shard, with the profile's own `runtime.teardown_timeout_s`); `graceful_exit_s` is absent from a killed worker's line.

## Agent review hand-off

1. `python -m curation review-export --profile ... --project-root . --run-id run-001` writes `data_root/review/run-001/batch-<n>.parquet` and a contact sheet per batch. It needs a current `decisions` table, so run `decide` first; without one it prints `review-export: not_run: <reason>` (exit 4).
2. On the dev machine `python -m curation review-run --profile ... --project-root . --run-id run-001` gives each batch without verdicts to an agent CLI of `review.agents.providers` as a read-only job, never to an agent in the batch's `exclude_agents` ([PM policy](../.agents/policy/PM_POLICY.md) sections 1 and 2), and writes `verdicts-<n>.parquet` into the same folder. Set `call_budget` above 0 only on the providers to use (a provider with budget 0 is listed as skipped and needs no installed CLI); the quota is yours to watch. Exit codes: 0 every batch answered, 3 a batch failed after its retries, 4 a batch not run (budget spent, no eligible provider); run it again and only the unanswered batches are sent. A provider entry that worked live (agy with a Gemini model, T-E2EREV; it reads files only inside its cwd, which the runner makes the job folder holding `sheet.jpg` and `prompt.txt`):

   ```yaml
   review:
     agents:
       providers:
         agy_gemini:
           agent: agy_gemini
           annotator_aliases: []
           command: [agy, -p, "Read the file {prompt_file} and follow its instructions exactly. Your whole reply must be the one JSON object it asks for.", --model, "{model}", --output-format, json, --print-timeout, 10m]
           stdin: none
           answer_key: response
           envelope: {status_key: status, ok_values: [SUCCESS], denied_key: denied_actions, denied_absent: ignore}
           stderr_fail_text: partial output
           model: gemini-4-neon-medium
           effort: null
           timeout_s: 660          # above --print-timeout
           concurrency: 2
           call_budget: 80
           retries: 1
   ```

   `envelope` makes the CLI's own report part of the check: a `status` other than `SUCCESS`, or any `denied_actions`, is a failed attempt (retried per `retries`, never a verdict), so a denied sheet read followed by a guessed answer cannot pass. The key is required: write `envelope: null` for a CLI whose envelope you do not check. While `denied_key` is set, `denied_absent` says what a MISSING denied key means: `ignore` (the CLI lists refusals only when there are some, as agy does) or `fail` (the attempt fails); it is `null` when `denied_key` is `null`. `stderr_fail_text` is also required: `null` checks no stderr, otherwise a stderr holding that text (compared case-insensitively) fails the attempt as `stderr_reported`, and a stderr cut at `max_capture_bytes` fails it as `stderr_unchecked` (the text cannot be ruled out). The text is the user's to name per CLI; nothing is built in. A `codex exec` provider has no status or denial field (`answer_key: null`, `envelope: null`): a refused tool shows only as a non-zero exit (`nonzero_exit`), an empty or unparsable stdout (`no_json`, `malformed_json`) or a schema failure, and a refusal followed by a well-formed, schema-valid answer on exit 0 cannot be told from a normal one (a stated residual). A layer's `providers` map adds to the example's providers, it does not replace them (the example ones have budget 0 and send nothing).
3. To submit your own verdicts, set `review.user_path.folder` in the profile (the examples use `user`). For `batch-1.parquet`, write `data_root/review/run-001/user/verdicts-1.parquet`. Copy the batch's `occurrence_id` and `batch_id` for each row you judge, set `source` to `user`, and leave `agent` null. Reserve permission to write into or replace this folder for the user. Move genuine legacy user files from beside the batch into the configured subfolder. Split mixed files by source. [Judge columns](../contracts/README.md#s8-and-review-tables)

   Run `python -m curation review-import --profile ... --project-root . --run-id run-001`. Use the exact configured folder spelling. Import notes name any listed verdict files it ignores (the pipeline's own folders, such as the concept-tree review's `concept-tree/<slug>/verdicts-<n>.parquet`, are not listed). A source mismatch, or an agent verdict whose `agent` is blank, names the file and appends a timestamped entry to `review/run-001/import-refusals.parquet` before the command aborts. A successful import preserves this history and reports that it exists. Re-importing the same valid files is idempotent.
4. `python -m curation decide ...` again: only the shards whose inputs changed are recomputed. Items with no verdict stay `review`.

**Removal audit (T-024).** With `review.audit.enabled: true` step 1 also exports a bounded sample of the images the profile REMOVES (`export.remove.*`), at most `review.audit.per_reason_max` per removal reason, in batches after the doubt batches; step 2 judges them with `prompts/<review.audit.prompt_id>.md` ("is the removal correct?"; a removed duplicate is shown next to its representative, the cell labelled `<n>R`); step 3 stores their verdicts in `audit_reviews` (never in `agent_reviews`) and writes `review/<run id>/audit-report.md` and `audit-report.parquet`: per reason the count, agree, disagree, unsure and the Wilson 95% interval of the agreement. It is measurement only: the audit verdicts change no decision and restore no image; read the report to see which reason (which threshold) removes too much, then decide. `enabled: false` sends no audit batch.

## Resume after an interruption

Run the same command again with the same profile and `--run-id`. Every stage keeps a state file per shard under `data_root/registry/state/<stage>/`, written after its outputs; a rerun skips each shard whose stage hash, input digest and listed files still match and prints `resumed`, and redoes any shard without a state file (a half-written one). A changed profile value that a stage reads changes that stage's hash, so it and its dependants recompute; `runtime.resume: false` redoes everything. If a stage failed, fix the cause and rerun: the stages after it show `skipped` until it has finished. Two passes over one source at the same time are unsupported.

Ctrl-C requests a cooperative stop at safe points; a second press reports what is still running, and a third forces exit 1. Interrupted work normally exits 3; a stop before work starts exits 1. See [execution](execution.md#ctrl-c) for teardown and resume details.

## Expected outputs under `data_root`

| Mode | Outputs | Check |
| --- | --- | --- |
| `score` | `registry/state/decode/`, `decode_index/`, `gpu_pass/`, `concepts/`, `concept_text/`, `concept_stats/`, `concept_scores/`, `concept_health/`, `dedup_center/`, `dedup_pairs/`, `dedup_recall/`, `dedup_clusters/`, `flags/`, `dedup_rep/` (one JSON per shard), and the shard data they list | one output line per stage; `dedup_clusters` and `dedup_rep` stay `not_run` until the near-duplicate thresholds are fitted |
| `route` | `registry/state/router/`, `vlm_calls/` | `S6 router: done`, `S7 vlm: done` (a stop for budget, key or backend shows `not_run: stopped: ...` and the next run continues) |
| `decide` | `registry/state/decisions/`, `exports/latest.json` and the manifest it names (`relative_path`, `remove`, `tags`) | `S8 decisions` and `S9 export` lines; the manifest is the truth, folders are views |
| `review-export` | `review/<run id>/batch-<n>.parquet` and `.png` or `.jpg` sheets | the line names the batch files written |
| `review-import` | the `agent_reviews` table; with audit batches also the `audit_reviews` table and `review/<run id>/audit-report.{parquet,md}` | the line counts verdict files and new rows (and the audit files, measurement only) |
| `ground_truth review-truth` (T-025) | the `review_truth` table, `review_truth_run.json` and `review_truth_report.md` in its shard | the line counts items per kind, agreement and the left-out verdicts; a re-run with the same verdicts says `(already committed)` |
| any | `registry/storage/<run id>/<process id>.json` (storage probe record) | |

**Review truth (T-025, decisions 401, 402).** After `review-import`, `python -m curation.ground_truth review-truth --profile P --project-root . --run-id R` turns every user `keep` or `reject` on a review or audit item that at least `review.truth.min_agent_judges` named agent families judged into a `user_reviewed` label with an `agreement` column (details: [G-ground-truth.md](stages/G-ground-truth.md#review-truth-user-verdicts-on-agent-judged-review-items-t-025-decisions-399-401-402-r-007-r-034)). It needs the finished S0 decode index of every source the verdicts name. The rows come from the review band and the removal audit only (items the pipeline doubted or removed), so they measure verifier and agent accuracy there and are never used to fit a threshold. A user verdict without user-path provenance (stored before decision 398) is left out and counted; the command prints how to fix it: move the file to `review/<run id>/<review.user_path.folder>/` and run `review-import` again.

The command never moves, copies or deletes an image; only the apply script does, and only with `--execute`.

## Production server run (proposal)

**The final configuration proposal and T-DEVPROV decisions were accepted by the user (decision 357).** Files: [configs/curation.server.proposal.yaml](../configs/curation.server.proposal.yaml) (decided values and labelled recommendations, every other fit-owned key a sentinel with its gap letter), [configs/curation.server.fitted.yaml](../configs/curation.server.fitted.yaml) (the 11 values tested on the dev machine, with `fitted.production_use` naming `configs/curation.dev.siglip.fitted.yaml` as their source), [configs/curation.server.deploy.example.yaml](../configs/curation.server.deploy.example.yaml) (your machine values and the VLM URL as `deploy_required` placeholders, decision 231), and the evidence table [evidence/final-config/proposal.md](../evidence/final-config/proposal.md). The gap letters A-J below are that report's. Sentinels remain until fitted on a real crawl; a production profile is refused until the named experiments run on your data (R-004).

**Gate 3 checklist** (the user runs the server and returns results, decision 462):

1. User: fill deploy placeholders and resolve gap J; see [profile and run order](#production-server-run-proposal).
2. User: measure server benchmarks, gap H; see (c) below.
3. User supplies a labelled crawl sample and reviews its manifest; run the production import and fit in (g), after code review.
4. User: score the crawl, then collect and calibrate S7 on the user's backend, gaps C and D; see (d) and run order below.
5. PM and user: resolve applicable remaining gaps A, F and G using the [gap register](../evidence/final-config/proposal.md#gaps-what-must-run-before-a-value-is-honest); E is a known limit and I is optional.
6. User: run the timed full run when prerequisites are met; `apply --execute` needs the user's separate go, see (b).

**(a) The production profile and where each value comes from.** For the dev-tested route, copy the deploy example to `configs/curation.server.local.yaml` (it stays out of Git) and keep `extends: curation.server.fitted.yaml`; that file extends the proposal, which extends `curation.example.yaml`. For a production-origin fit use the separate profile chain in (g), which cannot inherit that dev-fitted block. **Never extend `configs/curation.dev.fitted.yaml` or any `purpose: smoke` file:** the loader refuses a production profile built on dev fits ("a production run never reads values fitted on the dev machine", [N151](note/N151-fit-overlay-and-fitted-provenance.md)). The dev-tested values enter only through `curation.server.fitted.yaml` and its `fitted.production_use` record (decision 355), which the loader checks against the dev-fitted overlay and each `fit_result.json`. **Refit on the real crawl** when labelled data exists (gap B). **Update the file when the dev-fitted overlay is refit:** `curation.server.fitted.yaml` then fails to load ("the overlay was refitted, update this profile") until its values, `evidence` and `records` are copied from the new overlay. Before a run, check that your `router_calibrator.json` is the one of `routerv1-fit-4` (`sha256:27e07b1a...`): the fit record names no artifact hash (known limit). The loader refuses a concrete fit-capable value in a production-origin profile without a checked binding. Each typed line of the proposal names its source; labels saying "pending user review" predate its acceptance in decision 357. Check it without running anything: `python -m curation.profile configs/curation.server.proposal.yaml --project-root .` (remaining fit sentinels are accepted at inspect level), then the same with `--mode route` and `--mode decide` (refused while required sentinels remain, each named).

**(b) The `apply` script.** `python -m curation.apply run --profile <profile> --project-root . --manifest <manifest>` is a dry run: it checks that the manifest is the current S9 export (checks a to d; check d proves the S8 decisions are the ones S9 published, so the profile must be ready for `decide` and S0-S7 must be current, else the run is refused with exit 2), plans every copy, move and quarantine, and writes only its plan and report into `apply.journal`. Set `apply.output_root` and `apply.quarantine_root` (placeholders in the deploy example). `--execute` changes files and needs your go (decision 88); the proposal does not run it. `python -m curation.apply undo --profile <profile> --project-root . --plan <plan id>` plans restoration; only `--execute` performs it. Ctrl+C stops either command safely: running chunks finish within `apply.teardown_timeout_s`, the command exits 3, and rerunning the same command finishes the work ([execution](execution.md#apply-script-separate-decision-66-67), "Stop").

**(c) Server benchmarks for the `fit_from_bench` values (gap H).** There is no benchmark command in this repository: the storage benchmark and the S4 index benchmark are "not built" ([storage-backends](storage-backends.md)), and no profile value of the 14 `models.*` entries (`batch_size`, `vram_gb`), `runtime.shard_size`, `paths.thumb_*`, `storage.read/write/scratch.*`, `dedup.candidate_search.*` or `vlm.backends.main.max_concurrency` has a measured value. Measure them on the server by hand and record the source next to each typed value: storage with 1, 8, 32 and 128 parallel readers on large shards and small files ([storage-backends](storage-backends.md), "Benchmark matrix"); GPU batch and VRAM by one-shard `score` runs with the peak read from `gpu_meta.json`, under the `nvidia-smi` baseline rule of [VRAM check around a GPU mode](#vram-check-around-a-gpu-mode); the index by the run's own S4 timings. The dev GPU has 8 GB, so no value measured here transfers.

**(d) The S7 collection and calibration on your backend (gap C, D).** Set the placeholders of `vlm.backends.main` (`base_urls`, `dialect`, `model.id`, `model.revision`, `accepted_image_formats`, `max_request_image_bytes`); the repository names no production VLM (decision 52). Thinking must be off for the scorer roles (R-006): `llama_server` and `vllm` use `reasoning.template_kwargs_key`, `thinking_off_wire` stays `null`; for `openai_generic` set `thinking_off_wire` to the request-body fragment that turns thinking off for your model ([S7](stages/S7-vlm.md)). Then write the identity map (`collect-artifact`, [Before `route`](#before-route-the-s7-calibration-file)) for the first collection, collect answers on your backend with `fit --vlm-calls`, and calibrate there: a calibration made on another model or backend is not yours. The keyword cut remains unconfirmed after T-KWHOLD: 637 rows at the cut against a floor of 1000, precision 0.9937 (decision 617). Keyword partial matches stay `uncertain` and enter the bounded monitoring sample for review (R-001; [review](#agent-review-hand-off)).

**(e) Object store and several GPUs.** With `storage.backend: object` set `storage.data_root` to `s3://<bucket>/<prefix>` and fill `storage.object.endpoint_url`, `region`, `url_style` and `credentials.key_file` (a file under `.secrets/`, read only by project Python), then `storage.scratch.tier`, `path` and `max_gb` from the storage benchmark (`pvc_rwx` also needs the `pvc` block; [Kubernetes overlay](../configs/overlays/k8s-minio-pvc.example.yaml)). GPUs: leave `runtime.gpus` to auto-discovery or list ids, and set `runtime.vram_budget_gb` per GPU; one GPU and several use the same scheduler. The deploy example lists every placeholder.

**(f) Review without the dev machine's agent CLIs.** Agent review is the dev machine's (R-034). On the server `decide` writes `uncertain`-flagged items kept, never rejected on one signal (decisions 214, 291); only `review.monitor_sample_max` items (accepted recommendation, decision 357) go to review. Run `review-export`, hand the batches to whichever reviewer you use, and bring the `verdicts-<n>.parquet` files back with `review-import` ([Agent review hand-off](#agent-review-hand-off)). Items with no verdict stay `review`. A training loader drops or keeps `uncertain` rows by its own rule; the pipeline only writes the flag.

**(g) The production fit and its evidence rules (gap B).** Prepare and review a [production manifest](../contracts/production-provenance.md) with real-crawl source bytes and user-labelled rows. This first implementation accepts local storage and the ground-truth builder's one-level folder layout; each supplied split and group must match the builder's configured split. It imports only user-annotated gold, and each independently reviewed manifest needs its exact canonical digest. It never uses `review_truth` for fitting. After review, print each digest, then pass each manifest and reviewed digest to the importer:

```text
python -c "from pathlib import Path; from curation.ground_truth.production_provenance import parse_manifest; print(parse_manifest(Path('data/sample.json').read_bytes()).production_provenance_digest)"
python -m curation.ground_truth production-import --profile configs/curation.production.local.yaml --project-root . --run-id prod-import-001 --source-id SOURCE_ID --snapshot-id SNAPSHOT_ID --manifest data/sample.json --reviewed-digest DIGEST
python -m curation.fit --profile configs/curation.production.local.yaml --project-root . --run-id prod-fit-001 --overlay configs/curation.production.fitted.local.yaml --scenario SOURCE_ID
```

Copy [the production overlay example](../configs/curation.production.fitted.example.yaml) beside it as `curation.production.fitted.local.yaml`, set `status: ready`, and make the local run profile extend it with the required server and fit settings. This example inherits SigLIP 2 from its production parent until T-CLIPFIT; score the source using the same model and query settings as the fit profile. This chain replaces the dev-tested fitted block: its 11 values do not carry over and must be refitted on production data. The proposal's non-fitted server, policy and user-supplied settings remain; retain any local overrides in the new run profile. A production fit replaces only values it successfully fits, and keeps existing values or sentinels for other families. The configured `input.sources[]` entry named by `SOURCE_ID` must point to the same local sample root; score that source before fitting. Each additional manifest needs its own `--manifest` and `--reviewed-digest`; relative `--manifest` paths resolve against `--project-root`. The report and record are bound to the manifest digests and report hash. A hash detects a mismatch, not dishonest attestation. Add `--router` or `--vlm-calls` to fit those families from explicit manifest labels; use the existing S3 scores and S7 collection run. Unlabelled concepts, unknown tags and null outcomes are excluded, never construction negatives. An insufficient or one-sided pool keeps the sentinel and reports why. Silver is AI-labelled and benchmarks are public data; neither establishes production origin, so both are refused. External verdicts and exclusions are also refused for this production fit. Unconfirmed values and unrelated `fit_from_*` keys remain sentinels. The user-set folder-health operating point of decision 245 remains controlled by `fit.operating_points`.

Production fit evidence binds the non-fitted inputs of both the fit profile and its target overlay, together with the production provenance digests, to the report. Existing production records without both bindings must be regenerated. The fitted overlay can be inspected alone; a run must use the profile whose inputs were fitted. S9 labels the manifest metadata and report with the effective profile purpose. A production export refuses decisions written under a different profile hash; rerun `decide` under the current production profile.

**(h) Who owns what.**

| Owner | Keys |
| --- | --- |
| You (decision 231, 52) | machine values and the VLM URL (deploy example), `vlm.budget_calls.*`, `fit.min_folders_per_class`, the paths of `apply` |
| You (decisions of record) | R-035 and R-036 policy, `fit.precision_min` (166), `fit.false_flag_budget` (298), `router.candidate_recall_target` (244, 246, 254), `uncertain_action` (214, 291), `image_max_side` (89), the folder-health operating point (245) |
| User accepted recommendations (decision 357, Q1-Q4; main model updated by decision 722) | `ece_max`, `vlm_precision_min`, `dup_merge_precision_min`, `router.precision_target`, `monitor_sample_max`, `min_side`/`aspect`/`file_bytes` starts, Clipstral as the example main model; SigLIP-fitted profiles remain on SigLIP until T-CLIPFIT |
| Measured on your server | every `fit_from_bench` key (gap H) |
| Produced by `fit` once a production fit exists | thresholds, calibrators, cuts (gaps A-G) |

**Run order.** (1) Benchmarks (c), type the measured values. (2) `python -m curation score --profile configs/curation.server.local.yaml --project-root . --run-id run-001` (needs `features.working_size_long_side`, gap J; `integrity.min_side_px` is 32 by decision 374; wrap it in the VRAM check). (3) The production import and baseline fit (g). (4) `route`, after the S7 calibration file exists (d) and its remaining cuts are fitted. (5) `decide`. (6) The review sample (f). (7) The apply dry run (b); `--execute` is a separate decision of yours. Refusals by design: while a sentinel the mode reads remains, `route` and `decide` exit 1 and name each key.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | every stage `done` or `resumed` |
| 1 | refused before work, or forced exit on a third Ctrl-C; a refusal names the profile or stage problem (opening storage may have written a run record under `registry/storage/`) |
| 2 | bad command line (unknown mode, missing argument, a `--run-id` that names no valid folder, `apply`) |
| 3 | a stage failed, or the run was interrupted (Ctrl-C); the stages that needed a failed one are `skipped`; committed shards stay and a rerun resumes |
| 4 | no failure, but a `not_run` is present: a stage or a filter without its fitted value, or a stop for budget; the output says why |

A failure outranks `not_run`. `fit` is passed through unchanged: its exit 0 stays 0 (a `not_run` experiment is one of its own result lines) and its refusal (2) is reported as 1.

For the apply script, set the required `apply.spool_unlink_timeout_s` to a positive number of seconds. This bounds retries per unpublished spool when Windows reports a sharing violation; exhaustion reports the path and budget, while other errors fail immediately. The example profile uses 10 seconds.
