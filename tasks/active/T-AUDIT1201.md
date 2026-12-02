# External-audit verification and root-cause work plan

## Step 0

Approved documentation compilation for R-001–R-009, R-029–R-032 and R-037; decisions 671 and 672. Unknowns are confined to the batch results’ stated limitations. Plan: reconcile outcomes, compile the index and counter-tests, group root causes by wave, and preserve each unchecked subclaim. Finish: 121 indexed findings and complete sections below. No new code judgement or experiment is implied.

Progress: all 15 batch files reconciled; latest executed follow-ups replace earlier rows. Root-cause assignments and unchecked scope are documented below.

## Summary

Counts use index.tsv `sev`, with AUD1 severity from its own finding text; `P?` remains unclassified. Batch result rows override the TSV. Passed counter-tests and GPU-unfeasible portions do not turn an unverified claim into a confirmed defect. “Failed” refers to the verifier’s assertion, which may encode a proposal rather than a requirement.

| Severity | Executed verdict | Experiment outcome | Count |
|---|---|---|---:|
| P0 | confirmed | failed | 1 |
| P0 | partly_confirmed | failed | 9 |
| P1 | confirmed | failed | 4 |
| P1 | partly_confirmed | failed | 24 |
| P1 | partly_confirmed | not_feasible+failed | 2 |
| P1 | partly_confirmed | not_feasible+passed | 1 |
| P1 | partly_confirmed | passed | 1 |
| P2 | confirmed | failed | 25 |
| P2 | needs_user | failed | 1 |
| P2 | partly_confirmed | failed | 41 |
| P2 | partly_confirmed | failed (two assertions) | 1 |
| P2 | partly_confirmed | mixed | 2 |
| P2 | partly_refuted | passed | 1 |
| P2 | unverified | skipped | 1 |
| P3 | confirmed | failed | 3 |
| P3 | confirmed | mixed | 1 |
| P3 | partly_confirmed | failed | 1 |
| P? | not_checked | not_feasible+passed | 1 |
| P? | partly_confirmed | failed (follow-up) | 1 |

Total: 121 findings. F-044: TSV confirmed/skipped, but av01 explicitly says predicted only and unverified. F-042: TSV unknown, av10 reports two failures. PF-020: initial av14 not-checked row was superseded by its follow-up failed experiment; TSV says mixed. F-022 and F-055 likewise use their later executed rows. In AUD1-06 the failed comment assertion and passed refusal are reported together as mixed. For PF-012, PF-014 and PF-015, `not_feasible` applies to GPU and the adjacent CPU result is separately recorded.

## Findings

File locations are those cited by the batch verifier; they are not re-inspected here. Reproduction paths name the worker batch and may reside in another audit worktree. Scenarios and caveats are quoted or condensed from the latest batch row.

