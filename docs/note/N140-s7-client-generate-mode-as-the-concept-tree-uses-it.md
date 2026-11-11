# N140 The S7 client in `generate` mode, as the concept tree uses it (installed source, T-010)

- **Source:** this repository's `src/curation/vlm/client.py` (`VlmClient.run`, `_Tally`, the probe and breaker paragraphs of the docstrings), `src/curation/vlm/errors.py`, `contracts/vlm-request.md` rule 6, and the loopback double of `tests/vlm` as the concept-tree tests drive it (`tests/concepts/s3t_helpers.py`).
- **Class:** **source-verified** for the code reading, **experiment** for the behaviours the concept-tree tests observed against the loopback double (a fake OpenAI-compatible server, labelled test double). **Not verified:** any real backend (llama-server or a cloud API); the dev-GPU smoke is not authorised (`not_run`).
- **Checked:** 2026-11-12
- **Used in:** src/curation/concepts/tree/run.py (`_label_block`, `_classify`), tests/concepts/test_s3t_stage.py, docs/stages/S3-concept-scores.md

## Facts

| Item | Result |
| --- | --- |
| Result shape | `VlmClient.run(requests)` returns one `Outcome` per request, in order: either `result` or `error`, plus `attempts_sent` (attempts that reached the transport). The concept tree classifies on these three fields only. |
| Probe | the first request of a role in a client's life is the capability probe: it runs alone, first, and is a counted call (ledger, budget). Later requests of the role wait for it. A probe that fails hands its error to the rest of the batch with `attempts_sent` 0; the tree therefore treats a malformed answer with no attempt sent as a **stop**, never as a per-pair failure. |
| Breaker | after a provider-level failure (429, 401, 402, 403) the remaining requests are not sent and come back with that error and `attempts_sent` 0; an admitted request stays counted (no refunds). A budget stop does not withhold requests already admitted. |
| Malformed 2xx body | `MalformedResponse` with `attempts_sent` above 0: the provider answered, the body had the wrong shape. The call is counted and not retried, so the tree records it for that pair and the block still commits. |
| `generate` + `json_schema` | contract rule 6 allows structured output only with `generate` or `structured_answer`; a first-token probability is not available, so `concept_relations.confidence` is null. A reply is validated against `concept_relation.v0`; a valid label outside `concepts.tree.relations` becomes status `relation_not_allowed`. |
| Cost accounting | the number of requests of a block is bounded by its pairs plus the probe; a stop repays the open block only, because a block commits as one shard. |
