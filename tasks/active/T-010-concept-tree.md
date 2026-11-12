# T-010: Concept tree (relation labels and review)

## Task brief

- **Task name:** T-010, the concept tree of [docs/stages/S3-concept-scores.md](../../docs/stages/S3-concept-scores.md) (section "Concept tree"): for each concept, the `concepts.tree.neighbors` nearest concepts by text embedding (approximate or blocked search, never all pairs, R-032); the `relation_labeler` role (`vlm.roles.relation_labeler`, text only, prompt `concept_relation_v0`, schema `concept_relation.v0`) labels each pair `same / parent / child / sibling / related / unrelated`; agent review checks the graph (R-015, R-034); the tables the later stages read (tag rules of decision 68: no parent tag is added; parent-child and related pairs never become two tags of one image).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a new prompt and response schema on the S7 client, a resumable stage over concept pairs, the review export and import.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke with `llama-server` only when the PM authorizes it).
- **Current status:** Step 0 written (2026-11-12), waiting for the PM; no code written.
- **What was already done:** S3 (T-009, merged): `concepts`, `concept_text` (one text vector per concept and query kind, from the verified SigLIP 2 text tower), readers in `src/curation/concepts`; the S7 client with provider adapters, the capability probe, the structured-answer fallback and the call budget ledger (T-012a, T-012b) in `src/curation/vlm`; the storage layer and shard state (T-005a); the profile role `relation_labeler` with `design_required` values in `configs/curation.example.yaml`.
- **Expected output:** the concept tree per the S3 document and [contracts/README.md](../../contracts/README.md), resumable per pair block, Parquet or Arrow tables, a review batch export and verdict import for the agent CLIs, the prompt and schema files, tested on CPU with labelled doubles (a fake OpenAI-compatible server) and tiny synthetic concepts in several languages kept verbatim; a dev-GPU smoke against `llama-server` only when the PM authorizes it.
- **Constraints and security cautions:** no paid call (decision 88 budgets are for pipeline tests the PM runs); no keyword lists, regular expressions or per-language rules for content (S36); concept text kept verbatim; never touch `.secrets/`; no GPU and no network beyond loopback in the build.
- **What must not be repeated:** all-pairs comparison of concepts; a typed threshold; extending the S2 or S3 registry entries; test modules named like another tree's (use the prefix `test_s3t_`); notes numbered outside the range the brief reserves.
- **Ignored evidence paths:** None: no local evidence decides this task yet.

### Research required before code

Answered from the code at this worktree (`48952ab`), not from the scout note (its links point to a scout copy and its `min_similarity` and self-reported `confidence` contradict PM answers 3 and 5; not followed). Class `source-verified` unless marked.

1. **Text-only path of the S7 client.** `_prepare` refuses an image for `image: null` roles and `OpenAICompatibleAdapter._message` sends text only (`client.py:494-500`). Answered.
2. **Generate mode, schema validation, status.** `generate` + `json_schema` validates `text` against the role's schema file; failure gives `status=schema_invalid`, `parsed=None`, never repaired (`client.py:733-748`). Answered.
3. **What a generate result carries about logprobs.** `VlmResult.first_token` is filled only in `score_first_token` mode; generate mode keeps only the scrubbed body in `raw`. Contract rule 6 (`contracts/vlm-request.md`): structured output and first-token scoring do not mix. Consequence: see question 1. Answered.
4. **Probe of a generate role.** `_needs_probe` sends the role's first request as a counted probe and stores the record; counted against the ledger (`client.py:355-370`, `run` 242-290). Answered; the stage report must say that one call is the probe.
5. **Budget and breaker.** `BudgetExhausted` or a final 429/401/402/403 stops the backend for the client's life; later requests come back with `attempts_sent=0` (`client.py:242-290`). Answered: "stop cleanly" = a block whose outcomes include such an error is not committed.
6. **S4 search engines.** `NumpyExact`/`FaissIndex` need `Corpus.centered` and `DedupSettings` (`dedup/search.py`), and the switch is `dedup.candidate_search.exact_below_occurrences` (`fit_from_bench`). Answered: see question 3. faiss-cpu 1.16.0 is in the main `.venv` (N135); the worktree has no `.venv`, so `faiss` behaviour is re-read there at build.
7. **S3 readers and vectors.** `open_chain`, `read_concepts`, `read_concept_text`, `vectors_of` exist (`concepts/reader.py`, `tables.py`); `concept_text` holds one row per (concept, kind). Which row is "the concept vector" is settled at build by reading how S3 pools queries (`embedding.query_pooling`); planned, not yet read.
8. **Shard and resume API.** `commit_shard`, `committed`, `Storage.resume_check`, digests and stage hashes as `run.py` uses them (`run.py:167-181`, `_run_source`). Answered for a global stage; the stage-hash helper is read at build.
9. **llama-server `json_schema` on a text-only request, thinking off.** Planned, documented class from N055/N129 (re-read), `experiment` class only if the PM authorizes the dev-GPU smoke (`not_run` otherwise).
10. **Cycle and component detection.** No new dependency: an iterative Tarjan SCC and union-find in source (the repo has `dedup/unionfind.py`; reuse if its interface fits), property-tested with Hypothesis. Planned.