| ID | Severity | Verdict | Outcome | Current code file:line | Reproduction | Scenario from batch result |
|---|---|---|---|---|---|---|
| F-001 | P1 | confirmed | failed | `src/curation/export/run.py:285` | `tests/audit_repro/av01/test_f_001.py` | A delayed old publisher replaces the pointer after a newer export commits. `export.run`: uncoordinated publication; **L**; acceptance **cpu, object**. |
| F-002 | P1 | partly_confirmed | failed | `src/curation/aesthetic/vlm_stage.py:115` | `tests/audit_repro/av03/test_f_002.py` | A changed original enters an aesthetic request under its old identity. Original reader, missing content verification; **M; CPU; none**. |
| F-003 | P1 | partly_confirmed | failed | `src/curation/cli/compose.py:935` | `tests/audit_repro/av03/test_f_003.py` | A committed parent-child relation is absent from S8 inputs. Decision composition, missing tree wiring; **M; CPU; none**. |
| F-004 | P1 | partly_confirmed | failed | `src/curation/decode/listing.py:159` | `tests/audit_repro/av03/test_f_004.py` | Changing roots with matching path, size and timestamp resumes the old decode. Decode resume, incomplete source identity; **M; CPU; none**. |
| F-005 | P1 | partly_confirmed | failed | `src/curation/flags/rep.py:50` | `tests/audit_repro/av04/test_f_005.py` | Folder priority elects a too-small copy ahead of a healthy copy. `flags.rep`: ordering; S; CPU; none identified. Election tested, downstream manifest not tested. |
| F-006 | P1 | partly_confirmed | failed | `src/curation/vlm/stage.py:517` | `tests/audit_repro/av10/test_f_006.py` | Request identity changes while calibration lookup remains valid; VLM / incomplete calibration identity; **L**, CPU; related F-010. Full adjudication and image re-encoding were not exercised. |
| F-007 | P2 | partly_confirmed | failed | `src/curation/concepts/inputs.py:107` | `tests/audit_repro/av04/test_f_007.py` | An empty S2 job list is refused. `concepts.inputs`: empty-population handling; M; CPU; none identified. Technical-only output and other variants were not tested. |
| F-008 | P2 | partly_confirmed | failed | `src/curation/fit/inputs.py:586` | `tests/audit_repro/av10/test_f_008.py` | The same-build guard blocks separate production records; fit inputs / production guard; **M**, CPU; none. Real production ingestion and calibration loader were not exercised. |
| F-009 | P2 | confirmed | failed | `src/curation/profile/load.py:220` | `tests/audit_repro/av10/test_f_009.py` | A typed threshold loads without fit evidence when there is no inheritance chain; profile / provenance bypass; **M**, CPU; related F-036. |
| F-010 | P2 | partly_confirmed | failed | `src/curation/aesthetic/head.py:44` | `tests/audit_repro/av10/test_f_010.py` | Different vector-producing settings project to the same head binding; aesthetic / incomplete vector identity; **L**, CPU and GPU for refit; related F-006. Other consumers and a committed record were not exercised. |
| F-011 | P2 | confirmed | failed | `src/curation/storage/authority.py:152` | `tests/audit_repro/av01/test_f_011.py` | An observer searches its own scratch directory for a live writer’s fence. `storage.authority`: fence identity resolution; **M**; acceptance **cpu**. |
| F-012 | P2 | partly_confirmed | failed | `src/curation/export/run.py:259` | `tests/audit_repro/av02/test_f_012.py` | Publication verification performs an unbounded file read; `export.run` whole-file materialization; L; CPU, object; none identified. The test double detects the current read but needs a streaming interface before it can serve as a complete post-fix acceptance test. |
| F-013 | P2 | confirmed | failed | `src/curation/probe/stage.py:121` | `tests/audit_repro/av09/test_f_013.py` | A content repeated across shards contributes twice. `probe.stage`: duplicate accumulation; **M / cpu / none**. |
| F-014 | P2 | partly_confirmed | failed | `src/curation/aesthetic/vlm_stage.py:122` | `tests/audit_repro/av11/test_f_014.py` | The aesthetic feeder omits the original path; the test does not yet exercise image preparation and adapter dispatch. `aesthetic.vlm_stage`: request construction |
| F-015 | P2 | confirmed | failed | `src/curation/apply/currency.py:209` | `tests/audit_repro/av11/test_f_015.py` | Identical manifest bytes select the first source before checking the requested source. `apply.currency`: selection |
| F-016 | P3 | confirmed | failed | `src/curation/concepts/discover.py:558` | `tests/audit_repro/av11/test_f_016.py` | Text wins over a conflicting CSV row without reporting their disagreement. `concepts.discover`: missing report |
| F-017 | P3 | confirmed | failed | `docs/stages/S9-export.md:7` | `tests/audit_repro/av11/test_f_017.py` | The document contradicts the `decide` chain’s S9 step. `docs`: stale run instructions |
| F-018 | P2 | confirmed | failed | `experiments/aesthetic/pipeline_vectors.py:37` | `tests/audit_repro/av09/test_f_018.py` | Uncommitted Parquet files supply the converted row. `pipeline_vectors`: missing committed-state validation; **L / cpu / none**. |
| F-019 | P2 | confirmed | failed | `src/curation/dedup/search.py:239` | `tests/audit_repro/av06/test_f_019.py` | Exact search ignores a selected GPU; `dedup.search`, single-device dispatch; **L**; **cpu, gpu**; none. |
| F-020 | P2 | partly_confirmed | failed | `src/curation/concepts/context.py:419` | `tests/audit_repro/av04/test_f_020.py` | Historical block order overrides a successful retry. `concepts.context`: cached-row authority; M; CPU; related to F-021. Producer and rerun were not exercised. |
| F-021 | P2 | partly_confirmed | failed | `src/curation/concepts/context.py:450` | `tests/audit_repro/av04/test_f_021.py` | Cached UTF-8 text cannot be encoded under ASCII. `concepts.context`: cached serialization validation; S–M; CPU; related to F-020. |
| F-022 | P2 | confirmed | failed | `src/curation/apply/execute.py:309` | `tests/audit_repro/av04/test_f_022.py` | A newer export attempt selects a different journal and leaves the old tomb unreconciled. Root cause: apply journal selection; **M**, CPU acceptance; no dependency identified. Export currentness was a test double; planning, execution and journal filesystem operations were real. |
| F-023 | P1 | confirmed | failed | `src/curation/apply/fsops.py:230` | `tests/audit_repro/av01/test_f_023.py` | A competitor replaces the placeholder before fallback publication; the publisher overwrites it. `apply.fsops`: non-atomic no-clobber fallback; **M**; acceptance **cpu**. |
| F-024 | P2 | confirmed | failed | `src/curation/gpu_pass/shard.py:361` | `tests/audit_repro/av06/test_f_024.py` | A later group replaces an earlier over-budget peak; `gpu_pass.shard`, lost peak aggregation; **M**; **cpu, gpu**; none. |
| F-025 | P2 | confirmed | failed | `src/curation/review/run.py:753` | `tests/audit_repro/av10/test_f_025.py` | Two available judge families produce only one verdict per batch; review runner / missing crosscheck scheduling; **L**, CPU; none. |
| F-026 | P2 | confirmed | failed | `src/curation/review/agent_settings.py:178` | `tests/audit_repro/av10/test_f_026.py` | Old failed attempts exhaust retries for the changed prompt; review runner / incomplete attempt identity; **S**, CPU; none. |
| F-027 | P2 | confirmed | failed | `src/curation/review/export.py:470` | `tests/audit_repro/av10/test_f_027.py` | An accepted partial agent file causes the unresolved item to be skipped on resume; review import/export / batch completion granularity; **M**, CPU; none. |
| F-028 | P2 | confirmed | failed | `src/curation/review/export.py:567` | `tests/audit_repro/av11/test_f_028.py` | Mixed second-judge rows exclude the union of prior families, leaving neither judge eligible. `review.export`: batching |
| F-029 | P2 | confirmed | failed | `src/curation/gpu_pass/environment.py:47` | `tests/audit_repro/av02/test_f_029.py` | A cache child can resolve outside the project; `gpu_pass.environment` incomplete containment; M; CPU; related to F-032. |
| F-030 | P2 | partly_confirmed | failed | `src/curation/fit/pairs.py:129` | `tests/audit_repro/av09/test_f_030.py` | NFC/casefold-equivalent strings compare unequal in the truth-to-label path. `fit.pairs`: inconsistent keyword identity; **M / cpu / none**. |
| F-031 | P2 | partly_confirmed | failed | `src/curation/profile/load.py:301` | `tests/audit_repro/av11/test_f_031.py` | Score mode refuses the context budget even when context generation is disabled. `profile`: mode ownership |
| F-032 | P2 | partly_confirmed | failed | `src/curation/profile/rules.py:1820` | `tests/audit_repro/av02/test_f_032.py` | Cache paths are omitted from writable-path overlap checks; `profile.rules` incomplete write-intent classification; M; CPU; related to F-029. |
| F-033 | P2 | confirmed | failed | `src/curation/gpu_pass/fetch.py:588` | `tests/audit_repro/av02/test_f_033.py` | A destination arriving during transfer is replaced; `gpu_pass.fetch` publication race; M; CPU, multinode; none identified. |
| F-034 | P2 | partly_confirmed | failed | `src/curation/ground_truth/voc_import.py:477` | `tests/audit_repro/av02/test_f_034.py` | A sidecar can be written into a protected input; `ground_truth.voc_import` incomplete destination validation; M; CPU; none identified. |
| F-035 | P2 | partly_confirmed | failed | `src/curation/dedup/groups.py:45` | `tests/audit_repro/av09/test_f_035.py` | The reader accepts the supplied changed-generation corpus when IDs match. `dedup.groups`: missing currentness binding; **M / cpu / none**. This is a caller experiment with storage and corpus doubles, not an end-to-end S2 rerun. |
| F-036 | P1 | partly_confirmed | failed | `src/curation/fit/probe.py:411` | `tests/audit_repro/av10/test_f_036.py` | Fitted cuts lack the tested provenance block; probe-fit publication / missing binding; **L**, CPU; related F-009. Full production adoption was not exercised. |
| F-037 | P1 | partly_confirmed | failed | `src/curation/aesthetic/head.py:169` | `tests/audit_repro/av03/test_f_037.py` | The head reader accepts an embedding from a superseded decode shard. Aesthetic reader, missing freshness validation; **M; CPU; none**. |
| F-038 | P2 | partly_confirmed | failed | `src/curation/profile/families.py:48` | `tests/audit_repro/av07/test_f_038.py` | An incompletely mapped profile can treat two Claude IDs as independent; the fallback is warned and authorized. Root: example profile, missing family mappings; fix **S**; acceptance **cpu**; related to F-076/F-077. |
| F-039 | P2 | partly_confirmed | failed | `src/curation/ground_truth/vlm_label_exclusions.py:187` | `tests/audit_repro/av07/test_f_039.py` | Two unrelated files can satisfy the evidence-count check. Root: exclusions import, unverified evidence provenance; fix **L**; acceptance **cpu**; related to F-076/F-077. |
| F-040 | P2 | partly_confirmed | failed | `src/curation/ground_truth/gold.py:185` | `tests/audit_repro/av07/test_f_040.py` | Production’s gold scanner ignores the tested mapping CSV, potentially separating equivalent concepts. Root: production gold scanning, incomplete metadata resolution; fix **M**; acceptance **cpu**; related to F-093. |
| F-041 | P2 | confirmed | failed | `src/curation/fit/cal_inputs.py:357` | `tests/audit_repro/av01/test_f_041.py` | Opening a calibration input creates storage records in the input root. `fit.cal_inputs`: writable open for read-only input; **S**; acceptance **cpu**. |
| F-042 | P2 | partly_confirmed | failed (two assertions) | `src/curation/fit/vlm_confirm.py:564` | `tests/audit_repro/av10/test_f_042.py` | Reservations collide and a refusal consumes a marker; confirmation / reservation identity and atomicity; **M**, CPU; none. Later task documentation requires reservation before answers are loaded, so the proposed move after answer inspection is not established as safe. |
| F-043 | P2 | partly_confirmed | failed | `src/curation/ground_truth/concept_review.py:290` | `tests/audit_repro/av07/test_f_043.py` | Reimport commits a new shard instead of resuming. Root: concept-pair import, missing resume check; fix **S**; acceptance **cpu**; related to F-076’s judge-metadata claim. |
| F-044 | P2 | unverified | skipped | `src/curation/profile/rules.py:1397` | `tests/audit_repro/av01/test_f_044.py` | Predicted, not executed: Dev-origin fit records lack the production containment check. `profile.rules`: derived-path containment; **S**; acceptance **cpu**. |
| F-045 | P2 | confirmed | failed | `src/curation/probe/settings.py:249` | `tests/audit_repro/av10/test_f_045.py` | Overlapping decision bands pass profile validation but are refused later by probe settings; profile / missing cross-field validation; **S**, CPU; none. |
| F-046 | P2 | partly_confirmed | failed | `src/curation/fit/probe.py:305` | `tests/audit_repro/av07/test_f_046.py` | A later NFC-equivalent occurrence silently replaces the earlier label and split. Root: probe label reader, duplicate-key overwrite; fix **S**; acceptance **cpu**; depends on none. |
| F-047 | P1 | confirmed | failed | `src/curation/decode/adopt.py:22` | `tests/audit_repro/av03/test_f_047.py` | Adoption retains a size flag computed under the previous threshold. Decode adoption, stale stored feature; **M; CPU; none**. |
| F-048 | P1 | partly_confirmed | failed | `src/curation/gpu_pass/stdio.py:35` | `tests/audit_repro/av05/test_f_048.py` | A dead worker’s pipe fails again on close; `gpu_pass.stdio`, teardown error handling; **S**; acceptance **cpu, gpu**; no known dependency. |
| F-049 | P2 | confirmed | failed | `src/curation/external.py:318` | `tests/audit_repro/av05/test_f_049.py` | A local sampler startup timeout cancels the pass; `external`, timeout classification; **S**; **cpu**; no known dependency. |
| F-050 | P2 | confirmed | failed | `src/curation/gpu_pass/modelstore.py:144` | `tests/audit_repro/av05/test_f_050.py` | An ordinary parallel failure masks a later cancellation; `gpu_pass.modelstore`, failure ranking; **S**; **cpu**; no known dependency. |
| F-051 | P2 | partly_confirmed | failed | `src/curation/decode/analyse.py:343` | `tests/audit_repro/av05/test_f_051.py` | Valid JPEG pixels are lost when auxiliary EXIF is malformed; `decode.analyse`, unguarded metadata processing; **M**; **cpu**; no known dependency. |
| F-052 | P2 | partly_confirmed | failed | `src/curation/decode/features.py:85` | `tests/audit_repro/av05/test_f_052.py` | Opaque palette images bypass color conversion; `decode.features`, ICC mode handling; **M**; **cpu**; no known dependency. |
| F-053 | P2 | partly_confirmed | failed | `src/curation/gpu_pass/shard.py:155` | `tests/audit_repro/av05/test_f_053.py` | A thumbnail exceeding Pillow’s active limit aborts preparation; `gpu_pass.shard`, incomplete decode exception handling; **M**; **cpu**; no known dependency. |
| F-054 | P1 | partly_confirmed | failed | `src/curation/concepts/tree/graph.py:108` | `tests/audit_repro/av04/test_f_054.py` | Review cannot see that edge through the contradiction result. `concepts.tree.graph`: incomplete contradiction provenance; M; CPU; none identified. Higher-tier tag behavior was not tested. |
| F-055 | P2 | partly_confirmed | failed | `src/curation/cli/compose.py:1031` | `tests/audit_repro/av04/test_f_055.py` | A valid concept-tree verdict is ignored by `review-import`. Root cause: CLI/import wiring; **M**, CPU acceptance; no dependency identified. Upstream tree readers and S8 inputs were test doubles. |
| F-056 | P2 | partly_confirmed | failed | `src/curation/flags/filters.py:276` | `tests/audit_repro/av03/test_f_056.py` | One suggestive detector emits reject despite the two-model setting. Flags, incomplete agreement rule; **M; CPU; none**. |
| F-057 | P2 | partly_confirmed | failed | `src/curation/concepts/context.py:945` | `tests/audit_repro/av11/test_f_057.py` | Cleanup filters by the new filename and leaves the old one. `concepts.context`: mirror cleanup and idempotency |
| F-058 | P2 | partly_confirmed | failed | `src/curation/concepts/worker.py:194` | `tests/audit_repro/av05/test_f_058.py` | A failed text task skips model cleanup; `concepts.worker`, failure-path lifecycle; **S**; **cpu, gpu**; no known dependency. |
| F-059 | P2 | partly_confirmed | mixed | `src/curation/dedup/clusters.py:140` | `tests/audit_repro/av05/test_f_059.py` | Reordering tied members changes the selected medoid; `dedup.clusters`, order-dependent tie-breaking; **M**; **cpu, gpu**; no known dependency. |
| F-060 | P2 | partly_confirmed | failed | `src/curation/probe/reader.py:40` | `tests/audit_repro/av06/test_f_060.py` | A digest loads the cross-source map; `probe.reader`, unnecessary materialization; **M**; **cpu**; none. Concurrent initialization remains unchecked. |
| F-061 | P2 | partly_confirmed | failed | `src/curation/probe/run.py:94` | `tests/audit_repro/av06/test_f_061.py` | An empty probe requires unavailable S4 state; `probe.run`, missing empty-input guard; **M**; **cpu, gpu**; overlaps F-069 on probe teardown. |
| F-062 | P1 | partly_confirmed | failed | `src/curation/cli/compose.py:847` | `tests/audit_repro/av03/test_f_062.py` | A changed S5 filter is rejected by the freshness check but accepted by the composed route reader. Routing composition, missing freshness validation; **M; CPU; none**. |
| F-063 | P1 | partly_confirmed | failed | `src/curation/decision/policy.py:717` | `tests/audit_repro/av03/test_f_063.py` | A reject plus two agent keeps remains in review and maps to removal. Decision policy, dissent handling; **S; CPU; none**. |
| F-064 | P1 | partly_confirmed | failed | `src/curation/vlm/stage.py:1238` | `tests/audit_repro/av03/test_f_064.py` | A budget stop after rerouting leaves an old chunk under a new extent. VLM stage, incomplete materialization on stop; **M; CPU; none**. |
| F-065 | P2 | partly_confirmed | failed | `src/curation/review/process.py:471` | `tests/audit_repro/av06/test_f_065.py` | Simulated reused POSIX group leader blocks recovery; `review.process`, process identity classification; **M**; **cpu**; none. |
| F-066 | P2 | partly_confirmed | failed | `src/curation/decision/policy.py:665` | `tests/audit_repro/av04/test_f_066.py` | Review verdict application bypasses the tag limit and accepts the stale empty verdict. `decision.policy`: verdict validation; S–M; CPU; none identified. Import and manifest paths were not tested. |
| F-067 | P2 | partly_confirmed | failed | `src/curation/vlm/client.py:608` | `tests/audit_repro/av06/test_f_067.py` | A changed thinking switch can reuse a probe identity; `vlm.client`, incomplete request hash; **M**; **cpu**; none. Fallback preflight remains unchecked. |
| F-068 | P1 | partly_confirmed | failed | `src/curation/storage/authority.py:189` | `tests/audit_repro/av01/test_f_068.py` | A claim from a simulated prior boot blocks admission after its recorded process exits. `storage.authority`: orphan-claim recovery; **L**; acceptance **cpu, object, multinode**. |
| F-069 | P2 | partly_confirmed | failed | `src/curation/cli/compose.py:762` | `tests/audit_repro/av06/test_f_069.py` | Eager S3 and S4 can share a wave; `cli.compose`, GPU scheduling; **M**; **cpu, gpu**; overlaps F-061 on probe teardown. |
| F-070 | P2 | confirmed | failed | `src/curation/aesthetic/vlm_stage.py:116` | `tests/audit_repro/av06/test_f_070.py` | A missing original image aborts request generation; `aesthetic.vlm_stage`, incomplete storage-error handling; **S**; **cpu, object**; none. |
| F-071 | P2 | partly_confirmed | failed | `src/curation/profile/records.py:29` | `tests/audit_repro/av11/test_f_071.py` | A row accepted by the production manifest checker fails the published JSON schema. `profile.records`: schema drift |
| F-072 | P2 | partly_confirmed | failed | `src/curation/apply/plan.py:241` | `tests/audit_repro/av01/test_f_072.py` | Quarantine destinations retain characters unsafe on supported filesystems. `apply.plan`: incomplete destination normalization; **M**; acceptance **cpu**. |
| F-073 | P2 | confirmed | failed | `src/curation/profile/rules.py:1847` | `tests/audit_repro/av01/test_f_073.py` | An input root nested inside scratch passes profile validation. `profile.rules`: one-direction overlap check; **M**; acceptance **cpu**. |
| F-074 | P2 | partly_confirmed | failed | `src/curation/profile/reads.py:29` | `tests/audit_repro/av04/test_f_074.py` | Worker changes invalidate the S8 identity. `profile` / `decision.settings`: hash scope; S–M; CPU; none identified. R-031 does not explicitly state that hashes must be minimal, and downstream apply refusal was not tested. |
| F-075 | P3 | confirmed | failed | `src/curation/storage/layer.py:910` | `tests/audit_repro/av02/test_f_075.py` | Returned shallow prefixes cannot be passed back to the listing API; `storage` prefix-format mismatch; S; CPU, object; none identified. |
| F-076 | P1 | partly_confirmed | failed | `src/curation/review/run.py:341` | `tests/audit_repro/av07/test_f_076.py` | A teacher’s model family can pass the agent-name exclusion check. Root: silver judge eligibility, family identity not compared; fix **M**; acceptance **cpu**; related to F-038/F-077. |
| F-077 | P1 | partly_confirmed | failed | `src/curation/ground_truth/review_truth.py:471` | `tests/audit_repro/av07/test_f_077.py` | Missing content identities are accepted as current. Root: review-truth evaluation, absent identity treated as a match; fix **M**; acceptance **cpu**; related to F-038/F-076. |
| F-078 | P1 | partly_confirmed | failed | `src/curation/fit/calibration.py:215` | `tests/audit_repro/av08/test_f_078.py` | Isotonic fitting accepts a single constant level. `fit.calibration`: degeneracy validation; S; CPU; none. Downstream adoption was not tested. |
| F-079 | P1 | partly_confirmed | failed | `src/curation/fit/combine.py:247` | `tests/audit_repro/av08/test_f_079.py` | A failed overlay update leaves replaced evidence in the caller-level transaction. `fit.combine`: rollback; M; CPU; none. The report and overlay failure are labelled doubles. |
| F-080 | P1 | partly_confirmed | failed | `src/curation/ground_truth/benchmarks.py:372` | `tests/audit_repro/av08/test_f_080.py` | PITA imports a real synthetic Parquet shard while another manifest shard is missing. `ground_truth.benchmarks`: incomplete manifest validation; M; CPU; none. |
| F-081 | P2 | confirmed | failed | `src/curation/ground_truth/build.py:454` | `tests/audit_repro/av08/test_f_081.py` | Identical bytes in differently named gold folders cross split sides. `ground_truth.split`: content grouping; M; CPU; none. |
| F-082 | P2 | partly_confirmed | failed | `src/curation/profile/load.py:70` | `tests/audit_repro/av02/test_f_082.py` | Initial profile-chain file can be read outside the root; `profile.load` initial-path containment; M; CPU; none identified. |
| F-083 | P2 | partly_confirmed | failed | `src/curation/ground_truth/keyword_agent_labels.py:497` | `tests/audit_repro/av08/test_f_083.py` | A recovered label cannot be written with the declared label schema. `ground_truth.keyword_agent_labels`: lost provenance; M; CPU; none. The API documents one-judge family re-resolution, so the asserted minimum-judge subclaim needs separate interpretation. |
| F-084 | P1 | confirmed | failed | `src/curation/embedding_eval/aigc_driver.py:264` | `tests/audit_repro/av08/test_f_084.py` | Unknown-origin examples are passed as negative training and dev labels. `embedding_eval.aigc_driver`: provenance leakage; S; CPU; none. Split and fit are labelled caller-test doubles. |
| F-085 | P1 | partly_confirmed | failed | `experiments/e2elarge/extras.py:496` | `tests/audit_repro/av08/test_f_085.py` | A misplaced image inherits folder keywords instead of its source-class label. `e2elarge.extras`: synthetic truth construction; M; CPU; none. |
| F-086 | P2 | partly_confirmed | failed | `src/curation/embedding_eval/aigc_fetch.py:94` | `tests/audit_repro/av08/test_f_086.py` | A dry run fails when its destination has not been created. `embedding_eval.aigc_fetch`: destination validation; M; CPU; none. |
| F-087 | P2 | partly_confirmed | failed | `src/curation/embedding_eval/aigc_driver.py:201` | `tests/audit_repro/av09/test_f_087.py` | The report hashes the ungrouped manifest. `aigc_driver`: evidence binding; **S / cpu / none**. The separate source-contamination claim was not experimentally checked. |
| F-088 | P2 | partly_confirmed | failed | `src/curation/embedding_eval/__main__.py:51` | `tests/audit_repro/av02/test_f_088.py` | Read-only export mutates its data root; export caller opens writable storage; M; CPU, object; none identified. |
| F-089 | P2 | partly_confirmed | failed | `experiments/aesthetic/vlm_pipeline.py:681` | `tests/audit_repro/av09/test_f_089.py` | Reversal loses the flag. Normal parser output uses a zero vector, which remains unscored; the claimed fabricated score was not established. `vlm_pipeline`: state preservation; **S / cpu / none**. |
| F-090 | P2 | confirmed | failed | `experiments/aesthetic/qjudger.py:116` | `tests/audit_repro/av09/test_f_090.py` | Booleans and fractional numbers become valid scores. `qjudger`: loose type coercion; **S / cpu / none**. |
| F-091 | P2 | partly_confirmed | failed | `experiments/aesthetic/pipeline_vectors.py:143` | `tests/audit_repro/av09/test_f_091.py` | Native processor settings crash; mixed-hash fixture is accepted, but its files are also uncommitted. `pipeline_vectors`: binding and currentness; **M / cpu / F-018**. |
| F-092 | P3 | partly_confirmed | failed | `src/curation/aesthetic/settings.py:6` | `tests/audit_repro/av11/test_f_092.py` | The module description is stale; the other documentary claims were not experimentally checked. `aesthetic.settings`: documentation drift |
| F-093 | P2 | partly_refuted | passed | `src/curation/ground_truth/gold.py:192` | `tests/audit_repro/av07/test_f_093.py` | The tested fallback keeps underscores as required; downstream claims were not tested. Root: `ground_truth.gold`, specified behavior; fix **none**; acceptance **cpu**; depends on none. |
| PF-001 | P0 | partly_confirmed | failed | `src/curation/concepts/compute.py:198` | `tests/audit_repro/av12/test_pf_001.py` | Five blocks each load the same population; `concepts.compute`, repeated scans; **L**, cpu/gpu/scale; dependencies: none identified. |
| PF-002 | P0 | partly_confirmed | failed | `src/curation/probe/stage.py:299` | `tests/audit_repro/av12/test_pf_002.py` | Two blocks reread one shard; `probe.stage`, repeated scans; **L**, cpu/gpu/scale; depends on F-036 as reported, not independently verified. |
| PF-003 | P0 | partly_confirmed | failed | `src/curation/concepts/kernels.py:94` | `tests/audit_repro/av12/test_pf_003.py` | Small top-k still sorts the full candidate space; `concepts.kernels`, full sort; **M**, cpu/gpu; dependencies: none identified. |
| PF-004 | P1 | partly_confirmed | failed | `src/curation/decode/digest.py:28` | `tests/audit_repro/av12/test_pf_004.py` | Projection hashing serializes every value; `decode.digest`, row-wise serialization; **L**, cpu/object; dependencies: none identified. The timing target is machine-dependent. |
| PF-005 | P0 | partly_confirmed | failed | `src/curation/storage/scratch.py:225` | `tests/audit_repro/av12/test_pf_005.py` | Five chunks repeatedly scan ten cached files; `storage.scratch`, repeated metadata scans; **L**, cpu/object; dependencies: none identified. |
| PF-006 | P0 | partly_confirmed | failed | `src/curation/vlm/ledger.py:278` | `tests/audit_repro/av12/test_pf_006.py` | Reservations revisit growing ledger history; `vlm.ledger`, repeated listings; **L**, cpu/object/multinode; dependencies: none identified. Any replacement must preserve the shared-budget protocol. |
| PF-007 | P0 | partly_confirmed | failed | `src/curation/dedup/pairs.py:99` | `tests/audit_repro/av12/test_pf_007.py` | At four billion nodes, a valid pair decodes to a negative index; `dedup.pairs`, integer overflow; **S** for overflow, **L** for the separate memory architecture claim; cpu/scale; dependencies: none identified. |
| PF-008 | P0 | partly_confirmed | failed | `src/curation/decision/run.py:162` | `tests/audit_repro/av12/test_pf_008.py` | Five shard lookups each examine all ten occurrences; `decision.run`, repeated global filtering; **L**, cpu/scale; dependencies: none identified. |
| PF-009 | P0 | partly_confirmed | failed | `src/curation/apply/plan.py:206` | `tests/audit_repro/av13/test_pf_009.py` | Apply planning grows with manifest size; `apply.plan` whole-input materialization; **L**; **cpu, scale**; related F-012. Other modules and reported RSS estimates were not measured. |
| PF-010 | P0 | confirmed | failed | `src/curation/vlm/images.py:122` | `tests/audit_repro/av13/test_pf_010.py` | Concurrent resized images serialize at encoding; `vlm.images` lock scope; **S**; **cpu**; no dependency identified. |
| PF-011 | P0 | partly_confirmed | failed | `src/curation/gpu_pass/adapters/_onnx_runtime.py:38` | `tests/audit_repro/av13/test_pf_011.py` | The session leaves inter-op configuration to ORT; `_onnx_runtime` resource configuration; **M**; **cpu, gpu**; no dependency identified. This does not establish actual oversubscription or slowdown. |
| PF-012 | P1 | partly_confirmed | not_feasible+passed | `src/curation/gpu_pass/adapters/onnx_detector.py:97` | `tests/audit_repro/av13/test_pf_012.py` | The blanket batch-one claim does not hold for dynamic graphs; CUDA memory enforcement and throughput remain unmeasured. `gpu_pass` provider and batching; **M**; **cpu, gpu**; related PF-011. |
| PF-013 | P1 | partly_confirmed | failed | `src/curation/gpu_pass/shard.py:348` | `tests/audit_repro/av13/test_pf_013.py` | Multi-group preparation cannot overlap the first group’s inference; `gpu_pass.shard` scheduling; **L**; **cpu, gpu**; no dependency identified. Model reload costs and GPU throughput were not measured. |
| PF-014 | P1 | partly_confirmed | not_feasible+failed | `src/curation/probe/solver.py:139` | `tests/audit_repro/av13/test_pf_014.py` | The solver extracts a host scalar every iteration; `probe.solver` synchronization; **M**; **cpu, gpu**; no dependency identified. CUDA synchronization cost and transfer claims remain unmeasured. |
| PF-015 | P1 | partly_confirmed | not_feasible+failed | `src/curation/dedup/search.py:187` | `tests/audit_repro/av13/test_pf_015.py` | Index admission can use almost the entire budget before FAISS scratch; `dedup.search` incomplete resource estimate; **M**; **cpu, gpu**; related F-019. Configured sharding exists; real multi-GPU behavior was not tested. |
| PF-016 | P1 | partly_confirmed | failed | `src/curation/decode/pool.py:120` | `tests/audit_repro/av14/test_pf_016.py` | Each completed decode answer starts a callback thread; `decode.pool`, per-item thread creation; **M**; **cpu**; none identified. Other claims in the finding remain unchecked. |
| PF-017 | P1 | partly_confirmed | passed | `src/curation/flags/run.py:201` | `tests/audit_repro/av14/test_pf_017.py` | The flags phase does not load its input twice; other proposed redundant work remains unchecked. Root cause, fix size and acceptance needs for the remaining claims are **not established**; none identified. |
| PF-018 | P1 | partly_confirmed | failed | `src/curation/profile/reads.py:349` | `tests/audit_repro/av14/test_pf_018.py` | Changing worker count invalidates completed S8 work; `profile.reads`, operational setting in result identity; **S**; **cpu**; overlaps **F-074**. Tree interruption and other resume claims remain unchecked. |
| PF-019 | P1 | partly_confirmed | failed | `src/curation/gpu_pass/shard.py:349` | `tests/audit_repro/av14/test_pf_019.py` | Main-only execution is an optimization proposal: S2 documentation currently specifies the same models for references. `gpu_pass.shard`, unnecessary work **if** main-only is adopted; **M**; **cpu, gpu**; relates to **PF-010, PF-013**. The red test expresses the proposal, not an established requirement. |
| PF-020 | P? | partly_confirmed | failed (follow-up) | `src/curation/concepts/compute.py:368` | `tests/audit_repro/av14/test_pf_020.py` | S3 performs nullable-float conversions per score row; `concepts.compute`, row-wise Python conversion. |
| PF-021 | P2 | partly_confirmed | failed | `src/curation/decode/features.py:173` | `tests/audit_repro/av14/test_pf_021.py` | S1 repeats conversion for one image; `decode.features`, repeated allocation; **M**; **cpu**; none identified. The test checks the proposed allocation target, not the claimed speedup or 1,000-image equivalence. |
| PF-022 | P? | not_checked | not_feasible+passed | `src/curation/storage/base.py:163` | `tests/audit_repro/av14/test_pf_022.py` | Target GPU library coexistence, Tensor Core behavior, object-store contention and nvJPEG performance require target hardware or storage; multiple modules, unmeasured performance/compatibility; fix size **unknown**; **gpu, object**; Gate 3. |
| AUD1-01 | P2 | confirmed | failed | `configs/curation.example.yaml:720` | `tests/audit_repro/av15/test_aud1_01.py` | One reject signal enters review without the uncertain flag. Group: decision/profile default; **S**, CPU; no dependencies. |
| AUD1-02 | P2 | confirmed | failed | `src/curation/concepts/tree/neighbors.py:132` | `tests/audit_repro/av15/test_aud1_02.py` | Below the cutoff, concept candidate discovery scores all concept pairs. Group: S3 search routing; **M**, CPU; related to 03. |
| AUD1-03 | P2 | confirmed | failed | `src/curation/concepts/refscores.py:233` | `tests/audit_repro/av15/test_aud1_03.py` | The reference-count cutoff selects exhaustive image/reference scoring regardless of image count. Group: S3 search routing; **M**, CPU; related to 02. |
| AUD1-04 | P2 | needs_user | failed | `src/curation/concepts/discover.py:590` | `tests/audit_repro/av15/test_aud1_04.py` | The supplied AGENTS rule requires splitting; R-013 explicitly says the fallback is never split. Group: discovery/requirement conflict; **S**, CPU; no dependencies. |
| AUD1-05 | P2 | partly_confirmed | mixed | `src/curation/dedup/search.py:222` | `tests/audit_repro/av15/test_aud1_05.py` | Decision 632 explicitly permits bounded exact S4 search; the profile comment misstates it. Group: S4 documentation; **S**, CPU; no dependencies. |
| AUD1-06 | P3 | confirmed | mixed | `configs/curation.example.yaml:651` | `tests/audit_repro/av15/test_aud1_06.py` | The comment promises a value refused under decision 624. Group: profile documentation; **S**, CPU; no dependencies. |

