"""Resumable reliability pilot over a deterministic dataset subset; no switch decision is made.

State: a journal directory beside `paths.score_table` holds one atomically written file per
(item, repeat) unit, bound to the profile, dataset table and image digests. A killed run resumes
at the first unfinished unit; the table and report are published only after every unit is done.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from .locking import file_digest, shard_lock
from .metrics import _correlation, _ranks
from .qjudger_anthropic import USAGE_KEYS
from .qjudger_client import JudgeResult, QJudgerClient, read_ledger_calls_locked

_UNIT = re.compile(r"u(\d{8})-(\d{4})\.json")
_UNIT_KEYS = {"identity_sha256", "item", "repeat", "score", "parse_failed", "warnings", "attempts"}
# Decision 345: per-call evidence, stored in the same file as the score.
_EVIDENCE_KEYS = {"raw_text", "checklist_json", "image_size"}
# T-QJCLOUD: written together by every run, absent from journals of earlier runs (those still load).
_CLOUD_KEYS = {"usage", "stop_reason"}


def _valid_usage(usage: Any) -> bool:
    return usage is None or (
        isinstance(usage, dict)
        and set(usage) == set(USAGE_KEYS)
        and all(type(count) is int and count >= 0 for count in usage.values())
    )


def _unit_name(item: int, repeat: int) -> str:
    return f"u{item:08d}-{repeat:04d}.json"


def _atomic_write(path: Path, write: Any, *, binary: bool = False) -> None:
    """Write `path` through a temporary sibling so a kill never leaves a torn final file."""
    temporary = path.with_name(path.name + ".tmp")
    if temporary.is_symlink():
        raise ValueError("pilot temporary path is a link")
    if temporary.exists():
        temporary.unlink()
    stream: Any = temporary.open("xb") if binary else temporary.open("x", encoding="utf-8")
    with stream:
        write(stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _checked_row(row: dict[str, Any]) -> None:
    relative = row["relative_path"]
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
        or Path(relative).is_absolute()
        or not isinstance(row["group"], str)
        or not row["group"]
        or type(row["score"]) not in (int, float)
        or not math.isfinite(row["score"])
    ):
        raise ValueError("pilot row is invalid")


def _image_path(image_root: Path, relative: str) -> Path:
    path = (image_root / relative).resolve(strict=True)
    if not path.is_relative_to(image_root) or not path.is_file():
        raise ValueError("pilot image escapes its root")
    return path


def _valid_size(size: Any) -> bool:
    return size is None or (
        isinstance(size, list) and len(size) == 2 and all(type(v) is int and v > 0 for v in size)
    )


def _load_units(
    journal: Path, identity_sha256: str, items: int, repeats: int
) -> dict[tuple[int, int], JudgeResult]:
    """Read finished units; leftovers of a killed write are dropped, anything else invalid is refused."""
    done: dict[tuple[int, int], JudgeResult] = {}
    for entry in sorted(journal.iterdir()):
        if entry.is_symlink():
            raise ValueError("pilot journal contains a link")
        if entry.name.endswith(".tmp"):
            entry.unlink()
            continue
        if entry.name == "identity.json":
            continue
        match = _UNIT.fullmatch(entry.name)
        if match is None:
            raise ValueError(f"pilot journal has an unknown file: {entry.name}")
        item, repeat = int(match[1]), int(match[2])
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ValueError(f"pilot journal entry is not valid JSON: {entry.name}") from error
        score = data.get("score") if isinstance(data, dict) else None
        if (
            not isinstance(data, dict)
            or set(data) not in (_UNIT_KEYS | _EVIDENCE_KEYS, _UNIT_KEYS | _EVIDENCE_KEYS | _CLOUD_KEYS)
            or not _valid_usage(data.get("usage"))
            or not (data.get("stop_reason") is None or isinstance(data["stop_reason"], str))
            or data["identity_sha256"] != identity_sha256
            or (data["item"], data["repeat"]) != (item, repeat)
            or not (item < items and repeat < repeats)
            or not (score is None or (type(score) in (int, float) and math.isfinite(score)))
            or type(data["parse_failed"]) is not bool
            or (data["parse_failed"] and score is not None)
            or not isinstance(data["warnings"], list)
            or not all(isinstance(w, str) for w in data["warnings"])
            or type(data["attempts"]) is not int
            or data["attempts"] < 1
            or not all(data[k] is None or isinstance(data[k], str) for k in ("raw_text", "checklist_json"))
            or not _valid_size(data["image_size"])
            # The writer (`QJudgerClient.judge`) always records the size of the image it sent, and a checklist
            # exists exactly when the answer parsed, which needs the assistant text.
            or data["image_size"] is None
            or (data["checklist_json"] is None) != data["parse_failed"]
            or (data["raw_text"] is None and not data["parse_failed"])
        ):
            raise ValueError(f"pilot journal entry does not match this run: {entry.name}")
        done[(item, repeat)] = JudgeResult(
            None if score is None else float(score),
            data["parse_failed"],
            tuple(data["warnings"]),
            data["attempts"],
            data["raw_text"],
            data["checklist_json"],
            None if data["image_size"] is None else (data["image_size"][0], data["image_size"][1]),
            data.get("stop_reason"),
            data.get("usage"),
        )
    return done


def _decode(path: Path, digest: str) -> Image.Image:
    """Decode one image after re-checking its bytes; the caller closes the returned image."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("pilot image changed after it was selected")
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


