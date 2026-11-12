# T-TAGS: the manifest `tags` column becomes `list<string>`

Template: [AGENT_TASK_TEMPLATE](../../.agents/policy/AGENT_TASK_TEMPLATE.md). Status: **built, checked, waiting for the PM's review.** Step 0 was approved as written; the PM's answers: Q1 remove the key outright, a profile that still has it is refused as an unknown key naming decision 152; Q2 the old-string-manifest reader check lands with T-013; Q3 keep `manifest.v0`; Q4 `uniqueItems` on manifest `tags` (pending user review); Q5 `[]` is the only untagged value, `null` never valid (pending user review).

## Brief header

- **Goal:** manifest `tags` is a list of strings (Parquet/Arrow `list<string>`), one keyword per element, verbatim; `export.tag_separator` and its keyword refusal are gone; `input.folder_mode.keyword_separator` (default `|`) still splits the input text (decision 152, supersedes 150, amends 44; R-011, R-013, R-029).
- **Done check:** (1) `Grep tag_separator` over `src/ tests/ configs/ contracts/ docs/ tools/` finds only the retired-key message (`model.py:734`), the tests of the removal, the contract sentence that says the key is gone, and history lines in `docs/implementation-notes.md` (met); (2) `python -m curation.profile.export --dir contracts/schemas --check` passes; (3) `test_slot.py -- <venv python> -m pytest tests/profile tests/concepts -n 2 -q` passes, including the new tests listed below; (4) `ruff check` and `ruff format --check` clean on the changed files; (5) Configuration audit rows below all tested.
- **Scope:** the files listed under "Readers and writers" and "Tests", plus this task file and `docs/note/` for the one experiment. One owner per file.
- **Out of scope:** S8/S9/apply code (not written yet: T-012-2, T-013), `decisions.tags` content rules (decision 68), NFC/case folding (decisions 83, 84), `runs/` local profiles, `tasks/STATUS.md`, `DECISIONS_INDEX.md`, `IMPLEMENTATION_PLAN.md`.
- **Output:** report under 15 lines; details here.
- **Step budget:** about 60 tool calls after approval.
- **Run limit:** 45 minutes for Step 0 (used); no GPU, network, install, `.secrets/`.
- **Trivial:** no.

## Task brief

- **Task name:** T-TAGS. **Role:** implementer (Claude worktree `ttags`, branch `ttags` from main `7071566`). **Model:** Sonnet 5.5 (`claude-sonnet-5-5`); effort was not set by the brief. **Skills:** config-audit.
- **Current status:** Step 0 only. **What was already done:** read-only survey below. **Must not be repeated:** the survey; a re-ask of decision 152.
- **Constraints:** repository text in English; no `.secrets/`; the pipeline code for S8, S9 and apply does not exist (`Grep` of `src/` for `apply_manifest`, `manifest.parquet`, S9 stage: no hit), so this task changes contract, schema, profile and S3 only.
- **Ignored evidence paths:** none needed; the A4 local profile `runs/a4/a4.base.yaml` (Git-ignored, carries `export.tag_separator: "~"`) is read by nothing here (see question 1).

### Research required before code

| Question | Source | Plan |
|---|---|---|
| Does `pa.array([[], []])` infer `list<null>`, and does an all-empty `tags` column keep `list<string>` with an explicit schema through Parquet and Arrow IPC (installed pyarrow)? Does `null` list stay distinct from `[]`? Parquet inner field name (`element` or `item`) and whether type equality cares | installed `.venv` pyarrow source and a 10-line probe under `.tmp/T-TAGS/` | one note in `docs/note/` (class experiment); feeds the T-013 acceptance items, no repository code |
| JSON Schema 2020-12 `type: array`, `items`, `uniqueItems` (already used by `ListOf`) | `src/curation/profile/spec.py` `ListOf.json`, existing generated `decision.v0` | source-verified, no new note |

### Configuration impact

