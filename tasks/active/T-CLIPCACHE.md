# T-CLIPCACHE: Mistral remote-code verifier accepts the huggingface_hub local-dir metadata

## Brief header

- **Goal:** the pinned local model folder with its `.cache/huggingface/` download metadata passes `_verify_remote_modules`; every unverified `.py`/`.json` outside that subtree, and any `.py` inside it, is still refused.
- **Done check:** synthetic-folder tests (metadata accepted; `.py` in subtree, other dot folders, nested subtree, symlinked metadata refused), existing verifier tests green, 3-6 mutants killed, ruff, `ruff format --check`, mypy win32 and linux.
- **Scope:** `src/curation/gpu_pass/adapters/mistral_embedding.py`, `tests/gpu_pass/test_mistral_embedding.py`, `docs/note/N233-hub-local-dir-metadata.md` plus index row, this file.
- **Out of scope:** real-model smoke (PM reruns T-CLIPSTRAL-SMOKE), commits.
- **Trivial:** no. Step 0 approved in the brief (decision 702; R-040, R-008; decisions 82, 87, 705).

## Step 0

1. **Failure modes:** excluding too much (any `.cache`, any dot folder, a `.py`, a link) would reopen the remote-code hole; excluding by suffix match on the full path could accept `sub/.cache/huggingface/x.json`; Windows symlink creation may be unprivileged (tests skip transparently).
2. **Questions:** none open (approach fixed by the brief).
3. **Plan:** verify the installed hub layout -> note N233 -> exclude `.json` files whose model-relative path starts with exactly `.cache/huggingface/` and are not links -> tests -> mutants -> lint/type.

### Research required before code

Installed huggingface_hub local-dir metadata layout (writer source, version); answered in `Research evidence`.

### Configuration impact

None: the excluded subtree is the huggingface_hub artifact layout (protocol-bound literal `_HUB_LOCAL_DIR_METADATA = (".cache", "huggingface")`, source N233), not a deployment choice; no profile key, schema or example changes.

## Steps

- Research: hub 2.4.0 `_local_folder._huggingface_dir` and `_tree_cache.tree_cache_folder_for_local_dir` both use `local_dir/.cache/huggingface`; note N233 written.
- Bug-class audit (below): only `mistral_embedding.py:84` walks a model folder and refuses by name; fixed there.

## Bug-class audit

| Site | Walks | Verdict |
|---|---|---|
| `gpu_pass/adapters/mistral_embedding.py:84` `_verify_remote_modules` | model folder | affected: fixed |
| `gpu_pass/adapters/mistral_embedding.py:146` `_clear_module_cache` | project modules cache subtree, not the model folder | not affected |
| `gpu_pass/run.py:84` `_prepare_module_cache` | `modules.rglob(<listed .py name>)`, modules cache only | not affected |
| `gpu_pass/environment.py:101` `_remove_cache` | project cache before removal, link checks only | not affected |
| `gpu_pass/fetch.py:459` | `<dest>.part*` siblings of one artifact | not affected |
| `resolve_files` / `inspect_file` (run.py:70-87) | listed files only, no walk | not affected |
| `scripts/` | no `os.walk`/`rglob`/`iterdir`/`glob` hits | not affected |
| other `src/` walks (apply, fit, ground_truth, storage, review, decode) | journals, gold data, scratch, evidence; not model folders | not affected |

- Fix: `.json` under exactly `<model>/.cache/huggingface/` that is not a link is exempt; `.py` there still refused. Probe found `os.walk(followlinks=False)` enters Windows junctions (is_symlink False): must-fix, so `_is_link` (symlink or reparse point) now guards directories and exempt files.
- Tests, mutants, lint and types done (below). Scratch `.tmp/T-CLIPCACHE/` removed.

## Completion report

