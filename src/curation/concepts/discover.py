"""Concept discovery for folder-mode sources (R-011, R-013, decisions 79, 81, 83, 84): one concept per folder that
directly holds images, with its ordered keywords and its description from the concept text file, else the mapping CSV,
else the folder name. This module is the one reader of those rules for the stages after S0 (the ground-truth builder
keeps its own scanner of local gold folders); it owns no list of words or per-language rule: pieces are split on the
configured separator and compared after the configured Unicode normalisation and case folding.

Input is a read-only view of the source root (`Storage.input_view`) and the folder counts that S0 listed; concept files
are not in the `files` table (`input.listing.exclude_concept_files`), so they are read here, once per run."""

from __future__ import annotations

import csv
import hashlib
import io
import unicodedata
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

from curation.ground_truth.config import FolderModeSettings
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.keywords import BOM, Compare, read_concept_text, split_keywords
from curation.profile.sentinels import Sentinel

from .errors import ConceptsConfigError, ConceptsInputError

ROOT_CONCEPT = "root_folder_concept"  # protocol-bound: contracts/README.md Identity: root files belong to the root folder
KEYWORD_SOURCES = ("text_file", "csv", "folder_name")


@dataclass(frozen=True, slots=True)
class SourceInput:
    id: str
    root: str
    mode: str
    concept_csv: (
        str | None
    )  # None: no CSV; "auto": the folder-mode auto name; else a path relative to the root


@dataclass(frozen=True, slots=True)
class CsvMatch:
    by: tuple[str, ...]  # relative_folder_path and/or leaf_name, in order
    normalization: str
    trim: bool


@dataclass(frozen=True, slots=True)
class FolderRules:
    folder_mode: FolderModeSettings
    csv_match: CsvMatch
    root_level_images: str
    tag_separator: str
    sources: tuple[SourceInput, ...]

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> FolderRules:
        inp = values.get("input")
        export = values.get("export")
        if not isinstance(inp, Mapping) or not isinstance(export, Mapping):
            raise ConceptsConfigError("input and export must be mappings")
        block = inp.get("folder_mode")
        if not isinstance(block, Mapping):
            raise ConceptsConfigError("input.folder_mode must be a mapping")
        try:
            folder_mode = FolderModeSettings.from_values(block)
        except GroundTruthConfigError as exc:
            raise ConceptsConfigError(str(exc)) from exc
        match = block.get("csv_match")
        if not isinstance(match, Mapping):
            raise ConceptsConfigError("input.folder_mode.csv_match must be a mapping")
        by = match.get("by")
        if (
            not isinstance(by, list | tuple)
            or not by
            or len(set(by)) != len(by)
            or any(b not in ("relative_folder_path", "leaf_name") for b in by)
        ):
            raise ConceptsConfigError(
                "input.folder_mode.csv_match.by must be a non-empty list of distinct values of "
                "['relative_folder_path', 'leaf_name']"
            )
        norm = match.get("unicode_normalization")
        if norm not in ("NFC", "NFD", "NFKC", "NFKD"):
            raise ConceptsConfigError(
                "input.folder_mode.csv_match.unicode_normalization must be NFC, NFD, NFKC or NFKD"
            )
        trim = match.get("trim")
        if not isinstance(trim, bool):
            raise ConceptsConfigError("input.folder_mode.csv_match.trim must be true or false")
        root_level = block.get("root_level_images")
        if root_level != ROOT_CONCEPT:
            raise ConceptsConfigError(
                f"input.folder_mode.root_level_images must be {ROOT_CONCEPT!r} (contracts/README.md Identity), got {root_level!r}"
            )
        tag_sep = export.get("tag_separator")
        if not isinstance(tag_sep, str) or not tag_sep:
            raise ConceptsConfigError("export.tag_separator must be a non-empty string")
        raw_sources = inp.get("sources")
        if not isinstance(raw_sources, list | tuple) or not raw_sources:
            raise ConceptsConfigError("input.sources must be a non-empty list")
        sources: list[SourceInput] = []
        for n, item in enumerate(raw_sources):
            where = f"input.sources[{n}]"
            if not isinstance(item, Mapping):
                raise ConceptsConfigError(f"{where} must be a mapping")
            sid, root, mode, csv_ref = (
                item.get("id"),
                item.get("root"),
                item.get("mode"),
                item.get("concept_csv"),
            )
            if not isinstance(sid, str) or not sid:
                raise ConceptsConfigError(f"{where}.id must be a non-empty string")
            if mode not in ("folder", "free_style"):
                raise ConceptsConfigError(f"{where}.mode must be folder or free_style, got {mode!r}")
            if mode == "folder" and (isinstance(root, Sentinel) or not isinstance(root, str) or not root):
                raise ConceptsConfigError(f"{where}.root must be a location, got {root!r}")
            if csv_ref is not None and (
                isinstance(csv_ref, Sentinel) or not isinstance(csv_ref, str) or not csv_ref
            ):
                raise ConceptsConfigError(
                    f"{where}.concept_csv must be 'auto', null or a path, got {csv_ref!r}"
                )
            sources.append(SourceInput(sid, root if isinstance(root, str) else "", mode, csv_ref))
        if len({s.id for s in sources}) != len(sources):
            raise ConceptsConfigError("input.sources ids must be unique")
        return cls(
            folder_mode,
            CsvMatch(tuple(by), norm, trim),
            root_level,
            tag_sep,
            tuple(sources),
        )

    def hash_view(self) -> dict[str, Any]:
        fm = self.folder_mode
        return {
            "text_enabled": fm.text_enabled,
            "text_names": list(fm.text_names),
            "text_encoding": fm.text_encoding,
            "csv": [
                fm.csv_name,
                fm.csv_encoding,
                fm.csv_header,
                fm.csv_folder_column,
                fm.csv_name_column,
                fm.csv_description_column,
                fm.csv_name_column_enabled,
            ],
            "separator": fm.separator,
            "compare": [fm.compare.normalization, fm.compare.case_fold],
            "precedence": list(fm.precedence),
            "csv_match": [list(self.csv_match.by), self.csv_match.normalization, self.csv_match.trim],
            "root_level_images": self.root_level_images,
            "tag_separator": self.tag_separator,
        }


