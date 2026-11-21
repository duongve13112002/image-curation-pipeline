# T-P3SRC: one P3 batch for `src/` pipeline paths (decisions 372, 413, 416)

Kind: code. R-IDs: R-002, R-011, R-030, R-031; decisions 56, 296, 366, 372, 413, 416. Worktree `p3src` at `1bb37a5`. Lite lane, user-approved batch (decision 413): Step 0 written, work continues. Scout list: `.tmp/P3-scout.md` (copied below).

## Scout list (verbatim rows)

| ID | src file:line | Status | Defect |
|---|---|---|---|
| P3-01 | `profile/rules.py:1697-1726`, `profile/paths.py:124-161` | open | a source `root` inside `storage.data_root` is accepted (`info_root_disjoint` checks only info trees) |
| P3-02 | `vlm/adapters/base.py:417` | open | `_TOKEN_EDGE` ASCII-only class `[A-Za-z0-9_]` |
| P3-03 | `dedup/run.py:387` | open | `workers = 1 if s.compute == "gpu"` |
| cannot tell | `vlm/stage.py:1078` `_Feeder.close` in a `finally`? | | |
| cannot tell | `router/run.py:677` error wording | | |
| cannot tell | `concepts/refnear.py:172` pool order, caller deterministic? | | |
| cannot tell | `ground_truth/user_verdicts.py:122` split docs | | |

## Step 0

1. **Unknowns and failure modes.** P3-01: the new rule must not break any example profile (relative `data/` vs a source root such as `.` or `data`), object-store URIs (decision 366: `locations_overlap` compares scheme and segments, a path and a URI never overlap). P3-02: `\w` on a `str` pattern is Unicode; a token containing `_`/digits only (wire field names) keeps working; the digest pins of S6/S8/gpu_pass do not read this regex. P3-03: the reason may be a documented library limit or only a habit.
2. **Questions.** None blocking. Proposed: P3-01 error reuses the style of `info_root_conflicts`; the rule is added to `RULES` (so it shows in `RULE_INDEX`; check the docs table that lists rules).
3. **Plan.** (a) P3-02 regex + test; (b) P3-01 `paths.source_data_root_conflicts` + rule + tests + example sweep; (c) P3-03 read the reason, document it, pin with a test; (d) settle the four items; (e) ruff, mypy, test sets, 3-5 mutants. Finish line: new tests fail on `1bb37a5` and pass now; test sets green.

### Research required before code / Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Can several CPU threads search one faiss GPU index? | https://github.com/facebookresearch/faiss/wiki/Threads-and-asynchronous-calls (fetched 22/11 through WebFetch, a small-model summary, not the raw page) | "Faiss GPU indices are not thread-safe, even for read only functions."; `StandardGpuResources` "can only have a single user at a time"; "A single `StandardGpuResources` object must be created for each CPU thread that is actively running a GPU Faiss index." | documented (summary read; re-read of the raw page before any change of the rule) |
| Python `\w` in a `str` pattern | Python `re` docs: for str patterns `\w` matches Unicode word characters by default | Unicode letters, digits, underscore | documented |
| Is there a measured reason for one GPU pair worker in `docs/` or task history? | `docs/stages/S4-dedup.md`, `docs/note/N156`, `tasks/active/T-011*.md` grep: no thread note, no measurement | the line has no recorded reason; the documented library limit above is the reason | source-verified |

### Configuration impact

- P3-01: no new key. The rule reads existing `input.sources[].root` and `storage.data_root`; a refusal, never a default. Both stay profile values.
- P3-02: none (a protocol token matcher; class `protocol-bound`).
- P3-03: none. `runtime.cpu_workers` (profile) stays the CPU pair-worker count; on `compute: gpu` the single worker is `safety-bound` (library thread-safety), not a deployment choice.

## Steps

1. P3-02: `_TOKEN_EDGE` now `(?<!\w)%s(?!\w)` (`vlm/adapters/base.py`); three cases in `test_vlm_adapter_named_field_in_a_400_body` (Vietnamese letter before, after; non-ASCII quotes still an edge).
2. P3-01: `paths.source_data_root_conflicts` + rule `source_root_data_root_disjoint` (`profile/rules.py`), schema rule list (`contracts/schemas/profile.v0.schema.json`), tests in `tests/profile/test_source_roots.py`, S0 doc. The sweep found one example profile in conflict: `configs/curation.dev.smoke.yaml` (placeholder source `data/curate-input` under data root `data`); the placeholder moved to `inputs/curate-input`, the data root is unchanged (state location kept).
3. P3-03: reason is real and documented (faiss wiki: GPU indices are not thread-safe even for reads; one `StandardGpuResources` has one user at a time). `dedup.run.pair_workers` (code comment), N156 row 11, S4 doc, `tests/dedup/test_pair_workers.py` (pure function plus the stage call site through a pool spy). No behaviour change; no speed-up claimed.
4. The four "cannot tell" items settled below.

