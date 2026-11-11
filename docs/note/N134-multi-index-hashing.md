# N134 Multi-index hashing: exact search in Hamming space (Norouzi, Punjani, Fleet)

- **Source:** https://arxiv.org/abs/1307.2982 (arXiv v3, 25 Apr 2014; the PDF text was extracted and read by the T-011 implementer)
- **Class:** source-verified (documented, source-verified, experiment or assumption)
- **Verified by:** the T-011 implementer read the passages quoted below in the extracted PDF text of arXiv 1307.2982v3, Sections 2.1, 3 and 3.1; a first pass through a page summariser was only a lead and is not relied on
- **Checked:** 2026-11-12
- **Used in:** S4 (`src/curation/dedup/mih.py`)

## What this project relies on

- **Proposition 1 (Sec. 2.1):** a q-bit code split into m disjoint substrings; "when two binary codes h and g differ by r bits or less, then, in at least one of their m substrings they must differ by at most floor(r/m) bits" (proved by the pigeonhole principle).
- **Proposition 2 (Sec. 2.1):** write r = m r' + a with 0 <= a < m. Then a code within Hamming distance r has a substring within r' in one of the first a+1 substrings, or within r' - 1 in one of the remaining m - (a+1). When r < m (so r' = 0), only r + 1 substring tables need an exact-match lookup and the others are ignored. S4 uses this tighter form; both forms return every code within r, so recall within the radius is exact for any m.
- **Candidate culling (Sec. 2.1):** the items found in the probed buckets are not all r-neighbours, so every candidate is checked against the full Hamming distance; S4 does that with a popcount of the XOR of the 18 stored bytes.
- **Substring length (Sec. 3.1):** for uniformly distributed codes the cost is near minimal with substring length s = log2 n (the paper's empirical tests found the same heuristic reasonable for non-uniform data), so m is about q / log2 n. Number of lookups per substring table is the number of buckets within the substring radius, the sum of C(s, z) for z up to the radius.
- **Complexity (Sec. 3.2):** with s = log2 n the expected query time is O(q n^H(r/q) / log2 n) for uniform codes (H the binary entropy); for r/q = 16/144 (about 0.11) the paper's own example gives about the square root of n.

## Caveats

- The cost analysis assumes uniform codes. Real pHash bits are correlated and images share low-frequency content, so buckets are fuller than the model says; `dedup.candidate_search.hash_chunks` is therefore a `fit_from_bench` profile value, measured on the corpus (R-004). Correctness does not depend on it.
- With `radius + 1` substrings (the choice of the approach note) 144 bits give 8 to 9 bit substrings and about n/256 items per bucket, so n = 1 M costs about 17 n^2 / 256 candidate checks: brute force in disguise. That is why S4 uses chunks of about log2 n bits with multi-probe.
- A hot bucket (many identical or blank thumbnails) can hold a large share of the corpus, and the paper's cost model does not cover it. The implementation bounds memory and output, not time: the probe and candidate arrays of a batch stay within `block_rows^2` entries (one query is never split: alone, its candidates are within `n` entries and its probe array is its mask table, at most `MAX_PROBES` = 4,194,304 entries), and each query keeps at most `dedup.candidate_search.hash_k` neighbours (the nearest, ties to the smaller node, the rest counted as `hash_saturated`; a pair dropped this way that the embedding top-k also misses is not stored, so it can be a lost merge, never a lost image: see the S4 doc). Finding the nearest still verifies every candidate in the buckets a query touches, so the time of a hot bucket of H members is about H verifications per member. (Corrected in fix round 1: the first version of this note and of the S4 doc said the memory was bounded per batch; it was not, until the cap and the slicing existed.)