## Rebuttals and counter-tests

| ID | Counter-test and evidence | Follow-up |
|---|---|---|
| F-093 | `tests/audit_repro/av07/test_f_093.py` passed: the tested folder fallback preserves underscores, consistent with the cited requirements. Downstream propagation was not tested. | Keep as a regression; correct any documentation that misled the auditor. |
| F-059 | `tests/audit_repro/av05/test_f_059.py`: block-size counter-test passed for its fixture; the separate medoid-tie assertion failed. | Keep the passing case as a regression; correct any misleading documentation; resolve tie semantics before fixing. |
| PF-012 | `tests/audit_repro/av13/test_pf_012.py` passed: three dynamic-batch inputs used one session call. GPU memory and throughput claims remain unverified. | Keep as a regression; correct any misleading documentation; do not generalize to fixed-batch graphs. |
| PF-017 | `tests/audit_repro/av14/test_pf_017.py` passed: the tested S5 flags input was loaded once. Other claims remain unchecked. | Keep as a regression; correct any misleading documentation. |
| PF-022 | `tests/audit_repro/av14/test_pf_022.py` passed sequential ranged reads on CPU; it does not establish GPU or object-store behavior. | Keep as a regression; correct any misleading documentation. |
| AUD1-05 | `tests/audit_repro/av15/test_aud1_05.py`: bounded exact S4 search and its results passed; the profile-comment assertion failed. Decision 632 permits bounded exact S4 search. | Keep the counter-test as a regression; fix the misleading profile comment. |
| AUD1-06 | `tests/audit_repro/av15/test_aud1_06.py`: null refusal passed, but the profile comment incorrectly advertises null. | Keep the refusal as a regression; fix the misleading comment. |
| F-038 | `tests/audit_repro/av07/test_f_038.py` failed for incomplete example family mappings; decision 235 permits warned unmapped IDs, refuting a blanket prohibition on that fallback. | Preserve a regression for the allowed warning; correct misleading documentation if found. |
| F-089 | `tests/audit_repro/av09/test_f_089.py` failed on flag reversal, but normal parser output retains an unscored zero vector; the fabricated-score claim was not established. | Keep the normal-parser case as a regression; correct any misleading documentation. |
| PF-008 | `tests/audit_repro/av12/test_pf_008.py` failed on repeated Arrow filtering; the older whole-table Python-conversion claim is outdated according to the verifier’s source inspection. No separate counter-test was reported. | Add a regression for the currently observed path; correct any misleading documentation. |
| PF-001 | `tests/audit_repro/av12/test_pf_001.py` failed on repeated reads; the verifier reports that the current S3 documentation specifies a per-worker budget, contrary to the aggregate-budget subclaim. No separate budget counter-test was reported. | Retain the reading test as a regression after an agreed target; correct any misleading documentation and test an aggregate budget only if adopted. |

