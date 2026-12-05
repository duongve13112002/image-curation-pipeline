"""PF-020, R-030/R-032: S3's row-wise conversions grow with score rows consumed by S6."""

from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np

from curation.concepts import compute
from curation.concepts.kernels import NumpyBackend
from curation.router.calibrator import parse_calibrator
from curation.router.run import route_shard, source_ctx


def test_score_rows_and_router_consumer(tmp_path, monkeypatch):
    for name in ("stages", "router"):
        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / name))
    from s6_helpers import MODEL, SRC, S6Inputs, s6_calibrator_doc, s6_rep, s6_settings

    # test double: provide tiny in-memory upstream shards and capture the real S3 table at commit.
    class Store:
        def resume_check(self, *args):
            return NS(done=False)

    saved = {}
    monkeypatch.setattr(compute, "adoption_of", lambda settings: None)
    monkeypatch.setattr(compute, "hash_parts", lambda settings: {})
    monkeypatch.setattr(
        compute,
        "commit_shard",
        lambda store, stage, shard, h, d, tables, **kw: (saved.update(tables) or "attempt", ""),
    )
    n = [1]
    monkeypatch.setattr(
        compute,
        "read_population",
        lambda store, ref, dim: ([f"c{i}" for i in range(n[0])], np.tile([[1.0, 0.0]], (n[0], 1))),
    )
    monkeypatch.setattr(compute, "own_ordinals", lambda store, ref, folders, cids: [[0] for _ in cids])
    calls = []
    original = compute.nullable_floats

    # test double: count calls while retaining the actual nullable-float conversion.
    def counted(values):
        calls.append(1)
        return original(values)

    monkeypatch.setattr(compute, "nullable_floats", counted)
    settings = NS(main=NS(output_dim=2, model_ref=MODEL), run=NS(score_block=32), top_k=1, mad_scale=1.0)
    context = NS(hashes=NS(scores="hash"), n_concepts=1)
    ref = NS(job=NS(shard_id="s0"))
    stats = NS(
        concept_median=np.array([0.0]),
        concept_mad=np.array([1.0]),
        keyword_median=np.array([0.0]),
        keyword_mad=np.array([1.0]),
    )
    concepts = NS(
        folder_to_ordinal={"cat": 0},
        proto_sums=np.array([[2.0, 0.0]]),
        proto_counts=np.array([2]),
        keywords=[("cat",)],
    )
    backend = NumpyBackend()
    inputs = NS(
        concepts=concepts,
        stats=stats,
        concept_prepared=backend.prepare([np.array([[1.0, 0.0]])]),
        keyword_prepared=backend.prepare([np.array([[1.0, 0.0]])]),
        keyword_of=[[]],
    )
    router_settings = s6_settings()
    calibrator = parse_calibrator(s6_calibrator_doc(router_settings), router_settings, model_id=MODEL)
    counts = []
    for size in (1, 4):
        n[0] = size
        calls.clear()
        result = compute.score_shard(Store(), settings, context, ref, "digest", inputs, backend)
        assert result.statuses["scored"] == size
        rows = saved[compute.FILE_SCORES].to_pylist()
        reps = [s6_rep(f"k{i}", f"c{i}", "cat") for i in range(size)]
        # test double: router storage provider holds the actual S3 table produced above.
        router_inputs = S6Inputs(reps, rows)
        ctx = source_ctx(router_inputs, SRC)
        routed = route_shard(router_settings, calibrator, router_inputs, {SRC: ctx}, {}, reps, SRC, "s0")
        assert len(routed) == size
        assert all(row.p_present is not None for row in routed)
        counts.append(len(calls))
    assert counts[1] <= counts[0], f"per-row conversions grew from {counts[0]} to {counts[1]}"
