"""VLM label exclusions: keyword pairs whose gold-key label the VLM fit must not use (T-KWREFIT, decisions 552 and 561,
R-001, R-004, R-007).

A construction negative says "absent" only because the answer key does not support the keyword for the image. When two
independent judge families both saw the keyword present (decision 552), the label is a ground-truth error, and fitting the
keyword map on it would teach the map that a visible keyword is absent. The answer key is never rewritten and the pairs never
become user verdicts (decision 398: agent judgements are not the user's sight): the pairs live in their own Parquet table
(R-030), and the VLM fit leaves each matching keyword row out, counted. A user verdict on the same pair wins; a row of the
`test` split is never left out (the held measurement is never corrected).

Table `vlm_label_exclusions.v1`, one row per (scenario, image, request kind, asked text):
- `source_id`, `relative_path`: the scenario and crawl-relative path the CSV names; `content_id`: the decoded S0 content it
  resolves to (the fit matches on it, so a copy with other pixels is another image);
- `request_kind`: `keyword` only (decision 561, option A); any other kind is refused at import and at load;
- `keywords`: the asked text split by the profile's `input.folder_mode.keyword_separator` (verbatim pieces); a keyword
  request asks one keyword, so exactly one piece; compared through `input.folder_mode.keyword_compare` at join time;
- `decision`: the DECISIONS_INDEX row that approved the exclusion; `reason`: a code of the fixed vocabulary;
- `evidence_sha256`: the SHA-256 of each judge file the import was given (computed by the CLI, never typed); at least two
  distinct digests (decision 552: two judge families agree), refused at import and at load otherwise;
- `source_sha256`, `source_row`: the digest of the CSV and the data row number in it.

The CSV is read by header names (any column order); a row it cannot read or resolve refuses the import, naming the line.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from curation.storage import Storage, shard_id_for

from .build import listed_key, read_rows
from .errors import GroundTruthError
from .keywords import Compare, split_keywords
from .user_verdicts import fold_key

STAGE = "vlm_label_exclusions"  # protocol-bound: the stage name in storage keys and state files
FILE = "vlm_label_exclusions.parquet"  # protocol-bound: file names inside the shard
RECORD = "vlm_label_exclusions_run.json"
FORMAT_VERSION = "vlm_label_exclusions.v1"  # protocol-bound: a changed layout is a new version
KIND_KEYWORD = (
    "keyword"  # protocol-bound: `vlm_calls.request_kind` of a keyword request (`fit/pairs.KIND_KEYWORD`)
)
ALLOWED_KINDS = (KIND_KEYWORD,)  # protocol-bound: decision 561 option A, the keyword map only
REASON_TWO_FAMILY = (
    "gt_error_two_family_agreement"  # protocol-bound: two judge families saw the keyword (decision 552)
)
REASONS = (REASON_TWO_FAMILY,)
CSV_HEADER = ("source_id", "relative_path", "request_kind", "asked", "decision", "reason")  # artifact-bound
MIN_JUDGE_DIGESTS = (
    2  # protocol-bound: decision 552 needs two judge families to agree, so two distinct judge files
)
_SHA256 = re.compile(r"^[0-9a-f]{64}$")  # protocol-bound: a lowercase hex SHA-256 digest
STATUS_OK = "ok"  # protocol-bound: `files.status` of a decoded image

_S = pa.string()
SCHEMA = pa.schema(
    [
        pa.field("version", _S, nullable=False),
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("content_id", _S, nullable=False),
        pa.field("request_kind", _S, nullable=False),
        pa.field("keywords", pa.list_(_S), nullable=False),
        pa.field("decision", pa.int32(), nullable=False),
        pa.field("reason", _S, nullable=False),
        pa.field("evidence_sha256", pa.list_(_S), nullable=False),
        pa.field("source_sha256", _S, nullable=False),
        pa.field("source_row", pa.int32(), nullable=False),
    ]
)


class ExclusionError(GroundTruthError, ValueError):
    """An exclusion file or table that cannot be read or does not match the build."""


def match_key(row: Mapping[str, Any], compare: Compare) -> tuple[str, str, str, frozenset[str]]:
    """What a row excludes: (scenario, image, request kind, folded asked text)."""
    return (row["source_id"], row["content_id"], row["request_kind"], fold_key(row["keywords"], compare))


def canonical_digest(rows: Sequence[Mapping[str, Any]]) -> str:
    """The digest of the rows themselves (Parquet bytes are not promised to be identical, the rows are)."""
    ordered = sorted(
        (
            [r[name] if not isinstance(r[name], list | tuple) else list(r[name]) for name in SCHEMA.names]
            for r in rows
        ),
        key=lambda x: json.dumps(x, ensure_ascii=False),
    )
    payload = json.dumps([FORMAT_VERSION, ordered], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def check_rows(rows: Sequence[Mapping[str, Any]], compare: Compare, where: str) -> None:
    """Refuse a malformed table: wrong columns or version, a kind other than `keyword`, an empty field, a reason outside the
    vocabulary, a bad digest, or two rows for one (scenario, image, kind, asked text)."""
    seen: dict[tuple[str, str, str, frozenset[str]], int] = {}
    for i, r in enumerate(rows):
        if set(r) != set(SCHEMA.names):
            raise ExclusionError(
                f"{where}: row {i} has the columns {sorted(r)}, expected {sorted(SCHEMA.names)}"
            )
        if r["version"] != FORMAT_VERSION:
            raise ExclusionError(
                f"{where}: row {i} has version {r['version']!r}, expected {FORMAT_VERSION!r}"
            )
        if r["request_kind"] not in ALLOWED_KINDS:
            raise ExclusionError(
                f"{where}: row {i} names request kind {r['request_kind']!r}; only {list(ALLOWED_KINDS)} may be excluded "
                "(decision 561: the keyword map only)"
            )
        if not r["source_id"] or not r["content_id"] or not r["relative_path"]:
            raise ExclusionError(f"{where}: row {i} has an empty scenario, image or path")
        if len(r["keywords"]) != 1 or not str(r["keywords"][0]).strip():
            raise ExclusionError(f"{where}: row {i} must ask one keyword, got {r['keywords']!r}")
        if isinstance(r["decision"], bool) or not isinstance(r["decision"], int) or r["decision"] < 1:
            raise ExclusionError(
                f"{where}: row {i} has decision {r['decision']!r}, expected a positive integer"
            )
        if r["reason"] not in REASONS:
            raise ExclusionError(
                f"{where}: row {i} has reason {r['reason']!r}, expected one of {list(REASONS)}"
            )
        digests = list(r["evidence_sha256"])
        if (
            len(set(digests)) != len(digests)
            or len(digests) < MIN_JUDGE_DIGESTS
            or not all(_SHA256.match(d) for d in digests)
        ):
            raise ExclusionError(
                f"{where}: row {i} needs at least {MIN_JUDGE_DIGESTS} distinct SHA-256 digests of its evidence "
                f"(two judge families agree, decision 552), got {digests!r}"
            )
        key = match_key(r, compare)
        if key in seen:
            raise ExclusionError(
                f"{where}: rows {seen[key]} and {i} exclude the same image, kind and asked text ({r['keywords']!r})"
            )
        seen[key] = i


def parse_csv(text: str) -> list[dict[str, str]]:
    """The data rows of the CSV by header name, cells verbatim; `_line` holds the row's line number. The header must hold
    exactly `CSV_HEADER` (any order); a row with another cell count is refused."""
    try:
        reader = csv.reader(io.StringIO(text.removeprefix("﻿"), newline=""), strict=True)
        records = [(reader.line_num, row) for row in reader]
    except csv.Error as exc:
        raise ExclusionError(f"the exclusion CSV cannot be read: {exc}") from exc
    if not records:
        raise ExclusionError("the exclusion CSV is empty: no header")
    header = records[0][1]
    if len(header) != len(set(header)) or set(header) != set(CSV_HEADER):
        raise ExclusionError(
            f"the exclusion CSV header is {header!r}, expected the columns {list(CSV_HEADER)}"
        )
    out: list[dict[str, str]] = []
    for line, row in records[1:]:
        if not row:
            continue  # a blank line
        if len(row) != len(header):
            raise ExclusionError(f"exclusion CSV line {line}: {len(row)} cells, the header has {len(header)}")
        out.append({**dict(zip(header, row, strict=True)), "_line": str(line)})
    return out


def build_rows(
    text: str,
    files: Mapping[str, Sequence[Mapping[str, Any]]],
    compare: Compare,
    separator: str,
    evidence: Sequence[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Exclusion rows of the CSV, each path resolved to the decoded content of the committed S0 `files` of its scenario.
    `evidence`: (file name, SHA-256) of each judge file; every row records the digests. Nothing is dropped silently."""
    digests = [d for _, d in evidence]
    if len(set(digests)) < MIN_JUDGE_DIGESTS:
        raise ExclusionError(
            f"evidence: {len(evidence)} file(s) with {len(set(digests))} distinct digest(s); decision 552 needs the "
            f"judge files of at least {MIN_JUDGE_DIGESTS} distinct judge families, so at least {MIN_JUDGE_DIGESTS} "
            "distinct judge files (two distinct digests); a file given twice is one judge"
        )
    parsed = parse_csv(text)
    if not parsed:
        raise ExclusionError("the exclusion CSV holds no row")
    source = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows: list[dict[str, Any]] = []
    for number, raw in enumerate(parsed, start=1):
        line = raw["_line"]
        sid, rel, kind = raw["source_id"].strip(), raw["relative_path"], raw["request_kind"].strip()
        if kind not in ALLOWED_KINDS:
            raise ExclusionError(
                f"exclusion CSV line {line}: request kind {kind!r}; only {list(ALLOWED_KINDS)} may be excluded "
                "(decision 561: the keyword map only)"
            )
        if sid not in files:
            raise ExclusionError(
                f"exclusion CSV line {line}: scenario {sid!r} is not among the scenarios given"
            )
        found = [f for f in files[sid] if f["relative_path"] == rel and f["source_id"] == sid]
        if len(found) != 1 or found[0]["status"] != STATUS_OK or found[0].get("content_id") is None:
            raise ExclusionError(
                f"exclusion CSV line {line}: {sid}/{rel} is not one decoded image of the S0 files"
            )
        words = split_keywords(raw["asked"], separator, compare)
        if not words.keywords:
            raise ExclusionError(f"exclusion CSV line {line}: the asked text {raw['asked']!r} is empty")
        if words.problems or len(words.keywords) != 1:
            raise ExclusionError(
                f"exclusion CSV line {line}: a keyword request asks one keyword; {raw['asked']!r} splits into "
                f"{list(words.keywords)} with the separator {separator!r} ({', '.join(words.problems) or 'several'})"
            )
        decision = raw["decision"].strip()
        if not decision.isdigit() or int(decision) < 1:
            raise ExclusionError(
                f"exclusion CSV line {line}: decision {decision!r} is not a positive integer"
            )
        reason = raw["reason"].strip()
        if reason not in REASONS:
            raise ExclusionError(
                f"exclusion CSV line {line}: reason {reason!r}, expected one of {list(REASONS)}"
            )
        rows.append(
            {
                "version": FORMAT_VERSION,
                "source_id": sid,
                "relative_path": rel,
                "content_id": str(found[0]["content_id"]),
                "request_kind": kind,
                "keywords": list(words.keywords),
                "decision": int(decision),
                "reason": reason,
                "evidence_sha256": list(digests),
                "source_sha256": source,
                "source_row": number,
            }
        )
    check_rows(rows, compare, "exclusion CSV")
    return rows


