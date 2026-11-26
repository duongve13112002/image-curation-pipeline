"""Helpers of the S6 tests (test-only code, never imported by the package).

Everything here is a LABELLED DOUBLE or a synthetic table of the shape the contract gives (contracts/README.md): the
fitted calibrator is a hand-made file (`s6_calibrator_doc`: p = sigmoid(z), so a test fixes a probability with one number),
and `S6Inputs` feeds the stage plain tables instead of reading the S3 chain. Every number is a test value, not a
recommendation and not a fitted value."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
from probe_values import decision_probe_values, probe_values, router_probe_values

from curation.concepts.tables import REF_SCORES_SCHEMA
from curation.router import RouterSettings
from curation.router.artifact import body_sha256
from curation.router.calibrator import NULLABLE
from curation.router.inputs import FILES_SCHEMA, REPS_SCHEMA
from curation.storage import Storage
from curation.storage.base import write_bytes
from stage_helpers import open_store

MODEL = "model-test-1"
SRC = "a"  # the folder-mode source
FREE = "f"  # the free-style source
# concepts of source `a`: ordinal -> (folder, keywords)
CONCEPTS: dict[int, tuple[str, tuple[str, ...]]] = {
    0: ("cat", ("cat",)),
    1: ("dog", ("dog",)),
    2: ("bird", ("bird",)),
    3: ("duo", ("red", "blue")),
}


def s6_values(**overrides: Any) -> dict[str, Any]:
    """Every block `RouterSettings.from_values` reads, with explicit test values. `overrides` are dotted paths."""
    values: dict[str, Any] = {
        "router": {
            "calibrator": {
                "kind": "logistic",
                "features": ["z", "proto_cos", "is_own"],
                "keyword_features": ["z", "is_own"],
                "artifact": "router_calibrator.json",
            },
            "candidates": {"reference_ann": False},  # T-REFINFO B5: the examples' value
            "present_auto_accept": True,
            "keyword_auto_accept": True,  # labelled test value: today's behaviour; the examples ship false
            "present_p_min": 0.9,
            "absent_p_max": 0.1,
            "absent_proto_cos_max": 0.2,
            "candidate_p_min": 0.3,
            "keyword_present_p_min": 0.6,
            "precision_target": 0.95,
            "probe": router_probe_values(),  # T-032
        },
        "concepts": {"top_k": 3, "probe": probe_values()},
        "decision": {"probe": decision_probe_values()},
        "input": {"sources": [{"id": SRC, "mode": "folder"}, {"id": FREE, "mode": "free_style"}]},
        "runtime": {"cpu_workers": 2},
    }
    for dotted, value in overrides.items():
        cur: Any = values
        parts = dotted.split(".")
        for part in parts[:-1]:
            cur = cur[part]
        cur[parts[-1]] = value
    return values


def s6_settings(**overrides: Any) -> RouterSettings:
    return RouterSettings.from_values(s6_values(**overrides))


def s6_minus(values: dict[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    del cur[parts[-1]]
    return out


def s6_calibrator_doc(
    settings: RouterSettings | None = None, *, model_id: str = MODEL, kind: str = "logistic"
) -> dict[str, Any]:
    """A fitted-calibrator DOUBLE (not a fit): p = sigmoid(z) for both heads, so a test sets p through `z`."""
    s = settings or s6_settings()

    def head(features: tuple[str, ...]) -> dict[str, Any]:
        fill = {f: 0.0 for f in features if f in NULLABLE}
        if kind == "logistic":
            return {
                "features": list(features),
                "fill": fill,
                "coef": [1.0 if f == "z" else 0.0 for f in features],
                "intercept": 0.0,
            }
        j = list(features).index("z")  # one stump on z: leaf values -4 and +4 around z = 0
        return {
            "features": list(features),
            "fill": fill,
            "init": 0.0,
            "learning_rate": 1.0,
            "trees": [
                {
                    "feature": [j, -1, -1],
                    "threshold": [0.0, 0.0, 0.0],
                    "left": [1, -1, -1],
                    "right": [2, -1, -1],
                    "value": [0.0, -4.0, 4.0],
                }
            ],
        }

    doc: dict[str, Any] = {
        "schema": "router_calibrator.v0",
        "kind": kind,
        "identity": {
            "embedding_model_id": model_id,
            "fit_id": "fit-test",
            "evidence_report": "reports/test.md",
            # decision 292: the no-reference artifact never records `reference_ann` (the reference artifact does)
        },
        "heads": {"concept": head(s.features), "keyword": head(s.keyword_features)},
    }
    doc["sha256"] = body_sha256(doc)
    return doc


# T-REFFALLBACK (decision 292): a labelled test `router.reference` block (cuts are test values, never fitted ones)
S6_REFERENCE = {
    "features": ["z", "ref_max_z"],
    "artifact": "router_reference_calibrator.json",
    "present_p_min": 0.95,
    "absent_p_max": 0.05,
    "absent_proto_cos_max": 0.1,
    "candidate_p_min": 0.3,
}


def s6_reference_doc(
    settings: RouterSettings, *, coef: dict[str, float] | None = None, model_id: str = MODEL
) -> dict[str, Any]:
    """A reference-calibrator DOUBLE (decision 292, not a fit): logistic over `router.reference.features` with `coef`
    (default p = sigmoid(z)); fill 0 for every nullable feature; `reference_ann` the settings' toggle."""
    assert settings.reference is not None
    feats = settings.reference.features
    weights = coef or {"z": 1.0}
    doc: dict[str, Any] = {
        "schema": "router_reference_calibrator.v0",
        "kind": "logistic",
        "identity": {
            "embedding_model_id": model_id,
            "fit_id": "fit-test",
            "evidence_report": "reports/test.md",
            "reference_ann": settings.reference_ann,
        },
        "heads": {
            "concept": {
                "features": list(feats),
                "fill": {f: 0.0 for f in feats if f in NULLABLE},
                "coef": [weights.get(f, 0.0) for f in feats],
                "intercept": 0.0,
            }
        },
    }
    doc["sha256"] = body_sha256(doc)
    return doc


