# N112 Python `random`: what a seed guarantees across versions

- **Source:** Python 3.12 `random` documentation, section "Notes on reproducibility" <https://docs.python.org/3.12/library/random.html#notes-on-reproducibility> (read 2026-11-11), and `hashlib` <https://docs.python.org/3.12/library/hashlib.html> for SHA-256.
- **Class:** documented (the quoted guarantee); **experiment** (the pinned vectors of the builder's generator, computed from its definition and asserted in `tests/ground_truth/test_gt_units.py`).
- **Checked:** 2026-11-11
- **Used in:** src/curation/ground_truth/rng.py, docs/stages/G-ground-truth.md (Scenario builder)

## What this project relies on

- **The documented guarantee:** "Most of the random module's algorithms and seeding functions are subject to change across Python versions, but two aspects are guaranteed not to change: if a new seeding method is added, then a backward compatible seeder will be offered; the generator's `random()` method will continue to produce the same sequence when the compatible seeder is given the same seed." Only `random()` is guaranteed. `shuffle`, `sample`, `choice`, `randrange` and `randint` are not, so a seeded scenario built through them may change with a Python upgrade.
- **Consequence:** the builder does not use the module. `rng.py` defines the stream by SHA-256 over length-prefixed parts (the base seed, then each label) plus an 8-byte big-endian block counter; a draw is the first 8 bytes of a block as an unsigned integer; `below(n)` uses rejection sampling (no modulo bias); `shuffled` is Fisher-Yates over `below`. SHA-256 is a fixed standard, so the stream is the same on Windows, Linux and every Python version.
- **Pinned check:** `Stream(1, "a")` gives 13058546897694415393, 1851906958374398990, 15715802397308239879; the test recomputes the first value with `hashlib` directly from the definition.

## Not verified

Behaviour on a big-endian platform (the byte order is explicit in the definition, so none is expected; no such machine was run).
