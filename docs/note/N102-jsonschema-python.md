# N102 `jsonschema` (Python): draft 2020-12 validation, `referencing` registry, licence and wheels

- **Source:** the installed distribution in the project `.venv` (`jsonschema` 4.26.0, `jsonschema-specifications` 2025.9.1, `referencing` 0.37.0, `rpds-py` 2026.9.1, `attrs` 26.1.0, `typing_extensions` 4.16.0): package metadata and behaviour run on Python 3.12.10 (2026-11-11); wheel availability for `win_amd64` and `manylinux2014_x86_64` on Python 3.11 and 3.12 checked with pip 25.0.1 `install --dry-run --report` using `--only-binary=:all:` and `--target`-style platform options (four reports, scratch, not kept).
- **Class:** source-verified for the installed version (metadata and behaviour); the wheel check is an experiment on the dates above
- **Checked:** 2026-11-11
- **Used in:** src/curation/profile/roles.py, config.py, tests/profile/test_schema_export.py, requirements-cpu.txt

## What this project relies on

- **Licence:** all six packages declare MIT in their metadata (`License-Expression` or `License`). No copyleft dependency enters the CPU profile.
- **Validator:** `jsonschema.Draft202012Validator(schema, registry=...)`; `check_schema(schema)` raises `jsonschema.exceptions.SchemaError` for a schema that is not valid draft 2020-12 (the loader catches it and reports the file). `iter_errors(instance)` yields every error (the loader reports all of them, never the first only); each error has `.message`, `.absolute_path` and `.validator` (the keyword that failed, for example `required`).
- **References between files:** a `$ref` to another schema id (`"$ref": "vlm_role.v0"`) resolves through a `referencing.Registry` built with `Registry().with_resources([(id, Resource.from_contents(schema))])`; the validator takes it as `registry=`. The loader and the tests build the registry from files under `contracts/schemas/` only, so no reference reaches the network.
- **Formats:** `format` keywords are annotations unless a format checker is passed; the schemas here use `pattern` and `x-curation-kind` (an unknown keyword, ignored by validators) instead, and the loader checks kinds itself.
- **Draft semantics used:** `additionalProperties: false`, `required`, `anyOf`, `oneOf`, `enum`, `const`, `minItems`, `uniqueItems`, `exclusiveMinimum` and `exclusiveMaximum` as numbers (draft 2019-09 and later), `propertyNames`. A boolean `true` is not an `integer` and not a `number` in `jsonschema` (it follows the JSON Schema type model, unlike Python's `bool`); the loader tests rely on it.
- **Not relied on:** performance with large schemas (the profile schema is about 47 KB and validates in milliseconds in the tests; not benchmarked).