## Judgement items

| IDs | Evidence and question for PM |
|---|---|
| F-063 | The red test maps dissent to removal; existing review tests deliberately keep dissent queued. What should happen to dissenting panels and their manifest state? |
| F-068 | CPU simulation of a prior boot leaves a claim blocking admission; object-store and real reboot recovery were not run. What recovery authority and fencing protocol is acceptable? |
| F-069 | The test reports eager S3 and S4 can share a wave. Should their GPU work be ordered, and under which resource policy? |
| F-074, PF-018 | Worker count changes S8 identity; R-031 does not explicitly require minimal hashes. Should operational worker settings invalidate S8? |
| F-059 | Tied medoid selection changes with member order; block-size case passed on one fixture. Is deterministic tie-breaking required, and what is the canonical tie? |
| F-083 | The verifier did not establish whether the import minimum applies after decision-190 filtering. At which point must the minimum judge count apply? |
| F-042 | Cross-kind reservation collision and a marker remaining after local refusal were observed; later documentation requires reservation before loading answers. What atomic reservation order preserves that rule? |
| F-044 | File-symlink test skipped because the account lacked privilege. Arrange a permitted environment to execute it before deciding the defect. |
| PF-001–PF-022 | Performance red tests include audit-proposed counts or timing thresholds; some GPU and scale claims were not run. Which measurable budgets and baseline conditions should become acceptance requirements? PF-001's stage documentation specifies the host budget per worker. |
| PF-019 | Five configured model doubles ran for a selected-content reference job, while the S2 document specifies the same models for reference jobs. Should main-only reference execution become a requirement? |
| AUD1-04 | Supplied AGENTS folder-splitting rule conflicts with stored R-013 fallback wording; the test observed one unsplit keyword. Which rule controls, and which documents/tests should be aligned? |
| AUD1-05 | Decision 632 permits bounded exact S4 search, but the profile comment says never all pairs. Retain the decision and correct the comment, or change the requirement? |
| F-038 | Decision 235 allows unmapped family IDs with warning; the test found configured same-family IDs resolve differently. Should example mappings be completed while retaining the documented fallback? |

## Not verified here

The per-ID index below preserves the batch `Not checked` statements. Shared lines appear under each mentioned ID so that multi-ID caveats retain their context. A row’s narrower experiment and additional caveats are in Findings. Statements about execution describe the original verifier, not this compilation. Earlier superseded statements are explicitly marked in the source excerpts below.

**F-002:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-003:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-004:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-011:** [av01] F-068 object-store recovery and actual reboot/container replacement were not run; the CPU test simulates the prior boot identity. F-011 used a live claim in one process, not two processes.

**F-012:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-014:** [av11] F-014: valid unchanged JPEG through the adapter and the S7/context callers.

**F-016:** [av11] F-016: normalization-equivalent, description-only and disabled CSV-name cases.

**F-019:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-022:** [av04] F-055 was not tested with a committed S3 concept chain; F-022 was not tested with real S9 publication or historical undo.

**F-024:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-030:** [av09] **Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

**F-031:** [av11] F-031: role/backend variants and CLI preflight.

**F-033:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-034:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-035:** [av09] **Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

**F-037:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-039:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**F-040:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**F-043:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments. [av07] The first limiter-run pytest command reported **7 failed, 1 passed**; F-043 initially failed at the Windows path-length guard. After shortening its fixture, the limiter rerun failed at the intended attempt-ID assertion. Both commands used `--basetemp=.tmp\b\av07`; no GPU, network, downloads, paid calls or full suite were run.

**F-044:** [av01] F-044 needs a rerun on an account that can create file symlinks. No executed verdict is available.

**F-046:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**F-048:** [av05] F-048: complete retry-and-commit lifecycle and truncated pickle reader; multi-GPU execution.

**F-051:** [av05] F-051: malformed multi-frame TIFF; F-052: grayscale/CMYK alpha profiles; F-053: prefetcher exception path and actual shard outcome.

**F-052:** [av05] F-051: malformed multi-frame TIFF; F-052: grayscale/CMYK alpha profiles; F-053: prefetcher exception path and actual shard outcome.

**F-053:** [av05] F-051: malformed multi-frame TIFF; F-052: grayscale/CMYK alpha profiles; F-053: prefetcher exception path and actual shard outcome.

**F-055:** [av04] F-055 was not tested with a committed S3 concept chain; F-022 was not tested with real S9 publication or historical undo.

**F-056:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-057:** [av11] F-057: object-store repeat export, internal symlink and source-mode changes; the CPU test exercises the cleanup helper only.

**F-058:** [av05] F-058: actual GPU allocation and VRAM return. F-059: GPU search and the reported larger block-size counterexample.

**F-059:** [av05] F-058: actual GPU allocation and VRAM return. F-059: GPU search and the reported larger block-size counterexample.

**F-060:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-061:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-062:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-063:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-064:** [av03] Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.

**F-065:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-067:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-068:** [av01] F-068 object-store recovery and actual reboot/container replacement were not run; the CPU test simulates the prior boot identity. F-011 used a live claim in one process, not two processes.

**F-069:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-070:** [av06] **Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

**F-071:** [av11] F-071: decision schema and aesthetic-score variants.

**F-072:** [av01] F-072 prefix collisions and cross-platform plan equivalence were not tested; F-073’s actual scratch write was not tested.

**F-073:** [av01] F-072 prefix collisions and cross-platform plan equivalence were not tested; F-073’s actual scratch write was not tested.

**F-075:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-076:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**F-077:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**F-078:** [av08] F-078: end-to-end calibrator adoption and present-cut behavior.

**F-079:** [av08] F-079: same-run unconfirmed rerun and stale-key release with real profile loading.

**F-080:** [av08] F-080: stale crawl files, same-size replacement, and changed-stage-hash fit reads.

**F-081:** [av08] F-081: downstream `content_splits` error and pinned-split conflict.

**F-082:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-083:** [av08] F-083: stale family grouping and whether the import minimum applies after decision-190 filtering.

**F-084:** [av08] F-084: measured effect on pilot recall.

**F-085:** [av08] F-085: same-class misplaced-folder scenario.

**F-086:** [av08] F-086: short-read budget accounting, duplicate basenames, and plan-path containment.

**F-087:** [av09] **Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

**F-088:** [av02] F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.

**F-089:** [av09] **Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

**F-091:** [av09] **Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

**F-092:** [av11] F-092: Q-Judger operational claims and decision-ledger entries.

