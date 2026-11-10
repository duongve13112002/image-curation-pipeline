# T-005 review (Claude family reviewer)

Kind: review
R-IDs: R-004, R-033, R-037, R-040
Task file: tasks/active/T-005-review-claude.md
Test sets: not applicable: the evidence-hash, JSON-depth and digest-pin suites do not exist yet (no stage code); the suites that do exist are in scope: the configs sweep (every shipped file under `configs/` loaded by a test), `test_config_key_effect`, the schema drift test, and every test importing a module you question, all under `tests/profile`

## Brief header

- **Goal:** one independent high-risk review of commit `09ad357` ("Add the profile schema and loader"), which you did not write. Every later pipeline stage reads its settings only through this loader, so a hole here becomes a hidden default or an accepted bad value everywhere.
- **Done check:** a findings list in this file under `## Review`, each with severity P0 to P3, file and line, a reproduction (a test you ran or the exact code path), observed versus expected and a minimal fix, then one line `PASS` or `FAIL` (FAIL only for a proven P0 to P2).
- **Scope (read):** `git show --stat 09ad357`; `src/curation/profile/`, `tests/profile/`, `pyproject.toml`, `requirements-cpu.txt`, `contracts/schemas/*.schema.json`, the diff of `configs/`, `contracts/README.md`, `contracts/vlm-request.md`, the notes `docs/note/N102` to `N105`, and the implementer's task file `tasks/active/T-005-profile-schema-loader.md` (brief, Step 0, the PM's approval is summarised under its Step 0, research evidence, configuration audit, `Noticed, not done`). You may write only this task file and probe tests under `.tmp/T-005-review/`.
- **Out of scope:** fixing anything; style-only remarks; `tools/`, `.github/` (another worker is changing them now); Git writes; network; `.secrets/`.
- **Output:** a reply under 15 lines (verdict, counts by severity, the three most severe in one line each); details in this file.
- **Step budget:** about 50 tool calls; past it, stop and report.
- **Run limit:** 75 minutes; CPU only; no GPU, no network, no paid calls.
- **Trivial:** no.

## What to check (in this order)

1. **Research evidence first:** every external behaviour the code relies on (PyYAML events and duplicate keys, jsonschema API and draft, path resolution on Windows and Linux, canonical JSON) has a row; verify two of them yourself in the installed versions.
2. **Refusal classes, by attack:** write probes (labelled, under `.tmp/T-005-review/`, run through `tools/agent-workflow/test_slot.py` with the project `.venv` interpreter by its absolute path) that try to get a bad profile accepted: an unknown key at every nesting level; a missing key hidden by a default in source (search the package for defaults: `.get(` with a fallback, `or <literal>`, default arguments, dataclass defaults); a sentinel as a quoted string, inside a list, inside a map value, in a key position, with different case or surrounding spaces; a sentinel reaching a numeric or enum check; YAML tricks (anchors and aliases, merge keys `<<`, tags such as `!!python/object`, duplicate keys at depth, multi-document files, a byte-order mark, tabs, very deep nesting, very large scalars); text that looks like a boolean, number, octal, date or null in keyword, folder and description values (it must stay the exact text); `extends` cycles, a parent outside the configs folder, an overlay touching a block it may not touch; list merge behaviour.
3. **Sentinels per mode:** for each run mode of `docs/execution.md`, the keys whose sentinels are refused match the stages that mode runs; a key with no owner stage fails a test; `inspect` never passes as a run level. Check the implementer's open point: stage documents S1, S3, S4 and S5 mention threshold keys while `execution.md` lets `score` run with `fit_from_*` thresholds; say what the code does and whether any value could be silently used while still a sentinel.
4. **Paths and credentials:** containment after resolving links (a link or junction that escapes the root, `..`, drive letters, UNC paths, case on Windows, a relative path with a different working directory); credential entries are never opened, listed or stat-ed, and a path outside `.secrets/` is refused; an object-store URI is told apart from a path only through the backend value and the scheme registry.
5. **One definition:** the JSON Schema files are generated from the same spec the validator uses and the drift test really fails when one changes (mutate one and run it); `vlm_role.v0` matches `contracts/vlm-request.md`; the note in the report that `profile.v0` rejects a sentinel inside a role while the loader accepts it at inspect level: is that a contradiction a user will hit?
6. **Determinism (decision 92, multi-machine later):** two loads from different working directories give byte-identical canonical output and the same per-stage hash input; no process-local state, no dependence on dictionary order, locale, platform path separators or line endings of the profile file (CRLF versus LF must give the same result).
7. **Configuration audit:** every retained literal is classified; look for a `defect` (a deployment choice typed in source, a single-value enum that pins a user choice, a cap constant). The implementer flags `ground_truth.gold_source.layout` as a single-value enum: judge it against AGENTS.md section 5.
8. **Decisions honoured without narrowing:** 79 (keyword separator is a profile value), 83 (keyword comparison key), 88 (call budgets are integers or `ask_user`), 89 (`vlm.image_max_side` null or a positive integer, one value for every provider), 56 (data root path or object-store URI).
9. **Tests:** real code paths; Hypothesis uses the derandomized profile; add at most 3 mutants of your own on lines you doubt.

