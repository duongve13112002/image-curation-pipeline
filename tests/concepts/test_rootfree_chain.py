"""T-ROOTFREE fix round 1 (RF-C1, decision 307): files directly in a folder-mode source root are free-style from S3 on,
proven end to end over the REAL stage readers and writers, S3 -> S5 -> S6 -> S7 queue -> S8 -> S9, one store per tree.

The only doubles are LABELLED and test-only: the S0-S2 tower doubles of `c_helpers` (as every S3 test), an S4 singleton
clustering (`_singletons`: these trees hold no near-duplicate) and a hand-made S6 calibrator file (`_calibrator`: p is high
for the own concept and low for every other one, so no S7 request is queued; not a fit). Every stage reads the tables the
stage before it committed. A root file is compared with the same bytes in a free-style source: its routing row, its
decision and its manifest row are equal apart from the columns that name the source, the path or an attempt."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

_TESTS = Path(__file__).resolve().parents[1]
for _sub in ("flags", "router", "decision", "export"):  # the helper modules of the S5, S6, S8 and S9 tests
    sys.path.insert(0, str(_TESTS / _sub))

from s6_helpers import s6_calibrator_doc, s6_settings, s6_write_json  # noqa: E402
from s8_helpers import KEYWORD, SCORER, settings, values  # noqa: E402
from s9_helpers import export_settings  # noqa: E402
from test_s3_rootfree import _per_image, _same, run  # noqa: E402

from c_helpers import Project, build_project, tinted_jpeg  # noqa: E402
from curation.concepts import (  # noqa: E402
    open_chain,
    read_concept_scores,
    read_concept_stats,
    read_concepts,
    read_keyword_scores,
)
from curation.decision import run_decisions  # noqa: E402
from curation.decision.inputs import StorageDecisionInputs, rebuild_queue  # noqa: E402
from curation.dedup.tables import CLUSTERS_FILE, CLUSTERS_SCHEMA, CLUSTERS_STAGE, EDGES_FILE, EDGES_SCHEMA  # noqa: E402
from curation.export import read_manifest, run_export  # noqa: E402
from curation.flags import FlagsSettings, rep_hash, run_s5  # noqa: E402
from curation.flags.inputs import StorageFlagInputs  # noqa: E402
from curation.router import run_router  # noqa: E402
from curation.router.artifact import body_sha256  # noqa: E402
from curation.router.inputs import StorageInputs  # noqa: E402
from curation.router.run import read_routing  # noqa: E402
from curation.storage import ShardState, shard_id_for  # noqa: E402
from s5_helpers import s5_values  # noqa: E402

SRC = "main"
RUN = "r1"
S4_SHARD = shard_id_for(CLUSTERS_STAGE, "all")
# columns that name the source, the file or an attempt (the S6 stage hash binds the profile's source modes): the only
# ones a root file and its free-style twin may differ in
WHERE = {
    "source_id",
    "relative_path",
    "occurrence_id",
    "rep_occurrence_id",
    "run_id",
    "config_hash",
    "stage_hash",
}


@dataclass
class Chain:
    s3: Any
    s5: Any
    s6: Any
    queue: list[Any]
    s8: Any
    s9: Any
    routing: list[dict[str, Any]]
    manifest: list[dict[str, Any]]


def _mode(p: Project) -> str:
    return str(p.sources[0]["mode"]) if p.sources else "folder"


def _flags(p: Project) -> FlagsSettings:
    vals = s5_values(p.root)
    if p.sources:
        vals["input"]["sources"] = [dict(s) for s in p.sources]
    return FlagsSettings.from_values(vals)


def _singletons(p: Project, fs: FlagsSettings) -> None:
    """LABELLED S4 DOUBLE: every content its own cluster, committed once (a resumed run reads the same attempt)."""
    if p.store.read_state(CLUSTERS_STAGE, S4_SHARD) is not None:
        return
    raw = StorageFlagInputs(p.store, fs).load()
    files = [int(n) for n in raw.occ_node]
    rows = [
        {
            "content_id": c,
            "cluster_id": c,
            "cluster_size": 1,
            "n_occurrences": files.count(i),
            "guard": "none",
            "embedding_status": "ok",
        }
        for i, c in enumerate(raw.content_ids)
    ]
    with p.store.shard_writer(CLUSTERS_STAGE, S4_SHARD, "sha256:s4-test", "sha256:s4-singletons") as w:
        w.write_parquet(CLUSTERS_FILE, pa.Table.from_pylist(rows, schema=CLUSTERS_SCHEMA))
        w.write_parquet(EDGES_FILE, EDGES_SCHEMA.empty_table())


def _calibrator(p: Project, rs: Any) -> None:
    """LABELLED S6 CALIBRATOR DOUBLE (not a fit), written only when the source has a concept: p = sigmoid(20 is_own - 10)
    for both heads, so the own concept is present and every other concept absent."""
    if _mode(p) != "folder" or read_concepts(p.store, open_chain(p.store, p.settings(), SRC)).num_rows == 0:
        return
    doc = s6_calibrator_doc(
        rs, model_id=StorageInputs(p.store, p.settings(), None).model_id()
    )  # no rep table read
    for head in doc["heads"].values():
        head["coef"] = [20.0 if f == "is_own" else 0.0 for f in head["features"]]
        head["intercept"] = -10.0
    del doc["sha256"]
    doc["sha256"] = body_sha256(doc)
    s6_write_json(p.store, "router_calibrator.json", doc)


def _chain(p: Project, *, baseline: bool = False) -> Chain:
    """S3 -> S4 double -> S5 -> S6 -> S7 queue -> S8 -> S9 on the project's store, every stage over the real readers."""
    mode = _mode(p)
    s3 = run(p)
    fs = _flags(p)
    _singletons(p, fs)

    def s4_double() -> ShardState:
        state = p.store.read_state(CLUSTERS_STAGE, S4_SHARD)
        assert state is not None
        return state

    s5 = run_s5(p.store, fs) if baseline else run_s5(p.store, fs, s4=s4_double)
    rs = s6_settings(**{"input.sources": [{"id": SRC, "mode": mode}]})
    _calibrator(p, rs)
    s6 = run_router(p.store, rs, StorageInputs(p.store, p.settings(), rep_hash(fs)), relations=None)
    tables = read_routing(p.store, [SRC])[0]
    queue = rebuild_queue(4, SCORER, KEYWORD, True, tables)
    dv = values()
    dv["input"]["sources"] = [{"id": SRC, "mode": mode}]
    ds = settings(dv)
    di = StorageDecisionInputs(p.store, [SRC], p.settings(), chunk_set=None, rep_stage_hash=rep_hash(fs))
    s8 = run_decisions(p.store, ds, di, run_id=RUN)
    s9 = run_export(p.store, export_settings(), ds, di, run_id=RUN)
    assert s9.latest is not None
    manifest = read_manifest(p.root / "data" / s9.latest["manifests"][SRC]).to_pylist()
    routing = [r for t in tables for r in t.to_pylist()]
    return Chain(s3, s5, s6, queue, s8, s9, routing, manifest)


