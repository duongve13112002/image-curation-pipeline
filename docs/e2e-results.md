# End-to-end results

These are historical dev-machine runs, not a production-quality guarantee. Smoke overlays are uncalibrated; their results must not be used as fitted thresholds. Counts refer to different populations and should not be added together. `—` means not recorded or not applicable, not zero. Citations point to the recorded evidence; the `runs/` records live in the main project checkout and are Git-ignored.

## Runs

`score` covers S0–S5, `route` S6–S7, and `decide` S8–S9. Review means export unless otherwise stated; apply was a dry run. Outcomes are kept / removed / uncertain / review, where recorded. An uncertain flag can overlap a keep.

| Date and run | Main commit | Input: images, folders, sources | Stages and VLM calls | Exit; manifest rows; outcomes |
|---|---|---|---|---|
| [2026-11-15 smoke](../tasks/active/T-E2E-SMOKE.md#L85) | — | [60 images, 2 sources](../tasks/active/T-E2E-SMOKE.md#L86); folder count — | score, route, decide, review, apply; [14 local, 0 paid](../tasks/active/T-E2E-SMOKE.md#L96) | [score 4, route/decide 0; 60 rows; 7 / 8 / — / 45](../tasks/active/T-E2E-SMOKE.md#L98) |
| [2026-11-17 smoke 3](../tasks/active/T-E2E-SMOKE-3.md#L16) | [`b36934d`](../tasks/active/T-E2E-SMOKE-3.md#L174) | 1,127 occurrences; [34 text-file concepts](../tasks/active/T-E2E-SMOKE-4.md#L39); folder and free-style sources | score, route, decide, review, apply; [364 local, 0 paid](../tasks/active/T-E2E-SMOKE-3.md#L95) | [score 4, route/decide 0; 1,127 outcomes; 1,003 / 124 / 1,003 / 20 sampled](../tasks/active/T-E2E-SMOKE-3.md#L174) |
| [2026-11-18 root-free](../tasks/active/T-ROOTFREE-SMOKE.md#L155) | [`ccb25fb`](../tasks/active/T-ROOTFREE-SMOKE.md#L155) | same smoke crawl | score, route, decide, review, apply; [351 local, 0 paid](../tasks/active/T-ROOTFREE-SMOKE.md#L75) | [score 4, route/decide 0; 1,127 outcomes; 1,003 / 124 / 827 / 20 sampled](../tasks/active/T-ROOTFREE-SMOKE.md#L155) |
| [2026-11-18 smoke 4](../tasks/active/T-E2E-SMOKE-4.md#L164) | [`91c6ee2`](../tasks/active/T-E2E-SMOKE-4.md#L164) | same smoke crawl | score, route, decide, review, apply; [351 local, 0 paid](../tasks/active/T-E2E-SMOKE-4.md#L80) | [score 4, route/decide 0; 1,127 outcomes; 1,003 / 124 / 827 / 20 sampled](../tasks/active/T-E2E-SMOKE-4.md#L83) |
| [2026-11-19/20 large held-out](../tasks/active/T-E2ELARGE.md#L60) | — | [10,045 label rows, 4 sources](../tasks/active/T-E2ELARGE.md#L62); folder count — | score, route, decide, review, apply; 9,252 paid route calls (`runs/e2elarge/run-record.md` line 28, local run record, Git-ignored) | score 4 (`runs/e2elarge/run-record.md` line 22, local run record, Git-ignored); 10,045 rows; 9,806 / 239 / 2,091 / 500 sampled after fitted replay (`runs/e2elarge/run-record.md` line 48, local run record, Git-ignored) |
| 2026-11-20 held-out review (`runs/e2elarge/run-record.md` line 64, local run record, Git-ignored) | — | same held-out population | review, import, repeated decide; 63 agent calls (`runs/e2elarge/run-record.md` line 69, local run record, Git-ignored), then 13 second-judge and 26 audit calls (`runs/e2elarge/run-record.md` line 112, local run record, Git-ignored), then 4 third-judge calls (`runs/e2elarge/run-record.md` line 126, local run record, Git-ignored); no new paid API calls | final: — / 311 / 1,627 / 27 awaiting agreement (`runs/e2elarge/run-record.md` line 128, local run record, Git-ignored); exit and manifest rows — |
| [2026-11-28 smoke 5](../tasks/active/T-E2E-SMOKE-5.md#L110) | [`e83ad701`](../tasks/active/T-E2E-SMOKE-5.md#L110) | same smoke crawl | score, route; [351 local, 0 paid](../tasks/active/T-E2E-SMOKE-5.md#L38) | score 4, route 0; no manifest or outcomes: decide not run |
| [2026-11-29 local calibration](../tasks/active/T-VLMLOCAL.md#L55) | — | [3 scenarios of 936 rows each](../tasks/active/T-VLMLOCAL.md#L55); folder count — | score, route, fit; [2,127 local, 0 paid](../tasks/active/T-VLMLOCAL.md#L59) | [score 4; fit not_run; no manifest](../tasks/active/T-VLMLOCAL.md#L156) |
| [2026-11-29 full-chain cloud smoke](../tasks/active/T-VLMLOCAL.md#L150) | — | same smoke crawl; [1,127 rows](../tasks/HANDOFF.md#L10) | reused score, route, decide, review, apply; [351 paid calls](../tasks/active/T-VLMLOCAL.md#L150) | route/decide 0; 1,127 rows; 1,003 / 124 / 532 / 51 exported, including audit |

Exit 4 in these score runs means recorded `not_run` stages or filters, not a successful run of those filters. Review sample counts are not the same as a review outcome count.

## Recall and quality

- Smoke 3 retained [661 of 661 keyed keeps](../tasks/active/T-ROOTFREE-SMOKE.md#L32); its monitoring sample contained [20 items](../tasks/active/T-E2E-SMOKE-3.md#L98).
- Before agent review, fitted held-out replay retained 7,791/7,791 correct keeps, with 0 wrong rejects (`runs/e2elarge/run-record.md` line 51, local run record, Git-ignored). After the final review, it retained 7,787/7,791 = 0.9995; 4 key-keep removals (`runs/e2elarge/run-record.md` line 128, local run record, Git-ignored). This recall uses the answer key's `expected_outcome`, which counts those four removals as wrong; the tag key counts them as correct removals. The second judge shares the verifier's provider family, a limitation of that review ([evidence](../tasks/active/T-E2EREV2.md#L34)).
- The held-out monitoring sample had 500 items (`runs/e2elarge/run-record.md` line 49, local run record, Git-ignored). Before review, [436/436 constructed off-topic images were kept with the wrong folder tag](../tasks/active/T-E2ELARGE.md#L70); this is a quality limitation of that configuration.
- The removal audit sampled [153 of 306 removals before the last review](../tasks/active/T-E2EREV2.md#L35). It was measurement only; it did not change decisions. Unsure counts against agreement, and missing thumbnails made some reasons unmeasurable (audit (`runs/e2elarge/held2-audit-report.md` line 3, local audit report, Git-ignored)).

Final held-out decision across all 10,045 label rows (`runs/e2elarge/run-record.md` lines 128–130, local run record, Git-ignored; `data/e2elarge-run/exports/latest.json` identifies the decide5 manifests). Shares are exact fractions; uncertain and awaiting-agreement rows overlap kept rows.

| Outcome | Rows | Share of 10,045 |
|---|---:|---:|
| Kept | 9,734 | 9,734/10,045 |
| Kept with `uncertain` (doubt kept) | 1,627 | 1,627/10,045 |
| Sent to review (decision outcome) | 0 | 0/10,045 |
| Removed | 311 | 311/10,045 |
| Awaiting agreement (`second_judge`) | 27 | 27/10,045 |

| Reason | Sampled / judged | Agree / disagree / unsure | Agreement; Wilson 95% |
|---|---:|---:|---|
| ANIMATED (`runs/e2elarge/held2-audit-report.md` line 7, local audit report, Git-ignored) | 25 / 25 | 0 / 0 / 25 | 0.0%; 0.0% to 13.3% |
| EXACT_DUP (`runs/e2elarge/held2-audit-report.md` line 8, local audit report, Git-ignored) | 25 / 25 | 25 / 0 / 0 | 100.0%; 86.7% to 100.0% |
| NEAR_DUP (`runs/e2elarge/held2-audit-report.md` line 9, local audit report, Git-ignored) | 25 / 25 | 25 / 0 / 0 | 100.0%; 86.7% to 100.0% |
| NON_IMAGE (`runs/e2elarge/held2-audit-report.md` line 10, local audit report, Git-ignored) | 16 / 16 | 0 / 0 / 16 | 0.0%; 0.0% to 19.4% |
| REVIEW_REJECT (`runs/e2elarge/held2-audit-report.md` line 11, local audit report, Git-ignored) | 25 / 25 | 25 / 0 / 0 | 100.0%; 86.7% to 100.0% |
| TRUNCATED (`runs/e2elarge/held2-audit-report.md` line 12, local audit report, Git-ignored) | 25 / 25 | 0 / 0 / 25 | 0.0%; 0.0% to 13.3% |
| ZERO_VARIANCE (`runs/e2elarge/held2-audit-report.md` line 13, local audit report, Git-ignored) | 12 / 12 | 12 / 0 / 0 | 100.0%; 75.8% to 100.0% |

No known-content hash list exists, so there is no hash screening; the NSFW model flags content for review ([R-009 record](../tasks/active/T-E2ELARGE.md#L117)).

## Resume and interruption

The first smoke was stopped during S2: [2 of 4 GPU shards had committed; resume wrote the other 2; a further rerun recomputed nothing](../tasks/active/T-E2E-SMOKE.md#L94). Smoke 4 also resumed [score and decide without recomputation](../tasks/active/T-E2E-SMOKE-4.md#L77).

The tree-mode budget stop and unchanged rerun are documented in [turn 3](../tasks/active/T-023-tree-mode.md#L215). In [turn 4](../tasks/active/T-023-tree-mode.md#L236), Ctrl-C returned exit 3 while the in-flight block committed; resume found 7 blocks committed and re-asked 0 pairs, then stopped at its 150-call budget. The order of individual blocks was not directly logged ([qualification](../tasks/active/T-023-tree-mode.md#L239)).

## Find the manifests

The Git-ignored `exports/latest.json` identifies the current Parquet manifest for a data root; it can change on a later `decide` ([run guide](run-guide.md#L161)). Recorded roots are:

- First smoke: `data/e2e-smoke/work/exports/latest.json` ([root](../tasks/active/T-E2E-SMOKE.md#L93)).
- Smoke 3, root-free and smoke 4: `data/t-e2e-smoke-3/work/exports/latest.json`, `data/t-rootfree-smoke/work/exports/latest.json`, `data/t-e2e-smoke-4/work/exports/latest.json` ([roots](../tasks/active/T-ROOTFREE-SMOKE.md#L27), [smoke 4](../tasks/active/T-E2E-SMOKE-4.md#L37)).
- Large held-out: `data/e2elarge-run/exports/latest.json` (root and final run (`runs/e2elarge/run-record.md` line 128, local run record, Git-ignored)).
- Cloud smoke: `data/t-vlmlocal-haiku/work/exports/latest.json` ([handoff](../tasks/HANDOFF.md#L10)).

These are historical locations, not a promise that every ignored artifact still exists. From the project root, inspect a pointer with PowerShell:

```powershell
Get-Content data/t-vlmlocal-haiku/work/exports/latest.json
```

## Not run and limits

Smoke 5 did not run decide, review export or apply: [local VLM calibration was needed](../tasks/active/T-E2E-SMOKE-5.md#L110). The later local calibration fit produced [no usable calibration entries](../tasks/active/T-VLMLOCAL.md#L61); the subsequent full chain used a paid cloud verifier instead. Earlier apply dry runs lacked check d because the CLI did not pass S8 inputs; the later held-out replay passed all checks (record (`runs/e2elarge/run-record.md` line 50, local run record, Git-ignored)). No `apply --execute` is claimed. Some run records do not state a main commit, folder count, exit code, or separate manifest row count; the table leaves those fields open.
