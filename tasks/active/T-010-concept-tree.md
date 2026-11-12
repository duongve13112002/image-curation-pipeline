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

## AUTO PROGRESS 2026-11-12T06:19:29+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t010):
  - `## t010`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/concept_relation.v0.schema.json`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M src/curation/profile/model.py`
  - `M src/curation/profile/rules.py`
  - `M tasks/active/T-010-concept-tree.md`
  - `M tests/concepts/conftest.py`
  - `M tests/profile/test_validation.py`
  - `?? contracts/schemas/concept_relation_verdict.v0.schema.json`
  - `?? src/curation/concepts/tree/`
  - `?? tests/concepts/s3t_helpers.py`
  - `?? tests/concepts/test_s3t_graph.py`
  - `?? tests/concepts/test_s3t_neighbors.py`
  - `... 5 more lines`
- last changed files: `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/contracts/schemas/concept_relation_verdict.v0.schema.json`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tasks/active/T-010-concept-tree.md`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_stage.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_review.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/src/curation/concepts/tree/neighbors.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_neighbors.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_tags.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_graph.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_pairs.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t010/tests/concepts/test_s3t_settings.py`
- last assistant text: Adding the resume-identity and engine tests to the stage module.