# ---- the store -------------------------------------------------------------------------------------------------------
def shard_of(name: str) -> str:
    return shard_id_for("final", name)


@dataclass(slots=True)
class ImportReport:
    name: str
    rows: int
    by_kind: dict[str, int]
    digest: str
    resumed: bool


def import_exclusions(
    store: Storage,
    name: str,
    text: str,
    files: Mapping[str, Sequence[Mapping[str, Any]]],
    compare: Compare,
    separator: str,
    evidence: Sequence[tuple[str, str]],
) -> ImportReport:
    """Commit the table `name` (the profile's `fit.vlm_label_exclusions.file`). Idempotent: the same rows commit nothing new
    (R-031); other rows under the same name replace the table (the digest names which one a fit read)."""
    rows = build_rows(text, files, compare, separator, evidence)
    digest = canonical_digest(rows)
    stage_hash = "sha256:" + hashlib.sha256(FORMAT_VERSION.encode()).hexdigest()
    shard = shard_of(name)
    by_kind = {k: sum(1 for r in rows if r["request_kind"] == k) for k in ALLOWED_KINDS}
    report = ImportReport(name, len(rows), by_kind, digest, resumed=False)
    verdict = store.resume_check(STAGE, shard, stage_hash, digest)
    if verdict.done and verdict.state is not None:
        report.resumed = True
        return report
    record = {
        "name": name,
        "version": FORMAT_VERSION,
        "rows": len(rows),
        "digest": digest,
        "evidence": [{"file": f, "sha256": d} for f, d in evidence],
    }
    with store.shard_writer(STAGE, shard, stage_hash, digest) as writer:
        writer.write_parquet(FILE, pa.Table.from_pylist(rows, schema=SCHEMA))
        writer.write_bytes(RECORD, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return report


def read_exclusions(
    store: Storage, name: str, compare: Compare
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The committed table `name` and its record. A name never imported is refused, never read as empty; the digest is
    recomputed from the rows and must equal the recorded one."""
    state = store.read_state(STAGE, shard_of(name))
    if state is None:
        raise ExclusionError(
            f"fit.vlm_label_exclusions.file {name!r} has no imported table: run "
            "`python -m curation.ground_truth vlm-exclusions-import`"
        )
    rows = read_rows(store, state, FILE)
    record = json.loads(store.read_listed(state, listed_key(state, RECORD)))
    check_rows(rows, compare, f"exclusion table {name!r}")
    digest = canonical_digest(rows)
    if digest != record["digest"]:
        raise ExclusionError(
            f"exclusion table {name!r}: its rows do not match the recorded digest {record['digest']}"
        )
    return rows, {**record, "digest": digest}
