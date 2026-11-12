"""Freeze one arm from a project's stores: S0 `files` (path, folder, status), S2 `embedding.parquet` (image vectors) and
S3 `concepts` and `concept_text` (the text vectors). Read only; the stage readers refuse stale tables, so an arm is
exported only from a current S2 and S3 result of the profile it names."""

from __future__ import annotations

from typing import Any

import numpy as np

from .snapshot import Arm, SnapshotError


def export_arm(
    store: Any,
    gpu_settings: Any,
    concepts_settings: Any,
    *,
    name: str,
    source_id: str,
    profile_sha256: str,
) -> Arm:
    from curation.concepts import open_chain, read_concept_text, read_concepts
    from curation.concepts.queries import keyword_text, text_hash
    from curation.decode import read_current_rows
    from curation.gpu_pass import read_tables

    by_content: dict[str, np.ndarray] = {}
    model_refs: set[str] = set()
    for _job, table in read_tables(store, gpu_settings, source_id, "embedding.parquet"):
        for cid, vec, ref in zip(
            table.column("content_id").to_pylist(),
            table.column("vector").to_pylist(),
            table.column("model_id").to_pylist(),
            strict=True,
        ):
            by_content[cid] = np.asarray(vec, dtype=np.float32)
            model_refs.add(ref)
    if len(model_refs) != 1:
        raise SnapshotError(
            f"the S2 tables of {source_id!r} hold {len(model_refs)} image models, expected one"
        )
    paths: list[str] = []
    folders: list[str] = []
    rows: list[np.ndarray] = []
    for row in read_current_rows(store, source_id, "files"):
        if row["status"] == "ok" and row["content_id"] in by_content:
            paths.append(row["relative_path"])
            folders.append(row["folder"])
            rows.append(by_content[row["content_id"]])
    if not rows:
        raise SnapshotError(f"no embedded image of source {source_id!r}")

    chain = open_chain(store, concepts_settings, source_id)
    concepts = read_concepts(store, chain).to_pylist()
    concepts.sort(key=lambda r: r["concept_ordinal"])
    if [c["concept_ordinal"] for c in concepts] != list(range(len(concepts))):
        raise SnapshotError("the concepts table has gaps in its ordinals")
    text = read_concept_text(store, chain).to_pylist()
    text_models = {r["text_model_id"] for r in text}
    if len(text_models) != 1:
        raise SnapshotError(f"the concept text holds {len(text_models)} text models, expected one")
    by_hash = {r["text_hash"]: r for r in text if r["kind"] == "keyword"}
    keyword_rows: dict[str, int] = {}
    keyword_texts: list[str] = []
    keyword_vectors: list[np.ndarray] = []
    concept_keywords: list[tuple[int, ...]] = []
    fmt = concepts_settings.query_text
    for c in concepts:
        idx: list[int] = []
        for kw in c["keywords"]:
            t = keyword_text(kw, fmt)
            h = text_hash(t)
            if h not in by_hash:
                raise SnapshotError(f"keyword {kw!r} of folder {c['folder']!r} has no encoded text")
            if h not in keyword_rows:
                keyword_rows[h] = len(keyword_texts)
                keyword_texts.append(t)
                keyword_vectors.append(np.asarray(by_hash[h]["vector"], dtype=np.float32))
            idx.append(keyword_rows[h])
        concept_keywords.append(tuple(idx))
    kinds = sorted({r["kind"] for r in text if r["kind"] != "keyword"})
    per_kind: dict[str, np.ndarray] = {}
    per_kind_text: dict[str, tuple[str, ...]] = {}
    for kind in kinds:
        got = {r["concept_ordinal"]: r for r in text if r["kind"] == kind}
        if sorted(got) != list(range(len(concepts))):
            raise SnapshotError(f"query kind {kind!r} does not cover every concept")
        per_kind[kind] = np.stack(
            [np.asarray(got[i]["vector"], dtype=np.float32) for i in range(len(concepts))]
        )
        per_kind_text[kind] = tuple(got[i]["text"] for i in range(len(concepts)))
    arm = Arm(
        name=name,
        image_model=next(iter(model_refs)),
        text_model=next(iter(text_models)),
        profile_sha256=profile_sha256,
        paths=tuple(paths),
        folders=tuple(folders),
        images=np.stack(rows),
        folder_order=tuple(c["folder"] for c in concepts),
        concept_keywords=tuple(concept_keywords),
        keyword_texts=tuple(keyword_texts),
        keyword_vectors=np.stack(keyword_vectors),
        concept_vectors=per_kind,
        concept_texts=per_kind_text,
    )
    arm.check()
    return arm