class InputView(Protocol):
    """The two calls of `ReadOnlyView` that discovery needs (a test may pass a labelled double)."""

    def read(self, key: str) -> bytes: ...

    def stat(self, key: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class Concept:
    source_id: str
    folder: str  # relative folder path ("" for the source root)
    folder_name: str  # the leaf name; for the root, the root folder's name
    keywords: tuple[str, ...]
    keywords_source: str  # text_file, csv or folder_name
    keyword_problems: tuple[str, ...]
    description: str
    n_files: int  # files directly in the folder that are images or unreadable images (not non_image files)


@dataclass(frozen=True, slots=True)
class Discovery:
    concepts: tuple[Concept, ...]  # sorted by folder path (UTF-8 bytes): position = the concept ordinal
    notes: tuple[str, ...]  # source level problems (an unreadable CSV, a missing root name)
    files_digest: str  # hash of the bytes of every concept file that was read: part of the stage input digest

    def report(self, compare: Compare) -> dict[str, Any]:
        """The concept report (JSON): same-named folders, folded keyword groups with their spellings, dropped pieces and
        fallbacks per concept (decision 84)."""
        by_leaf: dict[str, list[str]] = defaultdict(list)
        spellings: dict[str, dict[str, int]] = defaultdict(dict)
        homes: dict[str, set[str]] = defaultdict(set)
        problems: list[dict[str, Any]] = []
        for c in self.concepts:
            by_leaf[compare.fold(c.folder_name)].append(c.folder)
            for k in c.keywords:
                key = compare.fold(k)
                spellings[key][k] = spellings[key].get(k, 0) + 1
                homes[key].add(c.folder)
            if c.keyword_problems:
                problems.append(
                    {
                        "folder": c.folder,
                        "keywords_source": c.keywords_source,
                        "problems": list(c.keyword_problems),
                    }
                )
        return {
            "notes": list(self.notes),
            "same_named_folders": sorted(sorted(v) for v in by_leaf.values() if len(v) > 1),
            "keyword_groups": [
                {"folded": k, "spellings": sorted(spellings[k]), "folders": len(homes[k])}
                for k in sorted(spellings)
            ],
            "problems": problems,
            "n_concepts": len(self.concepts),
        }


def root_folder_name(root: str, source_id: str) -> tuple[str, str | None]:
    """The name of the source root folder (last path segment of a path or `s3://bucket/prefix` location), else the
    source id with a note: a root folder without a name cannot name a concept."""
    parts = [p for p in root.replace("\\", "/").rstrip("/").split("/") if p]
    if root.startswith(("s3://",)) and len(parts) >= 2:
        name = parts[-1]
    elif parts and not (len(parts) == 1 and parts[0].endswith(":")):
        name = parts[-1]
    else:
        name = ""
    if not name or name.endswith(":"):
        return source_id, f"root {root!r} has no folder name; the source id names the root concept"
    return name, None


def _norm(rules: CsvMatch, text: str) -> str:
    out = text.strip() if rules.trim else text
    return unicodedata.normalize(cast(Any, rules.normalization), out)


@dataclass(frozen=True, slots=True)
class CsvRow:
    folder: str
    name: str
    description: str


def parse_csv(raw: bytes, fm: FolderModeSettings) -> list[CsvRow]:
    """The rows of the mapping CSV: columns are 1-based as in `input.folder_mode.concept_csv`; a missing cell is empty.
    The standard `csv` module parses the format (quotes, embedded separators); no content rule is involved."""
    text = raw.decode(fm.csv_encoding)
    if text.startswith(BOM):
        text = text[1:]
    reader = csv.reader(io.StringIO(text, newline=""))
    rows: list[CsvRow] = []
    for n, cells in enumerate(reader):
        if n == 0 and fm.csv_header:
            continue
        if not any(c.strip() for c in cells):
            continue

        def cell(index: int, cells: list[str] = cells) -> str:
            return cells[index - 1] if index <= len(cells) else ""

        rows.append(
            CsvRow(cell(fm.csv_folder_column), cell(fm.csv_name_column), cell(fm.csv_description_column))
        )
    return rows


def _csv_key(source: SourceInput, fm: FolderModeSettings) -> str | None:
    if source.concept_csv is None:
        return None
    return fm.csv_name if source.concept_csv == "auto" else source.concept_csv


def discover(
    view: InputView,
    source: SourceInput,
    rules: FolderRules,
    folder_counts: Mapping[str, int],
) -> Discovery:
    """The concepts of one source from the folders S0 listed (`folder_counts`: relative folder -> image files) and the
    concept files in the source. Raises `ConceptsInputError` for a configured CSV that is missing or cannot be decoded."""
    fm = rules.folder_mode
    notes: list[str] = []
    root_name, note = root_folder_name(source.root, source.id)
    if note:
        notes.append(note)
    digest = hashlib.sha256()

    def leaf_of(folder: str) -> str:
        return root_name if folder == "" else folder.rpartition("/")[2]

    folders = sorted(folder_counts, key=lambda f: f.encode("utf-8", errors="surrogatepass"))
    leaf_counts: dict[str, int] = defaultdict(int)
    for f in folders:
        leaf_counts[_norm(rules.csv_match, leaf_of(f))] += 1
    csv_rows: list[CsvRow] = []
    csv_key = _csv_key(source, fm)
    if csv_key is not None:
        info = view.stat(csv_key)
        if info is None:
            if source.concept_csv != "auto":
                raise ConceptsInputError(
                    f"input.sources[{source.id}].concept_csv {csv_key!r} does not exist in the source"
                )
        else:
            raw = view.read(csv_key)
            digest.update(b"csv\0" + hashlib.sha256(raw).digest())
            try:
                csv_rows = parse_csv(raw, fm)
            except (UnicodeDecodeError, csv.Error) as exc:
                raise ConceptsInputError(
                    f"the concept CSV {csv_key!r} cannot be read: {exc.__class__.__name__}: {exc}"
                ) from exc
    # Both maps hold the CSV cell as written (normalised): the path method compares the cell with the folder's path, the
    # leaf method compares the same cell with the folder's leaf name (a row naming just `rex`). Whether a path-valued cell
    # should also match by its own leaf is not decided by the documents (S3 doc, `csv_match`); QA question T-009 round 1.
    by_path: dict[str, list[CsvRow]] = defaultdict(list)
    by_leaf: dict[str, list[CsvRow]] = defaultdict(list)
    for csv_row in csv_rows:
        key = _norm(rules.csv_match, csv_row.folder)
        by_path[key].append(csv_row)
        by_leaf[key].append(csv_row)
    concepts: list[Concept] = []
    for folder in folders:
        problems: list[str] = []
        row = _match_row(rules.csv_match, folder, leaf_of(folder), leaf_counts, by_path, by_leaf, problems)
        keywords: tuple[str, ...] = ()
        chosen = "folder_name"
        description = ""
        for choice in fm.precedence:
            if choice == "text_file" and fm.text_enabled:
                parsed = _read_text_file(view, folder, fm, digest, problems)
                if parsed is not None and parsed[0]:
                    keywords, chosen, description = parsed[0], "text_file", parsed[1]
                    break
            elif choice == "csv" and row is not None and fm.csv_name_column_enabled:
                split = split_keywords(row.name, fm.separator, fm.compare)
                problems += [f"csv:{p}" for p in split.problems]
                if split.keywords:
                    keywords, chosen, description = split.keywords, "csv", row.description.strip()
                    break
                problems.append("csv:no_keyword")
            elif choice == "folder_name":
                keywords, chosen = (leaf_of(folder),), "folder_name"
                break
        if not keywords:
            problems.append("no_source_gave_a_keyword")
            keywords, chosen = (leaf_of(folder),), "folder_name"
        if (
            chosen == "folder_name"
            and row is not None
            and not fm.csv_name_column_enabled
            and row.description.strip()
        ):
            description = (
                row.description.strip()
            )  # the CSV supplies the description only (name column disabled)
        concepts.append(
            Concept(
                source.id,
                folder,
                leaf_of(folder),
                keywords,
                chosen,
                tuple(problems),
                description,
                folder_counts[folder],
            )
        )
    return Discovery(tuple(concepts), tuple(notes), "sha256:" + digest.hexdigest())


def _match_row(
    rules: CsvMatch,
    folder: str,
    leaf: str,
    leaf_counts: Mapping[str, int],
    by_path: Mapping[str, list[CsvRow]],
    by_leaf: Mapping[str, list[CsvRow]],
    problems: list[str],
) -> CsvRow | None:
    for method in rules.by:
        if method == "relative_folder_path" and folder:
            hits = by_path.get(_norm(rules, folder), [])
        elif method == "leaf_name":
            key = _norm(rules, leaf)
            if leaf_counts.get(key, 0) != 1:
                if by_leaf.get(key):
                    problems.append("csv:leaf_name_not_unique")
                continue
            hits = by_leaf.get(key, [])
        else:
            continue
        if hits:
            if len(hits) > 1:
                problems.append(f"csv:rows_for_one_folder:{len(hits)}")
            return hits[0]
    return None


def _read_text_file(
    view: InputView, folder: str, fm: FolderModeSettings, digest: Any, problems: list[str]
) -> tuple[tuple[str, ...], str] | None:
    for name in fm.text_names:
        key = f"{folder}/{name}" if folder else name
        if view.stat(key) is None:
            continue
        raw = view.read(key)
        digest.update(
            b"txt\0" + key.encode("utf-8", errors="surrogatepass") + b"\0" + hashlib.sha256(raw).digest()
        )
        try:
            text = read_concept_text(raw, fm.text_encoding)
        except UnicodeDecodeError:
            problems.append(f"text_file:unreadable:{name}")
            return None
        parsed = split_keywords(text.first_line, fm.separator, fm.compare)
        problems.extend(f"text_file:{p}" for p in parsed.problems)
        if not parsed.keywords:
            problems.append("text_file:no_keyword")
        return parsed.keywords, text.description
    return None


def refuse_tag_separator(concepts: Sequence[Concept], tag_separator: str) -> None:
    """Decision 84: a keyword that contains `export.tag_separator` would corrupt the manifest's `tags`; the run is
    refused before any model work, naming every concept and keyword."""
    bad = [
        f"{c.source_id}:{c.folder or '<root>'}: {k!r}"
        for c in concepts
        for k in c.keywords
        if tag_separator in k
    ]
    if bad:
        raise ConceptsInputError(
            f"{len(bad)} keyword(s) contain export.tag_separator {tag_separator!r}; change the concept files or "
            "the separator: " + "; ".join(bad)
        )