- **Work completed:** `mistral_embedding.py`: `_HUB_LOCAL_DIR_METADATA` (protocol-bound, N233), `_is_link`, exemption in `_verify_remote_modules`; directory link refusal widened to junctions/reparse points. Tests: metadata accepted; 7 exact-exemption refusals; directory symlink (3), junction (2, Windows), file symlink refused. Note N233 plus index row.
- **Result and evidence:** `test_mistral_embedding.py` 61 passed, 7 skipped (symlink creation unprivileged on this account: 5 symlink cases; real-model opt-in: 1; plus 1 pre-existing). Importers `test_adapters`, `test_cache_review4`, `test_gpu_settings` plus `tests/cli/test_fix3_structure.py`, `tests/test_unbounded_waits.py`: 282 passed. ruff `All checks passed!`; `ruff format --check` `2 files already formatted`; mypy `--platform win32` and `linux`: `Success: no issues found in 2 source files`. Junction probe: before the widening `ACCEPTED`, after `REFUSED remote-code directory contains a symbolic-link directory`.
- **Mutants (6, scratch copy via import override):** any-`.cache` killed; `.py`-in-subtree killed; directory check back to `is_symlink` killed; `continue`->`pass` killed; reparse bit dropped killed; exempt-file link check removed SURVIVED here (its test `test_symlinked_hub_metadata_file_refused` skips without symlink privilege; it runs on Linux CI).
- **Problems, risks and remaining work:** real-model smoke `not_run` (brief: the PM reruns T-CLIPSTRAL-SMOKE after merge). Behaviour change: a junction anywhere in a model folder is now refused (before it was walked); a hub-downloaded folder has none.
- **Cost:** about 33 tool calls; CPU only; no downloads, GPU, network or paid calls.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Where does the hub write local-dir metadata? | `.venv/Lib/site-packages/huggingface_hub/_local_folder.py` 2.4.0 (`_huggingface_dir`, `get_local_download_paths`) | raw | `<local_dir>/.cache/huggingface/{download,upload}/*.metadata`, `CACHEDIR.TAG`, `.gitignore` | source-verified (N233) |
| Where is `trees/<sha>.json`? | same, `_tree_cache.py` (`tree_cache_folder_for_local_dir`, `_tree_cache_path`) | raw | `<local_dir>/.cache/huggingface/trees/<commit>.json` | source-verified (N233) |
| Does `os.walk(followlinks=False)` skip junctions? | `.tmp` probe, CPython 3.12.10 win32 | experiment | no: it descends; `is_symlink()` False | experiment (N233) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Metadata root `(".cache", "huggingface")` | none (library artifact layout) | exact tuple match at model root | n/a | refusal: `test_hub_metadata_exemption_is_exact` (7 cases); acceptance: `test_hub_local_dir_metadata_is_accepted` | protocol-bound (N233) |
| Exempt suffix `.json` only | none | `.py` still refused | n/a | `test_hub_metadata_exemption_is_exact[.cache/huggingface/evil.py]` | safety-bound |
| Link refusal incl. reparse points | none | `_is_link` lstat | n/a | `test_junctioned_directory_refused`, `test_symlinked_hub_metadata_*` | safety-bound |

## Handoff

- **Current status:** done in the worktree, uncommitted; ready for review and merge.
- **What was already done:** fix, tests, mutants, lint, mypy (both platforms), note N233, bug-class audit.
- **What the next agent must do:** PM: review, merge, rerun T-CLIPSTRAL-SMOKE job 1; Linux CI exercises the symlink cases skipped here.
- **What must not be repeated:** the hub layout research (N233) and the bug-class audit (only `_verify_remote_modules` walks a model folder).

## Noticed, not done

- None.

## Review reviewer-clipcache (Claude, read-only role)

Step 0 (read-only, approved): unknowns none; plan: read diff/verifier/hub source, probe, run tests. **Verdict: PASS** (no P0-P2).

- Exemption bounds: `parts[:2] == (".cache","huggingface")` is relative to the model root, case-sensitive (fails closed), `.json` only; `.py` there still refused. Probe (scratch copies, deleted): `.CACHE/HuggingFace/evil.json` REFUSED; hard link `.json` and an ADS `a.json:evil.py` ACCEPTED, both harmless: the ADS is never enumerated, a hard-linked `.json` is data. transformers 5.22.2 has no reference to `.cache/huggingface` (grep) and loads only fixed root names, so nothing under the subtree is read; any other `.json` must be in `files` or the walk refuses it, so the later `auto_map` scan over `files` still covers every JSON transformers can read (relative imports resolve to `source.parent/<identifier>.py`, never into the subtree).
- Real tree `models/mistral-multimodal-embed-1b` (read-only listing): no reparse points; `.cache/huggingface/{download,trees}` plus one `trees/<sha>.json`; root has 6 `.py`, 9 `.json` as expected. The junction refusal does not break it.
- N233 verified against hub 2.4.0: `_local_folder.py:446-448` (`.cache/huggingface`), `:249` (`download/<f>.metadata`), `:281` (`upload/`), `:455-471` (CACHEDIR.TAG, `.gitignore`); `_tree_cache.py:89-97` (`trees/<commit>.json`). Claims hold.
- Tests: `test_mistral_embedding.py` + `test_adapters`, `test_cache_review4`, `test_gpu_settings` = 329 passed, 7 skipped (5 symlink, 1 real-model, 1 pre-existing). The exact-bounds test (7 cases) and the Windows junction tests run here and prove the bounds; only the file-symlink acceptance case is skipped, so the surviving `_is_link(path)` mutant on exempt files is not proven here. Matters little (a symlinked `.json` is data nobody reads; Linux CI runs it).
- **P3** `mistral_embedding.py:101`: a junction is refused with "symbolic-link directory"; accurate enough, but "symbolic-link or reparse-point directory" would be exact. **P3** N233 cites functions, not line numbers. **P3** `_is_link` on exempt files raises ModelLoadError if `lstat` fails mid-walk (acceptable, fail-closed).
- Probes: 1 script with 4 cases; scratch `.tmp/T-CLIPCACHE-rev/` removed after this report. Not run: lint/mypy (outside the brief's test sets).