## The four "cannot tell" items (the scout list mixed two of them with the wrong STATUS wording; settled on the STATUS text)

| Item | Result | Evidence |
|---|---|---|
| `vlm/stage.py` `_Feeder` stale request on early stop | fixed | `feeder.close()` sits in the outer `finally` (`vlm/stage.py:1077-1078`); it clears the window and reads and waits for running ones (`close`, ~`:995-1002`) |
| `router/run.py:677` (STATUS:202: second member of one concept turns `reference_ann+member_folder` into `topk+member_folder`) | fixed | `_add_member_candidates` keeps `VIA_REFERENCE_MEMBER`, `VIA_BOTH` and `VIA_MEMBER` on a second arrival (`router/run.py:835-842`); pinned by `tests/router/test_member_via.py:24,28` |
| `concepts/refnear.py:172` (`read_nearest` first shard wins) | fixed (order is deterministic) | the caller builds `states` from `work.items`, which comes from `prep.reference_refs` in S2 plan order (`concepts/run.py:899-902, 744-745`), the order the docstring promises; the G1 wording in STATUS (own pool before `concept_stats`) is a design note, not a defect |
| `ground_truth/user_verdicts.py:122` (a non-`|` separator leaves `a | b` as one keyword) | fixed (documented) | `docs/stages/G-ground-truth.md:137` states it: under a separator other than `|` the text `a \| b` is one keyword, never refused, and left out as `named_concept_unmatched` or `asked_text_matches_no_concept_or_keyword`; also `docs/implementation-notes.md` T-LABELP3 F3 residual |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| source root vs data root | `input.sources[].root`, `storage.data_root` | rule `source_root_data_root_disjoint` | all example profiles load (sweep) | non-overlap accepted (`test_sources_beside_the_data_root_are_accepted`), overlap refused (`test_a_source_root_overlapping_the_data_root_is_refused_naming_both`, link, URI) | configurable (no literal) |
| token edge of a wire field name | none (protocol matcher) | n/a | n/a | `test_vlm_adapter_named_field_in_a_400_body` (non-ASCII neighbour) | protocol-bound |
| GPU pair workers | `runtime.cpu_workers` (CPU only) | `DedupSettings` (int >= 1 or `auto`, existing) | `curation.example.yaml` | `test_pair_workers_follow_cpu_workers_on_cpu_and_are_one_on_gpu` (override 4 and 64 never raise the GPU count) | `1` on GPU: safety-bound (library thread-safety) |

## Checks (22/11, through `test_slot.py`, `-o pythonpath=src`, `-n 2`)

- `tests/profile tests/dedup tests/gpu_pass/test_gpu_settings.py tests/decision/test_s8_settings.py`: 2962 passed, 2 skipped, 1 failed (`test_no_dev_profile_has_an_8b_entry`: the smoke profile's source under the data root); after the profile fix, `test_t_qwen8b_profile`, `test_examples_and_modes`, `test_schema_export`, `test_source_roots`, `test_pair_workers`: 699 passed. `tests/vlm/test_vlm_adapters.py` passed in the first batch (141 passed with the two other files).
- Profile-loading test files outside those sets, per directory (apply, cli, concepts, export, gpu_pass, review, router, stages, storage, vlm): all pass (storage: 1 skipped; decision/flags collected no tests). `tests/dedup/test_crop_off_path_pins.py` is inside `tests/dedup`: passed; no digest pin moved.
- ruff check and ruff format --check: clean on the changed files; mypy win32 and linux: no issues on the changed `src` and the two new or extended test files.
- Mutants (scratch copy `.tmp/T-P3SRC/m`, removed): M1 token edge ASCII, M2 lookahead ASCII, M3 GPU uses `cpu_workers`, M4 exact equality only, M5 rule ignores data root: 5/5 killed.
- `not_run`: any GPU or faiss-GPU run; S0 re-check of the new rule.

## Noticed, not done

- `source_data_root_conflicts` runs at profile load only; S0 and S3 re-check `source_root_conflicts` at start, not this one (S0 is out of the brief's scope).
- A local, Git-ignored `configs/*.local.yaml` with a source under `data_root` will now be refused at load (not visible here).
- `faiss` wiki thread-safety row 11 was read through a page summary; re-read the raw page before relying on it for a design change.
