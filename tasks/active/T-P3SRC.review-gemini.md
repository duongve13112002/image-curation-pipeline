# Review: T-P3SRC (`1bb37a5..994bc00`)

Reviewer: Gemini 3.8 Flash (read-only job `gem-p3src`, sanitized workspace). Copied verbatim by the PM.

### Summary of Changes
1. **P3-01 (`src/curation/profile/rules.py:1697-1711`, `src/curation/profile/paths.py:124-146`)**: Registered and implemented profile validation rule `source_root_data_root_disjoint` using `source_data_root_conflicts` to forbid any `input.sources[].root` overlapping `storage.data_root`. Updated `configs/curation.dev.smoke.yaml` placeholder source from `data/curate-input` to `inputs/curate-input`. Registered in `contracts/schemas/profile.v0.schema.json:3212-3215`.
2. **P3-02 (`src/curation/vlm/adapters/base.py:420`)**: Changed `_TOKEN_EDGE` pattern from ASCII `r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"` to Unicode `r"(?<!\w)%s(?!\w)"` to prevent non-ASCII characters (e.g. Vietnamese diacritics) from acting as false token boundaries.
3. **P3-03 (`src/curation/dedup/run.py:126-135, 398`)**: Refactored pair worker count calculation into `pair_workers(s, blocks)`, documenting that `compute: gpu` uses exactly 1 worker due to `faiss` GPU index thread-safety constraints. Updated `docs/note/N156-faiss-gpu-index-api-v1-16-0.md` row 11 and `docs/stages/S4-dedup.md:12`.
4. **Scout Items (`tasks/active/T-P3SRC.md:46-52`)**: Verified resolution and documentation for the four candidate items (`vlm/stage.py:1077-1078`, `router/run.py:835-842`, `concepts/run.py:744-745`, `docs/stages/G-ground-truth.md:137`).

---

### Verification Against Brief Criteria

1. **P3-01 Correctness**:
   - **Overlap coverage**: `locations_overlap` delegates to `fspath.is_nested`, which checks `c == p or p in c.parents or c in p.parents`. Correctly covers equal paths, child-inside-parent, and parent-around-child.
   - **Path resolution & Links**: Resolved via `resolve_location` calling `fspath.resolve(..., strict=False)`, resolving symlinks and Windows junctions before containment checks.
   - **Separators & Case**: Handled cross-platform via `fspath.py` (`os.path.normcase`, stripping extended-length Windows prefixes `\\?\`).
   - **Object-store URIs (Decision 366)**: `uri_parts` compares URI schemes and whole path segments (`sa[:n] == sb[:n]`). Paths and URIs never overlap.
   - **Prefix independence**: Sibling paths with common prefixes (`data` vs `data2`, `data` vs `data-out`, `s3://bucket/work` vs `s3://bucket/workshop`) are not nested (`data` is not in `data2.parents`), avoiding false refusals. Verified by `tests/profile/test_source_roots.py:246`.
   - **Rule Index & Schema**: Rule is present in `RULE_INDEX` and registered in `contracts/schemas/profile.v0.schema.json`. Example configs load cleanly.

2. **P3-02 Boundary Precision**:
   - `\w` in Python `re` matching `str` matches Unicode word characters (letters, marks, digits, connector punctuation).
   - Because `\w` is a strict superset of `[A-Za-z0-9_]`, the negative lookaround `(?<!\w)%s(?!\w)` strictly constrains (narrows) match boundaries; it cannot widen any match.
   - Protocol-bound: Only matches provider wire parameter names in API 400 error responses (`src/curation/vlm/adapters/base.py:464`), not image content.

3. **P3-03 and R-008 Compliance**:
   - `docs/note/N156` row 11 cites primary URL `https://github.com/facebookresearch/faiss/wiki/Threads-and-asynchronous-calls`.
   - Honestly marked class: `Documented (T-P3SRC, 2026-11-22; read through a page summary, not the raw page: re-read before any change)`.
   - No performance or speed-up claims made.
   - Preserves existing behavior (`workers = 1 if s.compute == "gpu"`), now extracted to `pair_workers` and verified via `tests/dedup/test_pair_workers.py`.

4. **Tests & Configuration Audit**:
   - Regression and refusal tests exist across `tests/profile/test_source_roots.py`, `tests/dedup/test_pair_workers.py`, and `tests/vlm/test_vlm_adapters.py`.
   - Configuration audit table in `tasks/active/T-P3SRC.md:53-59` is complete, with appropriate retained-literal classifications (`configurable`, `protocol-bound`, `safety-bound`).

---

### Findings

- **P0-P2 Defects**: None.
- **P3 Observations**: None blocking.

### What Was Not Checked
- Live GPU execution and real multi-GPU FAISS runs (CPU-only review run per policy).

---

Verdict: PASS