- **Removed:** `export.tag_separator` (schema `profile/model.py:734`, example `configs/curation.example.yaml:520`, read rule `reads.py:228`, cross-field rule `rules.py:50-62`, S3 reader `discover.py:97-99`). After the change an old profile that still holds the key is refused as an unknown key (the contract refuses unknown keys).
- **Unchanged and still validated:** `input.folder_mode.keyword_separator` (`model.py:299`, example line 23, `reads.py:109`, GT parser `ground_truth/config.py:283`, `keywords.py:45` refuses empty). Its refusal "must differ from export.tag_separator" goes with the key; any non-empty separator (`,` and `;` included) is accepted.
- **New operational value:** none. `list<string>` is a protocol-bound wire constant.

## Step 0

### 1. Readers and writers (file:line, survey of the worktree at `7071566`)

`tags` as the manifest column, and `export.tag_separator`:

| Place | What it does | Change |
|---|---|---|
| `src/curation/profile/records.py:34` | `MANIFEST_SPEC` `tags=Str(min_len=0)` (the only definition of the manifest column; `decisions.tags` at `:22` is already `ListOf(item=text())`) | `ListOf(item=text())`, plus `unique=True` if question 4 is approved |
| `src/curation/profile/export.py:75-88` | generates `decision.v0` and `manifest.v0` from the specs | none; regenerate with `--write` |
| `contracts/schemas/manifest.v0.schema.json:12` | `"tags": {"type": "string", "minLength": 0}` | regenerated, never hand-edited |
| `contracts/schemas/profile.v0.schema.json:1463,1466,1943` | `tag_separator` in `export` required list and properties; `x-cross-field-rules` entry for the separators | regenerated |
| `src/curation/profile/model.py:734` | `tag_separator=text()` in `export` | delete |
| `src/curation/profile/reads.py:228` | `ReadRule("export.tag_separator", ("S3","S8","S9","APPLY"))` | delete |
| `src/curation/profile/rules.py:50-62` | rule `separators_differ` | delete the rule (its reason is gone) |
| `configs/curation.example.yaml:520` and comment `:23` | example value and the "refused when equal to export.tag_separator" comment | delete line 520; reword line 23 |
| `src/curation/concepts/discover.py:54,97-99,133,157` | `FolderRules.tag_separator` field, read and refusal of an empty value, constructor, `hash_view()["tag_separator"]` | remove all four; `from_values` then needs `export` for nothing: drop its `export` mapping check |
| `src/curation/concepts/discover.py:427-440` | `refuse_tag_separator` | delete the function |
| `src/curation/concepts/__init__.py:7,49` | import and `__all__` entry | delete |
| `src/curation/concepts/run.py:5,35,109` | docstring step 1 ("tag-separator refusal"), import, the call before any GPU work | delete; reword the docstring |
| `src/curation/concepts/errors.py:15` | `ConceptsInputError` docstring names "a keyword that contains the tag separator" | reword |
| `src/curation/concepts/settings.py:152,210` | builds `FolderRules`, puts `rules.hash_view()` in the stage hash view | no edit; the hash changes through `hash_view` (section 3) |
| `src/curation/ground_truth/*` | `keyword_separator` only; no `tag_separator`, no manifest `tags` | none |
| `src/curation/concepts/tree/tags.py`, `embedding_eval/compare.py:26,41`, `ground_truth/composed.py:7` | `tags` as lists or words in comments | none |
| `tools/` | no reader of the column or the key (searched: only git-tag and YAML-tag hits) | none |

Docs and contracts: `contracts/README.md:165-171` (Tags section: the example sentence, "Configuration problems" paragraph), `:181` (manifest table), `docs/architecture.md:31` (CSV text, no change expected), `docs/stages/S9-export.md:9` (Tags paragraph) and its failure-modes line, `docs/stages/S3-concept-scores.md:29` (refusals list; line 5 "Concepts" paragraph re-read for the same claim), `docs/execution.md:63` (apply reads "each tag": check wording), `docs/stages/S8-policy.md` (no separator claim; re-check line 34 only), `docs/implementation-notes.md:65,329,333` (A4 note, decision 84 note, profile refusals: add one dated "decision 152" entry, leave history), `tasks/REQUIREMENTS.md:32,35` (R-013 and R-029 wording: "joined by a configurable separator" becomes list). `dataset/README.md:22` only names `keyword_separator`: unchanged. Historical task files, `tasks/archive/`, `evidence/a4/report.md:51`, `DECISIONS_INDEX.md` stay as they are.

