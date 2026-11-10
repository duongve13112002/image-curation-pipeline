# S4 Global duplicate clusters

**Purpose.** Group copies and near-copies across all sources and folders, both input modes, so decisions run per cluster and one representative is chosen.

**Input and output.** `content_id`, `phash144`, SSCD 512-d, then `dup_edges` and `clusters` (`cluster_id`, `is_rep`, `rep_occurrence_id`); every occurrence of one `content_id` is in the same cluster (exact duplicates).

**Method.** Edges: exact (same `content_id`), hash (Hamming at most `dedup.near_dup.phash_hamming_max`, found by LSH), embedding (SSCD cosine at least `dedup.near_dup.sscd_cosine_min`, approximate kNN from a GPU index such as FAISS IVF or cuVS CAGRA, k about 32; exact blocked kNN only for a small run where it is cheaper). Never all pairs (R-032). Connected components by union-find.

**Decisions.** **Auto-merge only when exact, or when hash and embedding agree** (the intersection used by [N001](../note/N001-institutional-books-ve.md)). Start values 16 on 144-bit and 0.86 cosine come from that paper's own data; the real values come from experiment A7 on the `dataset/` near-duplicate scenarios (`fit_from_audit`), targeting merge precision of at least 99% [A]. A pair with one signal is a `possible_dup`, stored and never merged. **Chaining guard:** cap the cluster size and verify each member against the cluster medoid, because the same paper saw a group of 824,599 items. **Representative** is chosen after S5 by `dedup.representative_order`: a folder-mode occurrence first, then not rejected by a filter, resolution, IQA, file size. Every other occurrence gets outcome `duplicate` (`EXACT_DUP` or `NEAR_DUP`). The source folders of every member are candidate concepts for the cluster. Semantic thinning (SemDeDup, [N003](../note/N003-semdedup.md)) is not used to merge; `semantic_density` is only an optional diversity score in Phase 3.

**Compute.** GPU. 512-d fp16 is about 1 GB per million images; the index is built per shard set and queried in parallel; FAISS GPU limits k to 2048 ([N048](../note/N048-faiss-gpu.md)).

**Depends on.** S1 (hash), S2b (SSCD); representative choice needs S5.

**Failure modes.** Merging look-alike products, templates or screenshots; a threshold tuned on a small sample is too loose on a large run [A]; approximate search misses a few true neighbours (recall measured on audited pairs); SSCD resize versus pad shifts precision and recall; mirrored images.

**Experiments.** A7.

**References.** N001, N002, N003, N004, N006, N013, N048.
