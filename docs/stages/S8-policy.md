# S8 Decision policy and agent review

**Purpose.** Turn stored scores and review verdicts into one outcome per occurrence, as a pure function, so a threshold change reruns in minutes without a GPU.

**Input and output.** `files`, `features`, `flags`, `clusters_rep` (the representatives; the routing already holds the S3 scores of the representative), `routing`, `vlm_calls`, `concepts`, the tree's effective relations, `agent_reviews` and the profile, then `decisions` (`outcome`, `tags`, `flags`, `reasons`, `model_ids`, `config_hash`) and `review_queue`, all Parquet. S8 never writes `remove`: the export profile computes it (S9). Enums: [contracts](../../contracts/README.md#enums).

## Logic, in order

1. **Hard reasons** from S0/S1: `non_image` or `invalid` with their reason code. They outrank everything.
2. **Duplicates:** non-representative cluster members get `duplicate`; the representative's decision is computed once per cluster and copied to every other occurrence only for reporting.
3. **Filters:** a filter level whose action is `reject` gives `reject`; `review` sends the item to the review queue; `flag` only records the flag.
4. **Concepts (folder mode):** per (image, concept) *present* when `p_present >= router.present_p_min`, or when the VLM's calibrated probability is at or above `decision.vlm_present_p_min` (fitted) in the uncertain band; *absent* only with two independent signals (router absent, or the router's low score with a VLM probability at or below `decision.vlm_absent_p_max`, while budget remains); otherwise *uncertain*; a multi-keyword concept whose composite check is not present is *partial* and is decided per keyword (last-but-one row). Then:

| Own concept | Other concepts | Outcome, tags, reason |
| --- | --- | --- |
| present | none present, or only parent-child or related ones | `keep`, tags = every keyword of the own concept |
| present | other present concepts that the tree allows together | `keep`, tags = the own concept's keywords plus the others' (distinct keyword texts, up to `concepts.max_tags`, highest `p_present` first), `MULTI_CONCEPT` |
| absent | one or more others present (strong evidence and VLM yes) | `keep`, tags = the present ones, `RETAGGED` |
| absent | none present | `no_match`, empty tags, `NO_MATCH` |
| partial (several keywords, composite not present) | per-keyword evidence (S6 scores, S7 verifier) | `keep`, tags = the keywords verified present, `KEYWORD_SUBSET`; a verified keyword of another concept gives `RETAGGED`; none verified, or budget spent: review (`UNCERTAIN_CONCEPT`), never `reject` or `no_match` |
| uncertain | any | to the review queue (`UNCERTAIN_CONCEPT`) |

5. **Free-style:** steps 1 to 3 only; no tags.
6. **Review queue:** items sent to review get outcome `review` until a verdict arrives; `decide` reruns S8 after each verdict import (below).

**Constraints.** Every decision stores `config_hash` and the model revisions behind it. Pure function: the same inputs and profile give the same decisions (equal bytes on one machine, [N161](../note/N161-parquet-byte-determinism-of-repeated-writes.md)).

## Implementation (T-012 piece 3)

Code: `src/curation/decision/` (`policy.py` the pure function, `bind.py` the stored tables to facts, `run.py` the stage, `inputs.py` the readers, `verdicts.py` the verdict rules). Entry: `run_decisions(store, settings, inputs, run_id=...)`; there is no command-line entry yet (no stage has one).