### 2. Contract change

- `contracts/README.md` manifest table: `tags | list<string> | the kept keywords of the occurrence, one per element, verbatim, in the order of decisions.tags; an empty list when none; never null`. Elements are non-empty, non-null strings, unique. Parquet and Arrow carry the same logical type; JSON Schema is `{"type":"array","items":{"type":"string","minLength":1}}` (+ `uniqueItems` if approved).
- Tags section: delete the `export.tag_separator` sentences; add "a keyword may contain any character, `;`, `,` and `|` included; it is one tag; the manifest never joins or splits". Example becomes `["Áo bà ba","Nón lá","Khăn rằn"]`.
- Schema export: `python -m curation.profile.export --dir contracts/schemas --write`, then `--check` (a test runs the same check).
- Free-style, `no_match` and unresolved rows: `[]`.

### 3. Stage hashes and resume state

- **Changes:** S3 `concepts`, `stats`, `scores` and `health` stage hashes (`concepts/plan.py:61-83`) because `rules.hash_view()` loses `tag_separator`. `CODE_VERSION = "concepts.v1"` (`plan.py:33`) is not bumped: no table layout, score formula or row rule changes. The S3 `text` stage hash depends only on the text tower (`plan.py:65-66`) and stays valid.
- **On resume:** a committed S3 shard with the old `stage_hash` fails `resume_check`, so the run recomputes it (the existing path, `inputs.py:64` `stage_hash_mismatch` for readers). Those stages are CPU kernels over stored embeddings, so the cost is small and no GPU pass reruns. Decode, S2, S4, S5 are untouched. I chose recompute because the old hash is exactly what the storage contract calls stale; there is no value worth keeping.
- **S8, S9 and apply do not exist yet**, so no code-written manifest or `decisions` table with string `tags` exists. An old manifest could only come from a hand-made file. Chosen behaviour, to be an acceptance item of T-013 and written into the contract and `S9-export.md` now: a reader (the apply script, `review-export`, any validator) checks the Arrow type of `tags` against `list<string>` and **refuses with a clear message** (file, column, found type, "rebuild with S9 from stored decisions"). It never splits the string, never coerces, never mixes. Reason: splitting would need a separator that decision 152 proved unsafe, and silently accepting both shapes breaks R-029's single contract. S9 rebuilds manifests from stored decisions without models, so a refusal costs one cheap rebuild.
- **Local files:** `runs/a4/a4.base.yaml` has `export.tag_separator: "~"` and will be refused as an unknown key; the line must be deleted by whoever owns that run (I do not touch `runs/`).

### 4. Apply script (R-029)

Not implemented in this repository (docs only: `docs/execution.md:60-65`, `docs/stages/S9-export.md`). The contract it will read: for each kept row (`remove=false`) copy or move into `<output>/<tag>/` for every element of `tags`, `[]` goes to `export.untagged_folder`. With a list there is no splitting step, so a tag with `;`, `,` or `|` is one folder name; the apply script still sanitises characters invalid on the file system per tag (existing S9 failure-mode line), and must refuse or disambiguate two tags that sanitise to the same folder name (note for T-013, not decided here). Read rule `APPLY` for `export.tag_separator` is removed with the key. T-013 inherits: the `list<string>` type guard above and the explicit schema `pa.list_(pa.string())` when writing (an all-empty column otherwise infers `list<null>`; the research probe confirms or refutes this).

### 5. Tests to change and add (tests run through `test_slot.py`, `-n 2`)

Change:
- `tests/concepts/c_helpers.py:268` drop `values["export"] = {"tag_separator": ","}` (keep `export` only if another reader still needs it).
- `tests/concepts/test_discover.py:24` import; `:175-183` `test_a_keyword_with_the_tag_separator_is_refused_with_every_offender` is replaced; `:200` row `("export.tag_separator", "", "tag_separator")` removed; `:222` row `("export.tag_separator", ";")` in `test_the_hash_view_changes_with_every_rule_that_changes_concepts` removed.
- `tests/concepts/test_s3_stage.py:500-506` `test_the_tag_separator_is_refused_before_any_worker_starts` is replaced by the success test below.
- `tests/profile/test_validation.py:487` case `export.tag_separator` removed, `:509` REPORTED_AT entry removed, `:244` case "equals tag separator" removed (a `,` keyword separator is now valid), `:243` empty-separator refusal stays.
- `tests/profile/test_yaml_strict.py:195-199` stop setting `export.tag_separator` (the `keyword_separator = "010"` quoting check stays).
- `tests/profile/test_schema_export.py:262` `MANIFEST` becomes a list; `:284-300` the "tags must not be a list" probe flips (`["a"]` valid, `"a,b"` invalid).