def s6_write_json(store: Storage, name: str, doc: Mapping[str, Any]) -> None:
    import json

    write_bytes(store.backend, name, json.dumps(doc).encode("utf-8"))


def s6_store(root: Path, **kw: Any) -> Storage:
    return open_store(root, **kw)


# ---- synthetic S3 tables --------------------------------------------------------------------------------------------
def s6_score_row(
    content: str,
    *,
    own: Mapping[int, tuple[float | None, float | None]] | None = None,
    topk: list[tuple[int, float, float | None]] | None = None,
) -> dict[str, Any]:
    """A `concept_scores` row. `own`: ordinal -> (z, proto_cos); `topk`: (ordinal, score, z) by score descending."""
    own = own or {}
    topk = topk or []
    ordinals = sorted(own)
    return {
        "content_id": content,
        "model_id": MODEL,
        "topk_concept_ids": [t[0] for t in topk],
        "topk_scores": [t[1] for t in topk],
        "topk_z": [t[2] for t in topk],
        "own_concept_ids": ordinals,
        "own_scores": [0.5] * len(ordinals),
        "own_z": [own[o][0] for o in ordinals],
        "own_rank": [1] * len(ordinals),
        "own_margin": [None] * len(ordinals),
        "proto_cos_own": [own[o][1] for o in ordinals],
        "stage_hash": "h",
    }


def s6_keyword_row(content: str, ordinal: int, index: int, z: float | None) -> dict[str, Any]:
    return {
        "content_id": content,
        "concept_ordinal": ordinal,
        "keyword_index": index,
        "model_id": MODEL,
        "score": 0.5,
        "z": z,
        "rank": 1,
        "stage_hash": "h",
    }


def s6_rep(
    cluster: str,
    content: str,
    folder: str,
    *,
    source: str = SRC,
    path: str | None = None,
    members: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "cluster_id": cluster,
        "content_id": content,
        "source_id": source,
        "relative_path": path or f"{folder}/{cluster}.jpg",
        "folder": folder,
        "members": [{"source_id": s, "folder": f} for s, f in (members or [(source, folder)])],
    }