def _by_path(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["relative_path"]: r for r in rows}


def _what(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in WHERE}


def _project(factory: pytest.TempPathFactory, files: dict[str, bytes], mode: str = "folder") -> Project:
    root = factory.mktemp("c") / "p"  # short: Windows refuses keys past 259 characters
    root.mkdir()
    return build_project(root, files, mode=mode)


def _root_only() -> dict[str, bytes]:
    return {
        "r1.jpg": tinted_jpeg((50, 100, 150), 201),
        "r2.jpg": tinted_jpeg((80, 120, 190), 202),
        "info.txt": b"Rootword | rootkw\nA root description",
    }


def _nested() -> dict[str, bytes]:
    return {
        "r1.jpg": tinted_jpeg((100, 150, 200), 101),
        "info.txt": b"Rootword | rootkw\nA root description",
        "mapping.csv": b"folder,name,description\n,rootcsv,root row\nin,rootleaf,root leaf row\nouter,Parent,outer row\n",
        "reference/x.jpg": tinted_jpeg((140, 170, 200), 102),
        "outer/a.jpg": tinted_jpeg((30, 50, 200), 103),
        "outer/b.jpg": tinted_jpeg((40, 60, 210), 104),
        "outer/inner/a.jpg": tinted_jpeg((200, 60, 70), 105),
        "outer/inner/b.jpg": tinted_jpeg((220, 70, 80), 106),
        "outer/inner/info.txt": b"Nested | second\nA nested description",
    }


ROOT_FILES = {"r1.jpg", "r2.jpg", "info.txt"}  # what the free-style twin and the stripped tree are built from


def _twin(files: dict[str, bytes]) -> dict[str, bytes]:
    """The root images alone, for the free-style source (same bytes, so the same content ids)."""
    return {k: v for k, v in files.items() if k in ROOT_FILES and k.endswith(".jpg")}


def _images(c: Chain) -> dict[str, dict[str, Any]]:
    return {k: v for k, v in _by_path(c.manifest).items() if k.endswith(".jpg")}


def _assert_root_rows_are_free_style(c: Chain, free: Chain, roots: set[str]) -> None:
    routed, free_routed = _by_path(c.routing), _by_path(free.routing)
    images, free_images = _images(c), _images(free)
    for path in roots:
        assert routed[path]["concept_ordinal"] is None
        assert routed[path]["band"] == "general_only"
        assert _what(routed[path]) == _what(free_routed[path])
        assert images[path]["tags"] == [] and images[path]["remove"] is False
        assert _what(images[path]) == _what(free_images[path])


