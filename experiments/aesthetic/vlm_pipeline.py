"""Candidate 4 around the pipeline VLM client: settings match, client lifecycle, and the fit, smoke and swap stages.

No second client: every request goes through `curation.vlm.client.VlmClient` built from the pipeline profile that
`scoring.pipeline_profile` names. Stages write Parquet shards (R-030) that resume at the first unfinished shard
(R-031) and are bound to the images, prompts and pipeline profile they were asked with."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.aesthetic.vlm import identity_digest, role_identity
from curation.profile import load_profile as load_pipeline_profile
from curation.profile.config import thaw
from curation.storage import Storage, StorageSettings
from curation.vlm.client import VlmClient
from curation.vlm.settings import VlmSettings
from curation.vlm.types import MODE_FIRST_TOKEN, MODE_GENERATE, MODE_STRUCTURED

from .locking import file_digest, shard_lock
from .vlm_fit import (
    FIT_SPLITS,
    LetterVector,
    ScoreKey,
    fit_choice_scores,
    identities_digest,
    load_artifact,
    predict,
    sample_rows,
    spearman,
    write_artifact,
)
from .vlm_scorer import Client, StageStopped, ask_vectors

ROLE_MODES = frozenset(
    {MODE_GENERATE, MODE_FIRST_TOKEN, MODE_STRUCTURED}
)  # protocol-bound: the pipeline's role modes
SPLITS = frozenset({"train", "tune", "test"})  # protocol-bound: the dataset table's split names
DATASET_COLUMNS = {
    "identity",
    "relative_path",
    "score",
    "split",
    "group",
}  # protocol-bound: dataset table schema
SAMPLING_KEYS = ("temperature", "top_k", "seed")


class TimeBudgetExceeded(RuntimeError):
    """`vlm.time_budget_seconds` ran out between shards; finished shards stay and the stage resumes."""


@dataclass(frozen=True, slots=True)
class PipelineVlm:
    client: Client
    role: str
    key: ScoreKey


def effective_max_tokens(role: Any, backend: Any) -> int:
    """The token limit the client really sends for the role's own request: a structured-answer role sends the backend's
    `structured_max_tokens`, every other mode the role's `max_tokens`. (A first-token role that falls back to a
    structured answer sends `structured_max_tokens` for that request; it is compared separately.)"""
    return int(backend.structured_max_tokens if role.mode == MODE_STRUCTURED else role.max_tokens)


def require_matching_vlm(
    role: Any,
    backend: Any,
    effective_max_tokens: int,
    requested: Any,
    image_max_side: int | None,
) -> None:
    """Refuse a candidate-4 run whose pipeline VLM differs from the experiment's `vlm` section (any provider)."""
    expected_urls = () if requested["endpoint"] is None else (requested["endpoint"],)
    checks = {
        "provider": backend.provider == requested["provider"],
        "endpoint": tuple(backend.base_urls) == expected_urls,
        "model": backend.model_id == requested["model"],
        "timeout_seconds": backend.timeout_s == requested["timeout_seconds"],
        "retries": backend.retries_max == requested["retries"],
        "concurrency": backend.max_concurrency == requested["concurrency"],
        "call_budget": backend.budget == requested["call_budget"],
        "max_tokens": effective_max_tokens == requested["max_tokens"],
        "structured_max_tokens": backend.structured_max_tokens == requested["structured_max_tokens"],
        "mode": role.mode == requested["mode"],
        "prompt_id": role.prompt_id == requested["prompt_id"],
        "image_max_side": image_max_side == requested["image_max_side"],
        "thinking": (role.reasoning.get("mode") != "off") == requested["thinking"],
        **{key: role.sampling.get(key) == requested[key] for key in SAMPLING_KEYS},
    }
    wrong = [name for name, same in checks.items() if not same]
    if wrong:
        raise ValueError(f"pipeline VLM settings differ from the experiment profile: {', '.join(wrong)}")


