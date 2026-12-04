"""Blind contact sheets and domain-separated bindings for concept-pair review."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq

from curation.review.export import contact_sheet, numbered, read_parquet, review_prefix
from curation.review.run import _Batch, _now
from curation.review.settings import ReviewSettings
from curation.review_paths import DISPATCH_PAIR, PAIR_VERDICT_FILE
from curation.review_paths import PAIR_BATCH_FILE as PAIR_BATCH_FILE
from curation.storage import Storage, shard_id_for
from curation.storage.errors import ObjectNotFound

from .build import listed_key, read_rows
from .concept_pairs import ROLES, questions_and_membership, resolve_concept
from .errors import SilverError
from .judgment_seal import binding_of, check_seal, seal_key, sheet_digest
from .keyword_agent_labels import _check_judgments, _digest
from .keyword_judge import _KeywordRunner, agent_key, judge_identity, questions_of
from .keyword_review import KEYWORD_BATCH_SCHEMA, sheet_identity
from .silver_review import _put, _put_table

MEMBER = pa.struct(
    [
        pa.field("concept_key", pa.string(), nullable=False),
        pa.field("role", pa.string(), nullable=False),
        pa.field("positions", pa.list_(pa.int32()), nullable=False),
    ]
)
PAIR_BATCH_SCHEMA = KEYWORD_BATCH_SCHEMA.append(pa.field("members", pa.list_(MEMBER), nullable=False))
CONCEPT_STAGE = "concept_pair_judge"
CONCEPT_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("concept_key", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("split", pa.string(), nullable=False),
        pa.field("role", pa.string(), nullable=False),
        pa.field("value", pa.bool_()),
        pa.field("reason", pa.string()),
    ]
)


def sealed_questions(rows: Sequence[Mapping[str, Any]]) -> list[Any]:
    """Bind hidden membership with the visible questions under a distinct protocol domain."""
    ordered = sorted(rows, key=lambda r: r["sheet_index"])
    return ["concept-pair.v1", questions_of(ordered), [r["members"] for r in ordered]]


def validate_membership(rows: Sequence[Mapping[str, Any]], n: int, run_id: str) -> None:
    """Reject ambiguous, missing or inconsistent hidden pair membership."""
    from curation.fit.pairs import concept_key_of

    seen: set[tuple[str, str]] = set()
    indices: set[int] = set()
    for row in rows:
        index = row["sheet_index"]
        words = row["keywords"]
        if (
            type(index) is not int
            or index < 1
            or index in indices
            or row["batch_id"] != str(n)
            or row["keyword_run_id"] != run_id
            or not words
            or len(set(words)) != len(words)
            or not row["members"]
        ):
            raise SilverError("concept pairs: invalid sheet identity or questions")
        indices.add(index)
        covered: set[int] = set()
        for member in row["members"]:
            key = (row["content_id"], member["concept_key"])
            positions = member["positions"]
            if (
                key in seen
                or member["role"] not in ROLES
                or not positions
                or any(type(i) is not int or not 0 <= i < len(words) for i in positions)
            ):
                raise SilverError("concept pairs: invalid or duplicate membership")
            seen.add(key)
            covered.update(positions)
            try:
                decoded = json.loads(member["concept_key"])
                occurrence = decoded["occurrence"]
                if (
                    type(occurrence) is not int
                    or occurrence < 0
                    or member["concept_key"]
                    != concept_key_of([words[i] for i in positions], None, occurrence)
                ):
                    raise ValueError("key does not match positions")
            except (ValueError, KeyError, TypeError) as exc:
                raise SilverError("concept pairs: membership does not match concept key") from exc
        if covered != set(range(len(words))):
            raise SilverError("concept pairs: unreferenced question")
    if indices != set(range(1, len(rows) + 1)):
        raise SilverError("concept pairs: non-contiguous sheet indices")


def pair_judgment_files(store: Storage, prefix: str) -> dict[int, dict[str, str]]:
    found: dict[int, dict[str, str]] = {}
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, name = item.key.rpartition("/")
            match = PAIR_VERDICT_FILE.fullmatch(name)
            if match is not None and folder == prefix:
                found.setdefault(int(match.group(1)), {})[match.group(2)] = item.key
    return found


class PairRunner(_KeywordRunner):
    batch_file = PAIR_BATCH_FILE
    dispatch_dir = DISPATCH_PAIR

    def _seen(self, n: int, table: pa.Table) -> None:
        if not table.schema.equals(PAIR_BATCH_SCHEMA, check_metadata=False) or table.num_rows == 0:
            raise SilverError("concept pairs: invalid batch schema")
        validate_membership(table.to_pylist(), n, self.run_id)

    def _binding(self, batch: _Batch) -> tuple[str, Any]:
        rows = batch.table.to_pylist()
        questions = sealed_questions(rows)
        sheet, digest = sheet_identity(rows)
        return binding_of(self.run_id, str(rows[0]["batch_id"]), sheet, digest, questions), questions

    def _answered_tags(self) -> dict[int, set[str]]:
        return {n: set(tags) for n, tags in pair_judgment_files(self.store, self.prefix).items()}

    def _verdict_key(self, number: int, agent: str) -> str:
        return f"{self.prefix}/concept-pair-verdicts-{number}-{agent_key(agent)}.parquet"


def run_pair_judge(
    store: Storage, agents: Any, run_id: str, project_root: Any, families: Mapping[str, str]
) -> Any:
    cancel = threading.Event()
    runner = PairRunner(store, agents, run_id, project_root, _now, cancel, families)
    try:
        runner.resolve_executables()
        runner.load()
        runner.dispatch()
        return runner.finish()
    except KeyboardInterrupt:
        cancel.set()
        raise


def import_pairs(store: Storage, run_id: str, families: Mapping[str, str], minimum: int) -> dict[str, Any]:
    """Verify every sheet and seal before committing concept verdicts."""
    if type(minimum) is not int or minimum < 2:
        raise SilverError("concept pairs need at least two judge families")
    prefix = review_prefix(run_id)
    batches = numbered(store, prefix, PAIR_BATCH_FILE)
    if not batches:
        raise SilverError("concept pairs: no exported batches")
    files = pair_judgment_files(store, prefix)
    if set(files) - set(batches):
        raise SilverError("concept pairs: judgments for unknown batch")
    missing_batches = sorted(set(batches) - set(files))
    if missing_batches:
        raise SilverError(f"concept pairs: no judgment file for batch(es) {missing_batches}")
    verdicts: list[dict[str, Any]] = []
    digests: list[Any] = []
    judges: dict[str, dict[str, str]] = {}
    seen: set[tuple[str, str]] = set()
    counts: dict[str, dict[str, int]] = {}
    for n, batch_key in sorted(batches.items()):
        raw_batch = store.backend.read(batch_key)
        batch = pq.read_table(pa.BufferReader(raw_batch))
        if not batch.schema.equals(PAIR_BATCH_SCHEMA, check_metadata=False) or batch.num_rows == 0:
            raise SilverError("concept pairs: invalid batch schema")
        rows = batch.to_pylist()
        validate_membership(rows, n, run_id)
        sheet, sheet_hash = sheet_identity(rows)
        if sheet_digest(store.backend.read(sheet)) != sheet_hash:
            raise SilverError("concept pairs: sheet hash differs")
        expected: dict[Any, Any] = {}
        for row in rows:
            for k, word in enumerate(row["keywords"]):
                question_key = (row["source_id"], row["relative_path"], k)
                if question_key in expected:
                    raise SilverError("concept pairs: ambiguous questions")
                expected[question_key] = {
                    "number": n,
                    "batch_id": row["batch_id"],
                    "sheet_index": row["sheet_index"],
                    "split": row["split"],
                    "sheet_file": row["sheet_file"],
                    "keyword_run_id": row["keyword_run_id"],
                    "content_id": row["content_id"],
                    "keyword": word,
                    "barred": frozenset(row["exclude_agents"]),
                }
        answers: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        digests.append((batch_key, hashlib.sha256(raw_batch).hexdigest()))
        for tag, verdict_key in sorted(files.get(n, {}).items()):
            raw = store.backend.read(verdict_key)
            judged = _check_judgments(
                verdict_key, n, tag, pq.read_table(pa.BufferReader(raw)), expected, families
            )
            try:
                seal = store.backend.read(seal_key(verdict_key))
            except ObjectNotFound:
                seal = None
            answer = check_seal(
                verdict_key,
                seal,
                run_id=run_id,
                batch_id=str(n),
                sheet_file=sheet,
                sheet_sha256=sheet_hash,
                questions=sealed_questions(rows),
                judge=judge_identity(judged[0]),
                prompt_hash=judged[0]["prompt_hash"],
                rows=judged,
            )
            given = {
                (j["sheet_index"], a["keyword_index"]): a["value"]
                for j in answer["judgments"]
                for a in j["answers"]
            }
            for judgment in judged:
                if given.get((judgment["sheet_index"], judgment["keyword_index"])) != judgment["value"]:
                    raise SilverError("concept pairs: answer differs from judgment")
                judges[judgment["agent"]] = {k: judgment[k] for k in ("agent", "model", "family")}
                answers[(judgment["source_id"], judgment["relative_path"], judgment["keyword_index"])].append(
                    judgment
                )
            digests.append((verdict_key, hashlib.sha256(raw).hexdigest()))
            assert seal is not None
            digests.append((seal_key(verdict_key), hashlib.sha256(seal).hexdigest()))
        for row in rows:
            for member in row["members"]:
                pair_key = (row["content_id"], member["concept_key"])
                if (
                    pair_key in seen
                    or not member["positions"]
                    or any(
                        type(i) is not int or not 0 <= i < len(row["keywords"]) for i in member["positions"]
                    )
                ):
                    raise SilverError("concept pairs: invalid or duplicate membership")
                seen.add(pair_key)
                per_word = []
                for i in member["positions"]:
                    js = answers[(row["source_id"], row["relative_path"], i)]
                    families_seen = {j["family"] for j in js}
                    per_word.append([j["value"] for j in js] if len(families_seen) >= minimum else [])
                value, reason = resolve_concept(per_word)
                role = member["role"]
                if role not in ROLES:
                    raise SilverError("concept pairs: invalid role")
                verdicts.append(
                    {
                        "content_id": pair_key[0],
                        "concept_key": pair_key[1],
                        "source_id": row["source_id"],
                        "relative_path": row["relative_path"],
                        "split": row["split"],
                        "role": role,
                        "value": value,
                        "reason": reason,
                    }
                )
                name = reason or ("visible" if value else "not_visible")
                counts.setdefault(role, {})[name] = counts.setdefault(role, {}).get(name, 0) + 1
    digest = _digest(digests, minimum, sorted(families.items()))
    record = {
        "run_id": run_id,
        "input_digest": digest,
        "judges": list(judges.values()),
        "by_role": counts,
        "not_judged": sum(role_counts.get("not_judged", 0) for role_counts in counts.values()),
        "min_judges": minimum,
    }
    shard = shard_id_for("final", run_id)
    stage_hash = _digest("concept-pair.v1", minimum)
    verdict = store.resume_check(CONCEPT_STAGE, shard, stage_hash, digest)
    if verdict.done and verdict.state is not None:
        return cast(
            dict[str, Any],
            json.loads(store.read_listed(verdict.state, listed_key(verdict.state, "concept_run.json"))),
        )
    with store.shard_writer(CONCEPT_STAGE, shard, stage_hash, digest) as writer:
        writer.write_parquet(
            "concept_verdicts.parquet", pa.Table.from_pylist(verdicts, schema=CONCEPT_SCHEMA)
        )
        writer.write_bytes("concept_run.json", json.dumps(record, sort_keys=True).encode())
    return record


def read_concept_labels(store: Storage, run_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    state = store.read_state(CONCEPT_STAGE, shard_id_for("final", run_id))
    if state is None:
        raise SilverError(f"concept pair run {run_id!r} is not imported")
    return read_rows(store, state, "concept_verdicts.parquet"), json.loads(
        store.read_listed(state, listed_key(state, "concept_run.json"))
    )


def export_pairs(
    store: Storage,
    settings: ReviewSettings,
    run_id: str,
    rows: Sequence[Mapping[str, Any]],
    seed: int,
    read_image: Callable[[str, str], bytes],
) -> list[str]:
    """Publish blind sheets and resume only an identical previously exported prefix."""
    prefix = review_prefix(run_id)
    held = numbered(store, prefix, PAIR_BATCH_FILE)
    groups = questions_and_membership(rows, seed)
    total = (len(groups) + settings.batch_size - 1) // settings.batch_size
    if set(held) - set(range(1, total + 1)):
        raise SilverError("concept pair export: existing batches differ from requested pairs")
    result = []
    extension = {"png": "png", "jpeg": "jpg"}[settings.format]
    for start in range(0, len(groups), settings.batch_size):
        number = start // settings.batch_size + 1
        chunk = groups[start : start + settings.batch_size]
        if number in held:
            existing = read_parquet(store, held[number])
            if not existing.schema.equals(PAIR_BATCH_SCHEMA, check_metadata=False):
                raise SilverError("concept pair export: existing batch schema differs")
            old = existing.to_pylist()
            validate_membership(old, number, run_id)
            wanted = [
                (entry["content_id"], entry["identity"], entry["keywords"], entry["members"])
                for entry in chunk
            ]
            actual = [
                (
                    r["content_id"],
                    (r["source_id"], r["relative_path"], r["split"]),
                    r["keywords"],
                    r["members"],
                )
                for r in old
            ]
            existing_sheet, digest = sheet_identity(old)
            if actual != wanted or sheet_digest(store.backend.read(existing_sheet)) != digest:
                raise SilverError("concept pair export: existing batch or sheet differs")
            continue
        images = [read_image(*entry["identity"][:2]) for entry in chunk]
        for entry, data in zip(chunk, images, strict=True):
            if entry["content_id"] != "sha256:" + hashlib.sha256(data).hexdigest():
                raise SilverError("concept pair export: image content changed since decode")
        sheet_key = f"{prefix}/concept-pair-{number}.{extension}"
        sheet = contact_sheet(images, settings)
        sheet_hash = sheet_digest(sheet)
        batch = []
        for index, entry in enumerate(chunk, 1):
            source, path, split = entry["identity"]
            batch.append(
                {
                    "batch_id": str(number),
                    "sheet_index": index,
                    "source_id": source,
                    "relative_path": path,
                    "split": split,
                    "folder": "",
                    "keywords": entry["keywords"],
                    "exclude_agents": [],
                    "keyword_run_id": run_id,
                    "sheet_file": sheet_key,
                    "sheet_sha256": sheet_hash,
                    "content_id": entry["content_id"],
                    "members": entry["members"],
                }
            )
        key = f"{prefix}/concept-pair-{number}.parquet"
        _put(store, sheet_key, sheet)
        _put_table(store, key, pa.Table.from_pylist(batch, schema=PAIR_BATCH_SCHEMA))
        result.append(key)
    return result
