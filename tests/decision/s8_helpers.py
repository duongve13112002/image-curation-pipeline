"""Helpers of the S8 and review tests. TEST-ONLY code: `MemInputs` is a labelled test double of the `DecisionInputs` seam
(plain tables, no storage reads); the stage tests run the real `run_decisions` on a real posix `Storage` under a temporary
root. Values below are arbitrary valid ones, none is a recommendation or a fitted number."""

from __future__ import annotations

import copy
import io
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from functools import partial
from pathlib import Path
from typing import Any

import pyarrow as pa
from PIL import Image

from curation.decision import DecisionSettings, ShardData, ShardRef
from curation.decision.inputs import SourceRelations
from curation.profile.enums import DOUBT_KINDS
from curation.router.tables import ROUTING_SCHEMA
from curation.storage import Storage
from curation.vlm.stage import call_id_of

# `probe_values` lives in tests/stages: tests/decision/conftest.py puts it on sys.path, but importers in other trees
# (tests/cli/test_decide_e2e.py) run in their own pytest session on CI without that conftest (T-CIFIX-1129)
_STAGES = str(Path(__file__).resolve().parents[1] / "stages")
if _STAGES not in sys.path:
    sys.path.insert(0, _STAGES)

from probe_values import decision_probe_values, probe_values  # noqa: E402

SCORER, KEYWORD = "score_v1", "kw_v1"  # test-only prompt ids
CONFIG_HASH, STAGE_INPUT = "sha256:cfg", b"stage-input"


def set_in(data: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(data)
    cur = out
    *head, last = dotted.split(".")
    for part in head:
        cur = cur[part]
    cur[last] = value
    return out


def values() -> dict[str, Any]:
    """A profile fragment holding every key `DecisionSettings` and `ReviewSettings` read (test-only values)."""
    return {
        "runtime": {"teardown_timeout_s": 5},
        "decision": {
            "vlm_present_p_min": 0.8,
            "vlm_absent_p_max": 0.2,
            "vlm_candidate_present_p_min": 0.7,  # T-VLMKINDS: the candidate kind's own pair (test-only values)
            "vlm_candidate_absent_p_max": 0.3,
            "review_budget_fraction": 0.5,
            # T-NOREVIEW: every doubt kind goes to review here (the rule before it), so the older tests keep their
            # meaning; the keep_flagged tests override it
            "uncertain_action": {k: "review" for k in DOUBT_KINDS},
            "reject_min_judges": 2,  # decision 375: the floor; the override tests raise it
            "user_reject_final": True,  # decision 387: the profile example value; the key-off tests set false
            "run": {"workers": 2, "cluster_index_max_bytes": 1000000, "timeout_s": 60},
            "probe": decision_probe_values(),  # T-032: inert
        },
        "router": {
            "absent_p_max": 0.1,
            "candidate_strong_p_min": 0.9,
            "keyword_auto_accept": True,
        },  # test-only values
        "filters": {
            "blur": {"signals": ["lap_fixed", "iqa"]},
            "nsfw": {"reject_requires_two_models": True},
        },
        "concepts": {"max_tags": None, "add_parent_tag": False, "probe": probe_values()},
        "vlm": {
            "max_calls_per_cluster": 4,
            "stage": {"chunk_set": None},  # the unnamed `vlm/N` chunk layout
            "roles": {"scorer": {"prompt_id": SCORER}, "keyword_scorer": {"prompt_id": KEYWORD}},
        },
        "input": {
            "sources": [{"id": "a", "mode": "folder"}, {"id": "f", "mode": "free_style"}],
            "folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": True}},
        },
        "review": {
            "batch_size": 2,
            "contact_sheet": {
                "grid": [1, 2],
                "thumb_long_side": 32,
                "format": "png",
                "jpeg_quality": 80,
                "background_rgb": [250, 250, 250],
                "label_px": 10,
            },
            "cross_family_check_fraction": 0.5,
            "cross_family_seed": 7,
            "monitor_sample_max": 3,  # test-only values
            "monitor_sample_seed": 11,
            "audit": {"enabled": False, "per_reason_max": 2, "seed": 5, "prompt_id": "review_audit_v0"},
            "run": {"workers": 2, "read_ahead_batches": 1, "timeout_s": 60},
            "verdict_schema": "agent_review.v0",
            "user_path": {"folder": "user"},
        },
    }


def settings(vals: dict[str, Any] | None = None) -> DecisionSettings:
    return DecisionSettings.from_values(vals or values(), config_hash=CONFIG_HASH, stage_input=STAGE_INPUT)


def occ(source: str, path: str) -> dict[str, str]:
    return {"source_id": source, "relative_path": path}


# ---- row builders -----------------------------------------------------------------------------------------------
def file_row(
    source: str, path: str, content: str | None, status: str = "ok", flags: Sequence[str] = ()
) -> dict[str, Any]:
    return {
        "source_id": source,
        "relative_path": path,
        "content_id": content,
        "status": status,
        "flags": list(flags),
        "folder": path.rpartition("/")[0],
    }