**F-093:** [av07] F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.

**PF-001:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised. [av12] Final test outcomes above came from the permitted test-slot runner: seven failures in the batch run and the revised PF-001 failure in a subsequent run. No production files were changed; Git shows the reproduction directory untracked.

**PF-002:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.

**PF-004:** [av12] The PF-004 threshold comes from the audit, not a verified project requirement; its result varies by machine. Several count assertions encode the audit’s proposed efficiency targets and may need redesign if a fix changes the caller interface.

**PF-005:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.

**PF-006:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.

**PF-007:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.

**PF-008:** [av12] PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.

**PF-009:** [av13] The audit’s extrapolated performance numbers and PF-009’s other named modules were not experimentally verified.

**PF-016:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-017:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-018:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-019:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-020:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-021:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

**PF-022:** [av14] **Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.

### Complete source excerpts and shared limitations

The earlier av04 missing-reproduction statement for F-055/F-022 is superseded by later executed rows. The earlier av14 PF-020 not-checked statement is superseded only for its later row-conversion experiment; the other subclaims remain unchecked.

#### av01

**Not checked**

- F-044 needs a rerun on an account that can create file symlinks. No executed verdict is available.
- F-068 object-store recovery and actual reboot/container replacement were not run; the CPU test simulates the prior boot identity. F-011 used a live claim in one process, not two processes.
- F-072 prefix collisions and cross-platform plan equivalence were not tested; F-073’s actual scratch write was not tested.
- Object-store integration, GPU, multi-node, lint, formatting and mutation tests were not run. The requested experiment batch remains incomplete. The reproduction directory is untracked; no runtime files were changed.

#### av02

**Not checked**

- F-082 verdict import and fit/combine CLI behavior; F-088 ledger counting, other export caller and path containment; F-034 child junction escape; F-012 decision-table memory growth; F-075 read-only and object backends; F-033 competing matching file and multinode behavior.
- The eight tests ran together through `test_slot.py`: **8 failed in 1.85 s**. No GPU, network, object-store or multinode experiment ran. All eight reproduction files are untracked; no runtime or configuration files were changed.
- The test scratch tree under `.tmp/b/av02` remains for the PM to purge.

#### av03

**Not checked**

- Full S8/S9 consequences for F-062, F-064, F-037 and F-003; review re-export for F-063; S7 and cache integration for F-002; info-reference roots for F-004; and F-056’s dual-detector weighting. The tests establish the narrower failures stated above.
- GPU, object-store, multi-node, paid and network execution: outside the brief. No runtime configuration changed; the configuration audit is not applicable.
- Tests ran through `test_slot.py` with the requested basetemp; all nine current reproduction files failed on the assertions listed. Git status: `tests/audit_repro/av03/` is untracked.
- Pytest scratch remains at `.tmp/b/av03`. Automatic execution-policy review rejected its recursive removal with the stated reason **“blocked by policy”**; cleanup was not retried.

#### av04

**Not checked**

- F-055 and F-022 need executable reproductions; no verdict is claimed for either.
- The partial reproductions above do not establish all variants or end-to-end acceptance requested in the brief.
- No GPU, object-store, multi-node, network, paid-call, or apply execution was run. The two pytest commands ran through `test_slot.py`: four failures in each command, all at the described behavior.
- Cleanup of `.tmp/b/av04` was blocked by the repository’s `write_guard` hook; it was not retried. Git status showed the new reproduction directory and an existing missing `.secrets/README.md`; that path was not modified.
**Not checked**

- F-055 was not tested with a committed S3 concept chain; F-022 was not tested with real S9 publication or historical undo.
- Both tests ran together through `test_slot.py`; no GPU, network, paid call or non-synthetic apply was used.

#### av05

**Not checked**

- F-048: complete retry-and-commit lifecycle and truncated pickle reader; multi-GPU execution.
- F-051: malformed multi-frame TIFF; F-052: grayscale/CMYK alpha profiles; F-053: prefetcher exception path and actual shard outcome.
- F-058: actual GPU allocation and VRAM return. F-059: GPU search and the reported larger block-size counterexample.
- GPU jobs, network, downloads and paid calls were prohibited. No runtime or configuration files changed; configuration audit is not applicable. Eight reproduction files are untracked.

#### av06

**Not checked:** F-060 concurrency; F-061 folder-source sentinel and GPU cancellation; F-065 real POSIX PID reuse; F-067 fallback preflight and ledger; F-069 lazy scheduling and live VRAM; F-070 object-store errors; F-019 automatic device discovery and live multi-GPU dispatch; F-024 remaining peak combinations and live VRAM. These need additional experiments or the prohibited hardware/object-store access. The reproductions ran through `test_slot.py` with the requested basetemp; their doubles are CPU contract evidence, not live GPU or process-reuse evidence.

#### av07

**Not checked**

- F-093’s downstream S3-to-manifest propagation; F-039’s containment and fit-consumer claims; F-040’s `info_root` and unlabelled-population claims; F-043’s judge overwrite and export exclusions; F-046’s path containment; F-076’s incomplete-panel import; F-077’s model-family counting. These need separate executable experiments.
- The first limiter-run pytest command reported **7 failed, 1 passed**; F-043 initially failed at the Windows path-length guard. After shortening its fixture, the limiter rerun failed at the intended attempt-ID assertion. Both commands used `--basetemp=.tmp\b\av07`; no GPU, network, downloads, paid calls or full suite were run.
- Eight reproduction files are untracked under `tests/audit_repro/av07/`. The batch remains **incomplete** until the unchecked claims receive experiments.

#### av08

**Not checked**

- F-078: end-to-end calibrator adoption and present-cut behavior.
- F-079: same-run unconfirmed rerun and stale-key release with real profile loading.
- F-080: stale crawl files, same-size replacement, and changed-stage-hash fit reads.
- F-081: downstream `content_splits` error and pinned-split conflict.
- F-083: stale family grouping and whether the import minimum applies after decision-190 filtering.
- F-084: measured effect on pilot recall.
- F-085: same-class misplaced-folder scenario.
- F-086: short-read budget accounting, duplicate basenames, and plan-path containment.
- These subclaims need further experiments; no GPU, network, download, or paid calls were run. Only the eight reproduction files were added; Git reports their directory as untracked.

#### av09

**Not checked:** F-087 excluded-source grouping; F-089 score-table provenance and artifact rehash; F-091 CLI wiring and mixed hashes among committed attempts; F-030 full builder-to-router path and comparison overrides; F-035 real committed S2-generation transition. These require further CPU fixtures; the tests above do not establish those claims. The final run through `test_slot.py` produced **12 assertion failures** in 2.70 seconds. Only the eight reproduction files were added; Git reports `tests/audit_repro/av09/` as untracked.

#### av10

**Not checked**

- The narrower probes and untested paths are identified in their rows. No GPU, object-store, multi-node, network, paid-call, full-suite, mutation, lint, or format checks were run.
- All experiments ran through `test_slot.py`; the final VLM test waited for a shared slot and then completed. Scoped Git status shows `tests/audit_repro/av10/` as untracked.
- Removal of the owned `.tmp/b/av10` test directory was blocked by the command policy; it remains. No retry was attempted.

#### av11

**Not checked**

- F-014: valid unchanged JPEG through the adapter and the S7/context callers.
- F-016: normalization-equivalent, description-only and disabled CSV-name cases.
- F-031: role/backend variants and CLI preflight.
- F-057: object-store repeat export, internal symlink and source-mode changes; the CPU test exercises the cleanup helper only.
- F-071: decision schema and aesthetic-score variants.
- F-092: Q-Judger operational claims and decision-ledger entries.
- GPU, network and object-store runs were outside the authorized scope. The nine tests were run together through the required limiter: **9 failed**. The worktree already showed a deleted `.secrets/README.md` and untracked reproduction directory before these edits; no Git-writing command was run.

#### av12

**Not checked**

- GPU memory, GPU throughput, real object-store behavior, multi-node behavior, and production-scale resource estimates: prohibited or infeasible in this task. The CPU probes do not establish the report’s projected costs or speedups.
- PF-001 aggregate host-budget defect: the current stage documentation specifies a per-worker budget. PF-002 cluster-map memory; PF-005 footer reads and connection pools; PF-006 orphan sweeping, authority and answer loading; PF-007 corpus peak memory; PF-008 S6 and global-table memory were not independently exercised.
- The PF-004 threshold comes from the audit, not a verified project requirement; its result varies by machine. Several count assertions encode the audit’s proposed efficiency targets and may need redesign if a fix changes the caller interface.
- Final test outcomes above came from the permitted test-slot runner: seven failures in the batch run and the revised PF-001 failure in a subsequent run. No production files were changed; Git shows the reproduction directory untracked.

#### av13

Not checked:

- GPU runs, multi-GPU throughput and VRAM, large-scale RSS, object storage, network, downloads and paid calls were outside the brief’s authorization.
- The audit’s extrapolated performance numbers and PF-009’s other named modules were not experimentally verified.
- Tests ran sequentially through `test_slot.py` with the requested base temp. The seven reproduction files are untracked; no runtime or configuration files were changed.

#### av14

**Not checked:** PF-020’s vectorization claims; PF-016’s frame, timer and herd claims; PF-017’s other subclaims; PF-018’s interruption and scale claims; PF-019’s overlap and multi-node claims; PF-021’s speedups and output equivalence; PF-022’s target-hardware and object-store concerns. No GPU, network, object-store or multi-node experiment was run. Cleanup of `.tmp/b/av14` was blocked by the workspace write guard and was not retried.
**Not checked:** The reported speedups, memory savings, 100,000-row equivalence, and GPU precision claims. S6 currently batches calibrator predictions in [run.py:1068](D:/Project_github/image-curation-pipeline/.tmp/worktrees/av2/src/curation/router/run.py:1068); this experiment does not establish the finding’s claimed S6 speedup. The pytest scratch directory remains under `.tmp/b/av14b`.

#### av15

**Not checked:** GPU, object-store, multi-node and scale acceptance were outside this CPU-only brief. Lint and formatting were not run. Cleanup of the owned `.tmp/b/av15` and `.tmp/av15` scratch directories was blocked by the command hook; no retry was made. The six reproduction files are untracked; no runtime or profile files were changed.

Global: this compilation ran no tests, lint, formatting, mutations, GPU jobs, paid calls, downloads, web calls, object-store or multi-node experiments. Existing verifier tests and doubles are evidence only to their stated scope. Configuration audit: not applicable; no runtime, configuration or profile edits. Noticed, not done: no independent code review or re-judgement was requested.

## Fix plan

Replaces the compiled report's `Fix tasks` section (67 proposed tasks `T-AF-1`..`T-AF-67`, referred to below only as source tasks `src n`) with 26 merged tasks `T-AF-01`..`T-AF-26`. Verdicts are not re-judged; every ID, file:line, red-test path and outcome is taken from the Findings table above; nothing is invented. Configuration impact: not applicable (documentation only; no source, `configs/` or profile change).

**How to read a task.** Red tests live in `tests/audit_repro/<batch>/` of the audit worktree that holds the batch (checked by listing directory names only): `av1`: av01 av05 av09 av13; `av2`: av02 av06 av10 av14; `av3`: av03 av07 av11 av15; `av4`: av04 av08 av12. The audit worktrees are untracked, so a builder must first copy the listed tests into its own worktree (the PM owns that step). `not_run` plans name what cannot run on this CPU-only machine; a CPU double is never live evidence (AGENTS section 7).

**Grouping.** Tasks merge IDs that share files or a root cause, in the audit's wave order. Moves against the compiled grouping: F-012 sits with F-001 (same file `export/run.py`); F-033 with the apply no-clobber race F-023; F-017, F-092 and AUD1-06 ride with the tasks that touch their area; F-010 sits with the aesthetic experiments; judgement-gated items are kept apart from ungated ones wherever the files allow.