## Task brief

- **Task name:** T-005 review, Claude family.
- **Responsible role:** reviewer (read-only; Step 0 at the top of `## Review`, then continue).
- **Task difficulty and assigned model:** high-risk review; Claude Code CLI worker, Sonnet 5.5, a fresh session that did not write the change.
- **Reasoning effort and reason:** high; the foundation of every stage's configuration.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** the change is committed locally as `09ad357`, not pushed. The implementer reports 611 passing tests and 10 killed mutants; the PM reran the suite once (611 passed, 1 skipped), ruff and mypy pass, and applied `ruff format` to the new files (no logic change).
- **What was already done:** an approach scout's hazard map (`.tmp/T-005/approach-note.md`); a parallel review by Gemini runs at the same time (you do not see it).
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never read `.secrets/`; the package is not installed, tests find it through the settings in `pyproject.toml`; scratch only under `.tmp/T-005-review/`, removed before the report except small cited files.
- **What must not be repeated:** rerunning the implementer's whole suite (run your probes and the tests of the lines you question); unproven or style-only findings.
- **Ignored evidence paths:** `.tmp/T-005/` (approach note, the implementer's probe script).

### Research required before code

None: a review; external claims are checked against the implementer's `Research evidence` table and the installed packages.

### Configuration impact

None: read-only review.

## Review

### Step 0 (read-only role: written, then continued)

- **Unknowns:** (1) whether a sentinel nested inside an `Opaque` value is meant to be caught (the contract says "a sentinel is never a string that can pass a check"); (2) whether a quoted reserved word on a key that lists that sentinel should be refused (contracts/README.md:96 says it is ordinary text); (3) whether `extends` may leave the project (README says only "relative to the file that names it"). Settled points searched first: DECISIONS_INDEX 56, 79, 83, 88, 89, 92 and README line 96. Nothing blocks; each unknown is answered by a probe or by the code path.
- **Plan (finish line: findings list + PASS/FAIL):** (a) read all of `src/curation/profile/`; (b) attack probes in three scripts under `.tmp/T-005-review/` (refusal classes, YAML tricks, extends/overlay, modes, paths, determinism, role schema), run through `test_slot.py`; (c) 3 mutants on a scratch copy; (d) verify two external behaviours in the installed PyYAML 6.0.3 and jsonschema 4.26.0; (e) write the findings here.
- **Not done / not run:** Linux (Windows 11 host only: path findings on Linux are by code reading, `not_run`); the Gemini review is invisible to me; the full suite was not rerun (only my probes, the 3 mutant runs and the baseline of `test_schema_export`, `test_config_key_effect`, `test_paths`: 229 passed, 1 skipped on a scratch copy of HEAD).

### Research evidence checked (check 1)

| External behaviour the code relies on | Implementer row | My check (installed version) | Result |
| --- | --- | --- | --- |
| PyYAML `safe_load` keeps the last duplicate key; 1.1 typing (`010` -> 8, `off` -> False) | N103 | `yaml.safe_load("a: 1\na: 2")` -> `{'a': 2}`; `010` -> 8; `off` -> False (PyYAML 6.0.3) | confirmed |
| `yaml.parse` events carry `tag` (explicit only), `anchor`, `AliasEvent`, `style` None for plain | N103 | `!!str x` -> tag `tag:yaml.org,2002:str`; `&k` -> anchor on `SequenceStartEvent`; `*k` -> `AliasEvent`; plain scalars have tag/anchor None | confirmed |
| jsonschema draft 2020-12 `check_schema`, `format` not asserted by default | N102 | `Draft202012Validator({"format":"email"}).is_valid("not-an-email")` is True; `check_schema({"type":"strng"})` raises `SchemaError` (4.26.0) | confirmed |
| Path resolution / junction containment, canonical JSON | N104, N105 | junction escape refused (probe 3); canonical output identical across LF/CRLF/BOM/key order/cwd/root (probe 3) | confirmed |
| **Missing row:** CPython limits `int(str)` to 4300 digits (`ValueError`) | none | `int("9"*5000)` raises; reached by `Int._check` and `plain_value` (finding F2) | row missing |

## Findings

Severity: P2 = proven hole in a refusal class; P3 = real but narrow or documented; P4 = note. Probe scripts: `.tmp/T-005-review/probe1.py`, `probe2.py`, `probe3.py`, `role_schema.py`, `ext.py` (small, kept).

**F1 (P2) A sentinel nested inside an `Opaque` value is accepted as the plain string, in every mode.**
- Where: `src/curation/profile/spec.py:458-469` (`Opaque._check` returns `to_plain(node)`; `Spec.check` converts a sentinel only for a scalar at the key itself), used by `model.py:277` (`dedup.possible_dup_band`), `:305` (`filters.nsfw.level_map`), `:338` (`review.contact_sheet.grid`) and `:85` (`extra_body` values).
- Reproduction (`probe1.py`): `filters.nsfw.level_map: {a: fit_from_gt}` -> ACCEPTED at inspect, `score` and `decide`; `Config.get("filters.nsfw.level_map")` is `FrozenDict({'a': 'fit_from_gt'})`, a string, so `iter_leaves` never sees a `Sentinel` and `refusals` never fires. The same value is hashed as a normal string. (`extra_body: {k: deploy_required}` is refused only because the scalar sits at the `Opaque` itself; `extra_body: {k: {j: deploy_required}}` takes the accepted path.)
- Observed vs expected: README/`sentinels.py` say a sentinel "is never a string that can pass a check", and the refusal table says `decide` refuses `fit_from_gt` in keys S8 reads. These keys are exactly the ones `score` tolerates (`reads.py:155`, `:144`), so S5/S4 would read the text `"fit_from_gt"` as data.
- Minimal fix: in `Opaque._check`, walk the node (`yamlio.walk`) and report `sentinel_not_allowed` for any plain scalar whose text is in `SENTINEL_NAMES` below the top level (or convert it with the key's `sentinels`); add a test per Opaque key. Longer term replace `Opaque` by a real shape once the stage documents state one.

**F2 (P3) Hostile scalars crash the loader with an uncaught exception instead of a `ProfileError`.**
- `int("9"*5000)` in `spec.py:203` (`Int._check`) and `yamlio.py:102` (`plain_value`, reached by `Opaque`): `ValueError: Exceeds the limit (4300 digits)`; a flow list nested 5000 deep: `RecursionError` in `_Builder._node` (`yamlio.py:152-171`), also `walk`/`to_plain`/`freeze`; `1e999` inside an `Opaque` is accepted at load (`float` gives `inf`) and `Config.canonical_json()` then raises `ValueError: Out of range float values are not JSON compliant` (`config.py:79`, `allow_nan=False`). Reproduction: `probe1.py` ("big scalars"). `Num` handles `1e999` correctly (refused, `isfinite`).
- Expected: one `ProfileError` with a mark. Fix: catch `ValueError`/`RecursionError` around `parse_yaml` and in `plain_value` (cap the digit count with a protocol-bound constant), reject non-finite floats in `plain_value`/`Opaque`, and add the 5000-digit, deep-nesting and `1e999` cases to `test_yaml_strict`.

**F3 (P3) A quoted reserved word is silently a real value on keys that list that sentinel, including in run modes.**
- Where: `spec.py:64` (documented in contracts/README.md:96). `embedding.main_model.revision: "pin_required"` and `storage.data_root: "deploy_required"` are ACCEPTED in `score` (`probe2.py`); `data_root` then names the folder `<root>/deploy_required`. Plain `fit_from_gt` on a numeric key quoted is refused (type), so the hole is only on text keys.
- Fix: on a key whose `sentinels` is non-empty, refuse a quoted scalar whose text equals one of the 8 reserved words (a revision or a data root is never legitimately named so); keep "quote to use as text" for keys with no sentinels.

**F4 (P3) An empty value is read as `null` on every nullable key.**
- Where: `yamlio.py:82` (`NULL_TEXTS = ("", "~", "null")`) with `spec.py:76`. `vlm.image_max_side:` with nothing after the colon means "send the original image" (decision 89), `model.revision:` means "no pin", `api_key_file:` means "no key", `concepts.max_tags:` means "no limit". An unfinished edit therefore changes behaviour without a refusal (R-001/section 5: never silently fall back).
- Fix: accept only `null` and `~` for nullable keys; keep a bare empty value as a type error.

**F5 (P3) `extends` / `overlay_of` is not contained.**
- Where: `load.py:90-92`. An absolute parent outside the project is read (`probe2.py`: "parent outside root (abs)" ACCEPTED); `SourceFile.name` then holds a machine-specific absolute path. AGENTS.md section 6 (configurable paths are validated after resolving links) and decision 92 (a profile must load the same on every machine) both argue for refusing it. Not in the canonical bytes, so determinism of `config_hash` is unaffected.
- Fix: resolve the parent and require it under the project root (or a configured `configs` directory); refuse a link that leaves it.

**F6 (P3) `Config.get(dotted)` returns `None` for a path that does not exist.**
- Where: `config.py:106`, `reads.py:217-223`. `get("dedup.near_dup.phash_hamming_maxx")` and the legitimately null `concepts.max_tags` both return `None` (`probe3.py`). A stage that mistypes a key gets a silent "unset" (a hidden default by another name). Also a still-sentinel value (tolerated in `score`) is a `Sentinel` object whose `bool()` is True and `str()` is its name; nothing forces a stage to handle it.
- Fix: `get` raises `KeyError` for a path absent from the schema, and add `Config.value(path)` that raises `SentinelError` when the leaf is a `Sentinel`, so S4/S5 cannot read an unfitted threshold by accident.

**F7 (P3) Roles accept any sentinel except `ask_user` on any scalar key, and `profile.v0` contradicts the loader.**
- Where: `roles.py:27-28,105-116`. Only `mode`, `backend` and `output.format` are protected; `max_tokens: deploy_required`, `prompt_id: deploy_required` and `sampling.*` are accepted at inspect level (`role_schema.py`) although no document lists them as sentinel-bearing keys (the principle in `spec.py:48` is "allowed only where a key lists it"). `profile.v0.schema.json` points `vlm.roles.*` at `vlm_role.v0`, which has no sentinel branch, so a template profile validated against the generated schema (an editor, or CI using `profile.v0`) fails on every sentinel in a role while the loader accepts it. Nothing in the pipeline runs `profile.v0` over a profile today, so a user meets this only in an editor; the `$comment` states it.
- Fix: add a per-key sentinel allowlist to `vlm_role.v0` through an `x-curation-sentinels` annotation that the loader reads and the exporter copies into `profile.v0` as an `anyOf` (the same "one definition" the rest of the profile uses).

**F8 (P3) Single-value enums on user-facing keys (section 5 judgement).**
- `ground_truth.gold_source.layout: enum("folder")` (`model.py:367`) and `storage.capabilities: enum("probed_at_start")` (`:228`) cannot be overridden, so the "non-default override test" the audit demands cannot exist. `layout` is not a deployment choice (R-007 fixes the gold subset as folders), so it is not a pinned user choice and I do not call it a defect, but it is dead configuration: remove the key until a second layout is documented, or list it as `protocol-bound` with the citation in the audit. `storage.write.commit: manifest_last` is a real protocol invariant and is classified correctly.

**F9 (P3, not run on Linux) Path separators.** `paths.py` treats `\` as a separator in `segments`/`has_parent_segment` but `resolve_location` hands the text to `Path`, where on Linux `a\b` is one file name (a different location than on Windows, same containment). `ground_truth.output.root` (kind `relative`) is checked for `..` and absoluteness only, not for links. By code reading; add a Linux CI case.

**P4 notes.** `_check_location` does not require a non-empty remainder after `s3://` for `location_input` (`rules.py:190-193`); `STORAGE_BACKENDS` registers only `s3` (one place to extend, protocol-bound); the generated schema's `required` for `Obj` and the loader share one spec, so the JSON side cannot drift (mutant M1 below).

## Answers to the brief's checks

2. **Refusal classes, by attack (Windows, `.venv` Python 3.12.10):** refused: unknown key at the top of a role and inside each role sub-object, merge key (`unknown_key`), anchor, alias, `!!python/object` and `!!str` tags, multi-document, duplicate key at depth, tab indentation, top-level list, empty file, `extends` cycle and self-cycle, both parent keys, non-scalar `extends`, overlay carrying `embedding`, sentinel in a list item, sentinel in the wrong case or padded, `ask_user` outside budgets. Accepted correctly: BOM, CRLF. Text keeps its exact text: `010`, `yes`, `off`, `0x1F`, `1_000`, `2024-01-01` (plain or quoted); `~`, `null`, `1e3` need quotes and are refused plain; the keyword separator `"010"` stays `'010'`. Accepted wrongly: F1, F3, F4, F5. Crashes: F2. No `.get(x, default)`, `or <literal>` or dataclass default hides a deployment value in `src/curation/profile` (grep: only `reads.py:229` `or {}` and the schema-language defaults `min_len=1`, `nullable=False`); the explicit `optional` sets (`pvc`, backend `base_urls/source/file/mmproj_file`, `model.source/file/mmproj_file`, manifest extra columns) are the documented ones.
3. **Sentinels per mode:** `MODES` and `READ_RULES` agree with docs/execution.md for the six modes; probe 3 shows each mode refusing exactly the sentinels of its stages (`router.present_p_min` refused in `route` and `decide`, accepted in `score`; `filters.blur.threshold` and `integrity.min_side_px` accepted in `score`, `route`, `fit`, refused in `decide`). `inspect` is not a run level: `load_profile(mode="inspect")` raises `ValueError("unknown run mode")`. The implementer's open point: S1, S3, S4, S5 documents apply a threshold in a stage `score` runs while execution.md lets `score` run with `fit_from_*`; the code follows execution.md through `tolerant_in=("score",)` and marks the rows `pending`. What happens to such a value: it stays a `Sentinel` object (frozen dataclass, not a number or string subclass), so arithmetic or comparison raises `TypeError`; hashing writes `{"$sentinel": name}`; but `bool()` is True and `str()` is the name, and F1 shows two of the tolerated keys (`level_map`, `possible_dup_band`) can carry the text of a sentinel as a string. Only a whole-key sentinel, or F1's nested text, can reach a stage while unfitted. The PM must decide the pending point; until a stage task enforces it F6's `value()` is the guard.
4. **Paths and credentials:** junctions that leave the project refused for `project_dir` (`paths.models_dir`, `gold_source.root`) and for relative `data_path` (`scratch.path`), also with changed case and `sub\..\x`; drive letter, UNC and rooted paths refused for `project_dir`; secret paths refused for `..`, a junction inside `.secrets/`, absolute outside, no directory, a trailing slash; `.secrets/key` and `.SECRETS/key` accepted (Windows case-insensitive); the credential file itself is never opened or stat-ed (only its parent directory is resolved; a final-component link is not examined, by design); an absolute `data_path` is allowed (decision 56); UNC loopback resolved in 0.1 s. A URI is told from a path only through `storage.backend` and `STORAGE_BACKENDS` (`rules.py:178-194`). Gaps: F5, F9.
5. **One definition:** mutant M1 (below) shows the drift test fails when the spec changes; the generated files carry `x-cross-field-rules` equal to the registry; `vlm_role.v0` carries `additionalProperties: false` at the root and in `image`, `sampling`, `logprobs`, `reasoning`, `output`, and the contract table in `vlm-request.md` lists the backend fields the spec has. The `profile.v0` versus loader contradiction on role sentinels is real but only an editor user meets it (F7).
6. **Determinism:** probe 3: LF, CRLF, BOM, sorted key order, a different working directory and a second project root all give byte-identical `canonical_json()` and identical `stage_hash_inputs()` (the file SHA-256s differ, as they should, and are not hashed). `1`, `1.0`, `1e0`, `+1`, `10e-1` on a number key are one float. No locale, cwd or process state is read (`__main__` uses `Path.cwd()` only for a relative command-line path, documented); the `lru_cache` in `roles.py:131` is keyed on path, mtime and size.
7. **Configuration audit:** no deployment choice, cap constant or model name typed in source; retained literals are classified in the code comments (`protocol-bound`, `artifact-bound`). Defects: none of section 5's list; F8 is dead configuration, not a pinned choice. The storage backend scheme registry (`s3`) is protocol-bound and extended in one place.
8. **Decisions:** 79 (`keyword_separator` is a profile `text()` plus the rule `separators_differ`) honoured; 83 (`keyword_compare.case_fold` is a profile bool, with `unicode_normalization`) honoured; 88 (`budget_calls` integers or `ask_user`, with `fit_from_pilot` also allowed, and one entry per backend, no cap constant) honoured; 89 (`image_max_side` null or integer >= 1, one key for every provider, no `image.long_side` in the role) honoured (F4 weakens the null reading); 56 (path or URI by backend) honoured; 92 as in check 6 (F5 is the only departure).
9. **Tests and mutants (scratch copy of HEAD under `.tmp/T-005-review/mut`, removed after use):** baseline `test_schema_export` + `test_config_key_effect` + `test_paths`: 229 passed, 1 skipped. Hypothesis: `ci` profile is derandomized in `tests/profile/conftest.py`. Mutants, all killed: **M1** `max_image_pixels` min 1 -> 2 in `model.py`: the drift test fails (5 tests); **M2** delete the `features.phash_bits` row in `reads.py`: `test_every_leaf_of_the_profile_has_an_owner_stage` fails; **M3** skip the relative `.secrets` containment (`ok = True`) in `paths.py`: `test_a_secrets_folder_that_is_a_link_leaving_the_project_is_refused` fails (M2 and M3 ran together against the two test files).

`not_run`: Linux; a mutant on the F1 line (no test exists to kill it: that is the finding); the full suite.

Noticed, not done: `tools/` and `.github/` (out of scope); the implementer's "Noticed, not done" list not re-read beyond its audit tables.

**FAIL** (one proven P2: F1; F2 to F9 are P3 and do not block).

## Round 1 and retest (PM record, 2026-11-11)

- Accepted findings sent as one fix round: F1 to F9 and the P4 note (this review), G1 to G3 (Gemini review, verdict PASS), CI-1 and CI-2 (the two `tests/profile` failures of CI run 42885233242) and one stale comment. Fix round committed as `318a42e`.
- PM checks on that commit, once: `tests/profile` 855 passed, 2 skipped (both Linux-only); `ruff check` and `ruff format --check` on `src` and `tests`; `mypy`; the schema drift check; `eol_check`: all clean. The probe scripts of this review were rerun: the reproductions of F1, F2, F3, F6 and F7 are refused or raise as expected.
- Delta retest by a fresh reviewer of another family (Antigravity, Gemini 3.8 Flash high, read-only, `retest-t005-01`): all 15 items FIXED with file, line and the test that fails without the fix; no new finding; the three single-value enums kept by the implementer (`storage.write.commit`, `storage.capabilities`, `ground_truth.gold_source.layout`) judged protocol-bound, each with its contract citation; verdict **PASS**. The Claude reviewer was not resumed (its cache was cold and the Claude quota window was at 86 %); the PM ran its probes instead.
- `not_run`: Linux and Python 3.11 (CI-1, CI-2, the Linux halves of F9): proven only by the next CI run.
- **T-005 accepted by the PM**, subject to that CI run.