@contextmanager
def pipeline_vlm(profile: dict[str, Any], project_root: Path) -> Iterator[PipelineVlm]:
    """Construct the configured pipeline VLM client for the block and close it (and its storage) afterwards."""
    selection, requested = profile["scoring"], profile["vlm"]
    config = load_pipeline_profile(selection["pipeline_profile"], project_root=project_root)
    settings = VlmSettings.from_config(config, project_root, [selection["pipeline_role"]])
    role = settings.roles[selection["pipeline_role"]]
    backend = settings.backends[role.backend]
    if role.mode not in ROLE_MODES:
        raise ValueError("candidate 4 requires a generate, first-token or structured-answer VLM role")
    require_matching_vlm(
        role, backend, effective_max_tokens(role, backend), requested, settings.image_max_side
    )
    store = Storage.open(StorageSettings.from_config(config), project_root, selection["run_id"])
    try:
        key = build_score_key(
            requested,
            backend,
            role,
            config,
            settings.image_max_side,
            identity_sha256=identity_digest(role_identity(config, role.name, project_root)),
        )
        client = VlmClient(settings, store)
        try:
            yield PipelineVlm(client, role.name, key)
        finally:
            client.close()
    finally:
        store.close()


def resolved_settings_digest(config: Any) -> str:
    """Digest of the RESOLVED pipeline `vlm` section (the `extends` chain included), so a change in a base profile that
    alters admission, image limits, backends or roles invalidates a fitted artifact. Only the budget counters are left
    out: they bound cost, never a fitted value."""
    section = dict(thaw(config.get("vlm")))
    for name in ("budget_calls", "budget_ledger"):
        section.pop(name, None)
    return hashlib.sha256(json.dumps(section, sort_keys=True, default=str).encode()).hexdigest()


def build_score_key(
    requested: dict[str, Any],
    backend: Any,
    role: Any,
    config: Any,
    image_max_side: int | None,
    *,
    identity_sha256: str | None = None,
) -> ScoreKey:
    """What a fitted artifact is bound to: letters, provider, model, prompt label AND text, resolved settings, image
    side. Identity by content, not by label (an edit of `vlm.prompt` or of a base profile changes it)."""
    return ScoreKey(
        tuple(requested["choice_letters"]),
        backend.provider,
        backend.model_id,
        role.prompt_id,
        _digest(requested["prompt"], requested["fallback_prompt"]),
        resolved_settings_digest(config),
        image_max_side,
        identity_sha256,
    )


def check_fit_sample(profile: dict[str, Any], record: dict[str, Any], rows: Sequence[dict[str, Any]]) -> None:
    """Refuse an artifact fitted on another train or tune sample than `vlm.sample` selects now (R-004 binding)."""
    for split, field in (("train", "train_items_sha256"), ("tune", "tune_items_sha256")):
        if (
            identities_digest([row["identity"] for row in split_sample(profile, rows, split)])
            != record[field]
        ):
            raise ValueError(
                f"fitted choice scores were fitted on another {split} sample than vlm.sample selects"
            )


# ---- dataset and image access ----------------------------------------------------------------------------------


def read_dataset(profile: dict[str, Any]) -> list[dict[str, Any]]:
    source = profile["paths"]["dataset_table"]
    if source.is_symlink() or not source.is_file():
        raise ValueError("dataset table is missing or linked")
    table = pq.read_table(source)
    if set(table.column_names) != DATASET_COLUMNS:
        raise ValueError("dataset table columns are invalid")
    rows: list[dict[str, Any]] = table.to_pylist()
    names = [row["identity"] for row in rows]
    if not rows or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
        raise ValueError("dataset identities must be unique and nonempty")
    if any(row["split"] not in SPLITS for row in rows):
        raise ValueError("dataset split is invalid")
    return rows


def split_sample(profile: dict[str, Any], rows: Sequence[dict[str, Any]], split: str) -> list[dict[str, Any]]:
    """The seeded, nested, stratified sample of one split (sizes from `vlm.sample`)."""
    sample = profile["vlm"]["sample"]
    count = sample[{"train": "fit_items", "tune": "tune_items", "test": "test_items"}[split]]
    part = [row for row in rows if row["split"] == split]
    if len(part) < count:
        raise ValueError(f"the {split} split has fewer rows than vlm.sample asks for")
    return sample_rows(part, count, sample["seed"], sample["strata"])