Add:
1. `manifest.v0`: `["a;b","c|d","e,f"]` valid; `[]` valid; `null`, `"a,b"`, `[""]`, `[1]`, `["a","a"]` (if question 4), missing `tags` refused. `decision.v0` unchanged.
2. Discovery: text file line 1 `a;b | c,d | e` gives keywords `["a;b","c,d","e"]`; a folder named `x|y;z` (folder-name fallback) is one keyword; no refusal anywhere.
3. S3 stage: the former refusal fixture `Dogs, big | Puppies` runs to completion and the concept table keywords are `["Dogs, big","Puppies"]` (decision 84 data rules unchanged).
4. NFC and case folding unchanged: `A;B` and `a;b` fold to one keyword (first spelling kept); a decomposed and a composed spelling stay one keyword (existing tests kept and one `;` variant added).
5. Profile: a profile that still has `export.tag_separator` is refused as an unknown key naming the path; `keyword_separator` `,` and `;` accepted; the loader's read-rule table has no `export.tag_separator` (the existing completeness test keeps passing).
6. Hash: `FolderRules.hash_view()` has no `tag_separator` key; S3 hashes still change with `keyword_separator`.
7. Property test (Hypothesis `ci` profile) on the split: any keyword text (any character except the separator and line breaks) survives `split_keywords` as one element (extends the existing `_piece` strategy near `test_discover.py:230`).
8. Empty list versus null: schema tests 1 above; the pyarrow behaviour itself is the note's experiment, not a repository test (no repository writer exists).
9. Mutants (3-10 on changed lines): manifest `tags` back to string; `unique` off; `hash_view` keeps the key; the keyword refusal re-added in `run.py`; `separators_differ` re-added; folder-name keyword split.

### 6. Unknowns and failure modes

- A hidden reader of `tags` as a string outside what search finds (searched `src/ tests/ contracts/ docs/ tools/ configs/`; S8/S9/apply absent), low risk.
- Generated schemas drift: regenerate, never hand-edit; CRLF on Windows is ignored by the check.
- All-empty list column inferred as `list<null>`: affects T-013, not this task; recorded.
- Local profiles outside the repository holding the removed key are refused (question 1).
- `profile.v0` rule list is probably counted or enumerated by a test; I will find and update it, not guess.

### 7. Questions (ranked, with recommendations)

1. **Remove `export.tag_separator` outright, or accept-and-ignore it with a warning for one release?** Recommend outright removal: decision 152 says it goes away, the contract refuses unknown keys, nothing shipped; the owner of `runs/a4/a4.base.yaml` drops the `~` line.
2. **Where does the old-string-manifest guard live?** Recommend: contract and `S9-export.md` state the refusal now; the code check lands with the first reader (T-013 apply and S9), because no reader exists in this repository; this task adds the schema tests only.
3. **Keep the schema id `manifest.v0`?** Recommend keep: pre-release, no manifest was ever produced by code; a bump would only add a migration nobody needs.
4. **Uniqueness of elements:** recommend `uniqueItems` on the manifest `tags` only (an equal keyword from two concepts is one tag, `S9-export.md:9`; a duplicate would make apply copy a file twice into one folder); `decisions.tags` unchanged to keep decision 152's scope.
5. **Null versus empty:** recommend `[]` means untagged, `null` is never valid (required, non-nullable Arrow field, non-null elements); free-style, `no_match` and unresolved rows write `[]`.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does an all-empty `tags` column infer `list<null>`; do Parquet and Arrow keep `list<string>`; are `null` and `[]` distinct; does type equality see the inner field name | installed `.venv` pyarrow 26.0.1, probe `.tmp/T-TAGS/probe.py` (removed at cleanup), result in [N159](../../docs/note/N159-pyarrow-list-string-columns-in-parquet-and-arrow.md) | raw output | `pa.array([[], []])` is `list<item: null>`; with `pa.list_(pa.string())` and `nullable=False` both formats round-trip the type; `[None, [], ["x"]]` keeps `None` and `[]` apart; `list<item>` equals `list<element>`; `large_list` is not equal | experiment (one version, Windows) |
| `uniqueItems` and `items` emission | `src/curation/profile/spec.py` `ListOf._json` and the regenerated `manifest.v0.schema.json` | source read | `{"type":"array","items":{"type":"string","minLength":1},"uniqueItems":true}` | source-verified |

