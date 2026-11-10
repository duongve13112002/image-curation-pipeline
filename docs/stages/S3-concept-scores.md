# S3 Concept scores and concept tree

**Purpose.** Folder mode only (R-011): score every image against all concepts with comparable metrics, assess folder health, and build the concept relation graph. Free-style sources skip this stage ([execution](../execution.md#free-style-sources)).

**Concepts.** One concept per folder that directly holds images (`concept_id` = source and folder path; files in a source root belong to the root folder's concept). Its `name` (the tag text, verbatim) and `description` come from the text file (line 1, then the rest), else the mapping CSV row (matched by folder path, else by a unique leaf name), else the folder name (R-013, decision 68). Two folders with the same name stay two concepts; the report lists them.

**Input and output.** Image embeddings and concept text embeddings (queries `embedding.concept_queries`, truncated to the text encoder's token limit), then `concepts`, `concept_stats` (median and MAD of every concept's similarity over all images), `concept_scores` (top-K concept ids, scores and z-scores per content, K = min(`concepts.top_k`, number of concepts), plus `proto_cos_own`) and `concept_relations` ([contracts](../../contracts/README.md#tables)).

**Method.** Blocked matrix multiplication (image blocks x all concepts) with `topk` on GPU, blocks spread over the configured GPUs. For any (image, concept) pair the evidence features are: rank within the image as a fraction of the concept count, z-score against that concept's own distribution, margin to the next concept, and cosine to the concept's leave-one-out folder prototype. The same features serve the own concept and every candidate concept (S6). Raw cosine is not comparable across concepts; ranks and z-scores are [P].

**Concept tree.** Take `concepts.tree.neighbors` nearest concepts by text embedding, have the `relation_labeler` role label each pair `same / parent / child / sibling / related / unrelated`, then agent review checks the graph (R-015). Use: parent-child and related pairs never become two tags of one image (the child's tag alone is kept; no parent tag is added, decision 68); siblings and unrelated concepts may both be tags when each is present; `same` pairs are reported, their tags stay separate.

**Folder health.** The share of a folder's images whose own concept ranks within `concepts.health.coherence_rank_fraction` of the concept count; a folder below `min_coherence` (fitted) goes to whole-folder agent review and the re-crawl list instead of image-by-image VLM calls. It assumes most images match their folder [A, experiment A1].

**Compute.** 2 x N x C x d FLOP (images x concepts x embedding size): about 2.3e12 per million images and thousand concepts at 1152-d, seconds at ideal utilisation [P]; the real cost is `topk` and writing.

**Depends on.** S2a. The tree needs only concept text and starts early.

**Failure modes.** Polysemous or duplicate names across languages; only a folder name to go on; a mostly wrong folder makes its prototype and statistics meaningless; sigmoid and softmax models score on different scales; rare local concepts are poorly represented in the embedding model.

**Experiments.** A1, A4, A5.

**References.** N008, N010.