def read_images(profile: dict[str, Any], rows: Sequence[dict[str, Any]]) -> list[bytes]:
    root = Path(profile["paths"]["images"]).resolve(strict=True)

    def read(row: dict[str, Any]) -> bytes:
        name = row["relative_path"]
        if not isinstance(name, str) or not name or "\\" in name or ":" in name or Path(name).is_absolute():
            raise ValueError("image path must be relative")
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("image path escapes image root")
        return path.read_bytes()

    with ThreadPoolExecutor(max_workers=profile["runtime"]["decode_workers"]) as pool:
        return list(pool.map(read, rows))


# ---- vector tables ----------------------------------------------------------------------------------------------

VECTOR_SCHEMA = pa.schema(
    [
        ("identity", pa.string()),
        ("split", pa.string()),
        ("human", pa.float64()),
        ("mode", pa.string()),
        ("status", pa.string()),
        ("vector", pa.list_(pa.float64())),
        ("choice", pa.string()),
        ("outside_mass", pa.float64()),
        ("latency_ms", pa.float64()),
        ("attempts", pa.int64()),
        ("input_tokens", pa.int64()),
        ("output_tokens", pa.int64()),
        ("warnings", pa.list_(pa.string())),
        ("confidence_complete", pa.bool_()),
    ]
)


def vectors_table(items: Sequence[tuple[LetterVector, str, float]]) -> pa.Table:
    rows = [
        {
            "identity": v.identity,
            "split": split,
            "human": human,
            "mode": v.mode,
            "status": v.status,
            "vector": None if v.vector is None else list(v.vector),
            "choice": v.choice,
            "outside_mass": v.outside_mass,
            "latency_ms": v.latency_ms,
            "attempts": v.attempts,
            "input_tokens": v.input_tokens,
            "output_tokens": v.output_tokens,
            "warnings": list(v.warnings),
            "confidence_complete": v.confidence_complete,
        }
        for v, split, human in items
    ]
    return pa.Table.from_pylist(rows, schema=VECTOR_SCHEMA)


def read_vectors(path: Path) -> list[tuple[LetterVector, str, float]]:
    out = []
    table = pq.read_table(path)
    if (
        table.schema.names != VECTOR_SCHEMA.names
    ):  # a shard of an older layout is never read with a guessed flag
        raise ValueError(f"vector shard {path.name} has another column layout; remove it to ask again")
    for row in table.to_pylist():
        vector = None if row["vector"] is None else tuple(row["vector"])
        item = LetterVector(
            row["identity"],
            row["mode"],
            row["status"],
            vector,
            row["choice"],
            row["outside_mass"],
            row["latency_ms"],
            row["attempts"],
            row["input_tokens"],
            row["output_tokens"],
            tuple(row["warnings"]),
            confidence_complete=row["confidence_complete"],
        )
        out.append((item, row["split"], row["human"]))
    return out


def write_atomic(path: Path, table: pa.Table) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    if temporary.is_symlink() or path.is_symlink():
        raise ValueError("vector output is linked")
    temporary.unlink(missing_ok=True)
    with temporary.open("xb") as stream:
        pq.write_table(table, stream)
    os.replace(temporary, path)


# ---- resumable collection --------------------------------------------------------------------------------------


