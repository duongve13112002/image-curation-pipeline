# N105 Canonical JSON for the config hash (Python `json`)

- **Source:** Python 3.12.10 `json.dumps` behaviour run in the project `.venv` (2026-11-11), and the T-005 tests `tests/profile/test_canonical_and_cli.py`
- **Class:** experiment (run in this repository); the Python documentation was not re-read for this note
- **Checked:** 2026-11-11
- **Used in:** src/curation/profile/config.py, tests/profile/test_canonical_and_cli.py, contracts/README.md (profile contract), decision 92

## What this project relies on

- **Form:** `json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)` encoded as UTF-8: keys sorted, no whitespace, text kept as written (no Unicode normalisation: NFC and NFD spellings of a keyword give different bytes, by design). `{"b": 1, "a": "é"}` gives `{"a":"é","b":1}`.
- **NaN and infinity:** `allow_nan=False` raises `ValueError` ("Out of range float values are not JSON compliant"), so a non-finite number can never enter a hash.
- **Sentinels:** a sentinel is written as the object `{"$sentinel":"<name>"}`, so the text `"fit_from_gt"` and the sentinel `fit_from_gt` hash differently.
- **Determinism:** two processes with different `PYTHONHASHSEED` and working directories print the same hash (tested through the command line), because the form depends only on sorted keys and values.
- **Not relied on:** float formatting across Python versions (`repr` of a float is shortest-round-trip in Python 3; profile floats are short decimals; a cross-version byte comparison was not run).
