# N159 pyarrow 26.0.1: a `list<string>` column keeps its type, `[]` stays distinct from `null`, but an unannotated all-empty column infers `list<null>`

- **Source:** the installed `.venv` pyarrow 26.0.1 (`pa.__version__`), Windows, run on 2026-11-12 with a probe script kept under `.tmp/T-TAGS/` (not committed; every probe line is in the table below).
- **Class:** **experiment** (installed version and platform only). Nothing here is documented behaviour of other versions; T-013 must turn these lines into a test that runs on both CI platforms.
- **Checked:** 2026-11-12
- **Used in:** contracts/README.md (Manifest), docs/stages/S9-export.md, tasks/active/T-TAGS-tags-list-column.md (inputs for T-013; no repository code uses it yet).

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

## Consequence in this repository

The manifest writer (T-013) passes an explicit `pa.list_(pa.string())` schema with `nullable=False` and never infers the type from Python lists. A reader compares the column type with `pa.list_(pa.string())` (inner field name ignored), refuses a `string`, `large_list` or `list<null>` column, and refuses a null row. An empty list is the only untagged value (decision 152).
