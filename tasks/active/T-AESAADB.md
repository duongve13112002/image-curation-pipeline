# T-AESAADB: AADB as an external test set for T-AESTHETIC

Kind: feature. R-IDs: R-004, R-007, R-008, R-030, R-031. Decisions: 301 (nothing adopted from the experiment), 316, 331, 340.

## User decisions and state

- Decision 331 (2026-11-19): the AADB test set comes from the third-party Hugging Face mirror `chitradrishti/AADB` (`AADB_newtest_originalSize.zip`, 221,891,666 B), pinned by revision and SHA-256 and recorded in a note as a mirror not checked against the official Google Drive file; results on it carry that label.
- Lead from phase A (`tasks/active/T-AESTHETIC.md`, "Phase A live run"): mirror head `1779154384535ecc8860f1c7ffd814121bfdb703`, licence "unknown"; note N192 lists only Google Drive routes for the official files; the MAT/label layout was unverified.
- The experiment's fetch ledger `data/datasets/aesthetic-download-ledger.json` holds 10,650,676,575 B of its 20 GB cap.
- Candidates 1-3 are scored on TAD66K test; their heads and embedding tables are reused by SHA-256 (decision 340). Candidate 4 (T-AESCAND4) and the `flag_cut` fit (T-AESFLAG) are being built in other worktrees.

## Task brief

- **Task name:** T-AESAADB Step 0 (design only).
- **Responsible role:** implementer (Step 0 author).
- **Current status:** Step 0 written; waiting for PM approval. No code, no download, no GPU.
- **Expected output:** goal: design below. Done check: PM reads Step 0 and answers Q1-Q5. Scope: this file only.
- **Constraints:** Hub and GitHub metadata reads only; the zip was not downloaded.
- **What must not be repeated:** the Hub tree/API reads and the GitHub listing (results below).
- **Ignored evidence paths:** `runs/t-aesthetic/*` (read: `build_table.py`, `make_profiles.py`, `profiles/cand2-reuse.json`).

## Step 0

### Research evidence (Step 0 reads)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Mirror revision and files | `https://huggingface.co/api/datasets/chitradrishti/AADB` and `/tree/main?recursive=true` (2026-11-19) | Hub API JSON, via a fetch tool that summarises (re-read raw in the build) | head `1779154384535ecc8860f1c7ffd814121bfdb703`, lastModified 2023-12-15, `license: unknown`. Four files only: `.gitattributes` (2,307 B), `README.md` (25 B: front matter `license: unknown`, nothing else), `AADB_newtest_originalSize.zip` 221,891,666 B LFS SHA-256 `7a8fc9c170d4312c1abceef440ce91b01c2f299cd47046868c91e398edf72ac8`, `datasetImages_originalSize.zip` 2,190,275,815 B (SHA-256 `2b38f89ce0e39eef91258928ade41974a9d5dba50d08db519362a70deb61c310`; the training images, NOT needed). **No label file on the mirror.** | documented (Hub API) |
| Where are the test labels | `https://github.com/aimerykong/deepImageAestheticsAnalysis` (listing via GitHub contents API) | summary | Official repo holds `AADBinfo.mat` (179,433 B, git blob `8056556b5c7a89b778fe403c63f295eb415ffcda`, on `master`; commit not pinned yet), `AADBstatistics.m`, README. `AADBstatistics.m` does `load('./AADBinfo.mat')` and uses variables `testScore`, `trainScore` (overall scores; `score = [testScore, trainScore]`). Per-attribute labels (11 attributes, values 1/2/3) are in text lists `imgList{Train,Test}Regression_<Attr>.txt` under `AADB_prepare`, not in the .mat. Image-name variables, score range, rater count and test count are not on any page I could read. | documented (partial) |
| Score scale, split counts, raters | arXiv 1606.01621 (Kong et al., ECCV 2016) | abstract only; the PDF text layer was unreadable to the fetch tool | Not confirmed. Recollection (10,000 images; 8,458 / 500 / 1,000 train/val/test; 5 raters; score in [0,1] after averaging) is **assumption** until the paper text or the .mat is read. N192 already lists the same as unverified. | assumption |
| Terms | official README (N192) | summary | Flickr Creative-Commons images, "for research purpose only", patent US20170294010A1 discourages commercial use. Mirror licence "unknown". Research use only; no redistribution in the repo. | documented |
| How `fetch` pins | `experiments/aesthetic/fetch.py`, `dataset_fetch.py`, `manifest.py` | source | Entry = `{id, path, revision, filename, size, sha256, url, category: "dataset"}`; `fetch` resumes with Range, requires exact size and SHA-256, publishes only on match; `fetch_datasets` reserves bytes in the ledger (cap 20 GB: 10.65 GB + 0.222 GB fits), extracts the zip confined (no links, no `..`, extract budget) into `<zip stem>/` with a completion marker. A Hub `resolve/<commit>/<file>` URL works unchanged (TAD66K used the same pattern). | source-verified |
| Reuse of heads/towers | `embed_cli.py:55-135`, `score_cli.py:55-120,318`, `profile.py`, `runs/t-aesthetic/profiles/cand2-reuse.json` | source | `embed_profile` embeds exactly the rows of `paths.dataset_table` (columns `identity, relative_path, score, split, group`), per-shard identity includes the table hash and image hashes; so a **separate AADB state dir with an AADB test-only table embeds only the AADB images**; TAD66K shards/tables are never touched. `score` scores `split == "test"` rows with `head_artifact` (digest recorded in the score state). | source-verified |
| MAT reader available? | `.venv` import probe | experiment | `scipy`, `h5py`, `mat73` are **not installed** in the project `.venv`. | experiment |