**Estimates (hours, an estimate, not a measurement).** The compiled report estimated one builder plus one review per source task: its 66 estimable source tasks sum to 816–1428 hours (src 65 not estimable). That scale does not fit builder turns of 2–6 hours. The per-task estimate below is mine and assumes the red tests already exist: S 0.5 h, M 1 h, L 2.5 h per ID using the batch size labels (S/M counted as M; IDs without a label counted as M: F-014 F-015 F-016 F-017 F-028 F-031 F-057 F-071 F-092 PF-017 PF-020 PF-022; PF-007 counted as S, its separate memory-architecture claim excluded), plus 1 h for configuration audit, targeted mutants and the task file. Tasks above 6 h are marked; the builder's Step 0 may split them along the file groups shown.

**Frozen work.** T-QWENPARITY, T-NDCONFIRM and T-A3A16 (worktrees `qwp`, `ndcf`, `a316`): overlap with any file below is `unknown`; the report carries no file list for them and those worktrees were not opened. The PM compares their changed files with the `Files` lines before dispatch.

### Wave 1: storage, publication and containment

**T-AF-01: Storage access correctness: live fence lookup, prefix round trip, read-only opens**
- Wave: 1. IDs (4): F-011, F-075, F-041, F-088.
- Source tasks merged (compiled report): src 1, src 2, src 8.
- Files touched: `src/curation/storage/authority.py:152` (F-011); `src/curation/storage/layer.py:910` (F-075); `src/curation/fit/cal_inputs.py:357` (F-041); `src/curation/embedding_eval/__main__.py:51` (F-088).
- Red tests to turn green: `av01/test_f_011.py`, `av02/test_f_075.py`, `av01/test_f_041.py`, `av02/test_f_088.py`.
- Acceptance: cpu, object. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-02 (`src/curation/storage/authority.py`).
- Risk class: high-risk; fence identity and read-only input roots are containment/lock behaviour; two reviewers.
- Estimate: about 4.0 h (estimate).

**T-AF-02: Storage orphan-claim recovery after a prior boot**
- Wave: 1. IDs (1): F-068.
- Source tasks merged (compiled report): src 1.
- Files touched: `src/curation/storage/authority.py:189` (F-068).
- Red tests to turn green: `av01/test_f_068.py`.
- Acceptance: cpu, object, multinode. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`; multinode: `not_run` here; two processes, then two hosts, share one store prefix after user authorization; the CPU contract test is only a stand-in.
- Depends on: T-AF-01 (same file `storage/authority.py`); judgement F-068 defines the recovery authority and fencing protocol.
- Same files as (cannot run in parallel with): T-AF-01 (`src/curation/storage/authority.py`).
- Risk class: high-risk; claim recovery and fencing decide who may write; two reviewers.
- Estimate: about 3.5 h (estimate).
- **blocked on judgement F-068.**

**T-AF-03: Export publication: pointer serialization, bounded verification read, S9 run documentation**
- Wave: 1. IDs (3): F-001, F-012, F-017.
- Source tasks merged (compiled report): src 3, src 52, src 59.
- Files touched: `src/curation/export/run.py:285` (F-001); `src/curation/export/run.py:259` (F-012); `docs/stages/S9-export.md:7` (F-017).
- Red tests to turn green: `av01/test_f_001.py`, `av02/test_f_012.py`, `av11/test_f_017.py`.
- Acceptance: cpu, object. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`.
- Depends on: T-AF-01 (the compiled report names storage authority fencing as the dependency of F-001); coordinate with T-AF-02, whether it is required is unknown; F-012 needs a streaming interface in its test double (the compiled report put F-012 in the performance wave; it shares `export/run.py` with F-001, so it is placed here).
- Same files as: none.
- Risk class: high-risk; publication race on the export pointer (evidence binding); two reviewers.
- Estimate: about 7.0 h (estimate); above 6 h, may split at Step 0.

**T-AF-04: Apply and model-fetch publication: no-clobber, journal recovery, source selection, destination names**
- Wave: 1. IDs (5): F-022, F-023, F-033, F-015, F-072.
- Source tasks merged (compiled report): src 4, src 5, src 7.
- Files touched: `src/curation/apply/execute.py:309` (F-022); `src/curation/apply/fsops.py:230` (F-023); `src/curation/gpu_pass/fetch.py:588` (F-033); `src/curation/apply/currency.py:209` (F-015); `src/curation/apply/plan.py:241` (F-072).
- Red tests to turn green: `av04/test_f_022.py`, `av01/test_f_023.py`, `av02/test_f_033.py`, `av11/test_f_015.py`, `av01/test_f_072.py`.
- Acceptance: cpu, multinode. multinode: `not_run` here; two processes, then two hosts, share one store prefix after user authorization; the CPU contract test is only a stand-in.
- Depends on: T-AF-03 (the report names a shared publication protocol; its strength is unknown).
- Same files as (cannot run in parallel with): T-AF-24 (`src/curation/apply/plan.py`).
- Risk class: high-risk; no-clobber publication and quarantine destinations act on the user's files; two reviewers.
- Estimate: about 6.0 h (estimate).

**T-AF-05: Protected path, cache and sidecar containment**
- Wave: 1. IDs (4): F-029, F-032, F-073, F-034.
- Source tasks merged (compiled report): src 6, src 9.
- Files touched: `src/curation/gpu_pass/environment.py:47` (F-029); `src/curation/profile/rules.py:1820` (F-032); `src/curation/profile/rules.py:1847` (F-073); `src/curation/ground_truth/voc_import.py:477` (F-034).
- Red tests to turn green: `av02/test_f_029.py`, `av02/test_f_032.py`, `av01/test_f_073.py`, `av02/test_f_034.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none.
- Same files as: none.
- Risk class: high-risk; containment of writable paths; two reviewers.
- Estimate: about 5.0 h (estimate).

**T-AF-06: Profile loader hardening: initial-file containment, fit-evidence bypass, mode ownership, manifest schema drift**
- Wave: 1. IDs (4): F-082, F-009, F-031, F-071.
- Source tasks merged (compiled report): src 9, src 30, src 51.
- Files touched: `src/curation/profile/load.py:70` (F-082); `src/curation/profile/load.py:220` (F-009); `src/curation/profile/load.py:301` (F-031); `src/curation/profile/records.py:29` (F-071).
- Red tests to turn green: `av02/test_f_082.py`, `av10/test_f_009.py`, `av11/test_f_031.py`, `av11/test_f_071.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none (F-009 is related to F-036 in T-AF-18).
- Same files as: none.
- Risk class: high-risk; initial-path containment and provenance bypass; two reviewers.
- Estimate: about 5.0 h (estimate).

### Wave 2: recall-first and stage freshness

**T-AF-07: Reader freshness and content identity (aesthetic and dedup)**
- Wave: 2. IDs (6): F-002, F-014, F-070, F-037, F-035, F-092.
- Source tasks merged (compiled report): src 11, src 15, src 52.
- Files touched: `src/curation/aesthetic/vlm_stage.py:115` (F-002); `src/curation/aesthetic/vlm_stage.py:122` (F-014); `src/curation/aesthetic/vlm_stage.py:116` (F-070); `src/curation/aesthetic/head.py:169` (F-037); `src/curation/dedup/groups.py:45` (F-035); `src/curation/aesthetic/settings.py:6` (F-092).
- Red tests to turn green: `av03/test_f_002.py`, `av11/test_f_014.py`, `av06/test_f_070.py`, `av03/test_f_037.py`, `av09/test_f_035.py`, `av11/test_f_092.py`.
- Acceptance: cpu, object. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-22 (`src/curation/aesthetic/head.py`).
- Risk class: high-risk; content and generation identity binding of embeddings and originals; two reviewers.
- Estimate: about 6.5 h (estimate); above 6 h, may split at Step 0.

**T-AF-08: S1 and S5 recall-first facts: decode resume and adoption, representative election, two-signal agreement, doubt default**
- Wave: 2. IDs (6): F-004, F-047, F-005, F-056, AUD1-01, AUD1-06.
- Source tasks merged (compiled report): src 11, src 12, src 13, src 14, src 52.
- Files touched: `src/curation/decode/listing.py:159` (F-004); `src/curation/decode/adopt.py:22` (F-047); `src/curation/flags/rep.py:50` (F-005); `src/curation/flags/filters.py:276` (F-056); `configs/curation.example.yaml:720` (AUD1-01); `configs/curation.example.yaml:651` (AUD1-06).
- Red tests to turn green: `av03/test_f_004.py`, `av03/test_f_047.py`, `av04/test_f_005.py`, `av03/test_f_056.py`, `av15/test_aud1_01.py`, `av15/test_aud1_06.py` (mixed: one failing assertion, one passing counter-test).
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-19 (`configs/curation.example.yaml`).
- Risk class: standard; recall-first path (R-001); F-004 source identity is binding-adjacent, the reviewer may escalate.
- Estimate: about 5.5 h (estimate).

**T-AF-09: Decision-chain wiring: concept tree into S8 and review-import, S5 filter freshness**
- Wave: 2. IDs (4): F-003, F-062, F-054, F-055.
- Source tasks merged (compiled report): src 12, src 14, src 41.
- Files touched: `src/curation/cli/compose.py:935` (F-003); `src/curation/cli/compose.py:847` (F-062); `src/curation/concepts/tree/graph.py:108` (F-054); `src/curation/cli/compose.py:1031` (F-055).
- Red tests to turn green: `av03/test_f_003.py`, `av03/test_f_062.py`, `av04/test_f_054.py`, `av04/test_f_055.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-15 (`src/curation/cli/compose.py`).
- Risk class: standard; wiring and freshness; no containment or lifecycle change.
- Estimate: about 5.0 h (estimate).

**T-AF-10: Decision policy dissent and verdict validity, S8 operational hash scope**
- Wave: 2. IDs (4): F-063, F-066, F-074, PF-018.
- Source tasks merged (compiled report): src 13, src 17, src 44.
- Files touched: `src/curation/decision/policy.py:717` (F-063); `src/curation/decision/policy.py:665` (F-066); `src/curation/profile/reads.py:29` (F-074); `src/curation/profile/reads.py:349` (PF-018).
- Red tests to turn green: `av03/test_f_063.py`, `av04/test_f_066.py`, `av04/test_f_074.py`, `av14/test_pf_018.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: PM answers on F-063 and on F-074/PF-018.
- Same files as: none.
- Risk class: standard; recall path (R-001); the reviewer may escalate.
- Estimate: about 4.0 h (estimate).
- **blocked on judgement F-063, F-074, PF-018.**

