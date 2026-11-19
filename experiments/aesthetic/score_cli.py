"""Score a dataset in identity-bound shards with explicit candidate selection."""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from PIL import Image

from .embed_cli import embed_profile
from .flag_fit_cli import tune_score_table
from .head_binding import cross_binding
from .local_models import load_laion_head, load_v25_head, verify_local_files
from .locking import file_digest, shard_lock
from .qjudger_client import QJudgerClient
from .score_table import assert_dataset_identities_unique
from .storage import check_readable_embedding
from .towers import enforce_vram_budget
from .vlm_fit import identities_digest, load_artifact
from .vlm_pipeline import (
    Deadline,
    PipelineVlm,
    ask_resumable,
    check_fit_sample,
    drop_partial,
    pipeline_vlm,
    split_sample,
    vectors_table,
    write_atomic,
)
from .vlm_scorer import MODE_GENERATE, Scored, score_vectors, score_vlm

SPLITS = ("test", "tune")  # protocol-bound: `train` is never scored (the leak rule of decision 342)


def _shard_root(profile: dict[str, Any], split: str) -> Path:
    """Test shards keep their configured directory; tune shards use a `.tune` sibling of it."""
    root: Path = profile["paths"]["score_shards"]
    return root if split == "test" else root.with_name(f"{root.name}.tune")


def score_profile(
    profile: dict[str, Any],
    profile_path: Path,
    project_root: Path,
    *,
    vlm: PipelineVlm | None = None,
    judge_client: Any = None,
    split: str = "test",
) -> Path:
    if split not in SPLITS:
        raise ValueError(f"score split must be one of {list(SPLITS)}")
    with ExitStack() as stack:
        stack.enter_context(shard_lock(_shard_root(profile, split)))
        if (
            profile["scoring"]["candidate"] == 4
        ):  # the test-vector diagnostics and partial answers live in work_dir
            profile["vlm"]["work_dir"].mkdir(exist_ok=True)
            stack.enter_context(shard_lock(profile["vlm"]["work_dir"]))
        return _score_profile(
            profile, profile_path, project_root, vlm=vlm, judge_client=judge_client, split=split
        )