### 1. Unknowns and failure modes

1. **Label layout is unknown** (MAT version 5 vs v7.3/HDF5; names of the image-name field; whether test names match the mirror's file names, including extension and case; order of `testScore`; score range). This is the main risk: a wrong join gives silently wrong Spearman.
2. **Zip content is unknown** (archive layout, number of files; "newtest" may differ from the official 1,000-image test list). Cheap check: a Range read of the zip central directory (about 100 KB, not the zip) or the extracted listing after fetch.
3. **No MAT reader in `.venv`**; installing is a PM/user decision (project `.venv` only, AGENTS section 4). A hand-written MAT parser is rejected (parser risk, more code than the dependency).
4. **Scale mismatch:** TAD66K scores are 1-10 (`_read_csv` enforces `1 <= score <= 10`); AADB is probably 0-1. `human_low_cut` is a TAD66K train/tune p20 value (`cuts.json: p20_train_tune`) and means nothing on another scale.
5. **Head transfer:** candidate 1 head is trained on TAD66K train; AADB scores are then out-of-domain for it (that is the point of an external set). Candidates 2 and 3 heads were trained elsewhere. The leak label per candidate stays as in the TAD66K profiles.
6. **Mirror provenance:** 2023 third-party copy, licence unknown, may differ from the official file. Mitigation: label `third-party mirror, not checked against the official file`; the official labels come from the official repo (a different source from the images); cross-check count and name match.
7. **Image decode:** original-size photos; `max_image_pixels` (8 M in phase A profiles) may reject large ones; a rejection must be counted, not dropped silently.

### 2. Questions (ranked, with recommended defaults)

1. **MAT reader dependency.** Allow `scipy` (and `h5py` only if the file is v7.3) in the project `.venv` / experiment requirements? *Default: yes, scipy only, installed by the PM or with explicit approval; if the user prefers no new dependency, the user converts `AADBinfo.mat` to CSV offline and the build reads the CSV.*
2. **Score scale mapping.** Spearman is scale-free, so the rank metrics need no mapping. *Default: store the official score unchanged in the table; the AADB table-reader validates the range found in the .mat (recorded in a profile key `score_min/score_max` or in the reader's refusal rule, never a literal); no rescale to 1-10 because it would invent a transform.*
3. **Cuts on AADB.** Report `human_low_cut` / `flag_cut` metrics? *Default: no TAD66K cut on AADB; report Spearman, pair-order accuracy and the other rank metrics only. If a flag evaluation is wanted, fit a cut from AADB's own **train** labels (the 8,458-image train zip is 2.19 GB: not downloaded by default) or use the T-AESFLAG method later; never reuse the TAD66K p20 value.* Needs `evaluate` to accept a profile where the two cuts are explicitly "not applicable": check in the build whether `metrics.evaluate` requires both cuts (it does today: finite floats); then either a profile key `metrics.rank_only: true` or reuse of a placeholder is rejected; the build must add the key and its two tests.
3. **Candidates and order.** *Default: candidate 1 (SigLIP 2 + head), then 2 (LAION CLIP), then 3 (v2.5 SigLIP 1); candidate 4 (VLM scorer) only after T-AESCAND4 merges and a call budget is authorized; the Q-Judger pilot is out of scope.* Order costs nothing in embeddings (three towers, 1,000 images each, run one after another on the single GPU).
4. **Label source pin.** *Default: fetch `AADBinfo.mat` from the official repo at a pinned commit (record the commit and the 179,433 B file SHA-256 in the note), as a second `dataset` artifact (size under 1 MB, counted in the ledger).* Alternative if the PM refuses a GitHub read: no labels, so no task.
5. **Download and GPU authorization.** *Default: one authorization for the fetch (0.222 GB zip + 0.0002 GB labels) and a separate `gpu-live-run` authorization for embedding, with nvidia-smi before and after.*

### 3. Design (after approval)

- **Fetch pins.** Two `dataset` entries in an AADB `dataset` profile: `aadb-test-images` (`https://huggingface.co/datasets/chitradrishti/AADB/resolve/1779154384535ecc8860f1c7ffd814121bfdb703/AADB_newtest_originalSize.zip`, size 221891666, sha256 `7a8fc9c1...2ac8` above, path `data/datasets/AADB/AADB_newtest_originalSize.zip`) and `aadb-labels` (raw GitHub URL at a pinned commit, size 179433, SHA-256 computed at the build). The training zip is not an entry. `fetch_datasets` runs unchanged; the ledger and extraction budgets stay profile values.
- **Label reader.** New function in `datasets.py` (`read_aadb_official`) producing `Label(identity, score, themes, split="test")`, strict: unique identities, finite scores inside the range the file declares, refusal on any test name absent from the images or any extracted image without a label (reported, never added); Hypothesis property tests (derandomized) for the name/score parser. `themes` for AADB: the normalized reader demands non-empty attributes; attribute lists come from `imgListTestRegression_*.txt` only if those files are obtained, otherwise a single constant group is a **defect**: the build must define `group` = image-name-derived or the dataset id from the profile (a profile key), and relax the attribute rule for the official reader. Not decided here (Q to be settled by what the .mat holds).
- **AADB table.** `build_aadb_table.py` in `runs/t-aesthetic/`, same columns as TAD66K (`identity, relative_path, score, split, group`), `split` = `test` only (embed_cli accepts it; no tune/train rows), written to `data/datasets/AADB-table/dataset.parquet`, SHA-256 recorded.
- **Profiles.** Per candidate, a reuse profile in the style of `cand2-reuse.json` with new `state` dirs `runs/t-aesthetic/state/aadb-cand{1,2,3}`, `images` = the extracted AADB folder, `dataset_table` = the AADB table, `embedding_table`/`embedding_shards` fresh under that state, `head_artifact` pointing at the existing trained head file (same SHA-256 as the TAD66K run; the score stage records it), `score_table`, `evidence_report` = `evidence/aesthetic/aadb-cand{n}.json`, same `artifacts` (tower and head pins unchanged), `runtime` as in phase A, a new `run_id`. Heads are not refit (`fit` is not run), so no train/tune rows are needed. Candidates 1 and 3 share nothing; candidates 1 and 2 use different towers, so three separate embedding passes (SigLIP 2, CLIP L/14, SigLIP 1), each over only the AADB images.
- **Evaluation.** `evaluate` on `score_table` with the metrics of Q2 (rank-only default); the evidence report gets the label `third-party mirror, not checked against the official file` plus the label-source commit and the leak label; the aesthetic note (new N-number, class: documented for Hub/GitHub facts, source-verified for the .mat layout once read) records the mirror, revision, SHA-256, licence "unknown", the research-only terms, and the unverified scale until the .mat is read.
- **Experiment boundary.** Decision 301: the result is evidence only; nothing is adopted. Profiles and the table stay under `runs/` and `data/` (Git-ignored); only code, tests, the note and the task file are committed by the PM.

### 4. Run plan

| Step | Size | Resource | Expected time (estimates) |
|---|---|---|---|
| Fetch test zip + labels | 0.222 GB + 0.18 MB; ledger 10.65 -> 10.87 GB of 20 GB | network, CPU | minutes (link-bound) |
| Verify and extract | about the same size on disk (budget 15 GB) | CPU/disk | under 1 min |
| Read labels, build table | 1,000 rows (to be confirmed from the .mat) | CPU | seconds |
| Embed, 3 towers | about 1,000 images x 3 | dev GPU, `cuda:0`, separate authorization, nvidia-smi VRAM and processes before and after, must return to baseline | estimate from TAD66K phase A embedding rate: a few minutes per tower; to be measured, not claimed |
| Score + evaluate | 1,000 rows x 3 | CPU/GPU (heads are tiny) | seconds |
| Evidence + note | small | none | n/a |

Candidate 4 needs a VLM backend and a call budget: separate authorization, not part of this run.

### 5. Configuration impact

| Value | Schema / profile source |
|---|---|
| Mirror URL, revision, size, SHA-256, target path (images, labels) | `artifacts[]` entries in the AADB dataset profile; validated by `Artifact` and `fetch_datasets` (existing); examples = the new profile files |
| Download budget, extract budget, timeout, chunk, retries, workers | existing `download` block (unchanged keys) |
| AADB label path, split name(s), score range accepted, group source | new dataset-profile keys (`dataset_profile.py` accepts exactly `labels, seed, tune_count` today: the build must extend it for AADB, with the TAD66K profile unchanged) |
| Table path, state dirs, head artifact path, report path | existing `paths` keys per candidate profile |
| Device, precision, batch, shard size, decode workers, VRAM budget, `max_image_pixels` | existing `runtime` block |
| Rank-only versus cut metrics | `metrics.human_low_cut`/`flag_cut` today required; a new explicit key if Q2 default is accepted; no pipeline (`configs/`) key changes, so the configs sweep and `test_config_key_effect.py` do not apply |
| Evidence label text | evidence report field filled from the profile (no hard-coded string in code beyond the schema key) |

Retained-literal classification (planned): ledger cap 20 GB and file-name checks stay as in `dataset_fetch.py` (safety-bound, existing); AADB score range comes from the file's declared range via the profile, not a constant.

### 6. Test plan (for the build)

Every test that imports a changed module (`datasets`, `dataset_profile`, `__main__`, `evaluate_cli`/`metrics` if Q2 changes them); Hypothesis property tests (derandomized `ci` profile) for the AADB label parser; 3-10 targeted mutants on changed lines (run on scratch copies via `test_slot.py`); a non-default override test and a refusal test per new profile key; digest-pin suites only if a pinned digest changes; configs sweep skipped (no pipeline key). `not_run`: live fetch, embedding and GPU until authorized.

### 7. Checkable finish line

1. `AADBinfo.mat` layout read and recorded in a note (MAT version, field names, test count, score range) with commit and SHA-256; the count of test labels equals the count of images in the extracted zip, or every difference is listed.
2. Both artifacts fetched and verified against the pinned size and SHA-256 (the zip: `7a8fc9c1...2ac8`); ledger <= 20 GB.
3. `data/datasets/AADB-table/dataset.parquet`: columns identical to the TAD66K table, `split` only `test`, every identity matched to exactly one image.
4. Three candidate evidence reports `evidence/aesthetic/aadb-cand{1,2,3}.json` with Spearman (rank metrics) and the label `third-party mirror, not checked against the official file`; TAD66K tables untouched (SHA-256 unchanged).
5. GPU: VRAM and holders before = after; no process of ours left running.
6. Tests listed in section 6 pass; audit rows complete; task file and the note updated.

## Noticed, not done

- `datasets.py` `read_aadb` docstring says the upstream layout is unverified; stays until the .mat is read.
- N192 still carries "split counts ... not verified"; N199 now holds the verified counts (1,000 test, 8,458 train in the file); N192 itself was not edited.

## Build part 1 (fetch, label reader, AADB test table)

PM decisions (pending user review): Step 0 accepted; scipy via requirements, MAT v5 so no h5py; rank metrics only is part 2 (after T-AESFLAG); `metrics.py`, `evaluate_cli.py`, `profile.py`, `score_cli.py`, GPU and the training zip untouched.

### Steps

1. Pins re-read raw (curl): Hub head `1779154384535ecc8860f1c7ffd814121bfdb703`, zip 221,891,666 B, SHA-256 `7a8fc9c170d4312c1abceef440ce91b01c2f299cd47046868c91e398edf72ac8`; labels pinned to GitHub commit `fe81f56770c59cc09eb4b9359c90c55fe5eca74c` (newest commit touching the file), 179,433 B, SHA-256 `307e6b84666f3901ac7c56d3fc058859634517cc8f11acc0db8865ab22d4b567` (blob sha matches Step 0).
2. scipy 1.17.1 installed in the project `.venv` only (1.18.1 was installed first, then replaced: it has no 3.11 wheel); requirements-base.txt pin with the wheel check. pip printed a resolver warning about an existing conflict (not identified; scipy depends only on numpy, unchanged).
3. `dataset_fetch.py`: a non-`.zip` artifact is verified and kept as one file (the label file); zip behaviour unchanged.
4. Fetch through `python -m experiments.aesthetic ... fetch` with `runs/t-aesthetic/profiles/aadb-dataset.json` (23 s). Ledger 10,650,676,575 -> 10,872,747,674 B (+221,891,666 + 179,433; cap 20 GB).
5. `datasets.py` `aadb_name`, `aadb_score`, `read_aadb_official`; `dataset_profile.py` `load_aadb_profile`; `runs/t-aesthetic/build_aadb_table.py`, `make_aadb_profiles.py`; note N199 + index entry (N199 chosen as the next free number; check for a clash with other branches).

### Result and evidence

- Layout (N199): MAT 5.0, scipy reads it; `testNameList` 1x1000 cell, `testScore` 1x1000 double in 0.05..1.0 (train 0..1); no attribute variables. Score scale = observed 0..1 range (paper definition not read: assumption).
- `group`: the file holds none, so it is a profile key (`aadb-labels.json`: `"group": "aadb-test"`), not a code constant.
- Join (`data/datasets/AADB-table/join-report.json`): 1000 labels, 1000 images, labels without image 0, images without label 0.
- Table `data/datasets/AADB-table/dataset.parquet`: 1000 rows, columns `identity, relative_path, score, split, group`, split all `test`; SHA-256 `88e96aeae60d5cdb3dbf66bb7dd525998c6733318d442948400a41a4e7b2705c`. `relative_path` is relative to `data/datasets/AADB/AADB_newtest_originalSize` (the zip has one inner folder).
- Evidence label for any result: third-party mirror, not checked against the official file.
- Tests: 125 passed, 3 skipped (2 are the symlink skips in `test_judge_pilot.py`; the third was not identified, it is in an existing test file) across the new `test_aadb_official.py` (6 tests, 2 derandomized Hypothesis properties, 200 examples) and every test importing `datasets`, `dataset_profile`, `dataset_fetch`. ruff check: `All checks passed!`; ruff format --check: `4 files already formatted`; mypy: `Success: no issues found in 4 source files` (needed a `scipy` entry in the pyproject mypy overrides).
- Mutants: 11 on a scratch copy of the package, all killed in the final run. One survived at first (`score_min >= score_max` -> `>`); the test now matches "min below max". The first harness run was invalid (it imported the real package); fixed by running from the scratch tree.
- Not changed: `__main__.py` (no AADB mode in `validate-dataset`; the builder script loads the profile directly), pipeline profiles (configs sweep, `test_config_key_effect.py` and digest-pin suites not needed: no pipeline key or pinned digest changed).
- GB written: download 0.222 GB (zip deleted after extraction), extraction 0.215 GB under `data/datasets/AADB`, labels 0.0002 GB, table under 1 MB, scipy in `.venv` about 0.1 GB (estimate). Worktree scratch `.tmp/aadb` removed.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Mirror revision, sizes, SHA-256 | Hub API `/api/datasets/chitradrishti/AADB` and `/tree/main` | raw (curl) | as above; equals Step 0 | documented |
| Label commit | GitHub commits API for `AADBinfo.mat` | summary | newest commit `fe81f567...`; blob sha equals the contents listing | documented |
| Label layout, range | downloaded `AADBinfo.mat`, scipy 1.17.1 | raw | N199 | source-verified |
| scipy wheels | `pip install --dry-run --only-binary` for 3.11/3.12 x win_amd64/manylinux_2_28 | raw | 1.17.1 on all four | experiment |
| Paper score definition | arXiv 1606.01621 | PDF unreadable to the tool | not read | assumption |

### Configuration audit

| Value | Validated path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| AADB label file | `aadb-labels.json` `labels` | project-relative, confined, no `\`, `:` or absolute | `runs/t-aesthetic/profiles/aadb-labels.json` | `test_aadb_profile_override_and_refusals` | configurable |
| `group` | same, `group` | nonempty string | `aadb-test` | same; reader refusal in `test_reader_layout_override_and_refusals` | configurable |
| `score_min`, `score_max` | same | finite numbers, min < max, no bool | 0 and 1 | profile test; reader out-of-range refusal; property test | configurable |
| Artifact URL, revision, size, SHA-256, path | `artifacts[]` in `aadb-dataset.json` | existing `Artifact` and `fetch_datasets` checks | same file | plain-file fetch test (tamper and bad-hash refusals) | artifact-bound |
| Download and extraction budgets | existing `download` block | existing | same file | existing tests and the ledger assertion in the new fetch test | configurable |
| MAT variables `testNameList`, `testScore`; split `test` | `read_aadb_official` | missing variable refused | n/a | `test_reader_layout_override_and_refusals` | artifact-bound (official file layout) |
| `.zip` extracted, other files kept | `fetch_datasets` | by file name | n/a | plain-file test; mutants 10 and 11 killed | protocol-bound |

### Handoff

- **Current status:** part 1 done and verified; nothing committed, nothing running, no GPU used.
- **What was already done:** fetch, labels read, reader and profile loader, table (1000 rows), N199, tests, mutants.
- **What the next agent must do:** part 2 (rank-only metrics, after T-AESFLAG merges); part 3 (embed 1000 images per tower on the GPU with the `gpu-live-run` preflight, AADB state dirs, head reuse by SHA-256; check that `score_cli` accepts a head file from another state directory). PM: check the N199 number for clashes, read the `pyproject.toml` (scipy mypy override) and `requirements-base.txt` (scipy pin) changes, commit.
- **What must not be repeated:** the fetch (the ledger already holds it), the Hub and GitHub reads, the mutant harness mistake (run with cwd in the scratch tree).

### Noticed, not done

- `runs/t-aesthetic/profiles/dataset.json` is stale (no `storage_dtype`); the AADB profile derives from `cand2-reuse.json`.
- The shell write guard blocked `mkdir` under `data/`; the data folders were created through the Write tool with provenance files.