**T-AF-11: VLM request and calibration identity, reroute materialization**
- Wave: 2. IDs (3): F-006, F-064, F-067.
- Source tasks merged (compiled report): src 16, src 31.
- Files touched: `src/curation/vlm/stage.py:517` (F-006); `src/curation/vlm/stage.py:1238` (F-064); `src/curation/vlm/client.py:608` (F-067).
- Red tests to turn green: `av10/test_f_006.py`, `av03/test_f_064.py`, `av06/test_f_067.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none.
- Same files as: none.
- Risk class: high-risk; calibration and request identity binding (R-006); two reviewers.
- Estimate: about 5.5 h (estimate).

**T-AF-12: Empty and duplicate population handling (concepts and probe)**
- Wave: 2. IDs (5): F-007, F-061, F-013, F-060, F-045.
- Source tasks merged (compiled report): src 18, src 34, src 50.
- Files touched: `src/curation/concepts/inputs.py:107` (F-007); `src/curation/probe/run.py:94` (F-061); `src/curation/probe/stage.py:121` (F-013); `src/curation/probe/reader.py:40` (F-060); `src/curation/probe/settings.py:249` (F-045).
- Red tests to turn green: `av04/test_f_007.py`, `av06/test_f_061.py`, `av09/test_f_013.py`, `av06/test_f_060.py`, `av10/test_f_045.py`.
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: none; F-061 overlaps F-069 (T-AF-15) on probe teardown.
- Same files as (cannot run in parallel with): T-AF-23 (`src/curation/probe/stage.py`).
- Risk class: standard; population edge cases.
- Estimate: about 5.5 h (estimate).

### Wave 3: GPU and worker lifecycle, decode edges

**T-AF-13: Worker teardown, cancellation and timeout classification; decode metadata and colour edges**
- Wave: 3. IDs (7): F-048, F-049, F-050, F-058, F-065, F-051, F-052.
- Source tasks merged (compiled report): src 19, src 20, src 21, src 24.
- Files touched: `src/curation/gpu_pass/stdio.py:35` (F-048); `src/curation/external.py:318` (F-049); `src/curation/gpu_pass/modelstore.py:144` (F-050); `src/curation/concepts/worker.py:194` (F-058); `src/curation/review/process.py:471` (F-065); `src/curation/decode/analyse.py:343` (F-051); `src/curation/decode/features.py:85` (F-052).
- Red tests to turn green: `av05/test_f_048.py`, `av05/test_f_049.py`, `av05/test_f_050.py`, `av05/test_f_058.py`, `av06/test_f_065.py`, `av05/test_f_051.py`, `av05/test_f_052.py`.
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-25 (`src/curation/decode/features.py`).
- Risk class: high-risk; process and worker lifecycle (stdio teardown, cleanup on failure, process-group identity); two reviewers.
- Estimate: about 6.0 h (estimate).

**T-AF-14: GPU device dispatch, peak accounting and oversize thumbnails**
- Wave: 3. IDs (3): F-019, F-024, F-053.
- Source tasks merged (compiled report): src 21, src 22.
- Files touched: `src/curation/dedup/search.py:239` (F-019); `src/curation/gpu_pass/shard.py:361` (F-024); `src/curation/gpu_pass/shard.py:155` (F-053).
- Red tests to turn green: `av06/test_f_019.py`, `av06/test_f_024.py`, `av05/test_f_053.py`.
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: the compiled report names a 'GPU scheduling decision'; the only matching judgement item is F-069 (T-AF-15); whether it gates this task is unknown.
- Same files as (cannot run in parallel with): T-AF-19 (`src/curation/dedup/search.py`); T-AF-25 (`src/curation/dedup/search.py`); T-AF-26 (`src/curation/gpu_pass/shard.py`).
- Risk class: high-risk; GPU device selection and VRAM accounting; two reviewers.
- Estimate: about 5.5 h (estimate).

**T-AF-15: GPU stage ordering (S3/S4 wave) and medoid tie stability**
- Wave: 3. IDs (2): F-069, F-059.
- Source tasks merged (compiled report): src 23, src 25.
- Files touched: `src/curation/cli/compose.py:762` (F-069); `src/curation/dedup/clusters.py:140` (F-059).
- Red tests to turn green: `av06/test_f_069.py`, `av05/test_f_059.py` (mixed: one failing assertion, one passing counter-test).
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: PM answers on F-069 and F-059.
- Same files as (cannot run in parallel with): T-AF-09 (`src/curation/cli/compose.py`).
- Risk class: high-risk; GPU scheduling lifecycle; two reviewers.
- Estimate: about 3.0 h (estimate).
- **blocked on judgement F-069, F-059.**

### Wave 4: folder names, model families, fit and pilot data

**T-AF-16: Ground truth and pilot dataset: folder metadata conflict, gold mapping, benchmark completeness, splits, provenance leakage**
- Wave: 4. IDs (8): F-016, F-040, F-080, F-081, F-084, F-085, F-087, F-086.
- Source tasks merged (compiled report): src 26, src 36, src 37, src 47.
- Files touched: `src/curation/concepts/discover.py:558` (F-016); `src/curation/ground_truth/gold.py:185` (F-040); `src/curation/ground_truth/benchmarks.py:372` (F-080); `src/curation/ground_truth/build.py:454` (F-081); `src/curation/embedding_eval/aigc_driver.py:264` (F-084); `experiments/e2elarge/extras.py:496` (F-085); `src/curation/embedding_eval/aigc_driver.py:201` (F-087); `src/curation/embedding_eval/aigc_fetch.py:94` (F-086).
- Red tests to turn green: `av11/test_f_016.py`, `av07/test_f_040.py`, `av08/test_f_080.py`, `av08/test_f_081.py`, `av08/test_f_084.py`, `av08/test_f_085.py`, `av09/test_f_087.py`, `av08/test_f_086.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none.
- Same files as (cannot run in parallel with): T-AF-19 (`src/curation/concepts/discover.py`).
- Risk class: high-risk; provenance leakage and report evidence binding (R-007); two reviewers.
- Estimate: about 8.0 h (estimate); above 6 h, may split at Step 0.

**T-AF-17: Silver-judge independence and review-truth currency**
- Wave: 4. IDs (4): F-076, F-077, F-043, F-039.
- Source tasks merged (compiled report): src 28, src 45, src 46.
- Files touched: `src/curation/review/run.py:341` (F-076); `src/curation/ground_truth/review_truth.py:471` (F-077); `src/curation/ground_truth/concept_review.py:290` (F-043); `src/curation/ground_truth/vlm_label_exclusions.py:187` (F-039).
- Red tests to turn green: `av07/test_f_076.py`, `av07/test_f_077.py`, `av07/test_f_043.py`, `av07/test_f_039.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: related to F-038 in T-AF-19; the report keeps decision 235 (warned fallback) permitted.
- Same files as (cannot run in parallel with): T-AF-21 (`src/curation/review/run.py`).
- Risk class: high-risk; judge-family independence and content-identity binding (R-007); two reviewers.
- Estimate: about 6.0 h (estimate).

**T-AF-18: Fit pipeline: label identity, provenance block, input guard, calibration degeneracy, overlay rollback**
- Wave: 4. IDs (6): F-030, F-046, F-036, F-008, F-078, F-079.
- Source tasks merged (compiled report): src 29, src 30, src 32, src 33.
- Files touched: `src/curation/fit/pairs.py:129` (F-030); `src/curation/fit/probe.py:305` (F-046); `src/curation/fit/probe.py:411` (F-036); `src/curation/fit/inputs.py:586` (F-008); `src/curation/fit/calibration.py:215` (F-078); `src/curation/fit/combine.py:247` (F-079).
- Red tests to turn green: `av09/test_f_030.py`, `av07/test_f_046.py`, `av10/test_f_036.py`, `av10/test_f_008.py`, `av08/test_f_078.py`, `av08/test_f_079.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: none (F-009 in T-AF-06 is related to F-036).
- Same files as: none.
- Risk class: high-risk; fit evidence provenance and transactional rollback (R-004); two reviewers.
- Estimate: about 7.5 h (estimate); above 6 h, may split at Step 0.

**T-AF-19: Judgement-gated alignments: folder-name fallback, bounded exact S4 comment, family mappings, confirmation reservations, judge minimum**
- Wave: 4. IDs (5): F-042, F-083, AUD1-04, AUD1-05, F-038.
- Source tasks merged (compiled report): src 27, src 28, src 35, src 46, src 52.
- Files touched: `src/curation/fit/vlm_confirm.py:564` (F-042); `src/curation/ground_truth/keyword_agent_labels.py:497` (F-083); `src/curation/concepts/discover.py:590` (AUD1-04); `src/curation/dedup/search.py:222` (AUD1-05); `configs/curation.example.yaml:430` (AUD1-05; listed by the compiled Fix tasks); `src/curation/profile/families.py:48` (F-038); example profile family mappings (F-038; file not cited by the report: unknown).
- Red tests to turn green: `av10/test_f_042.py`, `av08/test_f_083.py`, `av15/test_aud1_04.py`, `av15/test_aud1_05.py` (mixed: one failing assertion, one passing counter-test), `av07/test_f_038.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: PM answers on all five items; each sub-item can start when its own item is answered.
- Same files as (cannot run in parallel with): T-AF-08 (`configs/curation.example.yaml`); T-AF-14 (`src/curation/dedup/search.py`); T-AF-16 (`src/curation/concepts/discover.py`); T-AF-25 (`src/curation/dedup/search.py`).
- Risk class: standard; reassess after the judgement: F-042 reservation atomicity is lock-like.
- Estimate: about 4.5 h (estimate).
- **blocked on judgement F-042, F-083, AUD1-04, AUD1-05, F-038.**

### Wave 5: provenance, review crosscheck, schema and docs

**T-AF-20: Concepts S3: cached rows, serialization, mirror cleanup, candidate search routing**
- Wave: 5. IDs (5): F-020, F-021, F-057, AUD1-02, AUD1-03.
- Source tasks merged (compiled report): src 38, src 39, src 40.
- Files touched: `src/curation/concepts/context.py:419` (F-020); `src/curation/concepts/context.py:450` (F-021); `src/curation/concepts/context.py:945` (F-057); `src/curation/concepts/tree/neighbors.py:132` (AUD1-02); `src/curation/concepts/refscores.py:233` (AUD1-03).
- Red tests to turn green: `av04/test_f_020.py`, `av04/test_f_021.py`, `av11/test_f_057.py`, `av15/test_aud1_02.py`, `av15/test_aud1_03.py`.
- Acceptance: cpu, object. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`.
- Depends on: none.
- Same files as: none.
- Risk class: standard; cache and search-routing correctness (R-030 no brute force).
- Estimate: about 6.0 h (estimate).

**T-AF-21: Review crosscheck scheduling, eligible batching, retry identity, partial-file resume**
- Wave: 5. IDs (4): F-025, F-026, F-027, F-028.
- Source tasks merged (compiled report): src 42, src 43.
- Files touched: `src/curation/review/run.py:753` (F-025); `src/curation/review/agent_settings.py:178` (F-026); `src/curation/review/export.py:470` (F-027); `src/curation/review/export.py:567` (F-028).
- Red tests to turn green: `av10/test_f_025.py`, `av10/test_f_026.py`, `av10/test_f_027.py`, `av11/test_f_028.py`.
- Acceptance: cpu. No `not_run` item: CPU only.
- Depends on: T-AF-17 (the compiled report names model-family mapping and judge eligibility; same file `review/run.py`).
- Same files as (cannot run in parallel with): T-AF-17 (`src/curation/review/run.py`).
- Risk class: standard; review runner correctness; no containment or lifecycle change.
- Estimate: about 6.0 h (estimate).

**T-AF-22: Aesthetic vector identity and experiment scripts**
- Wave: 5. IDs (5): F-018, F-091, F-089, F-090, F-010.
- Source tasks merged (compiled report): src 31, src 48, src 49.
- Files touched: `experiments/aesthetic/pipeline_vectors.py:37` (F-018); `experiments/aesthetic/pipeline_vectors.py:143` (F-091); `experiments/aesthetic/vlm_pipeline.py:681` (F-089); `experiments/aesthetic/qjudger.py:116` (F-090); `src/curation/aesthetic/head.py:44` (F-010).
- Red tests to turn green: `av09/test_f_018.py`, `av09/test_f_091.py`, `av09/test_f_089.py`, `av09/test_f_090.py`, `av10/test_f_010.py`.
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: F-018 precedes F-091; F-010 shares `aesthetic/head.py` with T-AF-07.
- Same files as (cannot run in parallel with): T-AF-07 (`src/curation/aesthetic/head.py`).
- Risk class: standard; experiment scripts and one identity hash; F-010 refit needs GPU acceptance.
- Estimate: about 8.0 h (estimate); above 6 h, may split at Step 0.

### Wave 6: performance