## Steps

1. Pyarrow probe, note N159 and its index row (the PM's brief required it before the contract text).
2. `records.py` (`ListOf(item=text(), unique=True)`), `Obj.retired` in `spec.py` and `obj(retired=...)` in `model.py`; `export.tag_separator` removed from `model.py`, `reads.py`, `rules.py` (rule `separators_differ`), the example profile; schemas regenerated (`--write`, then `--check` passes).
3. S3: `FolderRules.tag_separator`, its read and refusal, `hash_view` entry, `refuse_tag_separator` (function, export, call in `run.py`) removed; docstrings reworded.
4. Tests: 6 changed places, 6 added tests (below); `ruff check`, `ruff format --check`, `mypy` on `src/curation/profile` and `src/curation/concepts` clean.
5. Docs: contracts README (Tags, Configuration problems, Manifest table, new "Writing and reading `tags`" paragraph), S3 and S9 stage docs, `execution.md:63`, `REQUIREMENTS.md` R-029, `implementation-notes.md` section "T-TAGS".
6. Mutants on a scratch copy (9), final test run, cleanup.

## Completion report

- **Work completed:** manifest `tags` is `list<string>` (`uniqueItems`, items non-empty, required, `[]` untagged, never null); `export.tag_separator`, its cross-field rule, its read rule, its S3 reader and the S3 keyword refusal are gone; a profile that still has the key gets `unknown key 'tag_separator' (removed: decision 152: ...)`; `keyword_separator` is unchanged and may now be any non-empty text, `,` and `;` included.
- **Result and evidence:**
  - `python -m curation.profile.export --dir contracts/schemas --check`: exit code 0 (run after the last edit).
  - `tests/profile` + `tests/concepts` (once, after the last edit, `-n 2`, through `test_slot.py`): **1810 passed, 2 skipped** in 433 s (the 2 skips were already there in `tests/profile`; not examined further).
  - Sweep for `configs/` readers and the neighbours, `tests/fit tests/ground_truth tests/router tests/vlm tests/gpu_pass/test_gpu_smoke.py`: **1182 passed, 3 skipped** (the skips are the existing platform or GPU skips). The earlier runs of the two main suites before the ruff reformat: `tests/profile` 1497 passed, 2 skipped; `tests/concepts` 313 passed.
  - Suites named in the brief that do not exist in this tree: `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites (`find` over the tree found none). `tests/ground_truth` has no fixture that reads the manifest `tags` (only `expected_tags` lists of `labels_gt`, unchanged); it ran in the sweep.
  - `ruff check src tests`: "All checks passed!"; `ruff format --check src tests`: "358 files already formatted"; `mypy src/curation/profile src/curation/concepts`: "Success: no issues found in 47 source files".
  - Mutants (9, scratch copy under `.tmp/T-TAGS/mut/`, every file restored and sha256-compared with the worktree): all KILLED: M1 manifest tags back to a string (`test_schema_export`), M2 `unique` off (same), M3 `hash_view` keeps the key (`test_discover`), M4 retired-message lookup lost, M5 retired entry removed, M6 example profile carries the key again (all three: `test_the_removed_tag_separator_is_refused...`), M7 folder-name keyword split on `;` (`test_discover`), M8 read rule for the removed key returns (`test_config_key_effect` or `test_examples_and_modes`), M9 splitter also splits on `;` (`test_discover`, 2 failures). Each ran with `-x` on the test file named; the log is `.tmp/T-TAGS/mutants.log` (kept, with `approach-note.md`; the scratch copy, probe, scripts and test base temps were removed, test-made links unlinked one by one).
- **Important changes and reasons:**
  - The stage hashes of S3 `concepts`, `stats`, `scores` and `health` change (the rules view lost `tag_separator`); resume recomputes them once, the `text` stage keeps its state. `CODE_VERSION` is unchanged. Not run: a resume of an existing data root (none in this worktree); the stage-hash behaviour is covered by the existing `hash_view` and `stage_hash` tests, not by a live resume.
  - `Obj.retired` (a mapping key to reason, message-only; `additionalProperties: false` stays in the schema) carries the decision-152 message, so a future removal can reuse it.
  - No S9, apply or reader code exists: the type guard for an old string manifest is in the contract text and S9 doc only (PM answer Q2).
- **Problems, risks and remaining work:** `runs/a4/a4.base.yaml` still holds `export.tag_separator: "~"` and will be refused (not edited, per the PM); historical lines in `implementation-notes.md` (A4 `~` note, decision 84 refusal, T-KW test list) still name the removed key and are marked superseded in the new T-TAGS section; T-013 must write `tags` with an explicit `pa.list_(pa.string())`, check the type on read and decide the folder name for two tags that sanitise equally.
- **Noticed, not done:** `tasks/active/T-KW-multi-keyword-concepts.md`, `T-009`, `T-005` and `evidence/a4/report.md` describe the old separator (history, untouched); the S8 doc says "tags = keywords ... up to `concepts.max_tags`" without a list type, unchanged.

## Configuration audit

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Tag separator | `export.tag_separator` removed (decision 152) | `Obj.retired` entry: unknown key refused, message names decision 152 (`profile/model.py:734`, `spec.py` `Obj._check`) | key deleted from `configs/curation.example.yaml` | override: not applicable, the key is gone; refusal: `test_the_removed_tag_separator_is_refused_as_an_unknown_key_that_names_decision_152` (M4 to M6 kill the mutants) | n/a (removed) |
| Keyword splitting | `input.folder_mode.keyword_separator` | non-empty text (`profile/model.py:299`, `keywords.py:45`); the rule "must differ from export.tag_separator" is deleted with the key | `"|"` unchanged | override: `;` and `,` in `test_validation.OVERRIDES`, `"010"` in `test_yaml_strict`, property test `test_a_keyword_holding_former_separators_is_one_element_in_order`; refusal: empty (`test_validation.REFUSALS`, unchanged) | configurable |
| Keyword containing a former separator | none (no profile value) | S3 accepts any keyword text; `test_keywords_with_former_tag_separators_run_to_completion_verbatim`, `test_a_keyword_with_a_former_tag_separator_stays_one_keyword_verbatim` | n/a | n/a: nothing to configure; the old refusal tests are removed with the code | n/a (removed) |
| Manifest `tags` type | schema `manifest.v0` (generated from `records.py`), not a profile value | `list<string>`, `uniqueItems`, non-empty items, required, never null | `contracts/schemas/manifest.v0.schema.json` | `test_manifest_tags_is_a_list_of_verbatim_keywords_and_empty_means_untagged` (valid and refused values; M1, M2 kill) | protocol-bound (wire type, decision 152) |
| Message text of the retired key | `Obj.retired` in the `export` block | a constant string, no deployment choice | n/a | M4, M5 | protocol-bound (documentation of a removed key) |

Literals in the changed path: none added besides the message string above; the existing `ROOT_CONCEPT` is unchanged.

## Handoff

- **Current status:** built and verified as above; no Git write was made; nothing is running; scratch removed except this file and `.tmp/T-TAGS/approach-note.md`.
- **What was already done:** all plan items, the N159 probe note, 9 mutants (all killed), docs.
- **What the next agent must do:** the PM reviews and commits; T-013 (S9, apply) takes the writer and reader rules (explicit `pa.list_(pa.string())`, `nullable=False`, type guard that refuses a string or null, one folder per element, tags that sanitise to one folder name); the owner of `runs/a4/a4.base.yaml` drops its `tag_separator` line if that profile is ever reloaded.
- **What must not be repeated:** the survey, the probe, the mutant set; a split of an old string manifest (refuse it instead).