def test_a_root_only_folder_source_keeps_every_image_untagged_through_s9(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """(a) a folder-mode source whose images all sit in its root: no concept, every image in the manifest with the
    general filters only, `tags == []`, never an empty manifest, the same rows as a free-style source."""
    files = _root_only()
    c = _chain(_project(tmp_path_factory, files))
    free = _chain(_project(tmp_path_factory, _twin(files), mode="free_style"))
    rep = c.s3.sources[SRC]
    assert (rep.n_concepts, rep.n_images) == (0, 0)
    assert all(ph.status == "done" for ph in c.s5.phases), c.s5.text()
    assert c.queue == []  # S7 has nothing to ask
    assert c.s8.status == "done" and c.s9.status == "done", (c.s8.text(), c.s9.text())
    assert set(_images(c)) == {"r1.jpg", "r2.jpg"}  # every image, never a silent empty manifest
    assert all(r["reasons"] for r in _images(c).values())  # the general filters ran on them
    _assert_root_rows_are_free_style(c, free, {"r1.jpg", "r2.jpg"})


def test_b_nested_concepts_with_root_files_give_no_root_concept_or_tag(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """(b) nested `outer` and `outer/inner` concepts, a root image, a root `info.txt`, CSV rows naming the root (by path
    `""` and by its leaf `in`) and a `reference/` folder directly under the root: no root-derived concept or tag anywhere,
    the subfolder concepts and rows equal to the same tree without the root files, the root file a free-style row."""
    files = _nested()
    stripped = {k: v for k, v in files.items() if k not in ROOT_FILES}
    p, q = _project(tmp_path_factory, files), _project(tmp_path_factory, stripped)
    c, s = _chain(p), _chain(q)
    free = _chain(_project(tmp_path_factory, _twin(files), mode="free_style"))

    ca, cb = open_chain(p.store, p.settings(), SRC), open_chain(q.store, q.settings(), SRC)
    concepts = read_concepts(p.store, ca)
    assert concepts.column("folder").to_pylist() == ["outer", "outer/inner"]
    assert concepts.equals(read_concepts(q.store, cb))
    assert read_concept_stats(p.store, ca).equals(read_concept_stats(q.store, cb))
    for reader in (read_concept_scores, read_keyword_scores):
        _same(_per_image(p, reader), _per_image(q, reader))

    keywords = {k for row in concepts.to_pylist() for k in row["keywords"]}
    # no tag from the root name, its text file or the CSV rows naming it
    assert all(set(r["tags"]) <= keywords for r in c.manifest)
    assert c.queue == [] and s.queue == []
    assert c.s8.status == "done" and c.s9.status == "done", (c.s8.text(), c.s9.text())
    _assert_root_rows_are_free_style(c, free, {"r1.jpg"})

    sub = {k: v for k, v in _images(c).items() if k != "r1.jpg"}
    assert set(sub) == set(_images(s))
    # the folder path really ran: the nested images carry their own concept's keywords (the `outer` images go to review
    # on the general flags the S2 score doubles give their colours, which is not what this test is about)
    inner = next(r["keywords"] for r in concepts.to_pylist() if r["folder"] == "outer/inner")
    assert inner and all(sub[k]["tags"] == inner for k in ("outer/inner/a.jpg", "outer/inner/b.jpg"))
    for path, row in sub.items():
        assert _what(row) == _what(_images(s)[path])
    routed, routed_s = _by_path(c.routing), _by_path(s.routing)
    for path in sub:
        assert _what(routed[path]) == _what(routed_s[path])


@pytest.mark.parametrize("layout", ["root_only", "nested"])
def test_c_a_resumed_chain_reruns_nothing(tmp_path_factory: pytest.TempPathFactory, layout: str) -> None:
    """(c) the same chain run again on the same store: S3 runs no stage, S5, S6 and S8 resume every shard, S9 writes
    nothing; the manifest is unchanged."""
    p = _project(tmp_path_factory, _root_only() if layout == "root_only" else _nested())
    first = _chain(p)
    again = _chain(p)
    assert again.s3.sources[SRC].ran == []
    assert all(ph.status == "resumed" for ph in again.s5.phases), again.s5.text()
    assert again.s6.shards and all(r.status == "resumed" for r in again.s6.shards)
    assert again.s8.shards and all(r.status == "resumed" for r in again.s8.shards), again.s8.text()
    assert again.s9.status == "resumed", again.s9.text()
    assert again.manifest == first.manifest
