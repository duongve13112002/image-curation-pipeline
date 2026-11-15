"""The column order `contracts/README.md` documents for the S4 tables equals the order of the Arrow schemas, with the crop
option off and on (T-CROP fix round 1, QA finding 2: `sem_cos` is appended after `via` in `pairs`, and sits between
`sscd_cos` and `via` in `dup_edges`). The schemas are the source of truth; the document follows them."""

from __future__ import annotations

import re
from pathlib import Path

from curation.dedup.tables import (
    EDGES_SCHEMA,
    EDGES_SCHEMA_CROP,
    PAIRS_SCHEMA,
    PAIRS_SCHEMA_CROP,
)

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "README.md"


def top_level(text: str) -> str:
    """`text` without any parenthesised part (nested ones too): what is left names the columns in order."""
    out, depth = [], 0
    for ch in text:
        depth += ch == "("
        if depth == 0:
            out.append(ch)
        depth -= ch == ")"
    return "".join(out)


def documented_columns(table_file: str) -> list[str]:
    rows = [
        line
        for line in CONTRACT.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and f"`{table_file}`" in line.split("|")[1]
    ]
    assert len(rows) == 1, f"{table_file}: expected one row in contracts/README.md, found {len(rows)}"
    return re.findall(r"`([a-z_]+)`", top_level(rows[0].split("|")[2]))


def test_the_pairs_row_lists_the_columns_in_the_order_of_the_crop_schema() -> None:
    documented = documented_columns("pairs.parquet")
    assert documented == PAIRS_SCHEMA_CROP.names  # on: sem_cos appended after via
    assert [
        c for c in documented if c != "sem_cos"
    ] == PAIRS_SCHEMA.names  # off: the old layout, nothing moved


def test_the_dup_edges_row_lists_the_columns_in_the_order_of_the_crop_schema() -> None:
    documented = documented_columns("dup_edges.parquet")
    assert documented == EDGES_SCHEMA_CROP.names  # on: sem_cos between sscd_cos and via
    assert [c for c in documented if c != "sem_cos"] == EDGES_SCHEMA.names  # off: the old layout


def test_the_summary_row_of_dup_edges_keeps_the_same_order() -> None:
    summary = [
        line
        for line in CONTRACT.read_text(encoding="utf-8").splitlines()
        if line.startswith("| `dup_edges`, `clusters`")
    ]
    assert len(summary) == 1
    names = re.findall(r"`([a-z_]+)`", top_level(summary[0].split("|")[3]))
    edge_part = names[: names.index("in_cluster") + 1]
    assert edge_part == [
        "kind",
        *EDGES_SCHEMA_CROP.names[3:],
    ]  # kind, phash_dist, sscd_cos, sem_cos, via, in_cluster
