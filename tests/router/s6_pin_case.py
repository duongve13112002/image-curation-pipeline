"""T-REFINFO B5 pin case (test-only): the S6 output of a fixed synthetic scenario, reduced to digests. It uses only APIs
that exist before B5 (`run_router`, `_own_features`, the `s6_helpers` doubles), so the same function run against the
main-branch sources gives the bytes that `test_s6_refann.py::test_pin` pins: with `router.candidates.reference_ann`
false, B5 must not move them."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from s6_helpers import (
    FREE,
    S6Inputs,
    s6_calibrator_doc,
    s6_keyword_row,
    s6_rep,
    s6_score_row,
    s6_settings,
    s6_store,
    s6_write_json,
)

FEATURES = ["rank_fraction", "z", "margin", "proto_cos", "is_own"]


def pin_inputs() -> S6Inputs:
    reps = [
        s6_rep("k1", "c1", "cat"),
        s6_rep("k2", "c2", "dog"),
        s6_rep("k3", "c3", "bird"),
        s6_rep("k5", "c5", "duo"),
        s6_rep("k6", "c6", "x", source=FREE, path="x/k6.jpg"),
        s6_rep("k9", "c9", "cat", members=[("a", "cat"), ("a", "dog"), ("a", "bird")]),
    ]
    scores = [
        s6_score_row("c1", own={0: (3.0, 0.9)}, topk=[(0, 0.95, 3.0), (2, 0.6, 1.5), (1, 0.4, -0.5)]),
        s6_score_row("c2", own={1: (-3.0, 0.05)}, topk=[(0, 0.9, 2.5), (1, 0.8, -3.0), (2, 0.1, -1.0)]),
        s6_score_row("c3", own={2: (-3.0, None)}),
        s6_score_row("c5", own={3: (-3.0, 0.1)}, topk=[(3, 0.7, 0.4), (0, 0.65, None)]),
        s6_score_row("c9", own={0: (3.0, 0.9)}, topk=[(1, 0.7, 0.2)]),
    ]
    keywords = [s6_keyword_row("c5", 3, 0, 2.0), s6_keyword_row("c5", 3, 1, -2.0)]
    return S6Inputs(reps, scores, keywords, healthy={2: False})


def _plain(v: Any) -> Any:
    if isinstance(v, float) and math.isnan(v):
        return "nan"
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return v


def _digest(obj: Any) -> str:
    raw = json.dumps(_plain(obj), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def pin_case(root: Any) -> dict[str, str]:
    """{stage hash, routing rows digest, shard digests, feature rows digest} of the fixed scenario."""
    from curation.router import read_routing, run_router
    from curation.router.run import _own_features, _Pending, source_ctx

    s = s6_settings(**{"router.calibrator.features": FEATURES})
    inputs = pin_inputs()
    store = s6_store(root)
    try:
        s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
        summary = run_router(store, s, inputs, relations=None)
        tables, _ = read_routing(store, [src.id for src in s.sources])
        rows = sorted((r for t in tables for r in t.to_pylist()), key=lambda r: r["cluster_id"])
        states = []
        for res in sorted(summary.shards, key=lambda r: r.shard):
            st = store.read_state("router", res.shard)
            states.append((res.shard, None if st is None else st.input_digest))
        ctx = source_ctx(inputs, "a")
        feats = []
        rep_of = {r["content_id"]: r for r in inputs.reps}
        for row in inputs.scores:
            p = _Pending(rep_of[row["content_id"]])
            _own_features(s, ctx, p, row)
            feats.append((row["content_id"], p.own_feat, [(o, f, sc) for o, f, sc in p.cand_feats]))
        return {
            "stage_hash": summary.stage_hash,
            "routing": _digest(rows),
            "states": _digest(states),
            "features": _digest(feats),
        }
    finally:
        store.close()
