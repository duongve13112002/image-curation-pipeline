# N180 The stored main-model embedding as the second crop signal (T-CROP)

- **Source:** project source read at this commit: `src/curation/gpu_pass/tables.py` (`l2_normalise`, `vector_table`), `src/curation/gpu_pass/shard.py:340-350`, `src/curation/dedup/corpus.py`, [N131](N131-s2-model-loaders-installed-source.md) (the SigLIP preprocessing and embedding shape), [N179](N179-sscd-crop-robustness-not-documented.md)
- **Class:** source-verified (what is stored and how it is read), assumption (how independent it is from SSCD)
- **Verified by:** the T-CROP implementer, 2026-11-15, and by `tests/dedup/test_storage_inputs.py` (real readers over the model doubles)
- **Checked:** 2026-11-15
- **Used in:** S4 (`dedup.crop_copies`, decision 213), `docs/stages/S4-dedup.md`

## Facts

| # | Statement | Class |
| --- | --- | --- |
| 1 | S2 writes the main-model embedding of every decoded content to `embedding.parquet` (`EMBEDDING_FILE`), one row per content, `vector` a fixed-size list of float16, L2-normalised in float32 before the cast, `model_id` the model's `model_ref`; a non-finite or zero vector is dropped, so a content can have no row. | source-verified |
| 2 | S4 reads it only while `dedup.crop_copies.enabled`: one matrix next to the descriptor matrix, both under `dedup.candidate_search.max_resident_gb`, a table of another model or width refused, a shard with no `embedding.parquet` refused as stale (no fallback). | source-verified, test |
| 3 | The semantic cosine of a pair is the dot product of the two stored vectors divided by their norms again in float32 (the float16 cast loses unit norm); it is NaN when either side has no row, and NaN never passes a cut. No centering is applied (the descriptor is centred by decision 120; whether the embedding needs it is a question for the fit evidence, not settled). | source-verified |
| 4 | The embedding is a semantic model (a different network, objective and training data from SSCD; N131: SigLIP resizes to a square, no crop). Two images of one scene or concept share a high semantic cosine whether or not one is a copy of the other, so the signal alone cannot find copies; it is useful only as the second signal next to the SSCD band. | assumption |
| 5 | Independence from SSCD is partial: both read the same thumbnail and their errors can correlate on same-scene look-alikes. The fit measures it: negatives are every stored pair no key row names as true, and the evidence counts the false pairs each cut alone would admit and both together (`fit_crop`, `counts`). | assumption, measured by the fit |
| 6 | No FAISS call is added: the semantic cosine is computed for the pairs the existing candidate search already stored (`pairs.py`), so no index, search or training API of FAISS is new. | source-verified |

## Not verified

No real GPU run, no real-model embedding values and no fit on real data: the band stays a `fit_from_audit` sentinel until a separate fit run (decision 213, answer 5 of the T-CROP build).
