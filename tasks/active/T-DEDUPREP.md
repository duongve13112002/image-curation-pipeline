# T-DEDUPREP: representative election, chaining guard and dedup doc drift

Status: queued (decision 667, 2026-11-30). Owner: Codex worker. R-IDs: R-001, R-003, R-004, R-005, R-032, R-037.

## Source

An external reading of the repository, relayed by the user on 2026-11-30 and verified by the PM against `main` 73f1f9e4. The user approved the PM's proposal ("Làm theo đề xuất", decision 667).

## Verified findings

| ID | Finding | Evidence | Decision |
|---|---|---|---|
| D1 | The default election order ranks `folder_mode_first` before `not_rejected`, so a rejected or invalid folder copy (for example `TOO_SMALL`) is elected and the clean free-style copy becomes `duplicate`, which the export removes: the whole content leaves the dataset | `configs/curation.example.yaml:448`, `src/curation/flags/rep.py:50-56`, `src/curation/decision/policy.py:313-314`, `export.remove.outcomes` | 667 (a): `not_rejected` first in every example and fitted profile; docstring and docs say what the order guarantees |
| D2 | `resolution` ranks before `iqa`, so an upscaled copy beats a sharper original | `configs/curation.example.yaml:448` | 667 (c): experiment on gold upscale scenarios decides the order; no reorder before the evidence |
| D3 | The medoid check of the chaining guard runs only on components above `max_cluster_size`; a chain A~B~C under the cap merges A and C unchecked | `src/curation/dedup/clusters.py:103-131` | 667 (b): run the medoid check on every near-edge component of at least 3 contents |
| D4 | Saturation is counted per query, not per missed pair | `dedup.candidate_search.hash_k` comment, `hash_saturated` | P3, recall-safe (a missed merge keeps both images); record only |
| D5 | Dedup `runtime.cpu_workers: auto` uses `os.cpu_count()`, decode uses the cgroup-aware `detect_cpu_workers` | `src/curation/dedup/settings.py:122`, `src/curation/decode/settings.py:295-306` | 667: reuse the decode detector |
| D6 | Docs claim candidate concepts get the prototype feature; S6 passes `proto=None` for every candidate | `docs/stages/S3-concept-scores.md:13`, `src/curation/router/run.py:968-976` | 667: correct the doc to the code; implementing it is a separate experiment (needs an S6 refit) |
| D7 | Docs describe an English pivot query; the code has `name` and `name_and_description` only | `docs/stages/S2-gpu-pass.md:8`, `configs/curation.example.yaml:324` | 667: correct the doc; a pivot needs a translation model (S44: ask first) |
| D8 | `flags.v4` named in task files and notes while the code writes `flags.v5` | 17 mentions in `tasks/`, `docs/implementation-notes.md` | 667: correct live files; archived history stays verbatim |
| D9 | Example profile keys are `fit_from_*` / `design_required` sentinels | `configs/curation.example.yaml` | by design (R-004); no change |

Dedup fit context (`evidence/fit/t022b-clrun-fit-1/fit_evidence.md`): merge precision dev 2106/2127, test 1971/1988 (unlabelled pairs counted as false merges); true pairs merged dev 2106/3977, test 1971/4012; largest near-edge component at the fitted bounds 7 contents; `medoid_cosine_min` 0.7837 keeps 1824/1824 legitimate members on dev and test.
