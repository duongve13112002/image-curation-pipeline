# S8 Decision policy and agent review

**Purpose.** Turn stored scores and review verdicts into one outcome per occurrence, as a pure function, so a threshold change reruns in minutes without a GPU.

**Input and output.** `files`, `features`, `flags`, `concept_scores`, `routing`, `clusters`, `vlm_calls`, `agent_reviews` and the profile, then `decisions` (`outcome`, `tags`, `flags`, `reasons`, `config_hash`) and `review_queue`, all Parquet. S8 never writes `remove`: the export profile computes it (S9). Enums: [contracts](../../contracts/README.md#enums).

## Logic, in order

1. **Hard reasons** from S0/S1: `non_image` or `invalid` with their reason code. They outrank everything.
2. **Duplicates:** non-representative cluster members get `duplicate`; the representative's decision is computed once per cluster and copied to every other occurrence only for reporting.
3. **Filters:** a filter level whose action is `reject` gives `reject`; `review` sends the item to the review queue; `flag` only records the flag.
4. **Concepts (folder mode):** per (image, concept) *present* when `p_present >= router.present_p_min`, or when the VLM's calibrated probability passes its fitted threshold in the uncertain band; *absent* only with two independent signals (router absent and a confident VLM no while budget remains); otherwise *uncertain*; a multi-keyword concept whose composite check is not present is *partial* and is decided per keyword (last-but-one row). Then:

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

**Constraints.** Every decision stores `config_hash` and the model revisions behind it. Pure function: the same inputs and profile give the same decisions.

## Agent review

**Purpose (R-034, decision 72).** Judge every item of the review queue automatically, on the dev machine.

**Hand-off.** `review-export` writes batches; the orchestrator gives each batch to an agent CLI (PM_POLICY sections 1 and 2); verdicts come back as Parquet and `decide` imports them ([execution](../execution.md#agent-review-hand-off-decision-72)).

**Verdicts.** `keep` (with tags chosen from the run's keywords; a verdict is final evidence, the strong-evidence rule does not apply), `reject` (`REVIEW_REJECT`), `unsure`, `refused` (the provider declined the image, warning `PROVIDER_REFUSED`). `unsure`, `refused` and items left when every provider's quota is out stay `review` with `UNRESOLVED_REVIEW`; the export profile keeps them by default (decision 65).

**Rules.** A batch with verdicts is never re-sent; an agent never judges a scenario item whose answer key it wrote (R-007); a sample of batches goes to a second agent of another family (`review.cross_family_check_fraction`).

**Compute.** CPU (DuckDB or Polars over Parquet); agent review spends subscription quota.

**Depends on.** S5, S6, S7, G.

**Failure modes.** A wrong fitted threshold produces many wrong decisions at once, so every decision keeps reason codes and every removal reason gets an audit sample (T-024); if ground truth is weak, more items go to review and review volume grows (reported against `decision.review_budget_fraction`); quota limits review throughput on large runs.

**Experiments.** The audit in [G-ground-truth.md](G-ground-truth.md) and A10.
