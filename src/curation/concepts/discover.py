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
from curation.naturalorder import natural_key
from curation.profile.sentinels import Sentinel

from .errors import ConceptsConfigError, ConceptsInputError

ROOT_CONCEPT = "root_folder_concept"  # protocol-bound: contracts/README.md Identity: root files belong to the root folder
OK = "ok"  # protocol-bound: `files.status` of a file that decoded as a still image (contracts/README.md)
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
    sources: tuple[SourceInput, ...]

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> FolderRules:
        inp = values.get("input")
        if not isinstance(inp, Mapping):
            raise ConceptsConfigError("input must be a mapping")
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
        ref = folder_mode.reference
        if ref.enabled and ref.order == "diverse":
            # the diverse selection needs the S2 embedding of every reference: it is built with T-REFINFO B3; until
            # then the value is refused, never silently read as `natural`
            raise ConceptsConfigError(
                "input.folder_mode.reference_folder.order 'diverse' is not built yet (T-REFINFO B3); set 'natural'"
            )
        root_level = block.get("root_level_images")
        if root_level != ROOT_CONCEPT:
            raise ConceptsConfigError(
                f"input.folder_mode.root_level_images must be {ROOT_CONCEPT!r} (contracts/README.md Identity), got {root_level!r}"
            )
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
class ReferenceFile:
    """One file of a reference folder, from the `files` table of the source's reference shards (decode)."""

    relative_path: str
    folder: str  # the reference folder itself (`<concept folder>/<reference name>`)
    status: str
    content_id: str | None


@dataclass(frozen=True, slots=True)
class ConceptReferences:
    """The reference images of one concept (decisions 273, 274): trusted examples, never curated, never in the manifest.
    `images` are in natural order (reference folder name, then file name; `curation.naturalorder`); the first `used`
    are the ones later stages use (`input.folder_mode.reference_folder.max_images`, null: all)."""

    folder: str  # the concept folder
    images: tuple[ReferenceFile, ...]
    used: int
    unusable: tuple[
        ReferenceFile, ...
    ]  # listed by S0 but not decodable stills (non_image, corrupt, animated, ...)


@dataclass(frozen=True, slots=True)
class Discovery:
    concepts: tuple[Concept, ...]  # sorted by folder path (UTF-8 bytes): position = the concept ordinal
    notes: tuple[str, ...]  # source level problems (an unreadable CSV, a missing root name)
    # hash of what the concept files said (folder, keywords, their source, description, problems), never of a file
    # name: renaming `info.txt` to `infor.txt` with the same content recomputes nothing (decision 274)
    files_digest: str
    references: tuple[ConceptReferences, ...] = ()  # concepts with a reference folder, in concept order
    reference_notes: tuple[str, ...] = ()  # reference folders without a concept (warned, ignored)

    def reference_report(self) -> dict[str, Any]:
        """The reference section of the run report (rewritten every run, never part of a committed shard, so a change
        of the references never recomputes S3's text, concept, statistics or score shards)."""
        return {
            "concepts_with_references": len(self.references),
            "references": [
                {
                    "folder": r.folder,
                    "n_images": len(r.images),
                    "n_used": r.used,
                    "n_unusable": len(r.unusable),
                    "unusable": [{"path": f.relative_path, "status": f.status} for f in r.unusable],
                    "images": [f.relative_path for f in r.images],
                }
                for r in self.references
            ],
            "notes": list(self.reference_notes),
        }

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


def content_digest(concepts: Sequence[Concept]) -> str:
    """What the concept files and the CSV said, per concept: folder, keywords source, keywords, description and the
    keyword problems, each length-prefixed. File names and bytes that change none of these change nothing."""
    h = hashlib.sha256(b"concepts.content.v1")
    for c in concepts:
        parts = [c.folder, c.keywords_source, str(len(c.keywords)), *c.keywords, c.description]
        parts += [str(len(c.keyword_problems)), *c.keyword_problems]
        for part in parts:
            raw = part.encode("utf-8", errors="surrogatepass")
            h.update(len(raw).to_bytes(8, "big") + raw)
    return "sha256:" + h.hexdigest()


def attach_references(
    rules: FolderRules, concepts: Sequence[Concept], rows: Sequence[ReferenceFile]
) -> tuple[tuple[ConceptReferences, ...], tuple[str, ...]]:
    """Group the reference shards' files by concept folder (the parent of their reference folder) in natural order.
    A reference folder whose parent holds no image directly is not a concept: warned and ignored, never dropped
    silently."""
    ref = rules.folder_mode.reference
    by_concept: dict[str, list[ReferenceFile]] = defaultdict(list)
    for row in rows:
        by_concept[row.folder.rpartition("/")[0]].append(row)
    known = {c.folder for c in concepts}
    out: list[ConceptReferences] = []
    notes: list[str] = []
    for folder in sorted(by_concept, key=lambda f: f.encode("utf-8", errors="surrogatepass")):
        files = sorted(
            by_concept[folder],
            key=lambda f: (
                natural_key(f.folder.rpartition("/")[2]),
                natural_key(f.relative_path.rpartition("/")[2]),
            ),
        )
        images = tuple(f for f in files if f.status == OK)
        unusable = tuple(f for f in files if f.status != OK)
        if folder not in known:
            notes.append(
                f"reference folder of {folder or '<root>'!r} ignored: that folder holds no image directly, so it is "
                f"not a concept ({len(files)} files)"
            )
            continue
        used = len(images) if ref.max_images is None else min(ref.max_images, len(images))
        out.append(ConceptReferences(folder, images, used, unusable))
    return tuple(out), tuple(notes)


def discover(
    view: InputView,
    source: SourceInput,
    rules: FolderRules,
    folder_counts: Mapping[str, int],
    references: Sequence[ReferenceFile] = (),
) -> Discovery:
    """The concepts of one source from the folders S0 listed (`folder_counts`: relative folder -> image files), the
    concept files in the source and the files of its reference shards (`references`, empty when the reference folder
    is disabled). Raises `ConceptsInputError` for a configured CSV that is missing or cannot be decoded."""
    fm = rules.folder_mode
    notes: list[str] = []
    root_name, note = root_folder_name(source.root, source.id)
    if note:
        notes.append(note)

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
                parsed = _read_text_file(view, folder, fm, problems)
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
    refs, ref_notes = attach_references(rules, concepts, references)
    return Discovery(tuple(concepts), tuple(notes), content_digest(concepts), refs, ref_notes)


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
    view: InputView, folder: str, fm: FolderModeSettings, problems: list[str]
) -> tuple[tuple[str, ...], str] | None:
    """The first present name of `concept_text_file.names` (precedence order); any other text file is ignored."""
    for name in fm.text_names:
        key = f"{folder}/{name}" if folder else name
        if view.stat(key) is None:
            continue
        raw = view.read(key)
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