def _score_profile(
    profile: dict[str, Any],
    profile_path: Path,
    project_root: Path,
    *,
    vlm: PipelineVlm | None = None,
    judge_client: Any = None,
    split: str = "test",
) -> Path:
    """Score the rows of one split (test or tune) and commit each shard with its input and artifact identities."""
    paths, runtime, selection = profile["paths"], profile["runtime"], profile["scoring"]
    candidate, chunk = selection["candidate"], profile["download"]["chunk_bytes"]
    source, embedding = paths["dataset_table"], paths["embedding_table"]
    if source.is_symlink() or not source.is_file():
        raise ValueError("dataset table is missing or linked")
    dataset = pq.read_table(source)
    if set(dataset.column_names) != {"identity", "relative_path", "score", "split", "group"}:
        raise ValueError("dataset table columns are invalid")
    rows = dataset.to_pylist()
    assert_dataset_identities_unique(rows)
    names = [row["identity"] for row in rows]
    if any(row["split"] not in {"train", "tune", "test"} for row in rows):
        raise ValueError("dataset split is invalid")
    selected = [row for row in rows if row["split"] == split]
    if candidate == 4 and selected:
        selected = split_sample(profile, rows, split)  # the seeded nested sample (vlm.sample)
    if not selected or any(not isinstance(row["group"], str) or not row["group"] for row in selected):
        raise ValueError(f"{split} rows and their group labels are required")
    profile_hash, dataset_hash = file_digest(profile_path, chunk), file_digest(source, chunk)
    artifacts = {f"{item['category']}:{item['id']}": item["sha256"] for item in profile["artifacts"]}
    details: dict[str, str] = {"dataset": dataset_hash}
    features: dict[str, Any] = {}
    head: Any = None
    head_binding: dict[str, str] | None = None  # set only when a head fitted elsewhere scores this table
    budget_set = False
    entry: Any = None
    entries: list[dict[str, Any]] = []
    if candidate in {1, 2, 3}:
        reuse = selection["embedding_table_sha256"]
        if reuse is None:
            embed_profile(profile, profile_path)
        if embedding.is_symlink() or not embedding.is_file():
            raise ValueError("embedding table is missing or linked")
        details["embedding"] = file_digest(embedding, chunk)
        embedded_table = pq.read_table(embedding)
        if reuse is not None:
            # A finished table is trusted only through its digest, never through an inferred dtype.
            if details["embedding"] != reuse:
                raise ValueError("embedding table does not match scoring.embedding_table_sha256")
            if set(embedded_table.column_names) != {"identity", "split", "score", "embedding"}:
                raise ValueError("reused embedding table columns are invalid")
            if set(embedded_table.column("identity").to_pylist()) != set(names):
                raise ValueError("reused embedding table identities differ from the dataset table")
        check_readable_embedding(embedded_table)  # features are cast to float32 before scoring
        embedded = embedded_table.to_pylist()
        features = {row["identity"]: row["embedding"] for row in embedded}
        if len(features) != len(embedded) or any(row["identity"] not in features for row in selected):
            raise ValueError("embedding identities are incomplete or duplicated")
        if candidate == 1:
            path = paths["head_artifact"]
            if path.is_symlink() or not path.is_file():
                raise ValueError("fitted head is missing or linked")
            details["head"] = file_digest(path, chunk)
            record = pq.read_table(path).to_pylist()
            if len(record) != 1:
                raise ValueError("fitted head does not match embeddings and profile")
            head = record[0]
            for key in (
                "weights",
                "bias",
                "embedding_sha256",
            ):  # read below; a missing one is a named refusal
                if key not in head:
                    raise ValueError(f"fitted head record lacks {key}")
            if head["embedding_sha256"] != details["embedding"] or head.get("profile_sha256") != profile_hash:
                # Not the same table and profile: only a head bound to this tower may score (decision 352).
                head_binding = cross_binding(
                    head,
                    profile,
                    embedded_table,
                    head_sha256=details["head"],
                    embedding_sha256=details["embedding"],
                    dataset_sha256=dataset_hash,
                    chunk=chunk,
                )
                details["head_fit_embedding"] = head["embedding_sha256"]
                details["head_binding"] = head_binding["binding_sha256"]
        else:
            entry = next(
                (
                    item
                    for item in profile["artifacts"]
                    if item["category"] == "model" and item["id"] == selection["head_artifact_id"]
                ),
                None,
            )
            if entry is None:
                raise ValueError("head artifact is not pinned")
            directory = entry["path"].parent
            entries = [
                item
                for item in profile["artifacts"]
                if item["category"] == "model" and item["path"].parent == directory
            ]
            verify_local_files(directory, entries, chunk_bytes=chunk)
    image_root = Path(paths["images"]).resolve(strict=True)

    def image_path(row: dict[str, Any]) -> Path:
        name = row["relative_path"]
        if not isinstance(name, str) or not name or "\\" in name or ":" in name or Path(name).is_absolute():
            raise ValueError("image path must be relative")
        path = (image_root / name).resolve(strict=True)
        if not path.is_relative_to(image_root) or not path.is_file():
            raise ValueError("image path escapes image root")
        return path

    section: dict[str, Any] = (
        profile["vlm"] if candidate == 4 else {}
    )  # the other candidates need no VLM profile
    fitted: dict[str, Any] | None = None
    deadline = Deadline(section["time_budget_seconds"]) if candidate == 4 else None
    if candidate == 4 and vlm is None:
        raise ValueError("candidate 4 requires a configured pipeline VLM client")
    if candidate == 4 and vlm is not None:
        details["pipeline_profile"] = file_digest(selection["pipeline_profile"], chunk)
        details["sample"] = identities_digest([row["identity"] for row in selected])
        if section["mode"] != MODE_GENERATE:  # a letter mode scores only through its own fitted artifact
            fitted = load_artifact(section["choice_scores_artifact"], vlm.key)
            check_fit_sample(
                profile, fitted, rows
            )  # the artifact was fitted on the sample vlm.sample selects now
            details["pipeline_settings"] = vlm.key.pipeline_profile_sha256
            details["choice_scores"] = file_digest(section["choice_scores_artifact"], chunk)
    owned_judge = candidate == 5 and judge_client is None
    shard_root = _shard_root(profile, split)
    target = Path(paths["score_table"]) if split == "test" else tune_score_table(Path(paths["score_table"]))
    if split != "test":
        others = {
            paths[key]
            for key in ("dataset_table", "embedding_table", "head_artifact", "score_table")
            if key in paths
        } | {paths["score_shards"]}
        if shard_root in others or target in others:
            raise ValueError("tune score paths collide with another stage path")
    if shard_root.is_symlink() or not shard_root.parent.is_dir():
        raise ValueError("score shard directory has an invalid parent")
    shard_root.mkdir(exist_ok=True)
    if owned_judge:
        judge_client = QJudgerClient(profile["qjudger"], project_root)
    tables: list[pa.Table] = []
    try:
        for shard, start in enumerate(range(0, len(selected), runtime["shard_size"])):
            group = selected[start : start + runtime["shard_size"]]
            image_paths = [image_path(row) for row in group] if candidate in {4, 5} else []
            images_hash = [file_digest(path, chunk) for path in image_paths]
            identity = {
                "stage": "score",
                "shard": shard,
                "candidate": candidate,
                "profile_sha256": profile_hash,
                "artifacts": artifacts,
                "input": details,
                "images": images_hash,
            }
            if split != "test":
                identity["split"] = split  # absent for test, so existing shards and provenance stay valid
            state_path, table_path = shard_root / f"{shard:08d}.json", shard_root / f"{shard:08d}.parquet"
            pending = shard_root / f"{shard:08d}.pending.json"
            if state_path.is_symlink() or table_path.is_symlink() or pending.is_symlink():
                raise ValueError("score shard path is linked")
            if pending.exists() and json.loads(pending.read_text(encoding="utf-8")) != identity:
                raise ValueError("pending score shard has different inputs")
            if state_path.exists():
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if (
                    not table_path.is_file()
                    or any(state.get(key) != value for key, value in identity.items())
                    # `split` is absent from a test identity, so the loop above never looks at it: a tune state
                    # copied into the test directory must not pass as a test shard (and the reverse).
                    or state.get("split") != identity.get("split")
                    or state.get("output_sha256") != file_digest(table_path, chunk)
                ):
                    raise ValueError("score shard state does not match current inputs")
                if pending.exists():
                    pending.unlink()
            else:
                if table_path.exists() and not pending.exists():
                    raise ValueError("uncommitted score shard exists")
                if not pending.exists():
                    with pending.open("x", encoding="utf-8") as pending_stream:
                        json.dump(identity, pending_stream, sort_keys=True)
                elif table_path.exists():
                    table_path.unlink()
                for leftover in (table_path.with_suffix(".parquet.tmp"), state_path.with_suffix(".json.tmp")):
                    if leftover.is_symlink():
                        raise ValueError("pending score temporary is a link")
                    if leftover.exists():
                        leftover.unlink()
                start_time = time.monotonic()
                parse_failures = 0
                warnings: list[str] = []
                if candidate in {1, 2, 3}:
                    if not budget_set:
                        enforce_vram_budget(runtime["device"], runtime["vram_budget_bytes"])
                        budget_set = True
                    predicted = []
                    for offset in range(0, len(group), runtime["batch_size"]):
                        batch = group[offset : offset + runtime["batch_size"]]
                        values = np.asarray([features[row["identity"]] for row in batch], dtype=np.float32)
                        if candidate != 1 and head is None:
                            if candidate == 2:
                                head = load_laion_head(
                                    entry["path"].parent,
                                    entries,
                                    filename=entry["filename"],
                                    input_size=len(values[0]),
                                    device=runtime["device"],
                                    chunk_bytes=chunk,
                                )
                            else:
                                head = load_v25_head(
                                    entry["path"].parent,
                                    entries,
                                    filename=entry["filename"],
                                    device=runtime["device"],
                                    chunk_bytes=chunk,
                                )
                        with torch.inference_mode():
                            tensor = torch.as_tensor(values, device=runtime["device"])
                            if candidate == 1:
                                weights = torch.as_tensor(
                                    head["weights"], dtype=torch.float32, device=runtime["device"]
                                )
                                result = tensor @ weights + head["bias"]
                            else:
                                result = head(tensor)
                            predicted.extend(result.float().cpu().reshape(-1).tolist())
                elif candidate == 4:
                    assert vlm is not None and deadline is not None
                    deadline.check()  # between shards only: a finished shard is never lost
                    with ThreadPoolExecutor(max_workers=runtime["decode_workers"]) as pool:
                        payloads = list(pool.map(Path.read_bytes, image_paths))
                    answered: Scored
                    if section["mode"] == MODE_GENERATE:
                        answered = score_vlm(
                            vlm.client,
                            {row["identity"]: payload for row, payload in zip(group, payloads, strict=True)},
                            mode=section["mode"],
                            role=vlm.role,
                            prompt=section["prompt"],
                            fallback_prompt=section["fallback_prompt"],
                            letters=list(vlm.key.letters),
                            score_key=section["score_key"],
                            artifact=fitted,
                            rejection_stop_after=section["rejection_stop_after"],
                        )
                    else:
                        assert fitted is not None
                        # no answered request is paid twice: a stop keeps its answers in the shard's partial file
                        vectors = ask_resumable(
                            vlm,
                            group,
                            payloads,
                            table_path=section["work_dir"] / f"{split}-{shard:08d}.parquet",
                            identity=identity,
                            chunk=chunk,
                            prompt=section["prompt"],
                            fallback_prompt=section["fallback_prompt"],
                            rejection_stop_after=section["rejection_stop_after"],
                        )
                        answered = score_vectors(vectors, fitted)
                    predicted = [answered.scores[row["identity"]] for row in group]
                    parse_failures = sum(value is None for value in predicted)  # unscored, never scored 0
                    warnings = list(answered.warnings)
                    if (
                        answered.vectors
                    ):  # diagnostics of this shard (outside mass, status, tokens), not scored data
                        section["work_dir"].mkdir(exist_ok=True)
                        write_atomic(
                            section["work_dir"] / f"{split}-{shard:08d}.parquet",
                            vectors_table(
                                [
                                    (v, split, float(row["score"]))
                                    for v, row in zip(answered.vectors, group, strict=True)
                                ]
                            ),
                        )
                else:

                    def decode(path: Path) -> Image.Image:
                        with Image.open(path) as image:
                            if image.width * image.height > runtime["max_image_pixels"]:
                                raise ValueError("image exceeds configured pixel limit")
                            return image.convert("RGB")

                    with ThreadPoolExecutor(max_workers=runtime["decode_workers"]) as pool:
                        decoded = list(pool.map(decode, image_paths))
                    images = {
                        row["identity"]: (image, row["group"])
                        for row, image in zip(group, decoded, strict=True)
                    }
                    try:
                        scores = judge_client.score(images)
                        predicted = [scores[row["identity"]].score for row in group]
                        parse_failures = sum(scores[row["identity"]].parse_failed for row in group)
                        warnings = sorted({warning for item in scores.values() for warning in item.warnings})
                    finally:
                        for image, _ in images.values():
                            image.close()
                if image_paths and [file_digest(path, chunk) for path in image_paths] != images_hash:
                    raise ValueError("score image changed during inference")
                if any(
                    value is not None and (type(value) not in (int, float) or not math.isfinite(value))
                    for value in predicted
                ):
                    raise ValueError("score must be finite or unscored")
                output = pa.Table.from_pylist(
                    [
                        {
                            "identity": row["identity"],
                            "human": row["score"],
                            "predicted": value,
                            "group": row["group"],
                        }
                        for row, value in zip(group, predicted, strict=True)
                    ]
                )
                temporary = table_path.with_suffix(".parquet.tmp")
                with temporary.open("xb") as stream:
                    pq.write_table(output, stream)
                os.replace(temporary, table_path)
                state = {
                    **identity,
                    "output_sha256": file_digest(table_path, chunk),
                    "elapsed_seconds": time.monotonic() - start_time,
                    "peak_vram_bytes": int(torch.cuda.max_memory_allocated(runtime["device"]))
                    if candidate in {1, 2, 3} and runtime["device"].startswith("cuda")
                    else 0,
                    "parse_failures": parse_failures,
                    "unscored_images": sum(value is None for value in predicted),
                    "warnings": warnings,
                }
                temporary_state = state_path.with_suffix(".json.tmp")
                with temporary_state.open("x", encoding="utf-8") as state_stream:
                    json.dump(state, state_stream, sort_keys=True)
                os.replace(temporary_state, state_path)
                pending.unlink()
                if candidate == 4:
                    drop_partial(section["work_dir"] / f"{split}-{shard:08d}.parquet")
            tables.append(pq.read_table(table_path))
        if file_digest(source, chunk) != dataset_hash or file_digest(profile_path, chunk) != profile_hash:
            raise ValueError("score input changed during run")
        if "embedding" in details and file_digest(embedding, chunk) != details["embedding"]:
            raise ValueError("embedding input changed during scoring")
        if "head" in details and file_digest(paths["head_artifact"], chunk) != details["head"]:
            raise ValueError("fitted head changed during scoring")
        if (
            "pipeline_profile" in details
            and file_digest(selection["pipeline_profile"], chunk) != details["pipeline_profile"]
        ):
            raise ValueError("pipeline profile changed during scoring")
        states = [
            json.loads((shard_root / f"{index:08d}.json").read_text(encoding="utf-8"))
            for index in range(len(tables))
        ]
        input_hash = hashlib.sha256(
            json.dumps(
                [{"input": state["input"], "images": state["images"]} for state in states], sort_keys=True
            ).encode()
        ).hexdigest()
        run = {
            "candidate": str(candidate),
            "leak": selection["leak"],
            "leak_source": selection["leak_source"],
            "elapsed_seconds": sum(item["elapsed_seconds"] for item in states),
            "peak_vram_bytes": max(item["peak_vram_bytes"] for item in states),
            "profile_sha256": profile_hash,
            "artifact_sha256": artifacts,
            "input_sha256": input_hash,
            "parse_failures": sum(item["parse_failures"] for item in states),
            "unscored_images": sum(item["unscored_images"] for item in states),
            "warnings": sorted({warning for item in states for warning in item["warnings"]}),
        }
        if head_binding is not None:
            run["head_binding"] = head_binding  # absent for a same-table score, so its bytes stay as before
        result = pa.concat_tables(tables).replace_schema_metadata(
            {b"aesthetic_run": json.dumps(run, sort_keys=True).encode()}
        )
        if target.is_symlink():
            raise ValueError("score output is linked")
        if target.exists():
            if not pq.read_table(target).equals(result, check_metadata=True):
                raise ValueError("existing score output differs")
        else:
            with target.open("xb") as stream:
                pq.write_table(result, stream)
        return target
    finally:
        if owned_judge:
            judge_client.close()


def score_with_profile(
    profile: dict[str, Any], profile_path: Path, project_root: Path, *, split: str = "test"
) -> Path:
    """Construct and close the configured pipeline VLM only for candidate 4."""
    if profile["scoring"]["candidate"] != 4:
        return score_profile(profile, profile_path, project_root, split=split)
    with pipeline_vlm(profile, project_root) as vlm:
        return score_profile(profile, profile_path, project_root, vlm=vlm, split=split)
