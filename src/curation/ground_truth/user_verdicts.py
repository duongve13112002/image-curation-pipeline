"""User sight verdicts as gold label overrides (T-LABELFIX, decisions 270-272 and 277, R-007).

The user looked at an image and said whether a concept (or keyword) is visible in it. The answer key is never rewritten: the
verdicts live in a Parquet table kept apart from it (R-030), and the calibration fits read them as the highest-precedence label
(user verdict over gold over construction; an agent or silver label never replaces one). A verdict is keyed by the decoded
`content_id` of the judged image and the asked keyword text; the text is compared after the profile's keyword normalisation
(`input.folder_mode.keyword_compare`) at join time, so the stored text stays verbatim and a changed normalisation needs no re-import.

Table `user_verdicts.v1`, one row per (image, asked keyword list):
- `content_id`: the image the user looked at (the S0 decoded content). A copy with other pixels has another content id and
  does not inherit the verdict (the fit counts it);
- `gold_source_relative_path`: the gold file behind it (`labels_gt.source_occurrence_id`), provenance only;
- `source_id`, `relative_path`: where the user's file named the image (scenario id and crawl-relative path), provenance only;
- `keywords`: the asked text split by structure with the profile's `input.folder_mode.keyword_separator` (pieces verbatim
  after trimming): one entry for a keyword question and for a single-keyword concept, several for a multi-keyword concept
  (the VLM prompt shows a concept as its keywords joined by ` | `, so the default separator reads it back). An empty or
  repeated piece is refused as ambiguous; the user's own words stay verbatim in `user_words`;
- `verdict`: `present`, `absent` or `unsure` (`unsure` leaves a row out);
- `origin`: `asked` (the question the VLM was asked) or `named_concept` (decision 277: the user named the true concept of
  the image; the fit gives a present row only when exactly one concept of the scenario has that text);
- `asked_kind`, `user_words`: what the user's file held, copied verbatim and never parsed for meaning;
- `source_sha256`, `source_row`: the digest of the user's file and the row number in it.

The import reads the Markdown tables of the user's verdict file by structure (header names, `|` cells with `\\|` as a literal
bar, the first token of the verdict cell against the fixed vocabulary); a row it cannot read or resolve is refused, naming it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from curation.storage import Storage, shard_id_for

from .build import listed_key, read_rows
from .errors import GroundTruthError
from .keywords import Compare, split_keywords

STAGE = "user_verdicts"  # protocol-bound: the stage name in storage keys and state files
FILE = "user_verdicts.parquet"  # protocol-bound: file names inside the shard
RECORD = "user_verdicts_run.json"
FORMAT_VERSION = (
    "user_verdicts.v1"  # protocol-bound: a changed layout is a new version and recomputes the shard
)
PRESENT, ABSENT, UNSURE = "present", "absent", "unsure"  # protocol-bound: the verdict vocabulary
VERDICTS = (PRESENT, ABSENT, UNSURE)
ORIGIN_ASKED, ORIGIN_NAMED = "asked", "named_concept"  # protocol-bound: `user_verdicts.origin`
ORIGINS = (ORIGIN_ASKED, ORIGIN_NAMED)
# artifact-bound: the header names of the verdict file the PM writes (runs/<run>/user-label-verdicts.md)
ASKED_HEADER = ("#", "Kind", "Path", "Asked", "User answer (verbatim)", "Verdict")
NAMED_HEADER = ("#", "Named concept (verbatim)")

_S = pa.string()
SCHEMA = pa.schema(
    [
        pa.field("version", _S, nullable=False),
        pa.field("content_id", _S, nullable=False),
        pa.field("gold_source_relative_path", _S, nullable=False),
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("keywords", pa.list_(_S), nullable=False),
        pa.field("verdict", _S, nullable=False),
        pa.field("origin", _S, nullable=False),
        pa.field("asked_kind", _S),
        pa.field("user_words", _S, nullable=False),
        pa.field("source_sha256", _S, nullable=False),
        pa.field("source_row", pa.int32(), nullable=False),
    ]
)
_CELL_BREAK = re.compile(
    r"(?<!\\)\|"
)  # protocol-bound: a Markdown cell break; `\|` is a literal bar (a keyword list)
_SEPARATOR_CELL = re.compile(r"^:?-{1,}:?$")  # protocol-bound: a Markdown table separator cell


class UserVerdictError(GroundTruthError):
    """A verdict file or table that cannot be read or does not match the build."""


def fold_key(keywords: Iterable[str], compare: Compare) -> frozenset[str]:
    """What identifies the asked text: the set of its keywords after the profile's normalisation (order and repeats do not
    matter; accents still distinguish, `keywords.py`)."""
    return frozenset(compare.fold(k.strip()) for k in keywords)


def compare_of(values: Mapping[str, Any]) -> Compare:
    """The profile's `input.folder_mode.keyword_compare`, validated like the S3 loader does."""
    from .config import NORMALIZATIONS

    block = values.get("input", {}).get("folder_mode", {}).get("keyword_compare") if values else None
    if not isinstance(block, Mapping):
        raise UserVerdictError(
            "input.folder_mode.keyword_compare is missing: user verdicts are compared through it"
        )
    norm, fold = block.get("unicode_normalization"), block.get("case_fold")
    if norm not in NORMALIZATIONS or not isinstance(fold, bool):
        raise UserVerdictError(
            "input.folder_mode.keyword_compare must hold unicode_normalization "
            f"{list(NORMALIZATIONS)} and a boolean case_fold, got {dict(block)!r}"
        )
    return Compare(norm, fold)


