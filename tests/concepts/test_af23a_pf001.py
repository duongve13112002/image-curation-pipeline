"""PF-001: statistics read each population shard once per stage (labelled S2 doubles)."""

from dataclasses import replace
from pathlib import Path
from threading import local

import numpy as np
import pytest
from test_refscore import _s3, _tree

from c_helpers import build_project
from curation.concepts import stat_intermediate
from curation.concepts.compute import fill_slab
from curation.concepts.kernels import NumpyBackend
from curation.concepts.loader import load_text
from curation.concepts.plan import stage_hash
from curation.concepts.run import current_chain, prepare_source
from curation.concepts.tables import SPACE_CONCEPT, STAGE_CONCEPTS, STAGE_REF_STATS, STAGE_STATS


def test_population_is_read_once_per_statistics_stage(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch
) -> None:
    # a short root (the suite's `mktemp("c")` pattern): the long test-name folder overran the Windows 259-character
    # key path on the CI runner (run 47479179680)
    project = build_project(tmp_path_factory.mktemp("c"), _tree())
    reads = []
    worker = local()
    real = stat_intermediate.read_population
    real_write = stat_intermediate.write_part

    def write(*args, **kwargs):
        worker.stage = "reference" if kwargs.get("refs") is not None else "concept"
        return real_write(*args, **kwargs)

    def read(store, ref, dim):
        reads.append((worker.stage, ref.job.shard_id))
        return real(store, ref, dim)

    monkeypatch.setattr(stat_intermediate, "read_population", read)
    monkeypatch.setattr(stat_intermediate, "write_part", write)
    try:
        _s3(project, **{"concepts.stats.concept_block": 1})
        from collections import Counter

        settings = project.settings(**{"concepts.stats.concept_block": 1})
        prep = prepare_source(project.store, settings, settings.sources[0])
        expected = {(stage, ref.job.shard_id) for stage in ("concept", "reference") for ref in prep.refs}
        assert set(reads) == expected
        assert set(Counter(reads).values()) == {1}
        reads.clear()
        _s3(project, **{"concepts.stats.concept_block": 1})
        assert not reads
    finally:
        project.store.close()


def test_route_identity_only_changes_statistics_hashes(tmp_path: Path, monkeypatch) -> None:
    from c_helpers import s3_values
    from curation.concepts.settings import ConceptsSettings

    settings = ConceptsSettings.from_values(s3_values(tmp_path))
    stages = (STAGE_CONCEPTS, STAGE_STATS, STAGE_REF_STATS)
    before = [stage_hash(settings, stage, {}) for stage in stages]
    monkeypatch.setattr(stat_intermediate, "ROUTE", "different-test-route")
    after = [stage_hash(settings, stage, {}) for stage in stages]
    assert before[0] == after[0]
    assert before[1] != after[1]
    assert before[2] != after[2]


def test_interrupted_parts_resume_and_equal_serial(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch
) -> None:
    project = build_project(tmp_path_factory.mktemp("c"), _tree())  # short root, as above
    try:
        settings = project.settings(**{"concepts.stats.concept_block": 1})
        _s3(project, **{"concepts.stats.concept_block": 1})
        prep = prepare_source(project.store, settings, settings.sources[0])
        ctx = current_chain(project.store, settings, prep).ctx
        ctx = replace(ctx, hashes=replace(ctx.hashes, stats="sha256:" + "1" * 64))
        assert len(ctx.refs) > 1
        text = load_text(project.store, settings, ctx)
        backend = NumpyBackend()
        reads = []
        real = stat_intermediate.read_population

        def read(store, ref, dim):
            reads.append(ref.job.shard_id)
            return real(store, ref, dim)

        monkeypatch.setattr(stat_intermediate, "read_population", read)
        stat_intermediate.write_part(project.store, settings, ctx, ctx.refs[0], ctx.stats, backend, text=text)
        reads.clear()
        for ref in ctx.refs:
            stat_intermediate.write_part(project.store, settings, ctx, ref, ctx.stats, backend, text=text)
        assert reads == [r.job.shard_id for r in ctx.refs[1:]]
        for block in ctx.stats:
            mats = text.concept_mats if block.space == SPACE_CONCEPT else [text.keyword_mat]
            prepared = backend.prepare([m[block.lo : block.hi] for m in mats])
            serial = fill_slab(
                project.store,
                ctx.refs,
                int(settings.main.output_dim or 0),
                settings.run.score_block,
                ctx.n_images,
                block.hi - block.lo,
                lambda x, p=prepared: backend.scores(x, p),
            )
            np.testing.assert_array_equal(
                stat_intermediate.read_slab(project.store, ctx, ctx.stats, block), serial
            )
        total = 0
        for ref in ctx.refs:
            shard, _ = stat_intermediate.identity(ctx, ref, ctx.stats)
            state = project.store.read_state(stat_intermediate.CONCEPT_STAGE, shard)
            assert state is not None
            total += sum(entry.size for entry in state.files)
        print(f"intermediate_bytes={total} images={ctx.n_images} blocks={len(ctx.stats)}")
    finally:
        project.store.close()