class Deadline:
    """`vlm.time_budget_seconds` for one stage run; checked between shards only (a request is never cut)."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock, self._seconds, self._start = clock, seconds, clock()

    def check(self) -> None:
        if self._clock() - self._start >= self._seconds:
            raise TimeBudgetExceeded(
                "vlm.time_budget_seconds is spent; rerun to resume at the first unfinished shard"
            )


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


# A partial shard is a pair: the data file `<shard>.partial.<digest16>.parquet` (named by its own content) and the state
# file `<shard>.partial.json` (identity and the full digest). The state is the commit point and is written LAST, and
# a save never overwrites the data file the committed state names, so a kill at any point leaves either the previous
# committed pair or the new one; data files the state does not name are orphans (ignored by a load, removed by the
# next save or by `drop_partial`).
_PARTIAL_DIGEST_CHARS = 16  # protocol-bound: the length of the digest in a partial data file name


def _partial_state(table_path: Path) -> Path:
    return table_path.with_suffix(".partial.json")


def _partial_data(table_path: Path, digest: str) -> Path:
    return table_path.with_suffix(f".partial.{digest[:_PARTIAL_DIGEST_CHARS]}.parquet")


def _partial_data_files(table_path: Path) -> list[Path]:
    return sorted(table_path.parent.glob(f"{table_path.stem}.partial.*.parquet"))


def _remove_partial_data(table_path: Path, keep: Path | None) -> None:
    for path in _partial_data_files(table_path):
        if path.is_symlink():
            raise ValueError(f"partial vector path {path.name} is linked")
        if path != keep:
            path.unlink(missing_ok=True)


def drop_partial(table_path: Path) -> None:
    state = _partial_state(table_path)
    if state.is_symlink():
        raise ValueError(f"partial vector path {state.name} is linked")
    state.unlink(
        missing_ok=True
    )  # the commit point first: a kill after it leaves orphan data, which is absent
    state.with_suffix(".json.tmp").unlink(missing_ok=True)
    _remove_partial_data(table_path, None)


def _load_partial(table_path: Path, identity: dict[str, Any], chunk: int) -> dict[str, LetterVector]:
    state = _partial_state(table_path)
    if state.is_symlink():
        raise ValueError(f"partial vector path {state.name} is linked")
    if not state.exists():  # data without its state is an interrupted first save: absent
        return {}
    meta = json.loads(state.read_text(encoding="utf-8"))
    digest = meta.get("output_sha256")
    data = _partial_data(table_path, digest) if isinstance(digest, str) else None
    if data is not None and data.is_symlink():
        raise ValueError(f"partial vector path {data.name} is linked")
    if (
        meta.get("identity") != identity
        or data is None
        or not data.is_file()
        or digest != file_digest(data, chunk)
    ):
        raise ValueError(
            f"partial vector shard {state.name} does not match the current inputs; remove it (and its "
            f"{table_path.stem}.partial.*.parquet files) to ask those items again"
        )
    return {item.identity: item for item, _, _ in read_vectors(data)}


def _save_partial(
    table_path: Path,
    identity: dict[str, Any],
    group: Sequence[dict[str, Any]],
    done: dict[str, LetterVector],
    chunk: int,
) -> None:
    state = _partial_state(table_path)
    kept = [
        (done[row["identity"]], row["split"], float(row["score"])) for row in group if row["identity"] in done
    ]
    staging = table_path.with_suffix(".partial.new.parquet")
    write_atomic(staging, vectors_table(kept))
    digest = file_digest(staging, chunk)
    data = _partial_data(table_path, digest)
    os.replace(staging, data)
    temporary = state.with_suffix(".json.tmp")
    temporary.unlink(missing_ok=True)
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump({"identity": identity, "output_sha256": digest}, stream, sort_keys=True)
    os.replace(temporary, state)  # the commit point
    _remove_partial_data(table_path, data)


def ask_resumable(
    vlm: PipelineVlm,
    group: Sequence[dict[str, Any]],
    images: Sequence[bytes],
    *,
    table_path: Path,
    identity: dict[str, Any],
    chunk: int,
    prompt: str,
    fallback_prompt: str,
    rejection_stop_after: int,
) -> dict[str, LetterVector]:
    """Vectors of one shard with no answered request paid twice (R-031). The answers kept by an earlier run of the same
    shard are read back and only the unanswered items are asked. A stop of the backend (budget, quota, refused key)
    saves what was answered into the shard's partial file before it re-raises; a failure of one request is already an
    unscored vector and is kept like any answer. A kill in the middle of one batch loses at most that batch (the shard,
    `runtime.shard_size`): the client returns outcomes only when the batch ends."""
    done = _load_partial(table_path, identity, chunk)
    todo = {
        row["identity"]: image
        for row, image in zip(group, images, strict=True)
        if row["identity"] not in done
    }
    if todo:
        try:
            done.update(
                ask_vectors(
                    vlm.client,
                    todo,
                    role=vlm.role,
                    prompt=prompt,
                    fallback_prompt=fallback_prompt,
                    letters=list(vlm.key.letters),
                    rejection_stop_after=rejection_stop_after,
                )
            )
        except (
            StageStopped
        ) as stop:  # a rejection run too: its answers are kept, the rejected run is asked again
            done.update(stop.answered)
            if done:
                _save_partial(table_path, identity, group, done, chunk)
            raise
        # The shard is answered but not committed yet: keep the answers until the caller's commit (which calls
        # `drop_partial`), so a kill in that window does not make the rerun pay for the shard again.
        _save_partial(table_path, identity, group, done, chunk)
    return {row["identity"]: done[row["identity"]] for row in group}


def collect(
    profile: dict[str, Any],
    vlm: PipelineVlm,
    rows: Sequence[dict[str, Any]],
    directory: Path,
    stem: str,
    *,
    prompt: str,
    fallback_prompt: str,
    deadline: Deadline,
) -> list[tuple[LetterVector, float]]:
    """Ask the VLM about `rows` shard by shard; a finished shard is read back, not asked again. A shard is bound to
    its images, prompts, letters and pipeline profile, so a changed input refuses instead of reusing."""
    directory.mkdir(exist_ok=True)
    size = profile["runtime"]["shard_size"]
    out: list[tuple[LetterVector, float]] = []
    for shard, start in enumerate(range(0, len(rows), size)):
        group = list(rows[start : start + size])
        images = read_images(profile, group)
        identity = {
            "stem": stem,
            "shard": shard,
            "items": [row["identity"] for row in group],
            "images": [hashlib.sha256(image).hexdigest() for image in images],
            "prompts": _digest(prompt, fallback_prompt),
            "key": [*vlm.key.letters, vlm.key.provider, vlm.key.model_id, vlm.key.prompt_id]
            + [vlm.key.pipeline_profile_sha256, str(vlm.key.image_max_side)],
        }
        table_path, state_path = (
            directory / f"{stem}-{shard:08d}.parquet",
            directory / f"{stem}-{shard:08d}.json",
        )
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (
                state.get("identity") != identity
                or not table_path.is_file()
                or state.get("output_sha256") != file_digest(table_path, profile["download"]["chunk_bytes"])
            ):
                raise ValueError("vector shard state does not match the current inputs")
        else:
            deadline.check()
            asked = ask_resumable(
                vlm,
                group,
                images,
                table_path=table_path,
                identity=identity,
                chunk=profile["download"]["chunk_bytes"],
                prompt=prompt,
                fallback_prompt=fallback_prompt,
                rejection_stop_after=profile["vlm"]["rejection_stop_after"],
            )
            write_atomic(
                table_path,
                vectors_table([(asked[row["identity"]], row["split"], float(row["score"])) for row in group]),
            )
            temporary = state_path.with_suffix(
                ".json.tmp"
            )  # atomic: a torn state would be refused by every rerun
            temporary.unlink(missing_ok=True)
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(
                    {
                        "identity": identity,
                        "output_sha256": file_digest(table_path, profile["download"]["chunk_bytes"]),
                    },
                    stream,
                    sort_keys=True,
                )
            os.replace(temporary, state_path)  # the commit point of the shard
            drop_partial(table_path)
        out.extend((item, human) for item, _, human in read_vectors(table_path))
    return out


# ---- stages -----------------------------------------------------------------------------------------------------


def fit_vlm_profile(
    profile: dict[str, Any], vlm: PipelineVlm, *, clock: Callable[[], float] = time.monotonic
) -> Path:
    """Fit `choice_scores` on the train sample, choose on the tune sample, write the artifact. Test rows are never
    read; the artifact and its identity assert refuse any overlap. The destination must not exist yet."""
    section = profile["vlm"]
    destination, work = section["choice_scores_artifact"], section["work_dir"]
    if destination.exists() or destination.is_symlink():
        raise ValueError("fitted choice scores already exist; a refit needs a new artifact path")
    rows = read_dataset(profile)
    test_ids = {row["identity"] for row in rows if row["split"] == "test"}
    deadline = Deadline(section["time_budget_seconds"], clock)
    work.mkdir(exist_ok=True)
    with shard_lock(work):
        parts = {
            split: collect(
                profile,
                vlm,
                split_sample(profile, rows, split),
                work,
                f"fit-{split}",
                prompt=section["prompt"],
                fallback_prompt=section["fallback_prompt"],
                deadline=deadline,
            )
            for split in FIT_SPLITS
        }
    mode, fit = fit_choice_scores(
        parts["train"],
        parts["tune"],
        letters=vlm.key.letters,
        lambda_grid=section["fit"]["lambda_grid"],
        min_items=section["fit"]["min_items"],
    )
    write_artifact(destination, vlm.key, mode, fit, parts["train"], parts["tune"], test_identities=test_ids)
    return Path(destination)


def smoke_vlm_profile(
    profile: dict[str, Any], vlm: PipelineVlm, *, clock: Callable[[], float] = time.monotonic
) -> dict[str, Any]:
    """The one-job smoke: `vlm.smoke_items` images of the train sample, asked once, summarised. Its calls are
    separate from the fit and counted in the report (`attempts`)."""
    section = profile["vlm"]
    rows = read_dataset(profile)
    chosen = split_sample(profile, rows, "train")[: section["smoke_items"]]
    work = section["work_dir"]
    work.mkdir(exist_ok=True)
    with shard_lock(work):
        asked = collect(
            profile,
            vlm,
            chosen,
            work,
            "smoke",
            prompt=section["prompt"],
            fallback_prompt=section["fallback_prompt"],
            deadline=Deadline(section["time_budget_seconds"], clock),
        )
    items = [item for item, _ in asked]
    seconds = [item.latency_ms / 1000 for item in items]
    report = {
        "items": len(items),
        "modes": dict(Counter(item.mode for item in items)),
        "statuses": dict(Counter(item.status for item in items)),
        "unscored": sum(item.vector is None for item in items),
        "attempts": sum(item.attempts for item in items),
        "outside_mass_mean": _mean([i.outside_mass for i in items if i.outside_mass is not None]),
        "latency_median_seconds": median(seconds),
        "warnings": sorted({code for item in items for code in item.warnings}),
    }
    with (work / "smoke.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True)
    return report


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def swap_vlm_profile(
    profile: dict[str, Any], vlm: PipelineVlm, *, clock: Callable[[], float] = time.monotonic
) -> dict[str, Any]:
    """Rule 8: ask the first `vlm.swap_items` test-sample images again with the option order reversed and report the
    shift. The swap prompts list the same levels in reverse letter order, so letter i there means level K-1-i; the
    vector is flipped back before it is scored. Evidence only: it never enters the score table."""
    section = profile["vlm"]
    artifact = load_artifact(section["choice_scores_artifact"], vlm.key)
    check_fit_sample(profile, artifact, read_dataset(profile))
    scores = {
        row["identity"]: row["predicted"]
        for row in pq.read_table(profile["paths"]["score_table"]).to_pylist()
    }
    rows = split_sample(profile, read_dataset(profile), "test")[: section["swap_items"]]
    work = section["work_dir"]
    work.mkdir(exist_ok=True)
    with shard_lock(work):
        asked = collect(
            profile,
            vlm,
            rows,
            work,
            "swap",
            prompt=section["swap_prompt"],
            fallback_prompt=section["swap_fallback_prompt"],
            deadline=Deadline(section["time_budget_seconds"], clock),
        )
    letters = list(vlm.key.letters)
    original: list[float] = []
    swapped: list[float] = []
    unscored = 0
    for item, _ in asked:
        flipped = _flip(item, letters)
        value, before = predict(artifact, flipped), scores.get(item.identity)
        if value is None or before is None:
            unscored += 1
        else:
            original.append(before)
            swapped.append(value)
    report = {
        "items": len(asked),
        "pairs": len(original),
        "unscored": unscored,
        "attempts": sum(item.attempts for item, _ in asked),
        "mean_shift": _mean([b - a for a, b in zip(original, swapped, strict=True)]),
        "spearman_original_vs_swapped": spearman(original, swapped) if len(original) > 1 else None,
    }
    with (work / "swap.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True)
    return report


def _flip(item: LetterVector, letters: Sequence[str]) -> LetterVector:
    """Map a swapped-order answer back to the original letter order (letter i means level K-1-i)."""
    if item.vector is None:
        return item
    choice = None if item.choice is None else letters[len(letters) - 1 - letters.index(item.choice)]
    return LetterVector(
        item.identity,
        item.mode,
        item.status,
        tuple(reversed(item.vector)),
        choice,
        item.outside_mass,
        item.latency_ms,
        item.attempts,
        item.input_tokens,
        item.output_tokens,
        item.warnings,
        item.confidence_complete,
    )