def separator_of(values: Mapping[str, Any]) -> str:
    """The profile's `input.folder_mode.keyword_separator`: the one that splits a concept's keywords, so it splits the asked
    text of a verdict too. A missing or empty one is refused, never defaulted."""
    block = values.get("input", {}).get("folder_mode") if values else None
    sep = block.get("keyword_separator") if isinstance(block, Mapping) else None
    if not isinstance(sep, str) or not sep:
        raise UserVerdictError(
            "input.folder_mode.keyword_separator is missing or empty: the asked text of a verdict is split with it"
        )
    return sep


def split_asked(text: str, separator: str, compare: Compare, line: str) -> list[str]:
    """The keyword list of an asked or named text, by structure only (no word list). An empty piece or a piece that repeats
    another after the profile's normalisation is ambiguous and refuses the import, naming the row."""
    parsed = split_keywords(text, separator, compare)
    if parsed.problems or not parsed.keywords:
        raise UserVerdictError(
            f"verdict file line {line}: the text {text!r} does not split into distinct keywords with the separator "
            f"{separator!r} ({', '.join(parsed.problems) or 'no keyword'})"
        )
    return list(parsed.keywords)


def canonical_digest(rows: Iterable[Mapping[str, Any]]) -> str:
    """The digest of the verdict rows themselves (Parquet bytes are not promised to be identical, the rows are)."""
    ordered = sorted(
        (
            [
                r["content_id"],
                r["origin"],
                list(r["keywords"]),
                r["verdict"],
                r["gold_source_relative_path"],
                r["source_id"],
                r["relative_path"],
                r["asked_kind"],
                r["user_words"],
                r["source_sha256"],
                r["source_row"],
            ]
            for r in rows
        ),
        key=lambda x: json.dumps(x, ensure_ascii=False),
    )
    payload = json.dumps([FORMAT_VERSION, ordered], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def check_rows(rows: Sequence[Mapping[str, Any]], compare: Compare, where: str) -> None:
    """Refuse a malformed table: wrong version, empty identity, unknown vocabulary, a duplicate (image, keywords) pair."""
    seen: dict[tuple[str, frozenset[str]], int] = {}
    for i, r in enumerate(rows):
        if set(r) != set(SCHEMA.names):
            raise UserVerdictError(
                f"{where}: row {i} has the columns {sorted(r)}, expected {sorted(SCHEMA.names)}"
            )
        if r["version"] != FORMAT_VERSION:
            raise UserVerdictError(
                f"{where}: row {i} has version {r['version']!r}, expected {FORMAT_VERSION!r}"
            )
        if r["verdict"] not in VERDICTS or r["origin"] not in ORIGINS:
            raise UserVerdictError(f"{where}: row {i} has verdict {r['verdict']!r} / origin {r['origin']!r}")
        if not r["content_id"] or not r["keywords"] or any(not k.strip() for k in r["keywords"]):
            raise UserVerdictError(f"{where}: row {i} has an empty content id or keyword")
        if r["origin"] == ORIGIN_NAMED and r["verdict"] != PRESENT:
            raise UserVerdictError(
                f"{where}: row {i} names a concept with verdict {r['verdict']!r}; only present exists"
            )
        key = (r["content_id"], fold_key(r["keywords"], compare))
        if key in seen:
            raise UserVerdictError(
                f"{where}: rows {seen[key]} and {i} give a verdict for the same image and keyword text "
                f"({r['keywords']!r}); one image and text has one verdict"
            )
        seen[key] = i


# ---- the user's Markdown file --------------------------------------------------------------------------------------
def _cells(line: str) -> list[str]:
    inner = line.strip()
    # the closing bar is a cell break only when it is not the escape `\|` of the last cell's own text
    closed = inner.endswith("|") and not inner.endswith("\\|") and len(inner) > 1
    inner = inner[1:-1] if closed else inner[1:]
    return [c.strip().replace("\\|", "|") for c in _CELL_BREAK.split(inner)]


def parse_tables(text: str) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """The asked-question rows and the named-concept rows of the verdict file, by header names. Tables with other headers are
    ignored; a data row whose cell count differs from its header is refused (an unescaped `|` inside a cell would shift the
    columns; a keyword list is written with the Markdown escape `\\|`)."""
    asked: list[dict[str, str]] = []
    named: list[dict[str, str]] = []
    header: list[str] | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip().startswith("|"):
            header = None
            continue
        cells = _cells(line)
        if header is None:
            header = cells
            continue
        if all(_SEPARATOR_CELL.match(c) for c in cells):
            continue
        target = asked if tuple(header) == ASKED_HEADER else named if tuple(header) == NAMED_HEADER else None
        if target is None:
            continue
        if len(cells) != len(header):
            raise UserVerdictError(
                f"verdict file line {number}: {len(cells)} cells, the header has {len(header)}"
            )
        row = dict(zip(header, cells, strict=True))
        row["_line"] = str(number)
        target.append(row)
    return asked, named


def _number(cell: str, line: str) -> int:
    if not cell.isdigit():
        raise UserVerdictError(f"verdict file line {line}: the row number {cell!r} is not an integer")
    return int(cell)


def _verdict_of(cell: str, line: str) -> str:
    token = cell.split()[0] if cell.split() else ""
    if token not in VERDICTS:
        raise UserVerdictError(
            f"verdict file line {line}: the verdict starts with {token!r}, expected one of {list(VERDICTS)}"
        )
    return token


def build_rows(
    text: str,
    files: Mapping[str, Sequence[Mapping[str, Any]]],
    labels: Mapping[str, Sequence[Mapping[str, Any]]],
    compare: Compare,
    separator: str,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Verdict rows of the user's file, each path resolved to the decoded content of the committed S0 `files` and to the gold
    file of `labels_gt` of its scenario. `files`/`labels` are plain rows by scenario id; `separator` splits the asked and
    named texts into keyword lists. Every row that cannot be read or resolved refuses the import (nothing is dropped
    silently)."""
    asked, named = parse_tables(text)
    if not asked:
        raise UserVerdictError(f"the verdict file holds no table with the header {' | '.join(ASKED_HEADER)}")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows: list[dict[str, Any]] = []
    image_of: dict[
        int, tuple[str, str, str, str]
    ] = {}  # row number -> content, gold path, scenario, relative path
    counts = {"asked": 0, "named_concept": 0}
    for raw in asked:
        line, n = raw["_line"], _number(raw["#"], raw["_line"])
        if n in image_of:
            raise UserVerdictError(f"verdict file line {line}: the row number {n} appears twice")
        path = raw["Path"]
        if len(path) >= 2 and path[0] == path[-1] == "`":
            path = path[1:-1]
        parts = path.split("/")
        if len(parts) < 3 or not all(parts):
            raise UserVerdictError(
                f"verdict file line {line}: path {path!r} is not <scenario>/<crawl>/<relative path>"
            )
        sid, rel = parts[0], "/".join(parts[2:])
        if sid not in files or sid not in labels:
            raise UserVerdictError(
                f"verdict file line {line}: scenario {sid!r} is not among the scenarios given"
            )
        found = [f for f in files[sid] if f["relative_path"] == rel and f["source_id"] == sid]
        if len(found) != 1 or found[0]["status"] != "ok" or found[0].get("content_id") is None:
            raise UserVerdictError(
                f"verdict file line {line}: {sid}/{rel} is not one decoded image of the S0 files"
            )
        gold = [
            g
            for g in labels[sid]
            if g["occurrence_id"]["source_id"] == sid and g["occurrence_id"]["relative_path"] == rel
        ]
        if len(gold) != 1:
            raise UserVerdictError(
                f"verdict file line {line}: {sid}/{rel} has {len(gold)} answer-key rows, expected 1"
            )
        content = str(found[0]["content_id"])
        gold_path = str(gold[0]["source_occurrence_id"]["relative_path"])
        image_of[n] = (content, gold_path, sid, rel)
        rows.append(
            _row(
                content, gold_path, sid, rel, split_asked(raw["Asked"], separator, compare, line),
                _verdict_of(raw["Verdict"], line), ORIGIN_ASKED, raw["Kind"], raw["User answer (verbatim)"], digest, n,
            )
        )  # fmt: skip
        counts["asked"] += 1
    for raw in named:
        line, n = raw["_line"], _number(raw["#"], raw["_line"])
        if n not in image_of:
            raise UserVerdictError(
                f"verdict file line {line}: a named concept for row {n}, which the first table lacks"
            )
        content, gold_path, sid, rel = image_of[n]
        text_named = raw["Named concept (verbatim)"]
        rows.append(
            _row(
                content, gold_path, sid, rel, split_asked(text_named, separator, compare, line),
                PRESENT, ORIGIN_NAMED, None, text_named, digest, n,
            )
        )  # fmt: skip
        counts["named_concept"] += 1
    check_rows(rows, compare, "verdict file")
    return rows, counts


def _row(
    content: str,
    gold_path: str,
    sid: str,
    rel: str,
    keywords: list[str],
    verdict: str,
    origin: str,
    kind: str | None,
    words: str,
    digest: str,
    number: int,
) -> dict[str, Any]:
    return {
        "version": FORMAT_VERSION,
        "content_id": content,
        "gold_source_relative_path": gold_path,
        "source_id": sid,
        "relative_path": rel,
        "keywords": keywords,
        "verdict": verdict,
        "origin": origin,
        "asked_kind": kind,
        "user_words": words,
        "source_sha256": digest,
        "source_row": number,
    }


# ---- the store -------------------------------------------------------------------------------------------------------
def shard_of(name: str) -> str:
    return shard_id_for("final", name)


@dataclass(slots=True)
class ImportReport:
    name: str
    rows: int
    by_verdict: dict[str, int]
    by_origin: dict[str, int]
    digest: str
    resumed: bool


def import_user_verdicts(
    store: Storage,
    name: str,
    text: str,
    files: Mapping[str, Sequence[Mapping[str, Any]]],
    labels: Mapping[str, Sequence[Mapping[str, Any]]],
    compare: Compare,
    separator: str,
) -> ImportReport:
    """Commit the verdict table `name` (the profile's `fit.user_verdicts.file`) from the user's file. Idempotent: the same rows
    commit nothing new (R-031); other rows under the same name replace the table (the digest names which one a fit read)."""
    rows, _ = build_rows(text, files, labels, compare, separator)
    digest = canonical_digest(rows)
    stage_hash = "sha256:" + hashlib.sha256(FORMAT_VERSION.encode()).hexdigest()
    shard = shard_of(name)
    verdict = store.resume_check(STAGE, shard, stage_hash, digest)
    by_verdict = {v: sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}
    by_origin = {o: sum(1 for r in rows if r["origin"] == o) for o in ORIGINS}
    report = ImportReport(name, len(rows), by_verdict, by_origin, digest, resumed=False)
    if verdict.done and verdict.state is not None:
        report.resumed = True
        return report
    record = {
        "name": name,
        "version": FORMAT_VERSION,
        "rows": len(rows),
        "digest": digest,
        "by_verdict": by_verdict,
    }
    with store.shard_writer(STAGE, shard, stage_hash, digest) as writer:
        writer.write_parquet(FILE, pa.Table.from_pylist(rows, schema=SCHEMA))
        writer.write_bytes(RECORD, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return report


def read_user_verdicts(
    store: Storage, name: str, compare: Compare
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The committed table `name` and its record. A name that was never imported is refused, never read as empty; the digest
    is recomputed from the rows and must equal the recorded one."""
    state = store.read_state(STAGE, shard_of(name))
    if state is None:
        raise UserVerdictError(
            f"fit.user_verdicts.file {name!r} has no imported table: run `python -m curation.ground_truth user-verdicts-import`"
        )
    rows = read_rows(store, state, FILE)
    record = json.loads(store.read_listed(state, listed_key(state, RECORD)))
    check_rows(rows, compare, f"user verdict table {name!r}")
    digest = canonical_digest(rows)
    if digest != record["digest"]:
        raise UserVerdictError(
            f"user verdict table {name!r}: its rows do not match the recorded digest {record['digest']}"
        )
    return rows, {**record, "digest": digest}