Notes: N140 (generate-mode result, probe, budget: items 2-5), N141 (neighbour search and why S4's engine is not imported: items 6-7), N142 (llama-server schema and thinking-off facts, item 9). Index updated at acceptance.

### Step 0 (2026-11-12)

**Unknowns and failure modes, ranked.**
1. `confidence` cannot come from first-token logprobs in `generate` mode (item 3): the first token of a constrained JSON answer is `{`.
2. What the review covers: "agent review checks the graph" has no size bound (C x K pairs).
3. A pair whose answer is `schema_invalid` or `refused`: no `relation` exists, and the contract enum has no "unknown".
4. Neighbour symmetry: B in top-K(A) does not imply A in top-K(B); true relatives outside the K nearest are never labelled (recall loss, reported not hidden).
5. Cross-language concepts embed far apart; a top-K without a floor still labels the K nearest, so only the cost, not the coverage, depends on C.
6. Budget trip mid-block: calls already paid are not refunded (decision 121); the block reruns whole.
7. A model that answers cyclic or self-contradicting labels; a 4B model labels `parent`/`child` inconsistently.
8. Two processes on one block: both may pay; the ledger bounds the total, one writer per shard keeps the table right (decision 92).

**Questions (PM answers needed; each has my proposal; user away, so I take the proposal if no answer).**
1. *Challenge to answer 5.* Proposal: `confidence` is always null on this path (column kept, nothing fabricated); `rationale` removed from the draft `concept_relation.v0` (no consumer, a small model's rationale is not evidence) and `max_tokens` 32 (the longest answer `{"relation":"unrelated"}` is 24 characters, so at most 24 tokens at one token per character). Dropped alternative: role in `score_first_token` with letters A-F (a real, calibratable distribution, but it moves the role off `generate`, makes `structured_answer.v0` the fallback schema and leaves `concept_relation.v0` unused; worth experiment A-later, no ground truth for relations exists now, R-004).
2. Review scope. Proposal: batches hold (a) every contradiction component, (b) every pair without a label (question 3), nothing else; `concepts.tree.agent_review: false` marks and reports but writes no batch. Dropped: exporting every pair (cost grows with C x K) and a sampled check (a sampling rate is a new typed value).
3. Unlabelled pair. Proposal: no `concept_relations` row, one row in a new audit table `concept_relation_calls` (status, attempts, request hash, prompt, schema hash, warnings); the pair goes to review; a rerun never re-asks it (counted, never repaired); the block still commits. A budget or provider stop leaves the block uncommitted.
4. Neighbour engine. Proposal: own module and own keys `concepts.tree.search.{method, exact_below_concepts, block_rows, index.{factory, nprobe, train_rows}}` (S4's `FaissIndex` takes `Corpus` and `DedupSettings`, so reuse would tie the tree to `dedup.candidate_search.*` sentinels); same pattern (blocked exact running top-K below the switch size, faiss above, refused when absent, never all pairs). Exact scores of the proposed pairs are recomputed.
5. Verdicts. Proposal: imported into a second committed table `concept_relation_verdicts`; a pure reader merges (`user` over `agent` over `model`); the model table is never rewritten. `relations` in the profile: honoured as the allowed set in the prompt and the check; refused unless `parent` and `child` appear together.

**Plan** (new package `src/curation/concepts/tree/`, entry `run_concept_tree(store, settings, run_id, client=...)`; `run_concepts` unchanged, so the tree starts without GPU work):
1. Settings and profile: new keys, profile spec, exported schema, both example profiles, read rules. Gate: refusal and override tests.
2. Neighbours and pairs: blocked exact top-K, faiss branch, canonical (a<b) unordered union, deterministic ties (lower ordinal). Gate: equals a brute-force oracle on tiny data; never a C x C matrix.
3. Prompt `concept_relation_v0` (prompts/README.md), schema edit, request builder (verbatim concept text), result mapping and the `child` -> `parent` inversion (documented in contracts/README.md).
4. Stage: pair blocks as shards (`pair_block` pairs, stage hash = tree and role keys + prompt + schema + model identity; digest = pairs + concept attempts), `VlmClient.run` per block, fake OpenAI-compatible loopback server tests (200, invalid JSON, 429, 500, budget trip, resume with no call).
5. Graph and tags: SCC cycles and `same`-component conflicts (structural only), review export `data_root/review/<run_id>/...`, verdict import, tag-rule function of the table (parent-child and related never two tags; no parent tag; contradiction members add no constraint, R-001).
Skips: free-style sources are not in the stage; one concept writes an empty table plus a report reason. Targeted mutants on changed lines (3-10). Then once `test_slot.py` for `tests/concepts` (`test_s3t_*`), plus `tests/profile`, `tests/vlm` only if changed.
**Finish line:** an unchanged rerun sends zero requests; a block killed by the budget resumes at the first unfinished block; every pair is in `concept_relations` or `concept_relation_calls`; each Configuration audit row has an override and a refusal test; the dev-GPU smoke stays `not_run` unless authorized.

### Build progress (2026-11-12, PM answers 1-5 accepted; env: `.tmp/T-010/env.sh`, python = main checkout `.venv`, PYTHONPATH = worktree `src`)

- Done: profile spec keys (`concepts.tree.search.*`, `pair_block`, `review_batch_pairs`; rule `tree_relations_pair`), both example profiles, `profile.v0` regenerated, `concept_relation.v0` without `rationale`, validation rows in `tests/profile/test_validation.py`.
- Done: package `src/curation/concepts/tree/` (settings, neighbors, pairs, relations, prompt, graph, merge, tags, plan, reader, run, review); ruff and mypy clean on it.
- Done: `tests/concepts/s3t_helpers.py`, conftest `make_double` fixture, `test_s3t_stage.py` (14 tests; first run 10 passed, 4 failing to fix: not-allowed test, both-sides test, malformed-body test, provider-stop test).
- Reused (report): `curation.dedup.unionfind.UnionFind` (graph), `pool_mats`, `vectors_of`, `commit_shard`, readers and plan helpers of S3, S7 client, `scoring.load_schema`. Not reused: S4 `_merge_topk`/`FaissIndex` (ties by `argpartition`; module imports `Corpus`/`DedupSettings`).
- Done (2026-11-12, later): tests `test_s3t_settings/neighbors/pairs/graph/tags/review/stage` written; unit modules green (also `explore` x3), review 16 green, stage 14 green before 5 tests were added (resume identity, role change, engine, digest, free-style) - NOT yet run. Decisions made while building (PM review): neighbour scores are float64 products rounded to float32 (equal vectors must tie exactly; float32 BLAS differs per block shape); a malformed answer with no attempt sent (= failed probe handed to the block) is a stop, not a per-pair failure; the tree vector is the normalised mean of the concept's query kinds whatever `embedding.query_pooling` says; input digest = ordinals + keywords + descriptions (an added image never repays labels); verdicts accumulate in one shard per source bound to that digest.
- Last steps before handoff: run `test_s3t_*` once (slot), `tests/profile` once, `tests/dedup` NOT needed (S4 untouched); ruff format/check + mypy on src and tests; mutants 3-10 on a scratch copy; docs (contracts/README inversion + tables + `concept_relation_verdict.v0` schema file, S3 doc, prompts/README, vlm-request role note, notes N140-N142 + index, test-plan, implementation-notes); config audit table; delete `.tmp/T-010` except small reports.
- To do (old list): docs (contracts/README inversion + tables, S3 doc, prompts/README, S7 contract role note, notes N140-N142, docs/test-plan, implementation-notes), run `tests/profile` + `tests/dedup`? (not changed) once, mutants 3-10, config audit table, cleanup `.tmp/T-010`.
- Noticed, not done: letter-scoring alternative (`score_first_token` with A-F) once relation ground truth exists; transitive parent suppression (only direct pairs); blocks run one after the other (tail effect), blocks in parallel threads not built; merge uses Python dicts (fine to ~1e6 pairs).

### Configuration impact

| Value | Class | Path | Main example | Dev example |
|---|---|---|---|---|
| neighbours per concept | configurable | `concepts.tree.neighbors` (int >= 1) | `design_required` | 10 (as `concepts.top_k`) |
| exact/approximate switch, engine, block rows, index factory, nprobe, train rows | configurable (new) | `concepts.tree.search.*` | `design_required` | set, small |
| pairs per block (shard size) | configurable (new) | `concepts.tree.pair_block` | `design_required` | set, small |
| pairs per review batch | configurable (new) | `concepts.tree.review_batch_pairs` | `design_required` | set |
| role, review on/off, allowed relations | configurable | `concepts.tree.role`, `agent_review`, `relations` | present | present |
| sampling, `max_tokens`, reasoning of the role | configurable | `vlm.roles.relation_labeler.*` | `design_required` | temp 0, seed 0, reasoning off, `max_tokens` 32 |
| call budget | configurable | `vlm.budget_calls.<backend>` | sentinel | 200 (exists) |
Literals kept: the six relation names and the `child` -> `parent` inversion (protocol-bound, contract enum); the 24-character derivation of `max_tokens` is a dev-example value, not source.

## Completion report

- **Work completed:** the concept tree of S3 in `src/curation/concepts/tree/` (settings, neighbour search, canonical pairs, prompt `concept_relation_v0`, schema `concept_relation.v0` without `rationale`, labelling per pair block through the S7 client, contradictions, the tag rules `RelationGraph`, the verdict merge, review export and verdict import, readers); profile keys `concepts.tree.search.*`, `pair_block`, `review_batch_pairs` and rule `tree_relations_pair`; both example profiles; schemas `profile.v0` (regenerated) and `concept_relation_verdict.v0` (new); docs, notes N140-N142.
- **Result and evidence:** ruff format/check clean on `src/curation`, `tests/concepts`, `tests/profile`; mypy clean on `src/curation`, `tests/profile`, `tests/concepts`. `tests/concepts/test_s3t_*.py` 133 tests: 127 passed with `-n 2` and a deep basetemp, the 6 review tests that failed there with `StorageKeyError` (Windows path 266 > 259 characters, `popen-gw1` + the long table name) passed on rerun with a short basetemp (16 passed). `tests/profile` + the rest of `tests/concepts`: 1382 passed, 2 skipped. Unit modules also pass 3x under the Hypothesis `explore` profile. Mutants: see Handoff. Rerun the review module without `-n` and with a short `--basetemp` on Windows.
- **Important changes and reasons:** see `docs/implementation-notes.md` (T-010 section) and the "Build progress" list above. Reused: `UnionFind`, `pool_mats`, `vectors_of`, `commit_shard`, S3 readers and plan helpers, the S7 client, `scoring.load_schema`; not reused: S4 `_merge_topk` and `FaissIndex` (ties by `argpartition`, and the S4 module imports `Corpus`/`DedupSettings`).
- **Problems, risks and remaining work:** a deterministic malformed answer on the probe pair stops the stage on every rerun; a budget stop repays the open block; blocks run one after another; the merge uses Python dicts; the long table name adds 18 characters to a Windows shard path; relation quality on a real backend is unmeasured; the dev-GPU smoke is `not_run`. `tasks/STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md` were not edited (PM-owned).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| What the S7 client returns per request, the probe, breaker and attempt counting in `generate` mode | `src/curation/vlm/client.py`, `errors.py`, `contracts/vlm-request.md` (repository, this worktree) | raw source | N140 | source-verified; loopback double experiment |
| Why S4's engine is not importable, ties and float32 shape effect | `src/curation/dedup/search.py`; numpy 2.4.6 and faiss-cpu 1.16.0 in the project `.venv`; Hypothesis runs | raw source, experiment | N141 | source-verified, experiment |
| llama-server schema enforcement and thinking-off, `max_tokens` 32 derivation | `src/curation/vlm/adapters/openai_compatible.py`; no live request | raw source | N142 | assumption (live smoke `not_run`) |
| Fix round 1: which errors the client trips its breaker for, and what a failed probe hands on | `src/curation/vlm/client.py` `_maybe_stop` (line 329), `run` (lines 255-290), `BACKEND_STOP_STATUSES` (line 69); `errors.py` (this worktree, read raw) | raw source | breaker only for 401/402/403, budget and a final 429; a failed probe hands the same error object with 0 attempts and saves no probe record | source-verified (N140 updated); the loopback double confirms with a 400 |
| Fix round 1: the Windows path rule and the temporary suffix | `src/curation/storage/keys.py` (`local_path`, `check_windows_length`, `WINDOWS_MAX_PATH_CHARS` 259), `posix.py` (`TEMP_SUFFIX_CHARS` 37, `open_writer`), `shards.py` (`shard_dir`), `state.py` (`state_key`) (this worktree, read raw) | raw source | a shard file key is `shards/<shard>/<stage>/<attempt 32>/<file>`; the writer reserves 37 characters; the rule applies when `os.name == "nt"` only | source-verified; the boundary test runs the real rule on both platforms |
| Fix round 1: what a Windows run measured | `tests/concepts -n 2` from the worktree, basetemp `.tmp/f1/b` | experiment | 269 passed (the review found 6 failures at 265 characters with the old 132-character verdict key) | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| neighbours per concept | `concepts.tree.neighbors` | int >= 1, clipped to C-1 by `effective_k` (data fact) | main `design_required`; dev 10 | override `validation.py` OVERRIDES row (3), `test_s3t_settings` reach test; refusal row (0), sentinel and missing tests | Configurable |
| allowed relations | `concepts.tree.relations` | distinct known names, must hold `parent` and `child` (rule `tree_relations_pair`) | main and dev present | override row (subset), `test_s3t_stage` not-allowed test; refusal rows (unknown, no child, no parent) | Configurable |
| agent review on/off | `concepts.tree.agent_review` | bool | present | override row (false) + `test_s3t_review` marks-and-reports test; refusal: non-bool, missing | Configurable |
| role used | `concepts.tree.role` | must name a role the client builds; mode `generate`, output `json_schema` (`check_role`) | present | `test_a_role_the_tree_cannot_use_is_refused`, `test_the_output_of_the_role_must_be_the_validated_schema`, role-change test (stage) | Configurable; mode/format = protocol-bound |
| engine | `concepts.tree.search.method` | enum `DEDUP_INDEX_METHODS` | main `faiss` | `test_the_engine_switch_is_a_profile_value_at_the_boundary`; refusal row ("annoy") | Configurable |
| exact/approximate switch | `concepts.tree.search.exact_below_concepts` | int >= 0 | main `design_required`; dev 2000 | override rows (50, 0) + stage engine test; refusal (-1) | Configurable |
| block rows | `concepts.tree.search.block_rows` | int >= 1 | main `design_required`; dev 256 | override row (64) + `test_s3t_neighbors` block-shape test; refusal (0) | Configurable |
| index factory, nprobe, train rows | `concepts.tree.search.index.{factory,nprobe,train_rows}` | text non-empty, int >= 1, int >= 1; missing nprobe or untrainable index refused at search | main `design_required`; dev IVF16,Flat / 4 / 2000 | override rows (IVF8,Flat; 2; 500) + stage approx test; refusal rows (empty, 0, 0) | Configurable |
| pairs per block | `concepts.tree.pair_block` | int >= 1 | main `design_required`; dev 20 | override row (7) + `test_a_provider_stop_leaves_the_block_uncommitted...` (stage, blocks cut by it); refusal (0) | Configurable |
| pairs per review batch | `concepts.tree.review_batch_pairs` | int >= 1 | main `design_required`; dev 20 | override row (5) + `test_a_batch_is_never_exported_twice_in_one_run...`; refusal (0) | Configurable |
| missing `search` block | `concepts.tree.search` | required | both profiles | refusal row ("missing block") | Configurable |
| role sampling, `max_tokens`, reasoning | `vlm.roles.relation_labeler.{max_tokens,sampling,reasoning}` | validated by the S7 role schema (T-005, T-012 tests); the tree's `check_role` adds mode and format | main `design_required`; dev 32, temp 0 / seed 0, off | existing S7 role override and refusal tests; tree role tests above | Configurable (dev `max_tokens` 32 = example value with a derivation in N142) |
| call budget | `vlm.budget_calls.<backend>` | existing | sentinel / 200 | `test_a_spent_call_budget_stops_the_stage_cleanly...` (budget override), existing S7 tests | Configurable |
| relation names and inversion `child`<->`parent` | `relations.py` `INVERSE` | contract enum (`profile.enums.RELATIONS`), schema enum | n/a | `test_child_of_a_to_b_is_parent_of_b_to_a...` | protocol-bound |
| `PROMPT_ID`, `SCHEMA_ID`, `ROLE_MODE`, `ROLE_OUTPUT_FORMAT` | `tree/settings.py` | role check refuses another mode/format | n/a | role tests | artifact-bound (prompt, schema), protocol-bound (mode, format) |
| `KEYWORD_DISPLAY_JOIN " | "` | `tree/prompt.py` | prompt contract in `prompts/README.md` | n/a | `test_requests_carry_the_concept_text_verbatim_and_no_image` | protocol-bound |
| judges `agent`/`user`, `UNSURE`, review reasons (`unlabelled`, contradiction kinds), status strings | `relations.py`, `review.py`, `graph.py` | import validation | n/a | `test_s3t_review` | protocol-bound |
| `CODE_VERSION="concept_tree.v1"` | `tree/plan.py` | part of the stage hash | n/a | stage resume-identity test | artifact-bound |
| `confidence` null | `RELATIONS_SCHEMA` | schema | n/a | `test_the_tree_labels_every_neighbour_pair_once...` asserts every confidence null | protocol-bound (documented, PM answer 1) |
| Windows 259-character path | storage layer (T-005a) | `check_windows_length` | n/a | storage tests; now also `paths.check_paths` before the first request (fix round 1) | safety-bound (existing) |
| Fix round 1: `STATUS_REJECTED "provider_rejected"` and the per-pair HTTP class (4xx outside `BACKEND_STOP_STATUSES`, with an attempt sent) | `run.py::_pair_failure`, `relations.py` | HTTP semantics; the stop statuses are the client's own constant, not retyped | n/a | `test_a_pair_the_provider_always_rejects...` (400, probe pair and not), `test_a_status_that_refuses_the_whole_backend_still_stops_the_stage` (401, 402, 403) | protocol-bound |
| Fix round 1: stage and file names (`concept_verdicts`, `pairs.parquet`, `relations.parquet`, `calls.parquet`, `verdicts.parquet`, `report.json`) | `relations.py` | none (identity of stored artifacts) | n/a | `test_the_longest_tree_key_is_short_enough_for_a_normal_windows_workspace` (at most 112) | artifact-bound |
| Fix round 1: preflight sample (attempt id = 32 hex, review batch number up to 6 digits) | `paths.py` | the storage layer's own rule (`keys.local_path`, `TEMP_SUFFIX_CHARS`) | n/a | boundary test: exactly the longest key fits, one character less is refused before any request | protocol-bound (attempt id), safety-bound (batch digits) |
| Fix round 1: verdict columns (ten, `agent`..`reviewed_at` nullable) | `concept_relation_verdict.v0.schema.json`, `review.py` `VERDICT_COLUMNS` | the importer refuses other columns | n/a | `test_a_file_the_importer_accepts_satisfies_the_published_schema...` | protocol-bound |
| Fix round 2: the gate (a 4xx is the pair's only after the role was answered) | `run.py::_pair_failure`, `_Proof`, `VlmClient.role_proven` | no value: the rule is protocol; the proof comes from the client's plan or stored probe record | n/a | `test_a_backend_that_rejects_every_request_stops_after_the_probe_and_commits_nothing`, `test_a_poison_pair_asked_first_in_a_rerun...`, `test_the_client_knows_a_role_is_proven...` | protocol-bound |
| Fix round 2: `backend_id` (provider, model, revision, sorted base URLs), `FILE_REASK "reask.json"`, `REASK_STATUSES` (provider_rejected, malformed_response), `CODE_VERSION "concept_tree.v2"` | `plan.py::backend_identity`, `relations.py`, `plan.py` | none: identity of stored artifacts; the URL is deliberately in no stage hash | n/a | `test_a_rerun_against_another_endpoint_asks_only_the_pairs_the_first_endpoint_rejected` | artifact-bound (names, version), protocol-bound (statuses) |
| Fix round 2: stale verdict file skipped, not refused | `review.py::import_verdicts`, `ImportReport.skipped` | the batch's `inputs_digest` against the current text | n/a | `test_a_stale_verdict_file_is_skipped_and_the_valid_file_of_the_same_run_is_imported`, `test_verdicts_written_for_other_concept_text_are_never_applied` | protocol-bound |
| Fix round 1: no new configuration key | none | none | none | none needed: every value is a stage-wide constant of the protocol or the storage layer; `pair_block`, `relations` unchanged | n/a |

## Handoff

- **Current status:** built and self-reviewed in the worktree, not committed (workers never commit). Checks above. Mutants (8, scratch copy, through the slot): M1 tie by higher id, M2 self not masked, M3 same-rank verdict loses, M4 `unsure` counted, M5 no `child` inversion in `RelationGraph.relation`, M6 child keeps parent, M7 class order not inverted in the contradiction finder, M8 failed probe treated as a per-pair failure: **8 killed, 0 survived**. Self-review of the acceptance criteria and the audit rows above done; no independent review yet.
- **What was already done:** all code, tests, profile keys and schemas, docs (contracts/README tables and inversion, S3 doc, prompts/README, execution.md, test-plan, implementation-notes, N140-N142 + index), audit.
- **What the next agent must do:** (PM) review the "PM decision pending user review" items in `docs/implementation-notes.md`; run the review module without `-n` and with a short `--basetemp` on Windows; reviewer pre-mortem on the probe-pair deadlock and on the merge of verdicts; if authorised, the dev-GPU smoke with `llama-server` (`not_run`) and a relation ground-truth experiment before any letter-scoring variant.
- **What must not be repeated:** the Step 0 questions (answered); the S4 engine reuse analysis (N141); re-running the whole `tests/profile` + `tests/concepts` suite (run once on these bytes, plus the review module on a short basetemp).

## Fix round 1

### Step 0 (QA round 1, Claude Opus review `.tmp/r10/review.md`: F1, F2, F4 P2; F3, F5, F6, F7 P3)

**Root cause per finding.** F1: `_classify` raises `_Stop` for every error but a malformed body, so a deterministic 4xx of one pair stops the stage and every rerun repeats it. F3: the client hands a failed probe's error to the rest of the block with `attempts_sent` 0, which `_classify` also turns into `_Stop`; the probe record is saved only on success, so the same first pair is probed on every rerun. F2: `read_verdicts` raises `ConceptsStale` when the held verdict shard is for other text or relations; `import_verdicts` drops it in memory but returns without a commit when no new file exists, so the stale shard stays. F4/F5: shard keys are `shards/<32>/<stage>/<32>/<file>`; the verdict key is 132 characters (+37 temporary suffix) and nothing checks the path before the first paid request. F6: schema and importer disagree on the columns. F7: `pyproject.toml` lists do not name `s3t_*`.

**Class sweep, final.**

*(1) Places where one request or pair outcome could stop the stage: 7.* (a) `run.py::_classify` raised `_Stop` for every error but a malformed body, **fixed**: per-pair now = `MalformedResponse` or `ProviderRejected` 4xx outside {401, 402, 403}, each with at least one attempt sent (recorded, pair to review, block commits); stage-wide = `BudgetError` family, `LedgerError`, `CredentialError`, `CapabilityMismatch`, `ProviderRejected` 401/402/403 and 3xx, `ProviderUnavailable` and `QuotaExhausted` (after the client's retries), `TransportError`, `UnexpectedFailure`, `VlmConfigError`, `ImageError*`, and any error with no attempt sent that is not a probe hand-on. (b) the probe hand-on in `_label_block` (failed probe error copied to the rest of the block with 0 attempts), **fixed** by `_ask` (new call per pass, probe pair keeps its failure). (c) `_run_source` `except _Stop`: unchanged, only stage-wide kinds reach it now. (d) `run_concept_tree` skipping later sources after `report.stopped`: unchanged, correct for stage-wide stops (one backend, one budget), no longer reachable by a per-pair outcome. (e) `_contradictions_and_review` via `read_verdicts` (stale raised): **fixed** (reads as none, note with the count). (f) `export_review` (stale batch of the same run blocked a re-export): **fixed**. (g) `_ensure_pairs`/`concept_vectors` `ConceptsStale`: input errors, not request outcomes, no change. Counts: 7 places, 4 fixed, 3 correct as they are; per-pair outcome kinds 2 (+ the 4 statuses the client already records: refused, schema_invalid, not allowed, ok), stage-wide kinds 12.

*(2) Derived tables that depend on concept text or the tree block: 5.* `concept_pairs` and `report.json` (resume_check: digest holds the text attempt and `inputs_digest`, hash holds `neighbors` and the engine): repaired on rerun. `concept_relations` + `concept_relation_calls` per block (digest holds the pairs attempt and `inputs_digest`, hash holds role, prompt, schema, relations): repaired on rerun. `concept_verdicts` (digest `inputs_digest`, hash `relations`): **was not repaired**; now read as none and replaced by the next `import_verdicts`, also with no new file. Review batches (bound by `inputs_digest` in the file): **a batch of the same run for older text blocked the export**; now ignored. Counts: 5 tables, 3 repaired already, 2 fixed.

*(3) Longest shard key per new table, `len(root) + 1 + len(key) + 37` must be at most 259 on Windows:* `concept_relations/relations.parquet` 108 (the longest, root at most 113); `concept_relations/calls.parquet` 104; `concept_verdicts/verdicts.parquet` 106 (was 132); `concept_pairs/pairs.parquet` 100, `report.json` 98; state files `registry/state/<stage>/<shard>.json` 70; review `review/<run_id>/concept-tree/<32>/batch-<n>.parquet` 82 for run id `run-tree` (74 + the run id). All checked by `paths.check_paths` before the first request: 5 key families (pairs shard, relations shard, verdicts shard, state files, review batch).

**Result (fix round 1, 2026-11-12).**

| Finding | Fixed | Proof |
|---|---|---|
| F1 (P2) a 4xx rejection of one pair stopped the stage | yes: `run.py::_pair_failure` (4xx outside 401/402/403 with an attempt sent) records `provider_rejected`, pair to review, block commits | `test_a_pair_the_provider_always_rejects_is_that_pairs_failure_and_the_block_commits[True/False]` (400 on the probe pair and on a later pair: stage not stopped, later sources would run, rerun sends 0 requests); `test_a_status_that_refuses_the_whole_backend_still_stops_the_stage[401/402/403]`; `test_a_refused_key_on_the_last_request_of_a_block_does_not_commit_the_block[401/403]` |
| F2 (P2) stale verdicts stranded the stage | yes: `read_verdicts_checked` reads stale as none (count in the report note); `import_verdicts` commits the replacement also with no new file; a same-run batch of older text no longer blocks the export (found by the sweep) | `test_an_edit_of_the_concept_text_after_an_import_does_not_strand_the_stage`, `test_a_batch_of_older_text_in_the_same_run_does_not_block_the_export_for_the_new_text`, `test_verdicts_written_for_other_concept_text_are_never_applied` |
| F4 (P2) `-n 2` failed 6 review tests on Windows | yes: shorter stage and file names (longest key 132 to 108) | `tests/concepts -n 2 --basetemp .tmp/f1/b` from the worktree: 271 passed; `test_the_longest_tree_key_is_short_enough_for_a_normal_windows_workspace` |
| F5 (P3) path failure after the block was paid | yes: `paths.check_paths` before the first request (`keys.local_path` with `TEMP_SUFFIX_CHARS` reserved), limit documented | `test_a_storage_root_too_long_for_the_tree_keys_is_refused_before_any_request` (boundary: exactly the longest key fits, one character less is refused, 0 requests) |
| F3 (P3) malformed probe answer stopped the stage on every rerun | yes: `_ask` keeps the failure on the probe pair and asks the rest in a new call; `capability_probe: false` documented, not relied on | `test_a_malformed_probe_answer_is_that_pairs_failure_and_the_rest_of_the_block_is_sent` (each pair sent once, rerun sends 0) |
| F6 (P3) verdict schema vs importer | yes: schema lists the ten columns the judge writes (nulls allowed where the type says so) | `test_a_file_the_importer_accepts_satisfies_the_published_schema_and_a_row_it_refuses_does_not` |
| F7 (P3) `s3t_*` not in mypy `files` and isort lists | yes: `pyproject.toml` | `mypy` (configured list) 249 files clean |

**Checks run, each once after the last edit:** ruff check and format check on `src/curation`, `tests/concepts`, `tests/profile`: clean; `mypy` (configured list): clean, 249 files; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0; `tests/concepts -n 2`: 271 passed (949 s, a loaded machine); `tests/profile -n 2`: 1256 passed, 2 skipped (1535 s; it ran before the last edit, which touched no profile file). Mutants (6, scratch copies of `src` through the slot, `-o pythonpath=`): M1 a refused key is a per-pair failure, M2 a failed probe pair stops the stage, M3 a stale shard with no new file is not replaced, M4 an older-text batch still counts as exported, M5 the preflight drops the temporary suffix, M6 the preflight is not called: **6 killed**. M1 first survived: the client's breaker made it equivalent for the tests of that round, so the test `..._last_request_of_a_block_...` was added and kills it. Reports: `.tmp/f1/{concepts,profile}.log`, `.tmp/f1/mutants-report.txt`.

**not_run:** Windows CI, a Linux run, the Hypothesis `explore` profile, a real backend (llama-server, cloud) and the dev-GPU smoke; "later sources run" is checked by `report.stopped` being false (the fixtures hold one source), not by a two-source run.

**Open for the PM:** (a) a backend that rejects every request now commits blocks of `provider_rejected` rows that an endpoint change does not repay (no structural guard, because the PM listed 400, 404, 413, 422 as per-pair); (b) a verdict file of a run id that was exported for older text still refuses the import ("export a new batch") so after a text edit use a new run id; (c) storage root at most 113 characters on Windows.

**Files I will touch.** `src/curation/concepts/tree/{relations,run,reader,review,plan,settings?}.py` + new `paths.py`, `contracts/schemas/concept_relation_verdict.v0.schema.json`, `tests/concepts/test_s3t_{stage,review}.py` (+ helpers), `pyproject.toml`, docs that name the renamed stages and files (`contracts/README.md`, `docs/stages/S3-concept-scores.md`, `docs/implementation-notes.md`), this task file.

### Handoff (fix round 1)

- **Current status:** all seven findings fixed in the worktree, nothing committed; checks above; no independent re-review yet (Gemini next).
- **What was already done:** code (`run.py`, `reader.py`, `review.py`, `relations.py`, `plan.py`, new `paths.py`), schema, tests, `pyproject.toml`, docs (contracts, S3 doc, implementation notes, test plan, N140), the sweep lists and audit rows above.
- **What the next agent must do:** review the delta; run the module `tests/concepts/test_s3t_stage.py` and `test_s3t_review.py` once with `--basetemp` short; decide the open items (a)-(c) above and open the storage long-path follow-up.
- **What must not be repeated:** the round-1 reproductions (F1-F3); a deep `--basetemp` on Windows.

## Fix round 2 (QA retest of fd6a51d: P2 open point 1, P3 open point 2; counted round 2 of 3)

**Root cause.** (1) Round 1 turned "a 4xx belongs to the pair" into a rule that holds before the backend has answered once: `_pair_failure` cannot tell a poison pair from a wrong route, so a backend that answers 4xx to everything is recorded pair by pair, committed and sent to review; the base URL is in no hash (endpoints decide whether a result comes, not what it is), so a rerun after the fix finds every block done. (2) The verdict import checks each file's batch against the current text and refuses the whole import at the first stale file, so one old `verdicts-1.parquet` blocks `verdicts-2.parquet`.

**Class sweep: paths where a fault of the whole backend can be recorded as one item's outcome and committed (5).** (a) `_pair_failure` 4xx: **fixed** by the gate (a 4xx is the pair's only after the role has had an answer: `VlmClient.role_proven` or a success seen in this life; before that the stage stops, nothing is committed). (b) `_pair_failure` `MalformedResponse`: a backend that answers 200 with a wrong body for everything is recorded pair by pair; verdict: kept per the round-1 F3 decision (a deterministic malformed probe pair must not deadlock), recovery added (rerun re-asks them when the backend identity changed), cost (one call per pair, sequential) reported to the PM. (c) result status `refused` / `schema_invalid`: a model that never produces the schema fills blocks; verdict: by design, a property of the model and prompt, both in the stage hash (config change repays); not a transport fault. (d) `relation_not_allowed`: same, `relations` is in the stage hash. (e) every stop kind (`_Stop`): stage-wide, never committed. Count: 5 paths, 1 fixed, 1 recovered, 3 correct by design.

**Plan.** `VlmClient.role_proven(role)` (read-only accessor: probe succeeded in this life, or a stored probe record of the same shape, provider and model exists; the record key holds no base URL, so a record written against another URL of the same model counts: documented); `run.py` gate; calls table gets `backend_id` (hash of provider, model, revision, sorted base URLs; in no stage hash) and `CODE_VERSION` v2; a block with `provider_rejected` or `malformed_response` rows carries a small `reask.json` marker; a rerun with another `backend_id` asks only those pairs and recommits the block with the answers merged; `import_verdicts` skips a file whose batch is for older text (counted, noted) and imports the rest. Tests: 404 everywhere (1 request, nothing committed, rerun after the fix labels everything), stored-record backend with a rejected pair (per-pair), endpoint change (only rejected pairs asked, answered pairs untouched), same-run stale verdict file skipped, valid file imported. Cleanup asked: `.tmp/b`, `.tmp/r10/bt3` after a link check.

**Result (fix round 2).**

| Point | Fixed | Proof |
|---|---|---|
| P2 backend-wide 4xx committed as per-pair failures | yes: gate in `_pair_failure` (a 4xx is the pair's only once the role was answered: any result in this run or `VlmClient.role_proven`), calls carry `backend_id`, a rerun against another backend identity asks only the `provider_rejected` and `malformed_response` pairs (marker `reask.json`) and keeps every answer | `test_a_backend_that_rejects_every_request_stops_after_the_probe_and_commits_nothing` (404 everywhere: 1 call paid, no block state, rerun after the fix labels every pair); `test_a_poison_pair_asked_first_in_a_rerun_is_its_own_failure_because_the_backend_answered_before` (stored probe record, `pair_block=1`); `test_the_client_knows_a_role_is_proven_after_an_answer_and_from_a_stored_probe_record`; `test_a_rerun_against_another_endpoint_asks_only_the_pairs_the_first_endpoint_rejected` (only the rejected pairs asked, two backend ids in the table, nothing left on a third run); the round-1 test of a rejected pair after the probe still passes |
| P3 stale `verdicts-1` blocked `verdicts-2` | yes: the import skips a file whose batch is for older text (`ImportReport.skipped`, note names the current batches) and imports the rest | `test_a_stale_verdict_file_is_skipped_and_the_valid_file_of_the_same_run_is_imported`, `test_verdicts_written_for_other_concept_text_are_never_applied` (updated) |
| Cleanup | `.tmp/r10/bt3` removed (one junction `.secrets` inside it unlinked with `rmdir` first, its target untouched, main `.secrets` checked present); `.tmp/b` (the reviewer's scratch, no links) removed, my reports moved to `.tmp/f2/` | `.tmp/r10/review.md` kept |

**Checks run, each once after the last edit:** ruff check and format check, mypy (configured list, 249 files): clean; `tests/concepts/test_s3t_stage.py` + `test_s3t_review.py` `-n 2 --basetemp .tmp/b/c`: 51 passed; `tests/vlm -n 2` (the client got a new method): 419 passed, 1 skipped. Mutants (4, scratch copies of `src`): G1 a 4xx before any answer is the pair's, G2 the stored probe record is not asked, G3 a block rejected by another backend is not asked again, G4 an older-batch verdict file is imported as current: **4 killed**. Reports in `.tmp/f2/`. The other five s3t modules (tags, graph, settings, neighbors, pairs): 98 passed. `tests/profile` and the older S3 modules (`test_s3_*`, discover, kernels) were not rerun: no profile or S3 file changed.

**not_run:** Windows CI, Linux, Hypothesis `explore`, a real backend and the dev-GPU smoke; a two-source run.

**Open for the PM:** (a) a backend that answers 200 with a wrong body for everything is still recorded pair by pair (sequential, one call per pair) and recovered by the identity rule; stopping it needs a rule the PM has not given; (b) the stored probe record has no base URL in its key, so a record from another URL of the same model counts as proof; (c) `schema_invalid` everywhere (a model that never emits the schema) fills blocks by design.

### Handoff (fix round 2)

- **Current status:** both points fixed in the worktree, nothing committed; checks above.
- **What was already done:** `role_proven` in the S7 client, gate, `backend_id`, re-ask rule and marker, stale-file skip, tests, docs (contracts, S3 doc, implementation notes, N140, test plan), audit rows, class sweep (5 paths: 1 fixed, 1 recovered, 3 by design).
- **What the next agent must do:** review the delta; run the full `tests/concepts` and `tests/profile` once on the final bytes (not rerun in this round); decide open points (a) to (c).
- **What must not be repeated:** the 404-everywhere and stale-verdict reproductions; deep basetemps on Windows.

## Fix round 3 (QA retest 2 of 0a40246: three P2 with one root cause, one P3; counted round 3 of 3)

**Root cause.** The stage decided from one call, or from a probe record stored by an earlier run, whether a failure belongs to the pair or to the backend. Round 2 proved the role from a result in the call or `role_proven`; so (1) the probe is always pair 0 and a fresh backend that always rejects pair 0 is never proven (stall), (2) a malformed 200 body was committed per pair with no answer behind it, (3) a record stored for URL A proved URL B (the key holds no base URL). Common fault: a failure that looks like the pair's own was committed before this run had any answer from this backend.

**Fix.** `run.py::_ask`: until a request of this run has been answered, the pairs of a block are asked one alone, in order; a pair-looking failure (4xx other than 401/402/403, malformed body, attempts above 0) is held and the next pair is asked; the first answer (a result of any status) sets `proof.answered`, the held failures are then committed as their pairs' own and the rest runs concurrently; a stop-kind error stops at once; a block that ends with no answer raises `_Stop` and commits nothing (note "no request of this run has been answered yet"). `_pair_failure` and `_classify` lost the `answered` argument; `VlmClient.role_proven` and its two tests were removed (the stored record is never proof). P3: a block whose resume verdict is `stage_hash_mismatch` or `input_digest_mismatch` adds one report note with the count, the reason and `CODE_VERSION`.
**Deviation from the reviewer's minimal fix (PM to confirm):** the reviewer stops at the second failure with no answer (2 calls). On the shipped fixture the restored `probe_pair=True` test failed under that rule: pairs 0 and 1 carry the same concept text (two folders), both rejected, stage stopped. So the stage holds until the block is exhausted: a wrong route costs at most one block (`pair_block`, sequential), a poison text on fewer than `pair_block` leading pairs cannot stall. Evidence: the failing run before the change (`stopped = ProviderRejected: ... 400 ... (no request of this run has been answered yet ...)`).

**Class sweep (`src/curation/concepts/`, S3 parts of `src/curation/vlm/`): places that commit a non-answer outcome or read the stored probe record.**

| Place | Verdict |
|---|---|
| `run.py::_ask` first-answer gate (both `client.run` calls) | fixed: the gate, as above |
| `run.py::_pair_failure` (`provider_rejected`, `malformed_response`) | correct now: only reachable after `_ask` proved the role; 401/402/403, 3xx, budget, outage, transport stay stops |
| `run.py::_classify` statuses `refused`, `schema_invalid`, `relation_not_allowed` | correct by design: the backend answered (a result), so they are answers and also the proof |
| `run.py::_reask_block` (asks stale rejected/malformed pairs of a committed block) | correct: goes through `_label_block` -> `_ask` with the same proof, so a wrong endpoint stops it after a block and commits nothing |
| `review.py` verdict import and the S3 text/scores stages | no backend call; no non-answer outcome |
| stored probe record readers (`vlm/client.py` probe reuse via `ledger.load_probe`) | the only reader is the client itself (its own probe reuse, unchanged); the tree no longer reads it (`role_proven` removed) |
| `capability_probe: false` backend | correct: no probe, the first pair is still asked alone, so the proof rule is the same |

**Result.**

| Point | Fixed | Proof |
|---|---|---|
| P2 1 first pair always rejected stalls | yes | `test_a_pair_the_provider_always_rejects_is_that_pairs_failure_and_the_block_commits[True/False]` (restored); `test_a_failure_with_no_pair_left_to_answer_does_not_commit` for the limit |
| P2 2 wrong 200 body for everything | yes | `test_a_backend_that_answers_every_request_with_a_malformed_body_stops_and_is_asked_again_when_fixed` (5 calls, nothing committed, fixed rerun asks every pair and labels all) |
| P2 3 stored record from URL A proves URL B | yes | `test_a_stored_probe_record_does_not_prove_another_endpoint_and_the_labels_are_asked_when_it_is_fixed` (same ledger via `replace(rig, double=...)`) |
| 404 everywhere | adjusted | `test_a_backend_that_rejects_every_request_stops_after_one_block_and_commits_nothing` (5 calls, was 1) |
| P3 silent recompute | yes | assertion added in `test_a_changed_role_value_redoes_every_label_but_not_the_pairs` |

**Checks, each once after the last edit:** `ruff check`, `ruff format --check`, `mypy` (configured list, 249 files): clean. `tests/concepts -n 2 --basetemp .tmp/b/c`: 277 passed (4m14s). `tests/vlm/test_vlm_client.py -n 2`: 114 passed. Config sweeps, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites: not run, no config key, hash scope or pinned digest changed (`CODE_VERSION` stays `concept_tree.v2`; committed v2 blocks stay valid).
**Mutants (5, in place on `run.py` with a byte-for-byte restore, selected tests of `test_s3t_stage.py`), all killed:** M1 `_Proof.answered` starts true (gate dropped); M2 block that ends with no answer commits; M3 two-failure limit (the reviewer's rule); M4 recompute note dropped; M5 malformed body is a stop. The first attempt ran copies on `PYTHONPATH`, all five survived because the editable install wins; discarded, not counted.

**Configuration audit delta:** no new user value, no config key, no hash scope. Literals in the changed path: `NO_ANSWER_NOTE` (message text, `test-only`-checked wording, no behaviour), `RECOMPUTE_REASONS` (`protocol-bound`: the storage layer's reason codes), the count of pairs asked alone before the proof (derived: until the first answer or the end of the block; no constant). Hold bound = `pair_block` (`configurable`, existing).

**not_run:** `tests/profile` and older S3 modules (no file they cover changed), Windows CI, Linux, Hypothesis `explore`, a real backend, the dev-GPU smoke, a two-source run.

**Open for the PM:** (a) `pair_block: 1` with a poison first block stalls (no later pair in the block to prove the backend); (b) a backend that answered once and then flaps is recorded per pair with no rate guard, re-asked only when `backend_id` changes; (c) the deviation above (hold to the end of the block instead of 2 calls).

### Handoff (fix round 3)

- **Current status:** the three P2 and the P3 fixed in the worktree, nothing committed; all checks above green.
- **What was already done:** gate in `_ask`, `role_proven` removed, recompute note, tests (restored and three new), five docs (S3 stage doc, N140, implementation notes, test plan, this file), class sweep, 5 mutants.
- **What the next agent must do:** review the delta; decide open points (a) to (c); run `tests/profile` once on the final bytes if the PM wants it.
- **What must not be repeated:** the reviewer's two-failure limit (it stalls on a poison text shared by two leading pairs); mutating a `PYTHONPATH` copy (the editable install wins).

## Fix round 4 (QA retest 3 of c2b404f: one P2; decision 155; counted round 4 of 5)

**Root cause (P2).** Round 3 chose the pairs asked alone before the proof from the front of the block being labelled. Pairs are sorted by `a`, so the first block starts with concept 0 and its pairs: concept 0 has at least `neighbors` pairs, plus every concept that lists it as a neighbour. When that count reaches `pair_block` the whole first block shows one concept text, one text rejected by the provider means "no answer in the block", and the stage stops on every rerun (probe D: neighbors 7, pair_block 5: 5 calls, 0 blocks, three reruns; with `pair_block: 1` any poison first pair does the same). The held failures were also treated as independent evidence while they share a concept, and the stop note blamed only the endpoint.

**Class sweep.** (1) `_ask` pair choice before the proof: fixed (see Plan). (2) `_label_block` assembly of outcomes: changed to reuse the outcomes of pairs asked alone for the proof (an answered pair of a later block is not paid twice). (3) `_reask_block` stale-set choice and its proof: a re-ask of `provider_rejected` rows recorded by the same backend identity needs no new proof (the row exists only because that identity answered in the run that committed it); a re-ask against another identity still needs an answer of this run. (4) `_asked_another_backend` / marker: extended to say whether a block still holds a `provider_rejected` row with re-asks left (`min_reasks`). (5) the commit of `provider_rejected`: only after the gate (unchanged), now with a per-pair `reasks` count. (6) `review.py` export of unlabelled pairs: reads statuses only; unchanged and correct.

**Plan.** (a) Until the first answer, `_prove` asks one pair at a time, each the first pair of the source's pending pairs (any block) that shares no concept with a held failure; it stops after `max(pair_block, 2)` held failures or when no such pair is left, naming the held concept texts in the stop note as a possible cause besides the endpoint. The 2 is the least evidence that separates one poison text from a wrong route (`safety-bound`); `pair_block` is the profile value that sets the cost bound otherwise. An answered pair of another block is kept for its block. (b) New required key `concepts.tree.rejected_reasks` (integer >= 0; 0 keeps the round-3 behaviour): a `provider_rejected` pair is asked again on a rerun while its `reasks` (new column of `concept_relation_calls`) is below the key; each is a counted call; the count is in the committed row, so a resume never pays twice. Not in any stage hash (a policy of the rerun, like a budget). `CODE_VERSION` -> `concept_tree.v3` (new column).

### Configuration impact (fix round 4)

| Setting | Source | Note |
|---|---|---|
| `concepts.tree.rejected_reasks` (new) | profile spec `src/curation/profile/model.py` (`concepts.tree`), `contracts/schemas/profile.v0.schema.json`, both example profiles | integer >= 0, required, no default in source; main example `design_required`, dev example a value; not a hash input |
| `concepts.tree.pair_block` | existing | now also the bound of held failures before the proof (`max(pair_block, 2)`) |
| call budget | existing `vlm` budget | re-asks go through the client, so they are counted |

**What changed (fix round 4).** `run.py`: `_prove` replaces `_ask` (pairs asked alone, each the first pending pair of the source that shares no concept with a held failure; cap `max(pair_block, MIN_DISJOINT_FAILURES)`; stop note names the held concept texts); `_Proof` gained `pending` and `known`; `_label_block` reuses the outcomes of pairs asked for the proof and takes `trusted`; `_reask_plan`, `_Reask`, `_reask_due`, `_reask_marker` (`min_reasks`), `_reask_block` for decision 155. `relations.py`: `reasks` column. `plan.py`: `CODE_VERSION` v3. `settings.py`, `profile/model.py`, `profile.v0.schema.json` (regenerated with `python -m curation.profile.export --dir contracts/schemas --write`), both example profiles: `concepts.tree.rejected_reasks`.

**Result (fix round 4).**

| Point | Fixed | Proof |
|---|---|---|
| P2 hub text leads the first block | yes | `test_a_concept_text_the_provider_rejects_does_not_stall_the_stage_when_it_leads_the_first_block` (neighbors 7, pair_block 5: committed, failures are exactly the pairs showing that text, rerun sends 0) |
| P2 open point (a), `pair_block: 1` poison first pair | yes | `test_a_poison_first_pair_with_blocks_of_one_pair_does_not_stall_the_stage` |
| wrong route still bounded | yes | the 404-everywhere and malformed-everywhere tests (2 to 5 calls, at most `pair_block`, nothing committed); `test_a_wrong_route_with_blocks_of_one_pair_costs_two_calls_and_the_stop_names_the_concept_texts` (2 calls, texts named) |
| Decision 155 re-asks | yes | `test_a_rejected_pair_is_asked_again_up_to_the_profile_limit_and_the_count_is_stored` (counts 1, 2, then nothing at the limit, a raised limit asks once more), `test_a_rejected_pair_the_backend_accepts_on_a_rerun_is_labelled_with_the_count_kept`, `test_the_rerun_of_a_rejected_pair_is_a_counted_call` (spent budget refuses it) |
| New key | yes | `test_s3t_settings` override rows (4, 0), sentinel row, refusal rows (-1, true, "1"), missing-key row; `tests/profile/test_validation.py` rows (3, 0 valid; -1 refused); both example profiles load |

**Class sweep (round 4).**

| Place | Verdict |
|---|---|
| `_prove`: which pair is asked next before the proof | fixed: first pending pair of the source, in any block, sharing no concept with a held failure; cap `max(pair_block, 2)` |
| `_label_block`: outcomes of pairs asked for the proof | fixed: kept in `proof.known` and used by the pair's own block, a paid call is never repaid; stale entries cannot be committed because a run that ends without proof stops |
| `_reask_block` / `_reask_plan` stale set | extended: another identity's `provider_rejected`/`malformed_response` (fresh count, needs a proof of this run), or this identity's `provider_rejected` with `reasks` below the key (count + 1, no new proof: the row exists only because this identity answered in the run that committed it) |
| `_reask_due` / marker | extended: `min_reasks` lets a rerun find blocks with re-asks left without reading any calls table; N = 0 never selects a block for this reason |
| commit of `provider_rejected` (`_classify`) | unchanged and reachable only after `_prove` (untrusted) or for a pair of this identity (trusted); the row now carries `reasks` |
| `review.py` unlabelled export | reads status only; unchanged, a rejected pair at its limit stays in review as before |
| `malformed_response` | re-asked only on another identity (decision 155 names `provider_rejected` only): open point for the PM |

**Checks, each once after the last edit:** `ruff check`, `ruff format --check`, `mypy` (configured list, 249 files): clean. `tests/concepts -n 2 --basetemp .tmp/b/c2`: 289 passed (3m09s). `tests/vlm/test_vlm_client.py -n 2`: 114 passed. Config suites: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and digest-pin suites do not exist in this branch's `tests/` (they are not in this worktree); `tests/profile` (loads both example profiles, validation rows for the new key) is the suite that covers the key here.

**Configuration audit (new row).**

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| re-asks of a `provider_rejected` pair | `concepts.tree.rejected_reasks` | int >= 0 (bool and string refused), required, sentinel refused naming the key | main `design_required`; dev 1 (PM decision pending user review) | override rows (4, 0) + the three stage tests above; refusal rows (-1, true, "1"), sentinel, missing key; `tests/profile` rows | Configurable |

Retained literals in the changed path: `MIN_DISJOINT_FAILURES = 2` (`safety-bound`: the least evidence that separates one rejected text from a wrong route; the cap otherwise is the profile value `pair_block`), `CODE_VERSION` v3 (`artifact-bound`), the `reask.json` field names (`protocol-bound`). The key is in no stage hash (a policy of the rerun, like a budget), so changing it recomputes nothing.

**More checks:** `tests/profile -n 2`: 1262 passed, 2 skipped (examples load, validation rows for the new key).
**Mutants (6, in place on `run.py`, restored byte for byte, sha256 checked):** N1 the skip rule dropped, N2 no cap on held failures, N4 the re-ask row keeps count 0, N5 the marker ignores re-asks left, N6 the stop note does not name the texts: all **killed**. N3 (`spent < limit` dropped in `_reask_plan`) **survived**: equivalent in every reachable state, because `min_reasks` in the marker already keeps a block at its limit from being selected and all rejected rows of a block are re-asked together, so counts never mix; the check stays as a defence. Report: `.tmp/f4/mutants-report.txt`.

**not_run:** Windows CI, Linux, Hypothesis `explore`, a real backend, the dev-GPU smoke, a two-source run, the config sweep and digest-pin suites named in the brief (absent from this branch).

**Open for the PM:** (a) `malformed_response` pairs are re-asked only on another backend identity, not by the new key (decision 155 names `provider_rejected`); (b) the dev example value 1 is a pre-release choice pending your review; (c) a `max(pair_block, 2)` cap means a wrong route costs up to `pair_block` sequential calls on large blocks (the dev example has `pair_block: 20`).

### Handoff (fix round 4)

- **Current status:** the P2 and decision 155 are implemented in the worktree, uncommitted; checks above.
- **What was already done:** `_prove`, `known`/`pending`, re-ask plan, marker, `reasks` column, `rejected_reasks` key (settings, spec, schema, both examples), tests, S3 doc, N140, implementation notes, contracts, test plan, class sweep, audit row.
- **What the next agent must do:** review the delta; decide open points (a) to (c); commit.
- **What must not be repeated:** choosing the proof pairs from the front of a block; a fixed count of held failures with no skip rule; mutating a `PYTHONPATH` copy.

## Fix round 5 (QA retest 4 of 07deeb6: one P2, one P3 recorded; counted round 5 of 5, the last)

**Root cause (P2).** `_prove` *removed* from the candidates every pair that shares a concept with a held failure. The first failed pair (a, b) puts two concepts on the skip list; in a small source every other pair touches a or b (3 concepts: (0,1) fails, then (0,2) and (1,2) are both skipped), so the loop has no candidate, the "no pair left" exit stops the source after one call with nothing committed, and a stopped source halts the stage (`run_concept_tree`: "not started: an earlier source stopped the stage"). The deeper fault: the rule used the held failures as a hard filter instead of a preference, so it turned "which pair is most informative" into "which pairs may be asked at all", and a cap of 2 failures left no room to reach the one pair without the bad text.

**Smaller complete fix (deviation from the reviewer's "fall back to the remaining pairs in order", PM to confirm).** No pair is ever removed. Each next pair is the pending pair whose concepts have failed least (key: the highest failure count of its two concepts, then the sum, then its position in the pending list), so a pair that avoids every failed concept is asked first, then one that touches a single failed concept, and a pair of a twice-failed concept last. With one rejected text c this reaches a pair without c after at most two failures, so the floor of the failure cap goes from 2 to 3 (`MIN_FAILURES_BEFORE_STOP`, `safety-bound`, derived: three failures that the ordering could not route around are not one rejected text); the cap stays `max(pair_block, 3)`. The reviewer's fallback gives the same answer on the 3-concept probe but, with `pair_block: 1` (cap 2), still stops when (0,2) is tried before (1,2); the ordering plus the floor of 3 does not (the third call is (1,2) whichever pair failed first).

**Class sweep: every exit of the pre-proof selection (`_prove` and its callers).**

| Exit | Verdict |
|---|---|
| first answer | proof set, held failures are the pairs' own, the rest of the block runs concurrently; unchanged |
| a stop-kind error (budget, key 401/402/403, 3xx, outage, transport, bug) | stops at once; unchanged |
| cap reached: `max(pair_block, 3)` held failures | stops, nothing committed, note names the held concept texts; the floor was 2 and is 3 (the 3-concept source needs the third call) |
| pending pairs exhausted, all failed (a source with fewer pairs than the cap) | each pair is asked once, in the ordering above, then the source stops with nothing committed: a 3-pair source costs at most 3 calls, a 1-pair source 1 call; the pairs cannot be told from a wrong route. This exit used to fire after the first failure of any small source; now it fires only when every pair failed |
| pending empty with no failure | unreachable (`pending` holds every pair this run asks); stops with an internal error and commits nothing |
| `trusted` re-ask of this identity's rejections | asks the block's pairs in order until the first answer, commits what fails; no ordering, no cap (the identity answered when the rows were committed); unchanged |
| single-source run vs multi-source run | a stop ends the stage for later sources (unchanged, intended: the backend is unproven); the proof is per source, so a tiny source whose every pair is rejected stops the stage while earlier sources are all done (recorded, open point) |
| `pair_block` 1 vs larger | cap = `max(pair_block, 3)`: 3 for `pair_block` 1 and 2, `pair_block` above that; a wrong route costs at most the cap |

**P3 (recorded, no code).** The same-identity re-ask path (`_reask_block` with `trusted`) can spend `rejected_reasks` against a backend that answers nothing at the same URL: the rejection rows were committed when this identity answered, so no new proof is asked. Bounded by the key; the pair stays `provider_rejected` and goes to review (R-001 holds). A rule would trade against a run made only of truly poison pairs; the PM will ask the user.

**What changed (fix round 5).** `run.py` only: `_next_proof_pair` (new; the candidate not asked yet whose concepts failed least: highest count, then sum, then position; nothing is removed), `_prove` loops on it and counts failures per concept (`failed`), `MIN_DISJOINT_FAILURES = 2` became `MIN_FAILURES_BEFORE_STOP = 3`, the stop note names `sorted(failed)` texts. No profile key, no hash input, no schema, no docstring-only profile text changed; `CODE_VERSION` stays v3.

**Result (fix round 5).**

| Point | Fixed | Proof |
|---|---|---|
| P2 3-concept source, one rejected text | yes | `test_one_rejected_concept_text_does_not_stall_a_source_of_three_concepts` (each of the 3 concepts poisoned in turn, `pair_block` 1 and 5): no stop, the poisoned concept's pairs `provider_rejected`, the rest `ok`, at most 3 calls, rerun sends 0 |
| every pair fails (3 concepts) | stops within the cap | `test_a_source_of_three_concepts_where_every_pair_fails_stops_within_the_cap_and_commits_nothing` (3 calls, nothing committed, every concept text named, the fixed rerun labels all 3) |
| hub text, wrong route, poison first pair | unchanged | the round-4 tests, with the call counts now `max(pair_block, 3)`: wrong route 5 calls at `pair_block` 5, 3 at `pair_block` 1 and 2 |
| P3 trusted re-ask spends the allowance | recorded | task file (above), implementation notes, S3 doc; no code, as asked |

**Checks, each once after the last edit:** `ruff check`, `ruff format --check`, `mypy` (configured list, 249 files): clean. `tests/concepts -n 2 --basetemp .tmp/b/c5`: 297 passed (3m26s). `tests/vlm/test_vlm_client.py -n 2`: 114 passed. `tests/profile` and the config sweeps, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins: not run, no profile key, profile text, schema or stage-hash input changed this round (the last full `tests/profile` run, 1262 passed, was on the round-4 bytes; `run.py` is the only source file that changed since).
**Mutants (5, in place on `run.py`, restored byte for byte, sha256 checked before and after), all killed:** P1 the round-4 skip rule back (a pair that touches a failed concept is never asked), P2 the floor of the cap back to 2, P3 no ordering by failures, P4 no cap on held failures, P5 the stop note names no texts. Report: `.tmp/f5/mutants-report.txt`.

**Configuration audit delta:** no new user value, no config key, no hash scope. Retained literal changed: `MIN_FAILURES_BEFORE_STOP = 3` (`safety-bound`, derived above; replaces the 2); the cost bound stays the profile value `pair_block`.

**not_run:** Windows CI, Linux, Hypothesis `explore`, a real backend, the dev-GPU smoke, a two-source run, `tests/profile` on the final bytes (nothing it covers changed this round).

**Open for the PM:** (a) the two known limits above (proof per source; the trusted re-ask path against a backend that answers nothing at the same URL); (b) two distinct rejected concept texts that both fail among the first pairs need `pair_block` above 3; (c) the deviation from the reviewer's fallback (ordering plus floor of 3).

### Handoff (fix round 5)

- **Current status:** the P2 is fixed and the P3 recorded, in the worktree, uncommitted; checks above green. This was the last counted round.
- **What was already done:** `_next_proof_pair` and the floor of 3, the 3-concept tests (poisoned concept x `pair_block`, all-fail), updated call counts, S3 doc, N140, implementation notes, test plan, RCA, class sweep (7 exits), audit delta, 5 mutants.
- **What the next agent must do:** review the delta; commit; the PM puts the recorded limits to the user.
- **What must not be repeated:** removing pairs from the candidates; a cap of 2 failures; mutating a `PYTHONPATH` copy.

## Fix round 6 (QA retest 5 of f250b37: one P2, my open point (a); PM decision pending user review, beyond the five rounds of decision 154)

**Root cause.** `_run_source` created its own `_Proof()`, so the fact "this backend answered in this run" lived only as long as one source. Every source of a run uses the same client, role and backend (`inputs` is one object), so an answer an earlier source got is an answer of the backend for the later ones, and discarding it made a later source whose pairs are all rejected (a 2-concept source has one pair) stop after one call and halt every following source (`run_concept_tree`: "not started: an earlier source stopped the stage"), on every rerun.

**Class sweep: state kept per source versus per run, with the right scope.**

| State | Scope now | Why |
|---|---|---|
| `_Proof.answered` | per run (one `_Proof` made in `run_concept_tree`) | a fact about the backend and the role, the same for every source of the run; also true when it came from a trusted re-ask answer |
| `_Proof.pending` | per source (reset in `_run_source`) | holds concept ordinals of one source; with a shared proof a leftover list could name another source's concepts. A leftover cannot change a result today (a source that ended with pairs pending has answered, so `_prove` is not called), so the reset is a defence, not a mutant-killable behaviour |
| `_Proof.known` | per source (reset in `_run_source`) | keyed by (a, b) ordinals, which repeat across sources; every entry is popped by its block, the reset guards a source that stopped |
| held failures and per-concept failure counts (`_prove`: `held`, `failed`) | per proof attempt, local | they describe pairs of one source and one attempt; an attempt ends in an answer or a stop |
| re-ask counts (`reasks`) | per pair row, in the committed calls table of its block (per source) | stored, so a resume or another source never pays twice |
| backend identity (`backend_id`) | per run, from `inputs`, stored per row | the same for every source |
| call budget | the client's ledger, per run and beyond | not tree state; every call of every source is counted there, the per-source `calls_sent` is a report counter |
| `TreeSourceReport.notes`, `stopped`, `client_warnings` | per source | reporting only |

**Fix.** One `_Proof` in `run_concept_tree`, passed to `_run_source`; `pending` and `known` reset per source. Reviewer's minimal fix adopted unchanged (no smaller complete one: the proof is the only state that had the wrong scope). Cautious case kept and documented: when nothing in the run has answered yet (a single source, a rejected source run first, or earlier sources done in a past run) the stage stops with the texts named, nothing committed (R-001, R-031).

**What changed (fix round 6).** `run.py`: `run_concept_tree` makes one `_Proof` and passes it to `_run_source` (new parameter); `_run_source` resets `proof.pending` and `proof.known`; the `_Proof` docstring states the scope. Tests: `c_helpers.build_project(..., extra_sources=...)` and `Project.sources` (default unchanged, so every other module builds one source as before), `pair_files()` (a tree of two folders: one pair), fixtures `duo` and `second_first` in `test_s3t_stage.py`. No profile key, hash input, schema or example profile changed; `CODE_VERSION` stays v3.

**Result (fix round 6).**

| Point | Fixed | Proof |
|---|---|---|
| P2 later source with one rejected pair, an earlier source answered in the run | yes | `test_an_answer_of_an_earlier_source_proves_the_backend_for_a_later_source_with_one_rejected_pair`: no stop, the pair is `provider_rejected` with `reasks` 0 after 1 call, a rerun at `rejected_reasks` 0 sends 0, at 1 asks exactly once (`reasks` 1), then 0 again |
| the same source run first | cautious case kept | `test_a_source_run_first_whose_only_pair_is_rejected_stops_with_the_texts_named_and_commits_nothing`: stops after 1 call, texts `x` and `y` named, `main` "not started", nothing committed for it, still stopped on a rerun; run after `main` it is the pair's own |
| single-source cases of rounds 4 and 5 | unchanged | the whole stage module passes |

**Checks, each once after the last edit:** `ruff check`, `ruff format --check`, `mypy` (configured list, 249 files): clean. `tests/concepts -n 2 --basetemp .tmp/b/c6`: 299 passed (3m16s). `tests/vlm/test_vlm_client.py -n 2`: 114 passed. `tests/profile`, the config sweeps, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and the digest pins: not run, no profile key, profile text, schema or stage-hash input changed (the last `tests/profile` run was on the round-4 bytes).
**Mutants (4, in place on `run.py`, restored byte for byte, sha256 `be2e51291596268d` before and after).** R1 a proof built per source again, R3 the proof starts answered, R4 the answer is forgotten at the start of each source: **killed**. R2 (the reset of `pending` and `known` dropped) **survived**: equivalent in every reachable state, because the pending list can only be stale after a source that finished with pairs pending, and such a source has answered, so `_prove` is not called for the next one; the reset stays as a defence (class sweep above). Report: `.tmp/f6/mutants-report.txt`.

**Configuration audit delta:** none (no user value, no key, no hash scope, no new literal). The scope of the proof is not a setting.

**not_run:** Windows CI, Linux, Hypothesis `explore`, a real backend, the dev-GPU smoke, `tests/profile` on the final bytes (nothing it covers changed since round 4), a source whose proof would have to come from an earlier source done in a past run (the cautious case, documented).

**Open for the PM:** the cautious case (a tiny all-rejected source with nothing answered earlier in the run stops the stage, texts named, nothing committed); the trusted re-ask limit (b of round 5); two distinct rejected texts among the first pairs need `pair_block` above 3. This round is beyond the five of decision 154 and is a PM decision pending the user's review; it is small and reversible (one `_Proof` instead of one per source).

### Handoff (fix round 6)

- **Current status:** the P2 is fixed in the worktree, uncommitted; checks above green.
- **What was already done:** one proof per run, per-source `pending` and `known`, the two-source fixture and tests, S3 doc, N140, implementation notes, test plan, RCA, class sweep, 4 mutants.
- **What the next agent must do:** review the delta; commit; the PM records the sixth round as pending the user's review and puts the cautious case to the user.
- **What must not be repeated:** building a proof per source; claiming the reset of `pending` and `known` is test-killed (it is a defence).

## AUTO PROGRESS 2026-11-12T09:47:58+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010):
  - `## t010`
  - `M tasks/active/T-010-concept-tree.md`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\tasks\active\T-010-concept-tree.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\docs\test-plan.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\docs\note\N140-s7-client-generate-mode-as-the-concept-tree-uses-it.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\contracts\README.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\docs\implementation-notes.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\docs\stages\S3-concept-scores.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\.tmp\b\mutants.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\tests\concepts\test_s3t_review.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\tests\concepts\test_s3t_stage.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010\src\curation\concepts\tree\paths.py`
- last assistant text: Both points are fixed in the worktree, nothing is committed. All changed test modules, ruff and the configured mypy pass, and the 4 mutants on the new gate were killed. **P2: backend-wide 4xx committed as per-pair failures** - **Root cause:** round 1 treated a 4xx as the pair's own before the backend had answered once. A wrong route and a poison pair look the same until then. The base URL is in no hash, so a rerun after the fix saw every block as done. - **Gate:** a 4xx is the pair's failure only once the role has been answered, either by any result in this run or by the new read-only 'VlmClie ...
