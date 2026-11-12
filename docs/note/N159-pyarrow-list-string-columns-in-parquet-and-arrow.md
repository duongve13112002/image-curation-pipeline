# N159 pyarrow 26.0.1: a `list<string>` column keeps its type, `[]` stays distinct from `null`, but an unannotated all-empty column infers `list<null>`

- **Source:** the installed `.venv` pyarrow 26.0.1 (`pa.__version__`), Windows, run on 2026-11-12 with a probe script kept under `.tmp/T-TAGS/` (not committed; every probe line is in the table below).
- **Class:** **experiment** (installed version and platform only). Nothing here is documented behaviour of other versions; T-013 must turn these lines into a test that runs on both CI platforms.
- **Checked:** 2026-11-12
- **Used in:** contracts/README.md (Manifest), docs/stages/S9-export.md, tasks/active/T-TAGS-tags-list-column.md, `src/curation/export/manifest.py` (T-013); the facts are a test, `tests/export/test_s9_manifest.py::test_n159_facts_hold_on_the_installed_pyarrow`, run on both CI platforms once the PM adds `tests/export` to CI.
- **T-013 re-check (2026-11-12, same pyarrow 26.0.1, Windows):** every line below reproduced (probe scripts under `.tmp/T-013/`, scratch, removed at handoff; the test above pins the same facts); the last three rows are new.

## Facts

| Probe | Result (pyarrow 26.0.1) |
| --- | --- |
| `pa.array([[], []]).type` | `list<item: null>`: an all-empty column infers a null element type |
| `pa.array([[], ["a;b"]]).type` | `list<item: string>` |
| `pa.array([[], []], type=pa.list_(pa.string()))` | `list<item: string>`, `null_count` 0 |
| Parquet round trip of `pa.field("tags", pa.list_(pa.string()), nullable=False)` with rows `[]` and `["a;b", "c\|d"]` | read back as `list<element: string>`, `nullable=False`, values equal; an all-empty column written with the explicit type stays `list<element: string>` |
| Parquet physical path | `tags.list.element` (default compliant nested type); `use_compliant_nested_type=False` gives `tags.list.item` |
| Arrow IPC file round trip | `list<item: string>`, values equal |
| `[None, [], ["x"]]` through Parquet | read back `[None, [], ['x']]`, `null_count` 1: `null` and `[]` stay distinct |
| `pa.list_(pa.field("item", pa.string())) == pa.list_(pa.field("element", pa.string()))` | `True`: type equality ignores the inner field name |
| `pa.list_(pa.string()) == pa.large_list(pa.string())` | `False` |
| `pa.list_(pa.field("item", pa.string(), nullable=False)) == pa.list_(pa.string())` (T-013) | `False`: the inner field's nullability takes part in type equality (S8 `decisions.tags` uses the non-null inner field) |
| `pa.Table.from_pydict({"tags": [None, ["x"]]}, schema=<tags nullable=False>)` (T-013) | accepted, `null_count` 1: the schema flag does not check the data |
| that table through Parquet / Arrow IPC (T-013) | Parquet reads back `[[], ['x']]` (the null row became `[]` without an error); Arrow IPC reads back `[None, ['x']]` |

## Consequence in this repository

The manifest writer (T-013) passes an explicit `pa.list_(pa.string())` schema with `nullable=False`, never infers the type from Python lists, and refuses a null row before encoding (the flag does not, and Parquet would hide it as `[]`). The reader accepts a `list` whose value type is `string` (inner field name and nullability ignored), refuses a `string`, `large_list` or `list<null>` column, and counts null rows itself. An empty list is the only untagged value (decision 152).