def feature_row(
    content: str, *, zero: bool = False, small: bool = False, shard: str = "t0", offset: int = 0
) -> dict[str, Any]:
    return {
        "content_id": content,
        "zero_variance": zero,
        "below_min_side": small,
        "thumb_shard": shard,
        "thumb_offset": offset,
    }


def cluster_row(
    source: str, path: str, content: str, cluster: str, rep: tuple[str, str], is_rep: bool
) -> dict[str, Any]:
    return {
        "occurrence_id": occ(source, path),
        "content_id": content,
        "cluster_id": cluster,
        "is_rep": is_rep,
        "rep_occurrence_id": occ(*rep),
    }


def route_row(
    cluster: str,
    content: str,
    source: str,
    path: str,
    band: str,
    ordinal: int | None,
    *,
    p: float | None = None,
    folder_review: bool = False,
    keyword_p: Sequence[tuple[int, float | None, bool]] = (),
    candidates: Sequence[tuple[str, int, float | None]] = (),
    priority: float | None = 0.5,
) -> dict[str, Any]:
    return {
        "cluster_id": cluster,
        "content_id": content,
        "source_id": source,
        "relative_path": path,
        "band": band,
        "priority": priority,
        "concept_ordinal": ordinal,
        "n_keywords": None,
        "p_present": p,
        "proto_cos_own": None,
        "folder_review": folder_review,
        "keyword_p": [{"keyword_index": i, "p_present": q, "present_by_score": s} for i, q, s in keyword_p],
        "candidates": [
            {"source_id": s, "concept_ordinal": o, "folder": f"f{o}", "p_present": q, "via": "topk"}
            for s, o, q in candidates
        ],
        "model_id": "emb-1",
        "stage_hash": "sha256:route",
    }


def vlm_row(
    cluster: str,
    content: str,
    kind: str,
    source: str,
    ordinal: int,
    *,
    keyword: int | None = None,
    status: str = "ok",
    p: float | None = 0.9,
    verified: bool | None = None,
    prompt: str | None = None,
    model: str = "vlm-1",
) -> dict[str, Any]:
    return {
        "call_id": call_id_of(
            cluster, kind, source, ordinal, keyword, prompt or (KEYWORD if kind == "keyword" else SCORER)
        ),
        "content_id": content,
        "status": status,
        "p_present": p,
        "verified": verified,
        "model_id": model,
    }


def routing_table(rows: Sequence[dict[str, Any]]) -> pa.Table:
    return pa.Table.from_pylist(list(rows), schema=ROUTING_SCHEMA)