def judge_pilot(
    profile: dict[str, Any], profile_path: Path, root: Path, *, client: Any = None
) -> dict[str, Any]:
    """Run repeated checklist judgments, resuming a killed run, and save scores and a report."""
    paths = profile["paths"]
    source, table_path, report_path = paths["dataset_table"], paths["score_table"], paths["evidence_report"]
    journal = table_path.with_name(table_path.name + ".journal")
    staging = journal.with_name(journal.name + ".new")
    if (
        report_path.is_symlink()
        or report_path.exists()
        or table_path.is_symlink()
        or journal.is_symlink()
        or staging.is_symlink()
    ):
        raise ValueError("pilot outputs must not exist or be links")
    if table_path.exists() and not journal.exists():
        raise ValueError("pilot outputs must not exist or be links")
    if source.is_symlink() or not source.is_file():
        raise ValueError("pilot dataset is missing or linked")
    if not journal.parent.is_dir():
        raise ValueError("pilot state directory is missing")
    with shard_lock(journal) as lock:
        return _judge_pilot(profile, profile_path, root, client, journal, lock.recovered)


def _judge_pilot(
    profile: dict[str, Any],
    profile_path: Path,
    root: Path,
    client: Any,
    journal: Path,
    recovered_lock: str | None,
) -> dict[str, Any]:
    paths, cfg, runtime = profile["paths"], profile["qjudger"], profile["runtime"]
    source, table_path, report_path = paths["dataset_table"], paths["score_table"], paths["evidence_report"]
    chunk = profile["download"]["chunk_bytes"]
    profile_hash, dataset_hash = file_digest(profile_path, chunk), file_digest(source, chunk)
    table = pq.read_table(source)
    if set(table.column_names) != {"identity", "relative_path", "score", "split", "group"}:
        raise ValueError("pilot dataset columns are invalid")
    rows = sorted(
        (row for row in table.to_pylist() if row["split"] == "test"), key=lambda row: row["identity"]
    )
    rows = rows[: cfg["pilot_items"]]
    if len(rows) != cfg["pilot_items"] or len({row["identity"] for row in rows}) != len(rows):
        raise ValueError("pilot needs enough uniquely identified test images")
    for row in rows:
        _checked_row(row)
    image_root = Path(paths["images"]).resolve(strict=True)
    repeats, workers = cfg["pilot_repeats"], runtime["decode_workers"]
    files = [_image_path(image_root, row["relative_path"]) for row in rows]

    def inspect(path: Path) -> str:
        with Image.open(path) as image:
            if image.width * image.height > runtime["max_image_pixels"]:
                raise ValueError("pilot image exceeds the configured pixel limit")
        return file_digest(path, chunk)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        digests = list(pool.map(inspect, files))
    identity = {
        "profile_sha256": profile_hash,
        "dataset_sha256": dataset_hash,
        "repeats": repeats,
        "items": [
            [row["identity"], row["relative_path"], digest] for row, digest in zip(rows, digests, strict=True)
        ],
    }
    identity_sha256 = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    identity_path = journal / "identity.json"
    staging = journal.with_name(journal.name + ".new")
    if journal.exists():
        if identity_path.is_symlink() or not identity_path.is_file():
            raise ValueError("pilot journal has no identity")
        if json.loads(identity_path.read_text(encoding="utf-8")) != {"sha256": identity_sha256, **identity}:
            raise ValueError("pilot journal belongs to different inputs")
    else:
        # Publish the journal whole: a kill before the final rename leaves only a staging directory, which the
        # next run (it holds the lock) discards, so no kill point leaves a journal without its identity.
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        _atomic_write(
            staging / "identity.json",
            lambda stream: json.dump({"sha256": identity_sha256, **identity}, stream, sort_keys=True),
        )
        os.replace(staging, journal)
    done = _load_units(journal, identity_sha256, len(rows), repeats)
    resumed = len(done)

    def journal_unit(key: str, result: JudgeResult) -> None:
        item, repeat = (int(part) for part in key.split(":"))
        record = {
            "identity_sha256": identity_sha256,
            "item": item,
            "repeat": repeat,
            "score": result.score,
            "parse_failed": result.parse_failed,
            "warnings": list(result.warnings),
            "attempts": result.attempts,
            "raw_text": result.raw_text,
            "checklist_json": result.checklist_json,
            "image_size": None if result.image_size is None else list(result.image_size),
            "usage": result.usage,
            "stop_reason": result.stop_reason,
        }
        _atomic_write(
            journal / _unit_name(item, repeat), lambda stream: json.dump(record, stream, allow_nan=False)
        )
        done[(item, repeat)] = result

    pending = [i for i in range(len(rows)) if any((i, r) not in done for r in range(repeats))]
    ledger_before = read_ledger_calls_locked(cfg["ledger"], wait_seconds=cfg["timeout_seconds"])
    owned = client is None and bool(pending)
    if owned:
        client = QJudgerClient(cfg, root)
    try:
        # One chunk of `runtime.shard_size` items is decoded at a time, which bounds image memory to
        # shard_size * max_image_pixels * 3 bytes; repeats of an item share one decoded image.
        for start in range(0, len(pending), runtime["shard_size"]):
            group = pending[start : start + runtime["shard_size"]]
            with ThreadPoolExecutor(max_workers=workers) as pool:
                images = list(pool.map(lambda i: _decode(files[i], digests[i]), group))
            try:
                payloads = {
                    f"{i}:{r}": (image, rows[i]["group"])
                    for i, image in zip(group, images, strict=True)
                    for r in range(repeats)
                    if (i, r) not in done
                }
                client.score(payloads, on_result=journal_unit)
            finally:
                for image in images:
                    image.close()
    finally:
        if owned:
            client.close()
    ledger_after = read_ledger_calls_locked(cfg["ledger"], wait_seconds=cfg["timeout_seconds"])
    records: list[dict[str, Any]] = []
    human: list[float] = []
    predicted: list[float] = []
    consistent = 0
    for i, row in enumerate(rows):
        scores: list[float] = []
        for repeat in range(repeats):
            result = done[(i, repeat)]
            records.append(
                {
                    "identity": row["identity"],
                    "image_key": row["relative_path"],
                    "repeat": repeat,
                    "human": row["score"],
                    "score": result.score,
                    "parse_failed": result.parse_failed,
                    "prepared_width": None if result.image_size is None else result.image_size[0],
                    "prepared_height": None if result.image_size is None else result.image_size[1],
                    "raw_text": result.raw_text,
                    "checklist_json": result.checklist_json,
                }
            )
            if result.score is not None:
                scores.append(result.score)
        if len(scores) == repeats and len(set(scores)) == 1:
            consistent += 1
        if scores:
            human.append(float(row["score"]))
            predicted.append(sum(scores) / len(scores))
    ranked = _correlation(_ranks(human), _ranks(predicted)) if len(human) >= 2 else None
    # Decision 320 criterion 2: Spearman between two repeat runs, averaged over every pair of repeats.
    pair_ranks: list[float] = []
    for first in range(repeats):
        for second in range(first + 1, repeats):
            both: list[tuple[float, float]] = []
            for i in range(len(rows)):
                a, b = done[(i, first)].score, done[(i, second)].score
                if a is not None and b is not None:
                    both.append((a, b))
            if len(both) >= 2:
                pair = _correlation(_ranks([a for a, _ in both]), _ranks([b for _, b in both]))
                if pair is not None:
                    pair_ranks.append(pair)
    usages = [result.usage for result in done.values() if result.usage is not None]
    stop_reasons: dict[str, int] = {}
    for result in done.values():
        if result.stop_reason is not None:
            stop_reasons[result.stop_reason] = stop_reasons.get(result.stop_reason, 0) + 1
    if file_digest(profile_path, chunk) != profile_hash or file_digest(source, chunk) != dataset_hash:
        raise ValueError("pilot inputs changed during scoring")
    _atomic_write(
        table_path, lambda stream: pq.write_table(pa.Table.from_pylist(records), stream), binary=True
    )
    report = {
        "profile_sha256": profile_hash,
        "dataset_sha256": dataset_hash,
        "journal_identity_sha256": identity_sha256,
        "table_sha256": file_digest(table_path, chunk),
        # One row per (item, repeat): image key, prepared size, raw judge text, parsed checklist and score.
        "per_item_table": table_path.name,
        "per_item_columns": [
            "identity",
            "image_key",
            "repeat",
            "prepared_width",
            "prepared_height",
            "raw_text",
            "checklist_json",
            "score",
        ],
        "provider": cfg["provider"],
        "model": cfg["model"],
        "items": len(rows),
        "repeats": repeats,
        "resumed_units": resumed,
        # Calls of finished, journaled units over all resumes. A call charged and then lost to a kill is in
        # the ledger figures below (this run's own spend is after minus before) but in no journal entry.
        "journaled_attempts": sum(result.attempts for result in done.values()),
        "ledger_calls_before": ledger_before,
        "ledger_calls_after": ledger_after,
        # This run's own charge (F7): add this figure per run to the decision 259 total, never the cumulative one.
        "ledger_calls_delta": ledger_after - ledger_before,
        "usage_totals": {key: sum(usage[key] for usage in usages) for key in USAGE_KEYS},
        "usage_units": len(usages),
        "stop_reasons": stop_reasons,
        "repeat_rank_correlation": sum(pair_ranks) / len(pair_ranks) if pair_ranks else None,
        "warnings": sorted(
            {warning for result in done.values() for warning in result.warnings}
            | ({recovered_lock} if recovered_lock else set())
        ),
        "parse_rate": sum(not row["parse_failed"] for row in records) / len(records),
        "repeat_consistency": consistent / len(rows),
        "repeat_consistency_definition": "fraction of items with all repeats scored and equal",
        "rank_correlation": ranked,
        "ranked_items": len(human),
    }
    # The report is the commit marker: a table without it is a kill leftover that a rerun replaces.
    _atomic_write(report_path, lambda stream: json.dump(report, stream, sort_keys=True, allow_nan=False))
    return report
