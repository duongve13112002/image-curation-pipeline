"""T-ROOTFREE (decision 307): files directly in a folder-mode source root are free-style from S3 on. S3 runs on the real
S0/S1/S2 pass with LABELLED DOUBLES of the towers (`c_helpers`), as `test_s3_stage.py`.

Differential: the same tree with and without its root files gives equal S3 rows (concepts, statistics, scores, keyword
scores, health), because a free-style file has no S3 row and never enters a concept's statistics. Columns that may
differ: none of the tables' columns; only the shard ids, the input digests and the attempt ids of the committed states
(the decode shards hold other files), and the concept report's `notes` (the root count)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from c_helpers import Project, ThreadLauncher, build_project, factory_for, idle_probe, tinted_jpeg, tree_files
from curation.concepts import (
    open_chain,
    read_concept_scores,
    read_concept_stats,
    read_concepts,
    read_folder_health,
    read_keyword_scores,
    read_keyword_stats,
    read_prototypes,
    read_report,
    run_concepts,
)
from gp_doubles import FaultPlan


def run(p: Project) -> Any:
    return run_concepts(
        p.store,
        p.settings(),
        run_id="run-s3",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir))),
        backend_name="numpy",
        launcher=ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def _rows(table: pa.Table, key: str) -> list[dict[str, Any]]:
    """Rows sorted by `key`, the first row per key (S6 reads the first row of a content)."""
    out: dict[Any, dict[str, Any]] = {}
    for r in table.to_pylist():
        out.setdefault(r[key], r)
    return [out[k] for k in sorted(out)]


def _same(a: Any, b: Any) -> None:
    """Equal values; floats (alone or in lists) to a relative 1e-6, everything else exactly."""
    if isinstance(a, float) or isinstance(b, float):
        assert a == pytest.approx(b, rel=1e-6, abs=1e-7)
    elif isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys()
        for k in a:
            _same(a[k], b[k])
    elif isinstance(a, list | tuple):
        assert isinstance(b, list | tuple) and len(a) == len(b)
        for x, y in zip(a, b, strict=True):
            _same(x, y)
    else:
        assert a == b


def _per_image(p: Project, reader: Any) -> list[dict[str, Any]]:
    chain = open_chain(p.store, p.settings(), "main")
    tables = [t for _ref, t in reader(p.store, chain)]
    return _rows(pa.concat_tables(tables), "content_id") if tables else []


def test_root_files_leave_s3_and_the_rest_is_equal_to_the_tree_without_them(
    root: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    with_root = tree_files()
    assert {k for k in with_root if "/" not in k and k.endswith(".jpg")} == {"img00.jpg", "img01.jpg"}
    without = {k: v for k, v in with_root.items() if "/" in k or not k.endswith(".jpg")}
    other = tmp_path_factory.mktemp("c") / "p"
    other.mkdir()
    a, b = build_project(root, with_root), build_project(other, without)
    ra, rb = run(a), run(b)
    assert ra.sources["main"].n_concepts == rb.sources["main"].n_concepts == 7
    assert ra.sources["main"].n_images == rb.sources["main"].n_images == 27
    ca, cb = (open_chain(p.store, p.settings(), "main") for p in (a, b))
    assert read_concepts(a.store, ca).equals(read_concepts(b.store, cb))
    assert read_concept_stats(a.store, ca).equals(read_concept_stats(b.store, cb))
    assert read_folder_health(a.store, ca).equals(read_folder_health(b.store, cb))
    # equal sets of images in other S2 shard groupings: the float sums and the block products may round differently
    # in the last bits (BLAS), so the float columns are compared to 1e-6, every other column exactly
    _same(read_prototypes(a.store, ca).to_pylist(), read_prototypes(b.store, cb).to_pylist())
    _same(read_keyword_stats(a.store, ca).to_pylist(), read_keyword_stats(b.store, cb).to_pylist())
    _same(_per_image(a, read_concept_scores), _per_image(b, read_concept_scores))
    _same(
        sorted(_per_image(a, read_keyword_scores), key=str),
        sorted(_per_image(b, read_keyword_scores), key=str),
    )
    root_contents = set()
    from curation.concepts.inputs import plan_s2, read_files_rows

    for ref in plan_s2(a.store, a.settings(), "main"):
        for f in read_files_rows(a.store, ref).to_pylist():
            if f["folder"] == "":
                root_contents.add(f["content_id"])
    assert len(root_contents) == 2
    assert not root_contents & {r["content_id"] for r in _per_image(a, read_concept_scores)}
    notes = read_report(a.store, ca)["notes"]
    assert any(
        "2 image file(s) directly in the source root are free-style (decision 307)" in n for n in notes
    )
    assert not any("decision 307" in n for n in read_report(b.store, cb)["notes"])


def test_a_folder_source_with_only_root_images_has_no_concept_and_s3_does_not_fail(root: Path) -> None:
    """The empty-root case: S3 commits an empty chain (no concept, no score row), reported, never a crash."""
    files = {f"img{i}.jpg": tinted_jpeg((40 + 30 * i, 90, 160), 400 + i) for i in range(3)}
    files["info.txt"] = b"Root words | ignored"
    p = build_project(root, files)
    rep = run(p).sources["main"]
    assert (rep.n_concepts, rep.n_images) == (0, 0)
    chain = open_chain(p.store, p.settings(), "main")
    assert read_concepts(p.store, chain).num_rows == 0
    assert _per_image(p, read_concept_scores) == []
    assert read_folder_health(p.store, chain).num_rows == 0
    notes = read_report(p.store, chain)["notes"]
    assert any("3 image file(s) directly in the source root are free-style" in n for n in notes)
    assert any("concept text file(s) in the source root ignored (info.txt)" in n for n in notes)
    again = run(p).sources["main"]  # resumable: nothing reruns
    assert again.ran == []
