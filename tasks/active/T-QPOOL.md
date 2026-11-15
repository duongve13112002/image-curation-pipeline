# T-QPOOL: text-query bake-off for the info.txt concept embedding

Brief: PM, 2026-11-15 (T-020, decision 211; STATUS plan row 4b). Worker output below.
R-IDs: R-004, R-007, R-011, R-013, R-031. Kind: run (experiment, merged code, no runtime edit). Status: Step 0 written, waiting for PM approval; nothing has been run.

## Step 0

### What the code already does (source-verified, read this session)

- Query kinds: `concepts/queries.py` `build_queries` builds `name` and `name_and_description` per concept plus one query per distinct keyword text. The kinds are `embedding.concept_queries`; the pooling is `embedding.query_pooling` (`max` or `mean`), both PROVISIONAL in `configs/curation.example.yaml:319-320` (current: both kinds, `mean`).
- Pooling is applied at load time (`concepts/loader.py` `pool_mats`). The text-stage hash depends only on the text tower (`concepts/plan.py:61-82`, `STAGE_TEXT` view = `settings.text.identity()`), so a pooling change reuses stored text vectors and only reruns the concept/score stages (CPU). Changing the kinds changes which texts are encoded, so the text vectors are re-encoded on the GPU (small: a few hundred queries per kind).
- Truncation by the text-encoder token limit is recorded per query (`truncated` in `concept_text`, `query_truncated` per concept in the concepts table), so the truncated share per kind is readable from the existing store on CPU.
- A4 machinery (`python -m curation.embedding_eval export-arm|compare`, `embedding.bakeoff`) already reports retrieval per query form (`concept[form]@k`, Wilson intervals) but its paired bootstrap runs between arms (models), not between query forms. Existing A4 evidence (`evidence/a4/`) for siglip: both/max @1 dev 73.3 [69.1, 77.1], test 72.4 [68.2, 76.3]; both/mean @1 dev 73.7 [69.6, 77.5], test 75.2 [71.1, 78.9]; name/max @1 dev 74.4, test 71.6. Intervals overlap, so the retrieval level alone is likely "no winner". The router-level metrics (precision/recall after a refit) are new and need S3 reruns per arm.

### Unknowns

1. Whether the stored per-kind vectors cover all 14 `sc-…` scenarios of `data/t022b-cal` under the main digest (v2) (check, CPU, read only).
2. Whether the keyword ECE is really arm-independent (keyword texts do not depend on `concept_queries` or pooling): expected identical across arms; I will report it per arm and say so, not assume it.
3. The token limit of the SigLIP2 text tower and whether `name_and_description` hits it (read from the adapter and the `truncated` column).
4. Whether the S3 rerun of an arm runs on the GPU or CPU (`concepts.run.compute`): decides which arms need the GPU window.
5. A form-versus-form paired bootstrap over `split_group` does not exist in `compare`. If it needs more than a glue script under `.tmp/T-QPOOL/`, it becomes a separate code task (brief: "a code change found necessary becomes a separate task").

### Questions (ranked, each with my proposed answer)

1. **Scratch data root.** An arm run replaces the S3 stage state per (stage, shard), which would overwrite the committed `data/t022b-cal` baseline that T-NOISE reproduces. Proposed: run every arm in a scratch copy `data/t-qpool` (about 2.9 GB, 167 GB free on D:), leave the committed store untouched, delete the copy after the report (or keep it if you ask). Approve?
2. **Labels for the refits.** Proposed: gold + construction + the v1 keyword labels (`t022d-kw-v1-20261114-1`), NO concept labels, the same for all arms. The T-NOISE concept labels were audited on pairs chosen as false positives under the baseline arm, so using them would favour the baseline. Approve?
3. **Deciding design.** Proposed: `test_split` decides (as in decisions 202/206); folds k 4 and k 5 once each as corroboration (CPU, about 2 minutes each), reported, not deciding. Approve?
4. **Winner rule.** Proposed: paired bootstrap over `split_group` on `test_split` between each arm and the current arm (both/`mean`); a winner only if the 95% interval of the difference excludes 0 on the retrieval metric AND the router metrics do not worsen beyond their intervals; otherwise keep both/`mean` and say "no winner". Approve?
5. **Metric definitions.** Proposed: own-concept rank@1, rank@5 and median rank from S3 `own_rank`; recall at the router operating point from the refit's `router.candidate` / `router.present` held-out metrics and curve; keyword ECE per arm; truncated share per kind from the `concept_text` table. Approve?

