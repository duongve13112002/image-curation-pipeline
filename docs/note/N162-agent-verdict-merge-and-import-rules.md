# N162 Agent review verdicts: the merge, orphan, exclusion and idempotence rules of S8 (PM proposal)

- **Source:** the design of T-012 piece 3 (`src/curation/decision/verdicts.py`, `src/curation/review/`); decision 160 confirms the orphan rule and `exclude_agents[]`, the rest is a PM proposal pending the user's review.
- **Class:** **assumption** (no external source; each rule is tested, `tests/decision/test_s8_verdicts.py`, `tests/review/test_rvw_import.py`).
- **Checked:** 2026-11-12
- **Used in:** docs/stages/S8-policy.md, docs/execution.md (agent review hand-off), contracts/README.md (`agent_reviews`).

## Rules

| Rule | Behaviour | Why |
| --- | --- | --- |
| Effective verdict of an occurrence | a `user` verdict outranks an `agent` verdict; of the same source the later `reviewed_at` (compared as an instant) wins; a null date loses to any date; a remaining tie is broken by a total order over the other fields, never by file order | the same set of rows gives the same decision in any import order |
| `unsure` and `refused` | take part in the merge like any verdict: a later `unsure` replaces an earlier `keep` (differs from the concept tree, where `unsure` changes nothing) | the tree merges labels of a graph; here the item is one decision and a later doubt of a second agent is evidence (R-001 prefers review to a silent keep) |
| Orphan (decision 160) | a verdict applies only to the current representative occurrence it names; a verdict on another occurrence is counted as `ORPHAN_VERDICT` and the representative stays queued | `dedup_rep` can move a representative after S5 reruns |
| Content binding (fix round 1 of piece 3) | the import stores the batch row's `content_id` with each verdict; the merge is per (occurrence, content) and a verdict applies only when it equals the occurrence's current content id (null equals null); a verdict of other content is an `ORPHAN_VERDICT` and the item stays queued; the export treats (occurrence, content) as the item | a re-crawl can put other pixels at a path; an old `reject` must never remove them without a review (R-001) |
| `keep` without tags | accepted when the batch row lists no concept (free-style item), refused otherwise | contracts: no tags in free-style; otherwise a judge could only reject or keep under a wrong keyword |
| Stale `keep` | a `keep` whose tags are not keywords of the run is ignored (`STALE_VERDICT`) and the item returns to the queue; the export may send it again | tags are the run's keywords only |
| `exclude_agents[]` (decision 160) | each batch lists the verbatim `labels_gt.annotator` of the silver labels of its items; the import refuses a verdict whose `agent` is listed; mapping an annotator to an agent family stays with the dispatcher (T-013c) | R-007: an agent never judges what it labelled |
| Idempotence | the accumulated rows are keyed by (run, batch, occurrence) and sorted; the shard digest is the hash of the merged rows, so the same files, or the files in another order, commit nothing | R-031; decision 92 (one writer per shard) |
| Unit of resend | a batch is never re-sent; an item in an unanswered batch is not sent again; `unresolved` items (`unsure`, `refused`) are not re-sent | R-034: a batch with verdicts is never re-sent; quota is spent once |
