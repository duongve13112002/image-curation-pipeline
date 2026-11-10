# N103 PyYAML: duplicate keys, YAML 1.1 coercion and the event API

- **Source:** PyYAML 6.0.3 installed in the project `.venv` (MIT per its metadata), behaviour run on Python 3.12.10 with libyaml present (2026-11-11), `yaml.safe_load` and `yaml.parse(text, Loader=yaml.SafeLoader)`
- **Class:** experiment (run in this repository; PyYAML's own documentation was not re-read for this note)
- **Checked:** 2026-11-11
- **Used in:** src/curation/profile/yamlio.py, tests/profile/test_yaml_strict.py, contracts/README.md (profile contract)

## What this project relies on

- **Duplicate keys are not an error:** `yaml.safe_load("a: 1\na: 2\n")` returns `{'a': 2}` (the last wins, silently). The loader therefore cannot use `safe_load`; it reads the event stream and refuses a duplicate key with its line number.
- **YAML 1.1 coercion:** `safe_load` turns plain `yes` into `True`, `off` into `False`, `0x10` into `16`, `1_0` into `10` and `010` into `8`. A profile must not depend on these: the loader keeps every scalar as its exact text plus a plain/quoted flag and types only plain text that matches its own strict decimal grammar.
- **Events:** `yaml.parse` yields `ScalarEvent`s with `.value`, `.style` and `.implicit`. A plain scalar has `style None` and `implicit (True, False)`; a single-quoted scalar has `style "'"` and `implicit (False, True)`; a scalar with an explicit tag (`!!str z`) is plain-styled but `implicit (False, False)`. Mapping and sequence events carry `.anchor` and `.tag`; an alias is an `AliasEvent`. The loader reads the plain/quoted flag from `style` and refuses anchors, aliases and explicit tags.
- **Not relied on:** error messages (the loader writes its own), the pure-Python versus libyaml loader differences (events were run with libyaml present; the strict reader uses `SafeLoader` events either way, but the pure-Python path was not run separately).