- **Shards.** One `decisions` shard per decode shard (`decisions.parquet`, `review_queue.parquet`, `decide_counts.json`), decided in parallel (`decision.run.workers`). A cluster's representative decision depends only on its own cluster's rows, so no global pass exists. The input digest binds the decode shard (id and attempt), the `flags` and `dedup_rep` commits (a moved representative makes every shard stale), the S6 routing index, every committed `vlm_calls` chunk, the S3 concepts, the tree's relations and the imported verdicts; a changed profile value changes the stage hash. A missing earlier stage gives `not_run` with its reason; a stale or inconsistent table is refused.
- **VLM answers.** `vlm_calls` is read as the chunks `vlm/0`, `vlm/1`, ... until one is missing (a budget stop leaves the later ones absent). S8 rebuilds the S7 request queue from the current routing with S7's own function (`vlm.max_calls_per_cluster` and the two prompt ids come from the profile) and keeps a row only when its `call_id` is in that queue and names the same content: a row of an older routing or chunk size is never an answer. A queued request with no usable row (`unadjudicated`, `failed`, `refused`, `schema_invalid`, `non_letter_first_token`, no calibrated probability) is **unadjudicated**, never absent (decision 138); a request the queue never held (cut by the budget) is "not asked" and is not doubt.
- **VLM bands.** An own or candidate request is present at `p_present >= decision.vlm_present_p_min` and a confident no at `p_present <= decision.vlm_absent_p_max`; both are `fit_from_gt` values (R-004, R-006: never 0.5) that `decide` refuses while unfitted. An own concept in band `uncertain` is absent only when the VLM's confident no and the embedding score at or below `router.absent_p_max` agree (two signals); one signal sends the item to review.
- **Filters and `reject`.** S8 honours the profile action of each flag as the user's explicit policy (decision 41); it never creates a `reject` of its own. Concept absence gives `no_match`, never `reject` (R-001).
- **Tags.** The own concept's keywords, then the other present concepts highest probability first, each only while the tree allows it together with every kept tag (a labelled parent-child or related pair constrains, an unlabelled or contradicted one does not: decision 136; concepts of two sources have no pair), cut at `concepts.max_tags`; `concepts.add_parent_tag` adds the parents' keywords. Equal keywords after the configured folding are one tag, written in the run's most frequent spelling. Without a tree provider the run reports `RELATIONS_ABSENT` and constrains nothing.
- **Verdicts.** The effective verdict per occurrence is a deterministic merge (`user` over `agent`, later `reviewed_at` wins, [N162](../note/N162-agent-verdict-merge-and-import-rules.md)); it applies only to the current representative occurrence and only to the content it judged (`agent_reviews.content_id`, the batch row's). A verdict on another occurrence, or on a path whose content changed since the batch, is an `ORPHAN_VERDICT` (counted; the representative stays queued, and the export sends the new content again); a `keep` with no tags is valid for an item whose batch row lists no concept (free-style); a `keep` with a tag outside the run's keywords is a `STALE_VERDICT` and the item stays queued. `review_queue.status` is `pending` or `unresolved` (`unsure`, `refused`, which are not re-sent); resolved items leave the queue.
- **Report.** The summary counts outcomes, the binding (`queued`, `answered`, `repeated_call_rows`), verdict states and warnings (`RELATIONS_ABSENT`, `ORPHAN_VERDICT`, `PROVIDER_REFUSED`, `REVIEW_BUDGET_EXCEEDED` when the review share passes `decision.review_budget_fraction`).
- **Limits.** `clusters_rep` is filtered per shard with Arrow compute (never loaded as Python objects); the tag book, the routing rows and the VLM rows of the whole run are held in memory by the one process that runs the stage.

## Agent review

**Purpose (R-034, decision 72).** Judge every item of the review queue automatically, on the dev machine.

**Hand-off.** `review-export` writes batches; `run_review` (mode `review-run`, T-013c) gives each batch without verdicts to a configured agent CLI within its call budget (`review.agents.*`; the subscription windows of PM_POLICY section 1 are the user's to watch, the runner enforces only the profile budget) and writes the verdicts as Parquet; `import_verdicts` and `decide` import them ([execution](../execution.md#agent-review-hand-off-decision-72)).

**Verdicts.** `keep` (with tags chosen from the run's keywords; a verdict is final evidence, the strong-evidence rule does not apply), `reject` (`REVIEW_REJECT`), `unsure`, `refused` (the provider declined the image, warning `PROVIDER_REFUSED`). `unsure`, `refused` and items left when every provider's quota is out stay `review` with `UNRESOLVED_REVIEW`; the export profile keeps them by default (decision 65).

**Rules.** A batch with verdicts is never re-sent; an agent never judges a scenario item whose answer key it wrote (R-007: each batch carries `exclude_agents[]`, the verbatim `annotator` of the silver labels of its items, and the import refuses a verdict signed by a listed agent); a sample of batches goes to a second agent of another family (`review.cross_family_check_fraction`; batch `n` is sampled by a hash of `review.cross_family_seed`, the run and `n`, so a rerun samples the same batches). The runner never gives a batch to a provider whose `agent` or one of its `annotator_aliases` is in the batch's `exclude_agents`: family-level exclusion holds only while that alias list is complete (a residual the user maintains). The second judge of the cross-family check has no storage in the contracts yet (one verdict per occurrence and batch): the runner reports those batches as `not_run: cross_family_check_pending` and writes nothing for them.

**Code.** `src/curation/review/`: `export_review` (batches and numbered contact sheets, never reads a stale decision), `import_verdicts` (idempotent, order independent, refuses with the file named), `ReviewSettings` (`review.*`), `run_review` and `AgentSettings` (`review.agents.*`, T-013c: `process.py` and `winjob.py` hold every call's whole process tree in an ownership scope and end and check it after each call (a recorded child of an earlier run is stopped by PID and creation time), `answer.py` accepts exactly one complete JSON object and validates it against `agent_review.v0` and the import's own rules). File layout, columns and rules: [execution](../execution.md#agent-review-hand-off-decision-72) and [contracts](../../contracts/README.md#s8-and-review-tables).

**Compute.** CPU (DuckDB or Polars over Parquet); agent review spends subscription quota.

**Depends on.** S5, S6, S7, G.

**Failure modes.** A wrong fitted threshold produces many wrong decisions at once, so every decision keeps reason codes and every removal reason gets an audit sample (T-024); if ground truth is weak, more items go to review and review volume grows (reported against `decision.review_budget_fraction`); quota limits review throughput on large runs.

**Experiments.** The audit in [G-ground-truth.md](G-ground-truth.md) and A10.
