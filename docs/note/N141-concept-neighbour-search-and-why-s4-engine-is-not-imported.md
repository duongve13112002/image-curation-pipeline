# N141 Concept neighbour search for the tree, and why the S4 engine is not imported (numpy 2.4.6, faiss-cpu 1.16.0, T-010)

- **Source:** the installed packages in the project `.venv` and this repository's `src/curation/dedup/search.py` (module imports, `_merge_topk`) read for what it would drag in; the concept-tree tests (`tests/concepts/test_s3t_neighbors.py`, run in the default and the `explore` Hypothesis profile).
- **Class:** **source-verified** for the S4 module reading, **experiment** for the float32 and tie behaviours. **Not verified:** faiss on Linux wheels, large-C timing (no benchmark was run; nothing is claimed about speed).
- **Checked:** 2026-11-12
- **Used in:** src/curation/concepts/tree/neighbors.py, pairs.py, tests/concepts/test_s3t_neighbors.py, docs/stages/S3-concept-scores.md

## Facts

| Item | Result |
| --- | --- |
| Why S4's engine is not reused | `curation.dedup.search` imports `Corpus` and `DedupSettings` at module level (S4 settings and corpus come with it), and its running top-K merge breaks ties by `argpartition`, which is arbitrary. The tree needs deterministic ties: folders with the same keywords have **identical** concept vectors. Reused instead: `UnionFind`, `pool_mats`, `vectors_of`, `commit_shard` and the S3 plan helpers. |
| Exact search | blocked: `block_rows` query rows against all concept vectors, a running top-K merged by `np.lexsort((ids, -scores))` (score descending, lower ordinal first); never a C x C matrix. |
| float32 shape effect | float32 matrix products of equal rows differ in the last bit with the block shape (BLAS kernel choice, as in [N136](N136-siglip-text-tower-and-s3-numerics.md)); Hypothesis found a tie broken by that. Scores are therefore float64 products rounded to float32, so identical vectors tie exactly whatever the block width. |
| Approximate search | `faiss` IVF (`search.index.factory`, `nprobe`, `train_rows`) above `search.exact_below_concepts`; every candidate is rescored exactly and ranked by the same rule; an absent faiss, an untrainable index or a missing `nprobe` is refused, never replaced by all pairs (R-032). With `nprobe` equal to the list count the lists of the exact and the approximate engine agree (test). |
| Pairs | `a < b` from the union of both neighbour lists; the rank each side gave is kept (`rank_a`, `rank_b`, null when that side did not find the pair). |
