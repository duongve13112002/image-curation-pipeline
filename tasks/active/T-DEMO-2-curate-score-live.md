# T-DEMO-2: first live `curate score` on the dev GPU

## Task brief

- **Task name:** T-DEMO-2: `python -m curation score` run for real on the dev GPU, on a simulated crawl (composed_crawl of the gold copy), the way the user will run it from `docs/run-guide.md`. R-IDs: R-040, R-031, R-029, R-004, R-037.
- **Responsible role:** dev in a run role (Claude Code worker). Model: Sonnet 5.5; effort not set by me.
- **Current status / progress line:** in progress; READY FOR GPU written below before the first GPU stage.
- **Expected output:** `runs/demo-2/` of the canonical project (Git-ignored): commands, overlays and hashes, stage outcomes, VRAM table, comparison with T-DEMO-1, R-029 hash check, `report.md`.
- **Constraints:** no `src/`, `configs/`, `tests/` change; no Git write; no `.secrets/`; no VLM, download, paid call, `apply --execute`.

### Configuration impact

None (a run). Scratch overlays under `.tmp/T-DEMO-2/` only repoint `input.sources` and `storage.data_root` / `storage.scratch.path` of the shipped `configs/curation.dev.smoke.yaml`; no threshold and no model key.

## Step 0 (run role: written, then continuing without waiting; decision 78; the brief fixes plan and budget)

**Facts.** `python -m curation score --profile P --project-root R --run-id ID`; the venv is the canonical `.venv`; `PYTHONPATH` is this worktree's `src`; models and gold live in the canonical project (`--project-root` = canonical). The approval gate refuses without an approval manifest (decision 172): recorded, not bypassed.
**Unknowns (ranked).** (1) Smoke slice: no documented way to make one; I copy whole concept folders of the crawl (at most 64 images) to a second source and use a separate `data_root`. (2) The builder builds `gold_baseline` too (scenarios are only disabled by overlay); needed by composed_crawl or not, I keep what it writes. (3) Whether `--project-root` canonical plus worktree-relative roots pass the containment rule (T-022a did).
**Plan.** build crawl, hash it, make slice; smoke `score`; read back; full `score`; second `score` (resume); compare with T-DEMO-1 on the same scenario; hash again; teardown.
**Finish line.** `runs/demo-2/report.md` covering every step, `resumed` on every stage of the second run, hashes identical, VRAM at baseline, no process left.

## Progress

- Build done: composed_crawl `sc-f786b53b9e4a4cb3`, 1124 images + 34 concept txt in 34 folders + 225 loose files (same scenario id and rows as T-DEMO-1); crawl hashed (1158 files); smoke slice 63 images in 5 folders; overlays load (`accepted at score level`).
- GPU baseline 0 of 8151 MiB, no compute process. **READY FOR GPU.**
- Smoke (63 images): exit 4, 70 s, peak 2846 MiB. Full (1124): exit 4, 167 s, peak 2974 MiB. Second `score`: every stage `resumed`, 2 s. Runs 1 and 2 started from a scratch cwd: S3 silently lost `info.txt` (relative input root resolved against cwd, `src/curation/storage/layer.py:389`); rerun from the project root fixed it (S3 recomputed, then `resumed` again). Crawl hashes identical (R-029). VRAM 0 MiB after every run. Full report: `runs/demo-2/report.md` (canonical project).

## Handoff

- **Current status:** done; nothing running; GPU at baseline (0 of 8151 MiB). Configuration audit: not applicable (no runtime change; overlays repoint only input source and roots; no threshold typed).
- **What was already done:** build, smoke, full run, resume (twice), answer-key comparison with T-DEMO-1 (S4 identical, S3 within 0.0001 after the cwd fix), R-029 hash check; all in `runs/demo-2/`. Worktree-local `.tmp/T-DEMO-2/data` (485 MB) and `data-smoke` kept for reuse.
- **What the next agent must do:** the PM decides the findings in report section "Run-guide and tool findings" (cwd resolution defect first; CLI per-stage rows and durations; slice and scenario-selector gap); delete the worktree's `.tmp/T-DEMO-2/` when no rerun is planned.
- **What must not be repeated:** starting `score` from a directory other than the project root; comparing S3 numbers of a run whose `keywords_source` is `folder_name` for every concept.
- **`not_run`:** route, review, decide, fit, VLM, apply; proof that S3 and S4 overlapped in time.