class S6Inputs:
    """A labelled in-memory provider of `RouterInputs` (TEST DOUBLE of `StorageInputs`)."""

    def __init__(
        self,
        reps: list[dict[str, Any]],
        scores: list[dict[str, Any]],
        keywords: list[dict[str, Any]] | None = None,
        *,
        healthy: Mapping[int, bool] | None = None,
        shards: int = 1,
        digest: str = "digest-1",
    ) -> None:
        self.reps, self.scores, self.keywords = reps, scores, keywords or []
        self.healthy = dict.fromkeys(CONCEPTS, True) | dict(healthy or {})
        self.n_shards = shards
        self._digest = digest
        self.reads = 0
        # T-REFINFO B5: `reference_scores` rows (None: the source has no references) and the attempt id they stand for
        self.ref_rows: list[dict[str, Any]] | None = None
        self.ref_attempt = "ref-attempt-1"

    def reference_attempt(self, source_id: str, shard: str) -> str | None:
        return None if self.ref_rows is None else f"{self.ref_attempt}/{shard}"

    def reference_scores(self, source_id: str, shard: str) -> pa.Table:
        assert self.ref_rows is not None
        rows = [r for r in self.ref_rows if self._in_shard(shard, r["content_id"])]
        return pa.Table.from_pylist(rows, schema=REF_SCORES_SCHEMA)

    def set_digest(self, digest: str) -> None:
        self._digest = digest

    def digest(self) -> str:
        return self._digest

    def model_id(self) -> str:
        return MODEL

    def representatives(self) -> pa.Table:
        return pa.Table.from_pylist(sorted(self.reps, key=lambda r: r["cluster_id"]), schema=REPS_SCHEMA)

    def concepts(self, source_id: str) -> pa.Table:
        assert source_id == SRC
        return pa.table(
            {
                "concept_ordinal": pa.array(list(CONCEPTS), pa.int32()),
                "folder": [v[0] for v in CONCEPTS.values()],
                "keywords": [list(v[1]) for v in CONCEPTS.values()],
            }
        )

    def folder_health(self, source_id: str) -> pa.Table:
        return pa.table(
            {
                "concept_ordinal": pa.array(list(self.healthy), pa.int32()),
                "healthy": pa.array(list(self.healthy.values()), pa.bool_()),
            }
        )

    def n_keyword_texts(self, source_id: str) -> int:
        return 6

    def score_shards(self, source_id: str) -> list[str]:
        return [f"s{i}" for i in range(self.n_shards)]

    def _in_shard(self, shard: str, content: str) -> bool:
        return int(shard[1:]) == self._index_of(content)

    def _index_of(self, content: str) -> int:
        return sum(content.encode()) % self.n_shards

    def shard_files(self, source_id: str, shard: str) -> pa.Table:
        rows = [
            {"relative_path": r["relative_path"], "content_id": r["content_id"], "folder": r["folder"]}
            for r in self.reps
            if r["source_id"] == source_id and self._in_shard(shard, r["content_id"])
        ]
        return pa.Table.from_pylist(rows, schema=FILES_SCHEMA)

    def concept_scores(self, source_id: str, shard: str) -> pa.Table:
        self.reads += 1
        rows = [r for r in self.scores if self._in_shard(shard, r["content_id"])]
        schema_names = [
            "content_id",
            "model_id",
            "topk_concept_ids",
            "topk_scores",
            "topk_z",
            "own_concept_ids",
            "own_scores",
            "own_z",
            "own_rank",
            "own_margin",
            "proto_cos_own",
            "stage_hash",
        ]
        return pa.Table.from_pylist(rows) if rows else pa.table({n: [] for n in schema_names})

    def keyword_scores(self, source_id: str, shard: str) -> pa.Table:
        rows = [r for r in self.keywords if self._in_shard(shard, r["content_id"])]
        names = [
            "content_id",
            "concept_ordinal",
            "keyword_index",
            "model_id",
            "score",
            "z",
            "rank",
            "stage_hash",
        ]
        return pa.Table.from_pylist(rows) if rows else pa.table({n: [] for n in names})
