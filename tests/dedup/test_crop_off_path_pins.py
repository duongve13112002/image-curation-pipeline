"""Golden pins of the S4 default-off path (T-CROP, decision 213): with `dedup.crop_copies.enabled` false the stage hashes,
the table schemas and rows and the report are exactly what they were before the option existed.

The pins were captured from the unchanged tree (before any T-CROP edit) with the library versions fixed, so they do not
move with an installed numpy or pyarrow. A change that alters the off path fails here; a change of the edge rule that
should alter it must say so in the stage hash (`CODE_VERSION`) and refresh the pins on purpose."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from curation.dedup import run_dedup, stagehash
from curation.dedup.tables import CENTER_STAGE, CLUSTERS_STAGE, PAIRS_STAGE
from dd_helpers import MemoryInputs, committed, corpus_with_groups, fresh_store, make_raw, settings_of

# artifact-bound: S4 pair and recall identities remeasured for path-ranked exact and Hamming ties (T-AF-15).
PIN_HASHES = {
    "center": "sha256:6a7869a75b4d633be9d712c50bfa31b70eea3b6ad2e5c313119029176409cb1d",
    "pairs_exact": "sha256:bc05142696559143ff55ed45dbbc5cf7bc048847ffd1a696183a940fef3d8968",
    "pairs_ann": "sha256:f2d7a381ca7ba69007fd98b654e39c78be4f9509ebb60fd69f3bc4f8eff2888a",
    "recall": "sha256:550c286a9c58c2a7cd75ce7dd40fe1a21169389e91adfdaf705f1037ef59af88",
    "clusters": "sha256:67f89fcf8fb1c669fa905ec4e02bc66f3246e0b749d05099c0a67c57c70c6527",
}
PIN_TABLES = {
    "nodes": "853e7975543d15716edba44df46489d05414e32cafdb4ac9e54afb83764b32e9:5a345033004939bb9b96817d8c8808c1e612b99f292d1e21b79d0d0b32932377",
    "centering": "64ea93f041d5ddc3567c5b94f8d7db1061db3b4861ec130c208d5394aecda550:83c46821c7ba1c4ab4e573acc5dfbbad42534175fe3894a630a4b1da68d1d479",
    "pairs": "8e145fa59085253ebd8377ce82fe03076faeb61d763f9041c54315bdea7d3f8b:95839f3350a0a732234f1788e7b562b2aec606d0f2bbcf688837d750b4058c14",
    "dup_edges": "6d5373cf819db8eb68ebf86502fdb437ef6e2c64755b3f159d5074a5c2baf5e8:8580b5c2dc7a541144e57a6f886f0523544605ca30eb526efd5cd2d421d1fba5",
    "clusters": "11f9e11a5563c732bfc2e6cd5c827a7aeac4fd2a360149ec3fa6b7f3b9fe935e:e161d984a9f4c6b5734ee7c147e906d56ef6904b4dc223d467f9e75646671406",
}
PIN_REPORT = "4ea5e487b824490c14da672e79f8f1a691b07f28fcaf969ce874737ad934579c"


@pytest.fixture
def fixed_libraries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        stagehash, "library_versions", lambda *names: {n: "pinned" for n in sorted(set(names))}
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def hashes(root: Path) -> dict[str, str]:
    s = settings_of(root)
    return {
        "center": stagehash.center_hash(s),
        "pairs_exact": stagehash.pairs_hash(s, approximate=False),
        "pairs_ann": stagehash.pairs_hash(s, approximate=True),
        "recall": stagehash.recall_hash(s),
        "clusters": stagehash.clusters_hash(s),
    }


def table_pins(root: Path) -> tuple[dict[str, str], str]:
    items, _ = corpus_with_groups()
    store = fresh_store(root)
    run_dedup(store, settings_of(root), provider=MemoryInputs(make_raw(items)))
    out: dict[str, str] = {}
    for name, stage, shard, file in (
        ("nodes", CENTER_STAGE, "corpus", "nodes.parquet"),
        ("centering", CENTER_STAGE, "corpus", "centering.parquet"),
        ("pairs", PAIRS_STAGE, "0", "pairs.parquet"),
        ("dup_edges", CLUSTERS_STAGE, "all", "dup_edges.parquet"),
        ("clusters", CLUSTERS_STAGE, "all", "clusters.parquet"),
    ):
        state_rows = committed(store, stage, shard, file)
        out[name] = _digest(state_rows)
    # the schema is part of the layout: pin it through the column names and types of the written tables
    from curation.dedup.tables import (
        CENTERING_SCHEMA,
        CLUSTERS_SCHEMA,
        EDGES_SCHEMA,
        NODES_SCHEMA,
        PAIRS_SCHEMA,
    )

    for name, schema in (
        ("nodes", NODES_SCHEMA),
        ("centering", CENTERING_SCHEMA),
        ("pairs", PAIRS_SCHEMA),
        ("dup_edges", EDGES_SCHEMA),
        ("clusters", CLUSTERS_SCHEMA),
    ):
        out[name] += ":" + _digest([(f.name, str(f.type), f.nullable) for f in schema])
    from curation.dedup.run import key_of
    from curation.storage.keys import shard_id_for

    state = store.read_state(CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, "all"))
    assert state is not None
    report = store.read_listed(state, key_of(state, "dedup_report.json"))
    return out, hashlib.sha256(report).hexdigest()


def test_the_off_path_stage_hashes_are_the_pinned_ones(root: Path, fixed_libraries: None) -> None:
    assert hashes(root) == PIN_HASHES


def test_the_off_path_tables_and_report_are_the_pinned_ones(root: Path) -> None:
    tables, report = table_pins(root)
    assert tables == PIN_TABLES
    assert report == PIN_REPORT
