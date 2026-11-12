"""Stage S6 end to end: one resumable shard per S3 score shard of a folder-mode source (and one per free-style source), a
cluster routed on its representative occurrence's content (docs/stages/S6-router.md).

Per cluster: the calibrated `p_present` of the own concept and of every top-K candidate (one calibrator, two heads), the
band, the VLM queue priority, the per-keyword probabilities of a `partial` image, the candidate concepts (S3 top-K above
`router.candidate_p_min` and the folders of the other cluster members, minus parent, child and related pairs) and the
folder-review flag. The representative is routed in the shard that holds its occurrence, so a cluster has one row. Every
shard commits through the storage layer (state file last, decision 92): one writer per shard, no process-local lock."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from curation.dedup.stagehash import library_versions
from curation.storage import Storage

from .artifact import canonical
from .bands import GENERAL_ONLY, PARTIAL, Evidence, assign_band, present_by_score, priority
from .calibrator import Calibrator, load_calibrator
from .errors import RouterInputError
from .inputs import RouterInputs, check_health, digest_parts, free_shard_id, route_shard_id
from .settings import FOLDER, RouterSettings
from .tables import (
    INDEX_FILE,
    INDEX_SCHEMA,
    INDEX_SHARD,
    INDEX_STAGE,
    REPORT_FILE,
    ROUTING_FILE,
    STAGE,
    VIA_BOTH,
    VIA_MEMBER,
    VIA_TOPK,
    RoutingRow,
    routing_table,
)

CODE_VERSION = "router.v1"  # bump when a table layout or a rule changes: it enters every stage hash
RELATIONS_ABSENT = "RELATIONS_ABSENT"  # protocol-bound: stage warning code (contracts/README.md, Warnings)
# protocol-bound: `concept_relations.relation` values that remove a candidate (parent-child and related, S6 doc)
DROPPING_RELATIONS = ("parent", "child", "related")

Relations = Callable[[str], "set[frozenset[int]]"]


def related_pairs_from_table(table: pa.Table) -> set[frozenset[int]]:
    """The unordered concept-ordinal pairs of a `concept_relations` table (contract columns `a`, `b`, `relation`; a
    pair of the same source) whose merged relation drops a candidate. The caller maps `a` and `b` to ordinals."""
    out: set[frozenset[int]] = set()
    for a, b, rel in zip(
        table["a"].to_pylist(), table["b"].to_pylist(), table["relation"].to_pylist(), strict=True
    ):
        if rel in DROPPING_RELATIONS:
            out.add(frozenset((int(a), int(b))))
    return out


@dataclass(frozen=True, slots=True)
class ShardResult:
    shard: str
    source_id: str
    status: str  # `done` (written now) or `resumed` (committed earlier under this hash and these inputs)
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class RouterSummary:
    stage_hash: str
    shards: list[ShardResult]
    warnings: list[str]

    def band_counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for r in self.shards:
            for k, v in r.counts.items():
                out[k] += v
        return dict(out)


def stage_hash(s: RouterSettings, cal: Calibrator | None) -> str:
    body = {
        "stage": STAGE,
        "code_version": CODE_VERSION,
        "settings": {
            "kind": s.kind,
            "features": s.features,
            "keyword_features": s.keyword_features,
            "artifact": s.artifact,
            "present_p_min": s.present_p_min,
            "absent_p_max": s.absent_p_max,
            "absent_proto_cos_max": s.absent_proto_cos_max,
            "candidate_p_min": s.candidate_p_min,
            "keyword_present_p_min": s.keyword_present_p_min,
            "precision_target": s.precision_target,
            "top_k": s.top_k,
            "sources": [(x.id, x.mode) for x in s.sources],
        },
        "calibrator": None if cal is None else {"sha256": cal.sha256, "model_id": cal.model_id},
        "libraries": library_versions("numpy", "pyarrow"),
    }
    import hashlib

    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


@dataclass(frozen=True, slots=True)
class SourceCtx:
    """What one folder-mode source contributes: its concepts, folder health and keyword-text count."""

    id: str
    n_concepts: int
    n_keyword_texts: int
    folder_ordinal: dict[str, int]
    ordinal_folder: dict[int, str]
    n_keywords: dict[int, int]
    healthy: dict[int, bool]


def source_ctx(inputs: RouterInputs, source_id: str) -> SourceCtx:
    concepts = inputs.concepts(source_id)
    ordinals = [int(o) for o in concepts["concept_ordinal"].to_pylist()]
    folders = concepts["folder"].to_pylist()
    keywords = concepts["keywords"].to_pylist()
    return SourceCtx(
        id=source_id,
        n_concepts=len(ordinals),
        n_keyword_texts=inputs.n_keyword_texts(source_id),
        folder_ordinal=dict(zip(folders, ordinals, strict=True)),
        ordinal_folder=dict(zip(ordinals, folders, strict=True)),
        n_keywords={o: len(k) for o, k in zip(ordinals, keywords, strict=True)},
        healthy=check_health(inputs.folder_health(source_id), source_id),
    )


def run_router(
    store: Storage,
    settings: RouterSettings,
    inputs: RouterInputs,
    *,
    relations: Relations | None = None,
) -> RouterSummary:
    """Route every cluster. `relations(source_id)` returns the concept-ordinal pairs whose relation drops a candidate
    (the concept tree, T-010); `None` means no relations exist yet: candidates stay unfiltered (more calls, never a lost
    concept) and the summary carries the `RELATIONS_ABSENT` warning."""
    folder_sources = [s.id for s in settings.sources if s.mode == FOLDER]
    cal: Calibrator | None = None
    ctxs: dict[str, SourceCtx] = {}
    if folder_sources:
        cal = load_calibrator(store, settings, model_id=inputs.model_id())
        ctxs = {sid: source_ctx(inputs, sid) for sid in folder_sources}
    shash = stage_hash(settings, cal)
    base_digest = inputs.digest()
    reps = inputs.representatives()
    reps_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in reps.to_pylist():
        reps_by_source[row["source_id"]].append(row)
    related = {sid: relations(sid) for sid in folder_sources} if relations is not None else {}
    warnings = [RELATIONS_ABSENT] if relations is None and folder_sources else []

    jobs: list[
        tuple[str, str | None, str, str]
    ] = []  # (source, S3 shard or None, route shard id, input digest)
    for src in settings.sources:
        if src.mode == FOLDER:
            for shard in inputs.score_shards(src.id):
                jobs.append(
                    (src.id, shard, route_shard_id(src.id, shard), digest_parts(base_digest, src.id, shard))
                )
        else:
            jobs.append((src.id, None, free_shard_id(src.id), digest_parts(base_digest, src.id, "free")))

    def work(job: tuple[str, str | None, str, str]) -> ShardResult:
        sid, s3_shard, shard_id, digest = job
        verdict = store.resume_check(STAGE, shard_id, shash, digest)
        if verdict.done:
            return ShardResult(shard_id, sid, "resumed")
        if s3_shard is None:
            rows = [free_row(r) for r in reps_by_source.get(sid, [])]
        else:
            assert cal is not None
            rows = route_shard(
                settings, cal, inputs, ctxs, related, reps_by_source.get(sid, []), sid, s3_shard
            )
        counts: dict[str, int] = defaultdict(int)
        for r in rows:
            counts[r.band] += 1
        with store.shard_writer(STAGE, shard_id, shash, digest) as writer:
            writer.write_parquet(ROUTING_FILE, routing_table(rows, shash))
            writer.write_bytes(
                REPORT_FILE, json.dumps({"counts": counts, "source_id": sid}, sort_keys=True).encode()
            )
        return ShardResult(shard_id, sid, "done", dict(counts))

    with ThreadPoolExecutor(max_workers=max(1, min(settings.workers, len(jobs) or 1))) as pool:
        results = list(pool.map(work, jobs))
    write_index(store, shash, jobs)
    return RouterSummary(shash, results, warnings)


def write_index(store: Storage, shash: str, jobs: list[tuple[str, str | None, str, str]]) -> None:
    """The index of the committed routing shards (the reader of S7 and S8 follows it, like the decode-pass index): one
    row per shard with the attempt that holds it. Committed last, so a reader never sees a half-finished run."""
    entries = []
    for sid, _, shard_id, _ in jobs:
        state = store.read_state(STAGE, shard_id)
        if state is None:
            raise RouterInputError(f"routing shard {shard_id} has no committed state after the run")
        entries.append({"shard_id": shard_id, "source_id": sid, "attempt_id": state.attempt_id})
    digest = digest_parts(shash, *(e["attempt_id"] for e in entries))
    if store.resume_check(INDEX_STAGE, INDEX_SHARD, shash, digest).done:
        return
    table = pa.Table.from_pylist(entries, schema=INDEX_SCHEMA)
    with store.shard_writer(INDEX_STAGE, INDEX_SHARD, shash, digest) as writer:
        writer.write_parquet(INDEX_FILE, table)


def read_routing(store: Storage) -> tuple[list[pa.Table], str]:
    """The current `routing` tables (one per committed shard, in index order) and a digest of the attempts they come
    from. A shard replaced after the index was written, or a missing index, raises `RouterInputError`."""
    from curation.concepts.inputs import read_listed_table

    index_state = store.read_state(INDEX_STAGE, INDEX_SHARD)
    if index_state is None:
        raise RouterInputError("the router has no committed index: run stage S6 first")
    entries = read_listed_table(store, index_state, INDEX_FILE).to_pylist()
    tables: list[pa.Table] = []
    for e in entries:
        state = store.read_state(STAGE, e["shard_id"])
        if state is None or state.attempt_id != e["attempt_id"] or state.stage_hash != index_state.stage_hash:
            raise RouterInputError(
                f"routing shard {e['shard_id']} is not the attempt the index lists (rerun S6)"
            )
        tables.append(read_listed_table(store, state, ROUTING_FILE))
    return tables, digest_parts(index_state.stage_hash, index_state.attempt_id)


def free_row(rep: dict[str, Any]) -> RoutingRow:
    """A free-style source: general filters only, no concept, never queued for the VLM."""
    return RoutingRow(
        cluster_id=rep["cluster_id"],
        content_id=rep["content_id"],
        source_id=rep["source_id"],
        relative_path=rep["relative_path"],
        band=GENERAL_ONLY,
        priority=None,
        concept_ordinal=None,
        n_keywords=None,
        p_present=None,
        proto_cos_own=None,
        folder_review=False,
    )


def _nan(v: float | None) -> float:
    return float("nan") if v is None else float(v)


def _feature_row(
    names: tuple[str, ...],
    *,
    rank: int | None,
    n: int,
    z: float | None,
    margin: float | None,
    proto: float | None,
    own: bool,
) -> list[float]:
    values = {
        "rank_fraction": float("nan") if rank is None else rank / n,
        "z": _nan(z),
        "margin": _nan(margin),
        "proto_cos": _nan(proto),
        "is_own": 1.0 if own else 0.0,
    }
    return [values[name] for name in names]


@dataclass(slots=True)
class _Pending:
    """One cluster while its probabilities are computed."""

    rep: dict[str, Any]
    ordinal: int | None = None
    n_keywords: int | None = None
    own_idx: int | None = None
    own_feat: list[float] | None = None
    cand_feats: list[tuple[int, list[float], float]] = field(
        default_factory=list
    )  # (ordinal, features, score)
    p_own: float | None = None
    proto_cos: float | None = None
    cand_p: dict[int, float] = field(default_factory=dict)


def route_shard(
    s: RouterSettings,
    cal: Calibrator,
    inputs: RouterInputs,
    ctxs: dict[str, SourceCtx],
    related: dict[str, set[frozenset[int]]],
    reps: list[dict[str, Any]],
    source_id: str,
    s3_shard: str,
) -> list[RoutingRow]:
    ctx = ctxs[source_id]
    held = set(inputs.shard_files(source_id, s3_shard)["relative_path"].to_pylist())
    claimed = [r for r in reps if r["relative_path"] in held]
    if not claimed:
        return []
    scores = inputs.concept_scores(source_id, s3_shard)
    wanted = pa.array(sorted({r["content_id"] for r in claimed}))
    scores = scores.filter(pc.is_in(scores["content_id"], value_set=wanted))
    by_content: dict[str, dict[str, Any]] = {}
    for row in scores.to_pylist():
        by_content.setdefault(
            row["content_id"], row
        )  # one row per S2 shard that holds the content: the first is used
    pend = [_Pending(r) for r in claimed]
    # phase A: the composite probability of the own concept and of the top-K candidates
    for p in pend:
        _own_features(s, ctx, p, by_content.get(p.rep["content_id"]))
    own_rows = [p for p in pend if p.own_feat is not None]
    if own_rows:
        probs = cal.concept.predict(np.asarray([p.own_feat for p in own_rows], dtype=np.float64))
        for p, v in zip(own_rows, probs, strict=True):
            p.p_own = float(v)
    flat = [(p, o, f) for p in pend for o, f, _ in p.cand_feats]
    if flat:
        probs = cal.concept.predict(np.asarray([f for _, _, f in flat], dtype=np.float64))
        for (p, o, _), v in zip(flat, probs, strict=True):
            p.cand_p[o] = float(v)
    # bands
    rows: list[RoutingRow] = []
    partial: list[tuple[_Pending, RoutingRow]] = []
    for p in pend:
        rep = p.rep
        if p.ordinal is None or p.n_keywords is None:
            band, folder_review = (
                "uncertain",
                False,
            )  # no concept of S3 for the folder: no evidence, never absent
            n_kw = None
        else:
            n_kw = p.n_keywords
            band = assign_band(s, Evidence(n_kw, p.p_own, p.proto_cos))
            folder_review = not ctx.healthy.get(p.ordinal, True)
        row = RoutingRow(
            cluster_id=rep["cluster_id"],
            content_id=rep["content_id"],
            source_id=rep["source_id"],
            relative_path=rep["relative_path"],
            band=band,
            priority=priority(s, p.p_own),
            concept_ordinal=p.ordinal,
            n_keywords=n_kw,
            p_present=p.p_own,
            proto_cos_own=p.proto_cos,
            folder_review=folder_review,
            candidates=_candidates(s, ctxs, related, p, source_id),
            model_id=cal.model_id,
        )
        rows.append(row)
        if band == PARTIAL:
            partial.append((p, row))
    # phase B: per-keyword probabilities of the partial band (same calibrator, keyword head)
    if partial:
        _keyword_p(s, cal, inputs, ctx, partial, source_id, s3_shard)
    return rows


def _own_features(s: RouterSettings, ctx: SourceCtx, p: _Pending, row: dict[str, Any] | None) -> None:
    p.ordinal = ctx.folder_ordinal.get(p.rep["folder"])
    if p.ordinal is not None:
        p.n_keywords = ctx.n_keywords[p.ordinal]
    if row is None:
        return
    n = ctx.n_concepts
    if p.ordinal is not None and p.ordinal in row["own_concept_ids"]:
        i = row["own_concept_ids"].index(p.ordinal)
        p.own_idx = i
        p.proto_cos = row["proto_cos_own"][i]
        p.own_feat = _feature_row(
            s.features,
            rank=row["own_rank"][i],
            n=n,
            z=row["own_z"][i],
            margin=row["own_margin"][i],
            proto=row["proto_cos_own"][i],
            own=True,
        )
    ids, sc, zz = row["topk_concept_ids"][: s.top_k], row["topk_scores"], row["topk_z"]
    for j, cid in enumerate(ids):
        if cid == p.ordinal:
            continue
        nxt = sc[j + 1] if j + 1 < len(sc) and j + 1 < len(ids) else None
        margin = None if nxt is None else float(sc[j]) - float(nxt)
        p.cand_feats.append(
            (
                int(cid),
                _feature_row(s.features, rank=j + 1, n=n, z=zz[j], margin=margin, proto=None, own=False),
                float(sc[j]),
            )
        )


def _candidates(
    s: RouterSettings,
    ctxs: dict[str, SourceCtx],
    related: dict[str, set[frozenset[int]]],
    p: _Pending,
    source_id: str,
) -> list[dict[str, Any]]:
    ctx = ctxs[source_id]
    pairs = related.get(source_id, set())

    def dropped(ordinal: int) -> bool:
        return p.ordinal is not None and frozenset((p.ordinal, ordinal)) in pairs

    found: dict[tuple[str, int], dict[str, Any]] = {}
    for ordinal, pv in p.cand_p.items():
        if pv >= s.candidate_p_min and not dropped(ordinal):
            found[(source_id, ordinal)] = {
                "source_id": source_id,
                "concept_ordinal": ordinal,
                "folder": ctx.ordinal_folder[ordinal],
                "p_present": pv,
                "via": VIA_TOPK,
            }
    own_key = (source_id, p.ordinal)
    for member in p.rep["members"]:
        mctx = ctxs.get(member["source_id"])
        if mctx is None:
            continue  # a free-style member has no concept
        m_ord = mctx.folder_ordinal.get(member["folder"])
        if m_ord is None:
            continue
        key = (member["source_id"], m_ord)
        if key == own_key:
            continue
        if member["source_id"] == source_id and dropped(m_ord):
            continue
        if key in found:
            found[key]["via"] = VIA_BOTH
        else:
            found[key] = {
                "source_id": member["source_id"],
                "concept_ordinal": m_ord,
                "folder": member["folder"],
                "p_present": p.cand_p.get(m_ord) if member["source_id"] == source_id else None,
                "via": VIA_MEMBER,
            }
    return sorted(
        found.values(),
        key=lambda c: (
            c["p_present"] is None,
            -(c["p_present"] or 0.0),
            c["source_id"],
            c["concept_ordinal"],
        ),
    )


def _keyword_p(
    s: RouterSettings,
    cal: Calibrator,
    inputs: RouterInputs,
    ctx: SourceCtx,
    partial: list[tuple[_Pending, RoutingRow]],
    source_id: str,
    s3_shard: str,
) -> None:
    kws = inputs.keyword_scores(source_id, s3_shard)
    wanted = pa.array(sorted({p.rep["content_id"] for p, _ in partial}))
    kws = kws.filter(pc.is_in(kws["content_id"], value_set=wanted))
    index: dict[tuple[str, int, int], dict[str, Any]] = {}
    for r in kws.to_pylist():
        index.setdefault((r["content_id"], r["concept_ordinal"], r["keyword_index"]), r)
    feats: list[list[float]] = []
    slots: list[tuple[RoutingRow, int]] = []
    for p, row in partial:
        assert p.ordinal is not None and p.n_keywords is not None
        row.keyword_p = [
            {"keyword_index": k, "p_present": None, "present_by_score": False} for k in range(p.n_keywords)
        ]
        for k in range(p.n_keywords):
            r = index.get((p.rep["content_id"], p.ordinal, k))
            if r is None:
                continue  # S3 has no score for that keyword: its probability is null, never a guess
            feats.append(
                _feature_row(
                    s.keyword_features,
                    rank=r["rank"],
                    n=ctx.n_keyword_texts,
                    z=r["z"],
                    margin=None,
                    proto=None,
                    own=True,
                )
            )
            slots.append((row, k))
    if feats:
        probs = cal.keyword.predict(np.asarray(feats, dtype=np.float64))
        for (row, k), v in zip(slots, probs, strict=True):
            row.keyword_p[k]["p_present"] = float(v)
    for _, row in partial:
        flags = present_by_score(s, [e["p_present"] for e in row.keyword_p])
        for e, f in zip(row.keyword_p, flags, strict=True):
            e["present_by_score"] = f