def jpeg(color: tuple[int, int, int] = (200, 30, 30), size: tuple[int, int] = (40, 24)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


# ---- the labelled double ----------------------------------------------------------------------------------------
def _read_mem_shard(data: Mapping[str, ShardData], ref: ShardRef) -> ShardData:
    return copy.deepcopy(data[ref.shard_id])


def _mem_shard_reader(
    data: Mapping[str, ShardData],
) -> AbstractContextManager[Callable[[ShardRef], ShardData]]:
    return nullcontext(partial(_read_mem_shard, data))


class MemInputs:
    """TEST DOUBLE of `DecisionInputs`: plain tables. `digest` stands for the committed attempts every table comes from;
    a test changes it to model an earlier stage that was rerun."""

    def __init__(self) -> None:
        self.store: Storage | None = None
        self.digest = "g1"
        self.refs: list[ShardRef] = []
        self.data: dict[str, ShardData] = {}
        self.flag_rows: list[dict[str, Any]] = []
        self.cluster_rows: list[dict[str, Any]] = []
        self.routing_tables: list[pa.Table] = []
        self.vlm: list[dict[str, Any]] = []
        self.keywords: dict[tuple[str, int], tuple[str, ...]] = {}
        self.generated: set[tuple[str, int]] = set()  # concepts with `keywords_source: generated` (T-CTXGEN)
        self.folders: dict[tuple[str, int], tuple[str, str | None]] = {}
        self.rel: Mapping[str, SourceRelations] | None = None
        self.verdict_rows: list[dict[str, Any]] = []
        self.shard_reads = 0

    def add_shard(
        self, source: str, name: str, files: list[dict[str, Any]], features: list[dict[str, Any]]
    ) -> None:
        self.refs.append(ShardRef(source, name, "att-" + name))
        self.data[name] = ShardData(files, {f["content_id"]: f for f in features})

    def lease(self) -> AbstractContextManager[None]:
        return nullcontext() if self.store is None else self.store.lease()

    def global_digest(self) -> str:
        return self.digest

    def shards(self) -> list[ShardRef]:
        return list(self.refs)

    def shard(self, ref: ShardRef) -> ShardData:
        self.shard_reads += 1
        return copy.deepcopy(self.data[ref.shard_id])

    def worker_shard_reader(self) -> Callable[[], AbstractContextManager[Callable[[ShardRef], ShardData]]]:
        return partial(_mem_shard_reader, self.data)

    def flags(self) -> pa.Table:
        cols = ("content_id", "flag", "filter", "level", "action", "signal_value")
        rows = self.flag_rows
        return pa.table({c: [r[c] for r in rows] for c in cols})

    def clusters(self) -> pa.Table:
        return pa.Table.from_pylist(self.cluster_rows)

    def routing(self) -> list[pa.Table]:
        return list(self.routing_tables)

    def vlm_rows(self) -> list[dict[str, Any]]:
        return list(self.vlm)

    def require_chunk_set(self) -> None:
        return None  # the set check is the real reader's (tests/decision/test_s8_chunk_set_guard.py)

    def concept_keywords(self) -> dict[tuple[str, int], tuple[str, ...]]:
        return dict(self.keywords)

    def generated_concepts(self) -> frozenset[tuple[str, int]]:
        return frozenset(self.generated)

    def concept_folders(self) -> dict[tuple[str, int], tuple[str, str | None]]:
        return dict(self.folders)

    def relations(self) -> Mapping[str, SourceRelations] | None:
        return self.rel

    def verdicts(self) -> list[dict[str, Any]]:
        return list(self.verdict_rows)


def flag_row(content: str, flag: str, action: str) -> dict[str, Any]:
    return {
        "content_id": content,
        "flag": flag,
        "filter": flag,
        "level": "x",
        "action": action,
        "signal_value": 0.5,
    }


def world() -> MemInputs:
    """A small run: folder-mode source `a` (concepts 0 `Cat|Feline`, 1 `Dog`, 2 `Bird`), free-style source `f`.

    Shard `s1` (source a): cats/1 rep present; cats/2 rep absent; cats/3 a copy of cats/1 (exact duplicate); dogs/1 uncertain
    with a VLM yes; dogs/2 uncertain with no VLM row (review); notes.txt not an image; dogs/3 with two `reject` flags of two sources.
    Shard `s2` (source f): free/1 with a `flag` flag; free/2 with a `review` flag."""
    w = MemInputs()
    w.keywords = {("a", 0): ("Cat", "Feline"), ("a", 1): ("Dog",), ("a", 2): ("Bird",)}
    w.folders = {("a", 0): ("cats", "cats"), ("a", 1): ("dogs", None), ("a", 2): ("birds", "birds")}
    w.add_shard(
        "a",
        "s1",
        [
            file_row("a", "cats/1.jpg", "c1"),
            file_row("a", "cats/2.jpg", "c2"),
            file_row("a", "cats/3.jpg", "c1"),
            file_row("a", "dogs/1.jpg", "c3"),
            file_row("a", "dogs/2.jpg", "c4"),
            file_row("a", "notes.txt", None, status="non_image"),
            file_row("a", "dogs/3.jpg", "c5"),
        ],
        [feature_row(c, offset=i * 10) for i, c in enumerate(("c1", "c2", "c3", "c4", "c5"))],
    )
    w.add_shard(
        "f",
        "s2",
        [file_row("f", "free/1.jpg", "c6"), file_row("f", "free/2.jpg", "c7")],
        [feature_row("c6", offset=100), feature_row("c7", offset=110)],
    )
    for src, path, content, cluster in (
        ("a", "cats/1.jpg", "c1", "C1"),
        ("a", "cats/2.jpg", "c2", "C2"),
        ("a", "dogs/1.jpg", "c3", "C3"),
        ("a", "dogs/2.jpg", "c4", "C4"),
        ("a", "dogs/3.jpg", "c5", "C5"),
        ("f", "free/1.jpg", "c6", "C6"),
        ("f", "free/2.jpg", "c7", "C7"),
    ):
        w.cluster_rows.append(cluster_row(src, path, content, cluster, (src, path), True))
    w.cluster_rows.append(cluster_row("a", "cats/3.jpg", "c1", "C1", ("a", "cats/1.jpg"), False))
    w.routing_tables = [
        routing_table(
            [
                route_row("C1", "c1", "a", "cats/1.jpg", "present", 0, p=0.97),
                route_row("C2", "c2", "a", "cats/2.jpg", "absent", 0, p=0.01),
                route_row("C3", "c3", "a", "dogs/1.jpg", "uncertain", 1, p=0.5),
                route_row("C4", "c4", "a", "dogs/2.jpg", "uncertain", 1, p=0.5),
                route_row("C5", "c5", "a", "dogs/3.jpg", "present", 1, p=0.95),
                route_row("C6", "c6", "f", "free/1.jpg", "general_only", None, priority=None),
                route_row("C7", "c7", "f", "free/2.jpg", "general_only", None, priority=None),
            ]
        )
    ]
    w.vlm = [vlm_row("C3", "c3", "own", "a", 1, p=0.93)]
    w.flag_rows = [
        flag_row("c5", "watermark_obvious", "reject"),
        flag_row("c5", "text_heavy", "reject"),  # a second, independent reject signal (decision 214)
        flag_row("c6", "blur", "flag"),
        flag_row("c7", "text_heavy", "review"),
    ]
    return w
