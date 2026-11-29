# Production-provenance manifest v1

This proposed contract implements decision 621 for R-001, R-004, R-007, R-031 and R-040. It is an input contract, not a claim that its validator or an ingestion command already exists. A user supplies an attested, content-bound sample of a real production crawl. Neither a profile nor a fit argument selects or asserts its origin. A valid manifest alone does not make every experiment statistically valid.

## Format and fields

One UTF-8 JSON object, no BOM, exactly the fields below; unknown, duplicate or missing keys are errors, including in nested objects. No floats, NaN or infinities. All strings are Unicode scalar values, preserve spelling verbatim and contain no NUL; nonempty strings must contain at least one non-whitespace character. Paths use the identity rules in [README](README.md#identity), without Unicode normalization. SHA-256 strings are `sha256:` followed by exactly 64 lowercase hexadecimal digits. Integers are JSON integers, not booleans, in `[0, 9223372036854775807]`. Required means the key must be present even when null is explicitly allowed. The file is at most 16 MiB of UTF-8 bytes: this is a per-document parser bound, not a dataset limit; larger samples may use multiple independent manifests, with cross-manifest checks below. The maximum JSON nesting depth is 8 (the root object is depth 1; every object or array adds one). Reject before publication if any limit is exceeded.

| Field | Type and bounds | Required | Meaning |
|---|---|---|---|
| `schema_version` | integer, exactly `1` | yes | This contract version. |
| `source_snapshot` | object | yes | Real-crawl source identity for every item. |
| `source_snapshot.source_id` | nonempty string | yes | Exact configured `input.sources[].id`; source occurrence namespace. |
| `source_snapshot.snapshot_id` | nonempty string | yes | User's immutable snapshot identifier, preserved verbatim; not a claim of verified whole-crawl content. |
| `sampling` | object | yes | How this manifest's items were selected. |
| `sampling.method` | nonempty string | yes | User's sampling method, preserved verbatim. |
| `sampling.population_count` | integer or null | yes | Eligible population size if known; null means unknown. |
| `sampling.sample_count` | integer, at least 1 | yes | Number of occurrences in this manifest; must equal `len(items)` and not exceed a known population count. |
| `attestation` | object | yes | Explicit user attestation made at ingestion. |
| `attestation.who` | nonempty string | yes | Identity of the user making the attestation. |
| `attestation.when` | string | yes | A valid UTC timestamp in exactly `YYYY-MM-DDTHH:MM:SSZ` form, Gregorian calendar. |
| `attestation.statement` | nonempty string | yes | User's verbatim statement that the sample came from the identified production crawl and the labels and sampling record are accurate. |
| `attestation.confirmed` | boolean, exactly `true` | yes | User explicitly affirmed that statement for this manifest at ingestion; never generated from profile purpose. |
| `items` | nonempty array of objects | yes | One object per sampled source occurrence. |
| `items[].relative_path` | nonempty relative POSIX path | yes | Relative to the configured snapshot root; source `occurrence_id.relative_path`. No absolute, drive, UNC, empty, `.`, `..`, backslash or NUL component. |
| `items[].content_sha256` | SHA-256 string | yes | Hash of the actual source file bytes at ingestion, not decoded pixels or a filename. |
| `items[].labeller` | nonempty string | yes | Actual identity of the person or system that labelled this occurrence, preserved verbatim; not silently converted into `user`. |
| `items[].split` | `dev` or `test` | yes | Existing `labels_gt.split`; these are fit partitions, not provenance origins. |
| `items[].split_group` | nonempty string | yes | Existing `labels_gt.split_group`; identical groups always remain on one side. |
| `items[].labels` | object | yes | One existing `labels_gt` concept label for this occurrence. |
| `items[].labels.task` | string, exactly `concept` | yes | Existing `labels_gt.task`; v1 does not define defect labels. |
| `items[].labels.expected_outcome` | `keep`, `reject`, `no_match`, or null | yes | Existing `labels_gt.expected_outcome`; null is unknown. |
| `items[].labels.forbidden_outcomes` | array of unique `keep`, `reject`, `no_match` | yes | Existing `labels_gt.forbidden_outcomes`; may be empty. |
| `items[].labels.expected_tags` | array of unique nonempty strings | yes | Existing `labels_gt.expected_tags`, copied verbatim; may be empty. |
| `items[].labels.known_present_tags` | array of unique nonempty strings | yes | Existing `labels_gt.known_present_tags`, copied verbatim; may be empty. |
| `items[].labels.unknown_tags` | array of unique nonempty strings | yes | Existing `labels_gt.unknown_tags`, copied verbatim; may be empty. |
| `items[].labels.label_certainty` | `gold_exact` or `gold_partial` | yes | Existing `labels_gt.label_certainty`; `construction_only` is not an original human label. |
| `items[].labels.annotator` | nonempty string | yes | Exact existing `labels_gt.annotator`; use `user` only when the user actually labelled it. |

All 28 field paths above are required; there are no optional fields. `population_count` and `expected_outcome` may explicitly be null. Items are source occurrences, not content identities: the same bytes may occur at multiple paths. Their content hash and `split_group` must never place identical bytes on different split sides. A split group may not appear on both sides. Paths must be unique within a snapshot, including cross-manifest; reject path collisions on the host filesystem, including case collisions where relevant. An expected outcome cannot also be forbidden; `known_present_tags` and `expected_tags` must each be disjoint from `unknown_tags` by exact spelling. A `no_match` outcome cannot accompany nonempty `expected_tags` or `known_present_tags`. Lists preserve order and verbatim text; do not infer unknown tags, negative labels, truth, label family or sample representativeness from absence.

The importer maps `source_snapshot.source_id` and each `relative_path` to the original source occurrence and binds it to the generated scenario's `source_occurrence_id`; it sets `occurrence_id` to the scenario occurrence and `scenario_id` to that scenario's id, per `ground_truth/tables.py:21-43` and `build.py:291-313`. Copy the listed existing label columns, `split` and `split_group` without semantic alteration. Set `tier` to `gold` only for labels independently established as gold by the ingestion workflow; otherwise refuse for this v1. Preserve the actual `annotator`: the existing `concept_reference_rows` accepts only `tier == gold`, `annotator == user`, `gold_exact` and must not be broadened by relabelling. Generated `seed`, `split_strategy`, `dup_group`, `near_dup_group`, `mixed_folder` and scenario transformations come from the existing validated builder, not the manifest; transformed rows must retain their construction provenance and never claim their transformed bytes match the source hash. No `review_truth` row is a threshold-fitting label.

## Canonical bytes and digest

After strict parsing and validation, serialize the entire object, including attestation and items, with Python-equivalent `json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`: no BOM or trailing newline. Sort object keys by Unicode code point; preserve all array order and all string code points. `production_provenance_digest` is `sha256:` plus the lowercase SHA-256 hex of those canonical bytes. It is derived, never a field in the document. Whitespace and object key order therefore do not change the digest; item/list reordering does. Multiple manifests are individually validated and recorded as sorted `(source_id, snapshot_id, digest)` triples in `fit_result.json` under `info.production_provenance`, each as an object with those three keys; never collapse them into an unbound aggregate. A source or label mutation must change a manifest digest and invalidate dependent production shards. A digest detects mismatch, not fabrication or dishonest attestation.

## Validation and refusal

Resolve the selected manifest file and source root through links before containment checks: each must be under the project root or the configured **local** data root; reject traversal, missing paths, directories as files and inaccessible paths. The source root must correspond to the configured source id and snapshot selected by the ingestion caller; no path from the manifest can select a root. Open source files read-only, resolve each under that root, reject escapes, non-regular files and unreadable files, stream hash actual bytes and compare to `content_sha256`. Record the validated source identity, manifest digest and resulting source-to-scenario bindings before a production fit may read rows. Recheck the source and manifest bytes at the commit boundary or use an immutable snapshot: a changed file is refused, and a stale validated object must not authorize publication. Storage object URIs are not local paths; object-store ingestion is unsupported by this v1 interface until an equivalent snapshot reader exists, and must fail explicitly.

Refuse malformed UTF-8/JSON, excessive size or depth, duplicate/unknown/missing keys, wrong types or values, unpaired surrogates, invalid time or hashes, unsafe or colliding paths, mismatched counts, absent/unconfirmed attestation, untrusted or unbound label provenance, inconsistent labels, split leakage by group or bytes, changed or missing content, cross-manifest occurrence conflicts, mismatched source id/snapshot, unsupported schema, gold-only/dev input, and any mixing with dev inputs. Refuse before any persistent write; each caller validates its full input set before publishing. Do not use T-025 review-truth as fitting input. Error messages identify the field and occurrence without exposing file content. Later fitting must additionally validate per-result lineage, holdout and scorer-family independence; this parser cannot decide these from a manifest alone.

Limits: the user attestation is a trust assertion, not a signature or proof that the crawl is representative. The free-text `labeller` does not identify a human or system by a closed rule; v1 requires `annotator == "user"` and relies on the attestation. A `snapshot_id` is an asserted identity; the per-item hashes prove only the bytes read. This v1 contract does not itself establish who is an independent gold labeller, validate sample quality, implement import or verify unlisted source files. Do not adopt a cut until those downstream checks succeed.
