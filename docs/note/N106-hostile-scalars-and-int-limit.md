# N106 Hostile scalars: the integer string limit, non-finite floats and nesting (Python 3.12)

- **Source:** Python 3.12.10 run in the project `.venv` (2026-11-11), script `.tmp/T-005/int_limit.py` (output below), and the T-005 tests `tests/profile/test_reserved_words.py`
- **Class:** experiment (run in this repository); the Python documentation on `sys.set_int_max_str_digits` was not re-read for this note
- **Checked:** 2026-11-11
- **Used in:** src/curation/profile/yamlio.py (`MAX_NUMBER_CHARS`, `MAX_DEPTH`), contracts/README.md (profile contract)

## What this project relies on

- **Integer limit:** `int("9" * 4300)` works; `int("9" * 4301)` and `int("9" * 5000)` raise `ValueError: Exceeds the limit (4300 digits) for integer string conversion`. The limit is the interpreter's default (`sys.get_int_max_str_digits()` was 4300) and can be changed by an environment variable or an option of the process, so the loader does not rely on it.
- **Non-finite floats:** `float("1e999")` is `inf` (no error); `json.dumps(inf, allow_nan=False)` raises `ValueError` (see [N105](N105-canonical-json-for-hashing.md)). A YAML `1e999` would therefore reach the hash step as a failure.
- **Nesting:** a flow list nested thousands of levels deep makes the YAML parser or a recursive walk raise `RecursionError`.
- **Decision (protocol-bound parser limits, not deployment choices):** the loader refuses a plain number longer than `MAX_NUMBER_CHARS` = 100 characters or not finite, and nesting deeper than `MAX_DEPTH` = 64, with a `ProfileError` that names the file and line; a `RecursionError` from the parser is converted the same way. 100 characters is far above any profile number (a float repr is at most 24 characters) and far below the interpreter limit, so `int()` and `float()` never fail after the parse. 64 levels is far above the profile's deepest structure (about 8).

## Output of the experiment

```
python 3.12.10 max_str_digits 4300
4300 digits: int() ok
4301 digits: ValueError: Exceeds the limit (4300 digits) for integer string conversion: value has 4301 digits; use sys.set_int_max_str_digits() to increase the limit
5000 digits: ValueError: Exceeds the limit (4300 digits) for integer string conversion: value has 5000 digits; use sys.set_int_max_str_digits() to increase the limit
float('1e999') = inf
json.dumps allow_nan=False: Out of range float values are not JSON compliant: inf
```