### Arms

| arm | `concept_queries` | `query_pooling` | S3 work | GPU |
|---|---|---|---|---|
| A | `[name]` | n/a (one kind) | text re-encode, concept/score/stats rerun | text tower, small |
| B | `[name_and_description]` | n/a | text re-encode, rerun | text tower, small |
| C (current) | both | `mean` | existing re-scored store (T-NOISE) | none |
| D | both | `max` | rescore of the concept/score stages, stored text vectors reused | none expected (unknown 4) |

S2 image embeddings are reused in every arm. Each arm sees the same 14 scenarios.

### Commands (all `--help` checked this session; scratch under `.tmp/T-QPOOL/`, run with `python -B -I`, paths from the project root)

1. Preparation (CPU, read only): count queries per kind, truncated share per kind, store coverage of the 14 scenarios.
2. Scratch store: copy `data/t022b-cal` to `data/t-qpool` (arm C stays the baseline copy). Arm profiles are scratch overlays of `.tmp/T-NOISE/score.yaml`/`base.yaml` that change only `embedding.concept_queries` / `embedding.query_pooling` and the data root; no committed profile value is changed.
3. Per arm: `python -m curation score --profile <arm.yaml> --project-root <root> --run-id qpool-<arm>-1` (modes `score`; exit 4 = documented `not_run`). Every run id goes through `python tools/agent-workflow/run_approval_gate.py check` first: the expected refusal is `REFUSED: no approval manifest <id>.json: record it after the user approved the profile`; I quote it and continue per decision 172 once you approve this Step 0.
4. Refit per arm: `python -m curation.fit --profile <cell.yaml> --project-root <root> --run-id qpool-fit-<arm>-<design> --overlay <scratch overlay> --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --scenario <the 14 ids>` for `test_split` (and, with `gen_cells.py`-style cells, folds k 4 / k 5). Scratch calibrator artifact names `qpool_<arm>_<cell>.json` so the committed `router_calibrator.json` is not replaced.
5. Retrieval per arm: `python -m curation.embedding_eval export-arm` then `compare` (CPU), plus a glue script for the form-versus-form paired bootstrap (unknown 5).
6. GPU runner: the `.tmp/T-NOISE/run_score.py` pattern (baseline `nvidia-smi` before, PID file, 2 s samples, after-check within 64 MiB of the baseline, result JSON). Only arms A and B (and D if unknown 4 says GPU) are GPU jobs; one heavy model at a time; never a CPU fallback.

### GPU time (estimate, not measured)

At most about 5 minutes per text-changing arm (text tower about 2 GB VRAM; the full S3 rerun in the T-NOISE re-score took 163.6 s), so about 10 minutes for A and B, about 20 minutes if D also needs the GPU. CPU refits about 7 minutes per `test_split` fit, about 2 minutes per folds fit, 4 arms: about 1 hour of CPU in total, run concurrently where independent. I tell you when each GPU job starts and ends so you can notify the GPU peer; `nvidia-smi` before and after, VRAM must return to the 0 MiB baseline (currently 0 MiB); PIDs recorded.

### Finish line

- A per-arm table with 95% intervals on `test_split`: own-concept rank@1/@5/median, recall at the router operating point, `router.present` and `router.candidate` precision and recall after the refit, keyword ECE, truncated share of concepts.
- A winner / no-winner statement under the rule of question 4; without a winner the current arm (both/`mean`) is kept and said so.
- VRAM back to 0 MiB with before/after output, job start/end times reported, PIDs and gate quotes recorded, no committed profile value or committed data changed, scratch store and `.tmp/T-QPOOL/` temp files cleaned or reported, the PM applies the winner after review.
- Test sets: not applicable (experiment with merged code).