**T-AF-23: Population scan repetition (S3, probe, decision, S5) and S3 row conversion**
- Wave: 6. IDs (6): PF-001, PF-003, PF-020, PF-002, PF-017, PF-008.
- Source tasks merged (compiled report): src 53, src 54, src 58, src 65, src 67.
- Files touched: `src/curation/concepts/compute.py:198` (PF-001); `src/curation/concepts/kernels.py:94` (PF-003); `src/curation/concepts/compute.py:368` (PF-020); `src/curation/probe/stage.py:299` (PF-002); `src/curation/flags/run.py:201` (PF-017); `src/curation/decision/run.py:162` (PF-008).
- Red tests to turn green: `av12/test_pf_001.py`, `av12/test_pf_003.py`, `av14/test_pf_020.py`, `av12/test_pf_002.py`, `av14/test_pf_017.py` (passing counter-test: keep as regression, no red test), `av12/test_pf_008.py`.
- Acceptance: cpu, gpu, scale. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in; scale: `not_run` here; bounded synthetic scale run with budgets the PM approves under the performance judgement; no number is claimed before it runs.
- Depends on: judgement PF-001–PF-022 (performance budgets and baseline conditions); PF-002 reports a dependency on F-036 (T-AF-18), not independently verified; T-AF-12 (same file `probe/stage.py`).
- Same files as (cannot run in parallel with): T-AF-12 (`src/curation/probe/stage.py`).
- Risk class: standard; performance refactor with equivalence tests.
- Estimate: about 11.5 h (estimate); above 6 h, may split at Step 0 (seam: `concepts/` PF-001, PF-003, PF-020 versus `probe/`, `flags/`, `decision/` PF-002, PF-017, PF-008).
- **blocked on judgement PF-001–PF-022 (performance budgets and baseline conditions); PF-001 documentation specifies a per-worker host budget.**

**T-AF-24: Storage scale: scratch metadata scans, ledger listings, apply planning memory**
- Wave: 6. IDs (3): PF-005, PF-006, PF-009.
- Source tasks merged (compiled report): src 56, src 59.
- Files touched: `src/curation/storage/scratch.py:225` (PF-005); `src/curation/vlm/ledger.py:278` (PF-006); `src/curation/apply/plan.py:206` (PF-009).
- Red tests to turn green: `av12/test_pf_005.py`, `av12/test_pf_006.py`, `av13/test_pf_009.py`.
- Acceptance: cpu, object, multinode, scale. object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`; multinode: `not_run` here; two processes, then two hosts, share one store prefix after user authorization; the CPU contract test is only a stand-in; scale: `not_run` here; bounded synthetic scale run with budgets the PM approves under the performance judgement; no number is claimed before it runs.
- Depends on: judgement PF-001–PF-022 (performance budgets and baseline conditions); T-AF-04 (same file `apply/plan.py`); PF-009 is related to F-012 (T-AF-03); any ledger replacement must preserve the shared-budget protocol.
- Same files as (cannot run in parallel with): T-AF-04 (`src/curation/apply/plan.py`).
- Risk class: high-risk; shared multi-node budget protocol (PF-006); two reviewers.
- Estimate: about 8.5 h (estimate); above 6 h, may split at Step 0 (seam: PF-005 and PF-006 versus PF-009).
- **blocked on judgement PF-001–PF-022 (performance budgets and baseline conditions).**

**T-AF-25: Decode and dedup hot paths: digest serialization, per-answer threads, array allocation, pair overflow, FAISS admission**
- Wave: 6. IDs (5): PF-004, PF-016, PF-021, PF-007, PF-015.
- Source tasks merged (compiled report): src 55, src 57, src 63, src 64, src 67.
- Files touched: `src/curation/decode/digest.py:28` (PF-004); `src/curation/decode/pool.py:120` (PF-016); `src/curation/decode/features.py:173` (PF-021); `src/curation/dedup/pairs.py:99` (PF-007); `src/curation/dedup/search.py:187` (PF-015).
- Red tests to turn green: `av12/test_pf_004.py`, `av14/test_pf_016.py`, `av14/test_pf_021.py`, `av12/test_pf_007.py`, `av13/test_pf_015.py`.
- Acceptance: cpu, gpu, object, scale. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in; object: `not_run` here; run the same red test plus one real-store smoke on a user-supplied object-store profile after the user authorizes it; evidence under `runs/`; scale: `not_run` here; bounded synthetic scale run with budgets the PM approves under the performance judgement; no number is claimed before it runs.
- Depends on: judgement PF-001–PF-022 (performance budgets and baseline conditions); T-AF-13 (`decode/features.py`), T-AF-14 and T-AF-19 (`dedup/search.py`).
- Same files as (cannot run in parallel with): T-AF-13 (`src/curation/decode/features.py`); T-AF-14 (`src/curation/dedup/search.py`); T-AF-19 (`src/curation/dedup/search.py`).
- Risk class: standard; throughput and a 64-bit index decode; PF-007 overflow is a correctness defect and may be released alone.
- Estimate: about 7.0 h (estimate); above 6 h, may split at Step 0.
- **blocked on judgement PF-001–PF-022 (performance budgets and baseline conditions); PF-004's timing target is machine-dependent.**

**T-AF-26: GPU and VLM throughput: group preparation, reference jobs, solver sync, ORT threads, batching check, image encoding lock**
- Wave: 6. IDs (6): PF-013, PF-019, PF-014, PF-011, PF-012, PF-010.
- Source tasks merged (compiled report): src 60, src 61, src 62, src 66.
- Files touched: `src/curation/gpu_pass/shard.py:348` (PF-013); `src/curation/gpu_pass/shard.py:349` (PF-019); `src/curation/probe/solver.py:139` (PF-014); `src/curation/gpu_pass/adapters/_onnx_runtime.py:38` (PF-011); `src/curation/gpu_pass/adapters/onnx_detector.py:97` (PF-012); `src/curation/vlm/images.py:122` (PF-010).
- Red tests to turn green: `av13/test_pf_013.py`, `av14/test_pf_019.py`, `av13/test_pf_014.py`, `av13/test_pf_011.py`, `av13/test_pf_012.py` (passing counter-test: keep as regression, no red test), `av13/test_pf_010.py`.
- Acceptance: cpu, gpu. gpu: `not_run` here; one smoke run on the dev machine after user authorization, `nvidia-smi` baseline before and VRAM back to baseline after (AGENTS section 8); the CPU double test is only a stand-in.
- Depends on: judgement PF-001–PF-022 (performance budgets and baseline conditions) and PF-019; T-AF-14 (same file `gpu_pass/shard.py`).
- Same files as (cannot run in parallel with): T-AF-14 (`src/curation/gpu_pass/shard.py`).
- Risk class: standard; throughput; GPU effects unmeasured.
- Estimate: about 8.0 h (estimate); above 6 h, may split at Step 0 (seam: `shard.py` PF-013, PF-019 versus the rest).
- **blocked on judgement PF-001–PF-022 (performance budgets and baseline conditions); PF-019.**

### IDs left out of every task

- F-044 (P2, unverified): the file-symlink test needs an account that can create symlinks; no executed verdict exists. It is judgement item F-044. If the PM wants it, add it to T-AF-05 (same file `profile/rules.py:1397`) as a conditional sub-item after the test has run.
- F-093 (P2, partly_refuted): counter-test passed; the folder fallback keeps underscores as the requirement says. No fix; keep `av07/test_f_093.py` as a regression.
- PF-022 (P?, not_checked): needs target GPU hardware and object storage (Gate 3); fix size unknown; the CPU sequential-read counter-test passed. No fix task; keep `av14/test_pf_022.py` as a regression.

### Dispatch order

File conflicts above and the dependency lines decide the order; at most 4 tasks run at once. High-risk tasks need two reviewers each, so reviewer capacity may lower the number in flight. The list is a rolling schedule: start the next task of the lowest open step as soon as a slot frees and its predecessors are merged.

1. **First parallel group (4):** T-AF-01, T-AF-05, T-AF-06, T-AF-08. No dependencies, no shared files among them, no judgement gate.
2. **Next, as slots free:** T-AF-07, T-AF-09, T-AF-11 at once (no dependencies, no shared files among them); T-AF-03 as soon as T-AF-01 is merged.
3. **Then:** T-AF-04 (after T-AF-03), T-AF-12, T-AF-13, T-AF-14.
4. **Then:** T-AF-16, T-AF-17, T-AF-18, T-AF-20; after them T-AF-21 (after T-AF-17) and T-AF-22 (after T-AF-07).
5. **Judgement-gated, dispatch the moment the PM answers and the file predecessors are merged:** T-AF-02 (after T-AF-01), T-AF-10, T-AF-15 (after T-AF-09 and T-AF-12), T-AF-19 (after T-AF-08, T-AF-14 and T-AF-16, which share files with it).
6. **Last, after the performance judgement and the file predecessors:** T-AF-23 (after T-AF-12, T-AF-18), T-AF-24 (after T-AF-04), T-AF-25 (after T-AF-13, T-AF-14, T-AF-19), T-AF-26 (after T-AF-14).

### Coverage check

IDs placed: 118; left out: 3 (F-044, F-093, PF-022); judgement-blocked: 8 tasks (T-AF-02, T-AF-10, T-AF-15, T-AF-19, T-AF-23, T-AF-24, T-AF-25, T-AF-26) holding 32 IDs. Tasks: 26 (waves 1–6: 6/6/3/4/3/4); high-risk: 15 (T-AF-01 to T-AF-07, T-AF-11, T-AF-13 to T-AF-18, T-AF-24; count: 15). Source tasks: 67 merged; 66 appear in a task, src 10 (F-044 only) is left out with its ID. Each placed ID appears in exactly one task (checked by a read-only script over the Findings table and the source tasks; the script is not retained).

Judgement items to tasks: F-063 and F-074/PF-018: T-AF-10; F-068: T-AF-02; F-069 and F-059: T-AF-15; F-042, F-083, AUD1-04, AUD1-05, F-038: T-AF-19; PF-001–PF-022: T-AF-23 to T-AF-26 (PF-018 sits in T-AF-10); PF-019: T-AF-26; F-044: left out.

## PM re-check of P0 and P1 rows

- Executed: the PM reran every batch av01-av15 on the same bytes as the verifier; every outcome matched (109 red reproductions failed as reported; the counter-tests of F-093, PF-017, the CPU parts of PF-012 and PF-022 and the block-size part of F-059 passed).
- Read at code level by the PM on 2026-12-02: PF-010 (P0, confirmed): `src/curation/vlm/images.py:65-74` holds one process-wide `threading.RLock` for the whole `_pixel_limit` block, and `:122-134` decodes, transposes, resizes and encodes inside it, so concurrent image preparation is serialized. PF-007 (P0, partly confirmed): `src/curation/dedup/pairs.py:99` packs a pair as `a * n + b` in int64 and `:106` decodes it with `//` and `%`, which overflows once `n` exceeds about 3.04e9 nodes.
- Not read at code level by the PM: the other P0 rows (PF-001, PF-002, PF-003, PF-005, PF-006, PF-008, PF-009, PF-011) and the P1 rows. Their executed reproductions are the evidence; each builder confirms the root cause at code level in its Step 0 before any fix (S31), and a disagreement goes back to the PM.
- Red tests: kept under `.tmp/auditv/repro-avNN/` and in worktrees av1-av4 `tests/audit_repro/`; the worktrees are removed only after the tests are copied into the first builder worktree that needs them.

## Task completion (T-AUDIT1201)

- [x] Changes: this file only (`tasks/active/T-AUDIT1201.md`), written with the Write and Edit tools in chunks. The Step 0, Summary, Findings, Rebuttals and counter-tests, Judgement items and Not verified here sections were copied from `.tmp/worktrees/av1/.tmp/T-AUDIT1201.md` and checked byte-identical with `diff` (source lines 1–198 and 291–575). The report's `Fix tasks` and `Worker completion` sections are replaced by `Fix plan` and this block.
- [x] Checks: coverage asserted by script (118 placed, 3 left out, 26 tasks); tests, lint, format and mutants are `not_run` (documentation only). No source, `configs/` or profile change; configuration audit not applicable.
- [x] Cleanup: scratch `.tmp/af-plan/fixplan.md` (generated draft of the Fix plan) remains for the PM to purge; no process left running; nothing committed.
- [x] Remaining: PM answers the judgement items (8 tasks wait); the frozen-worktree file overlap is `unknown`; estimates are mine, not the report's. Current status: plan complete. What was already done: verification report placed, 67 proposed tasks merged into 26. What the next agent must do: dispatch per `Dispatch order`, copying red tests from the audit worktrees. What must not be repeated: re-judging verdicts, treating PF thresholds as requirements, or counting F-044 as executed.
