# N161 pyarrow 26.0.1: writing one Arrow table to Parquet twice gives identical bytes, also from concurrent threads

- **Source:** the installed `.venv` pyarrow 26.0.1, Windows, run on 2026-11-12 with a probe script under `.tmp/t0123/` (not committed; the lines are in the table below) and the tests `tests/decision/test_s8_stage.py::test_equal_inputs_give_identical_bytes_in_two_stores` and `tests/review/test_rvw_import.py::test_the_files_in_any_order_give_the_same_bytes`.
- **Class:** **experiment** (installed version and platform only). The Linux CI job runs the same two tests.
- **Checked:** 2026-11-12
- **Used in:** docs/stages/S8-policy.md (constraints), src/curation/decision/run.py, src/curation/review/import_.py.

## Facts

| Probe | Result |
| --- | --- |
| a table of 500 rows (struct key, `list<string>` that is `[]` or two items, nullable float64) written three times with `pq.write_table(table, buf)` | the three SHA-256 values are equal |
| the same table written from four threads at once | all four equal the first |
| footer `created_by` | `parquet-cpp-arrow version 26.0.1`: the footer holds the writer version, no timestamp or random value |
| S8 `decisions`, `review_queue` and `decide_counts.json` of one small run in two stores | identical bytes (the stage sorts rows by occurrence and writes counts with sorted keys) |
| `agent_reviews` after two verdict files imported in the two orders | identical bytes (rows keyed by run, batch and occurrence and sorted) |

## Consequence in this repository

S8 and the import rely on byte-identical rewrites only through sorted rows and a fixed schema; they never rely on file order or on a clock. The attempt id of a shard stays random, so two commits of equal content are two attempts: the stage digest, not the bytes, decides resume. Bytes may differ between pyarrow versions.
