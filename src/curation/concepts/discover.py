"""Concept discovery for folder-mode sources (R-011, R-013, decisions 79, 81, 83, 84, 307): one concept per folder that
directly holds images, except the source root (its files are free-style, decision 307), with its ordered keywords and its description from the concept text file, else the mapping CSV,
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
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from curation.decode.listing import ORIGIN_DATASET, ORIGIN_INFO_TREE
from curation.decode.settings import DecodeConfigError, info_root_of
from curation.ground_truth.config import FolderModeSettings
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.keywords import (
    BOM,
    Compare,
    folder_keyword_parse,
    folder_keywords,
    read_concept_text,
    split_keywords,
)
from curation.naturalorder import natural_key
from curation.profile.sentinels import Sentinel
from curation.source_mode import ROOT_FOLDER, ROOT_LEVEL_IMAGES_RETIRED

from .errors import ConceptsConfigError, ConceptsInputError

OK = "ok"  # protocol-bound: `files.status` of a file that decoded as a still image (contracts/README.md)
GENERATED = "generated"  # T-CTXGEN: a concept text written by vlm.roles.context_writer (decision 326)
KEYWORD_SOURCES = ("text_file", "csv", "folder_name", GENERATED)


@dataclass(frozen=True, slots=True)
class SourceInput:
    id: str
    root: str
    mode: str
    concept_csv: (
        str | None
    )  # None: no CSV; "auto": the folder-mode auto name; else a path relative to the root
    info_root: str | None = (
        None  # `input.sources[].info_root` (T-REFINFO B2): the info tree, None when not set
    )


@dataclass(frozen=True, slots=True)
class CsvMatch:
    by: tuple[str, ...]  # relative_folder_path and/or leaf_name, in order
    normalization: str
    trim: bool


@dataclass(frozen=True, slots=True)
class FolderRules:
    folder_mode: FolderModeSettings
    csv_match: CsvMatch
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
        if "root_level_images" in block:
            raise ConceptsConfigError(
                f"input.folder_mode.root_level_images is removed ({ROOT_LEVEL_IMAGES_RETIRED})"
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
            try:
                info_root = info_root_of(item, where, mode, root)
            except DecodeConfigError as exc:
                raise ConceptsConfigError(str(exc)) from None
            sources.append(SourceInput(sid, root if isinstance(root, str) else "", mode, csv_ref, info_root))
        if len({s.id for s in sources}) != len(sources):
            raise ConceptsConfigError("input.sources ids must be unique")
        return cls(
            folder_mode,
            CsvMatch(tuple(by), norm, trim),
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
            "folder_name_format": fm.folder_name_format,
            "compare": [fm.compare.normalization, fm.compare.case_fold],
            "precedence": list(fm.precedence),
            "csv_match": [list(self.csv_match.by), self.csv_match.normalization, self.csv_match.trim],
        }


class InputView(Protocol):
    """The two calls of `ReadOnlyView` that discovery needs (a test may pass a labelled double)."""

    def read(self, key: str) -> bytes: ...

    def stat(self, key: str) -> Any: ...


@dataclass(frozen=True, slots=True)
class Concept:
    source_id: str
    folder: str  # relative folder path (never the source root: decision 307)
    folder_name: str  # the leaf name
    keywords: tuple[str, ...]
    keywords_source: str  # text_file, csv or folder_name
    keyword_problems: tuple[str, ...]
    description: str
    n_files: int  # files directly in the folder that are images or unreadable images (not non_image files)


@dataclass(frozen=True, slots=True)
class ReferenceFile:
    """One file of a reference folder, from the `files` table of the source's reference shards (decode)."""

    relative_path: str  # relative to the root of its origin (the source root or the info tree)
    folder: str  # the reference folder itself (`<concept folder>/<reference name>`)
    status: str
    content_id: str | None
    origin: str = ORIGIN_DATASET  # `dataset` or `info_tree` (T-REFINFO B2)


class InfoView(InputView, Protocol):
    """The info tree's read-only view: discovery also lists it to find its concept text files."""

    def list_pages(self, prefix: str) -> Any: ...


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
    origin: str = ORIGIN_DATASET  # the one origin whose whole reference folder is used (never a merge)


@dataclass(frozen=True, slots=True)
class Discovery:
    concepts: tuple[Concept, ...]  # sorted by folder path (UTF-8 bytes): position = the concept ordinal
    notes: tuple[str, ...]  # source level problems (an unreadable CSV, a missing root name)
    # hash of what the concept files said (folder, keywords, their source, description, problems), never of a file
    # name: renaming `info.txt` to `infor.txt` with the same content recomputes nothing (decision 274)
    files_digest: str
    references: tuple[ConceptReferences, ...] = ()  # concepts with a reference folder, in concept order
    reference_notes: tuple[str, ...] = ()  # reference folders without a concept (warned, ignored)
    # the info tree's collisions and info-only folders (warned, ignored; never part of `files_digest`)
    info_notes: tuple[str, ...] = ()

    def reference_report(self) -> dict[str, Any]:
        """The reference section of the run report (rewritten every run, never part of a committed shard, so a change
        of the references never recomputes S3's text, concept, statistics or score shards)."""
        return {
            "concepts_with_references": len(self.references),
            "references": [
                {
                    "folder": r.folder,
                    "origin": r.origin,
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


def concept_folders(folder_counts: Collection[str]) -> list[str]:
    """The concept folders of a folder-mode source in concept order (UTF-8 bytes of the path): every listed folder that
    directly holds images except the source root, whose files are free-style (decision 307)."""
    return sorted(
        (f for f in folder_counts if f != ROOT_FOLDER),
        key=lambda f: f.encode("utf-8", errors="surrogatepass"),
    )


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


def _utf8(text: str) -> bytes:
    return text.encode("utf-8", errors="surrogatepass")


def _examples(items: Sequence[str]) -> str:
    return ", ".join(repr(i or "<root>") for i in items[:EXAMPLES])


EXAMPLES = 3  # protocol-bound: example folders a note names (display only; the count is exact)


@dataclass(frozen=True, slots=True)
class InfoMatch:
    """How the info tree's folders map to the dataset's concept folders (T-REFINFO B2, decision 274)."""

    by_concept: Mapping[str, str]  # dataset concept folder -> its one info-tree folder
    ambiguous: tuple[
        str, ...
    ]  # normalised keys that name several folders (the info tree is ignored for them)
    info_only: tuple[str, ...]  # info-tree folders that match no concept folder


@dataclass(slots=True)
class InfoFindings:
    """What the info tree overrode or could not give, per source; `warning_lines` turns it into counted outcome lines
    (never keyword problems, so no digest part)."""

    text_collisions: list[str] = field(default_factory=list)  # concept folders whose two text files differ
    reference_collisions: list[str] = field(
        default_factory=list
    )  # concept folders whose reference folders differ
    unreadable: list[str] = field(
        default_factory=list
    )  # info-tree text files that cannot be decoded (their keys)
    no_keyword: list[str] = field(
        default_factory=list
    )  # info-tree text files that decode but give no keyword (their keys)

    def warning_lines(self, match: InfoMatch | None) -> tuple[str, ...]:
        ambiguous, info_only = ((), ()) if match is None else (match.ambiguous, match.info_only)
        groups = (
            (ambiguous, "info tree folder key(s) match several folders after csv_match normalisation; the info "
            "tree is ignored for them"),
            (info_only, "info tree folder(s) match no concept folder of the source and are ignored"),
            (self.text_collisions, "concept text file(s) differ between the info tree and the dataset; the info "
            "tree's wins"),
            (self.reference_collisions, "reference folder(s) differ between the info tree and the dataset; the info "
            "tree's wins as a whole (no merge)"),
            (self.unreadable, "info tree text file(s) cannot be decoded and are skipped; the dataset's text file, "
            "the CSV or the folder name is used instead"),
            (self.no_keyword, "info tree text file(s) give no keyword and are skipped; the dataset's text file, "
            "the CSV or the folder name is used instead"),
        )  # fmt: skip
        return tuple(f"warning: {len(i)} {what} (e.g. {_examples(i)})" for i, what in groups if i)


def info_text_folders(view: InfoView, fm: FolderModeSettings) -> set[str]:
    """The info-tree folders that hold a concept text file (any configured name), from one streamed listing."""
    out: set[str] = set()
    if not fm.text_enabled:
        return out
    for page in view.list_pages(""):
        for info in page.items:
            folder, _, name = info.key.rpartition("/")
            if name in fm.text_names:
                out.add(folder)
    return out


def match_info(rules: FolderRules, folders: Sequence[str], info_folders: set[str]) -> InfoMatch:
    """Match every info-tree folder to a dataset concept folder by path, both compared after
    `input.folder_mode.csv_match` normalisation and trim (no OS separator: keys use `/` on every backend). A key that
    names two info folders, or two dataset folders, is a collision: warned, and none of them uses the info tree (the
    dataset folder keeps its own files, R-001). An info folder that matches no concept folder is warned and ignored."""
    info_by_key: dict[str, list[str]] = defaultdict(list)
    for f in sorted(info_folders, key=_utf8):
        info_by_key[_norm(rules.csv_match, f)].append(f)
    data_by_key: dict[str, list[str]] = defaultdict(list)
    for f in folders:
        data_by_key[_norm(rules.csv_match, f)].append(f)
    by_concept: dict[str, str] = {}
    ambiguous: list[str] = []
    for key in sorted(info_by_key, key=_utf8):
        infos, datas = info_by_key[key], data_by_key.get(key, [])
        if not datas:
            continue
        if len(infos) > 1 or len(datas) > 1:
            ambiguous.append(key)
            continue
        by_concept[datas[0]] = infos[0]
    only = sorted((f for k, v in info_by_key.items() if k not in data_by_key for f in v), key=_utf8)
    return InfoMatch(by_concept, tuple(ambiguous), tuple(only))


def attach_references(
    rules: FolderRules,
    known: Collection[str],
    rows: Sequence[ReferenceFile],
    match: InfoMatch | None = None,
    findings: InfoFindings | None = None,
) -> tuple[tuple[ConceptReferences, ...], tuple[str, ...]]:
    """Group the reference shards' files by concept folder (the parent of their reference folder) in natural order.
    Per concept, the whole reference folder of the info tree wins over the dataset's (no merge; `match` maps the info
    folders; a differing pair is recorded in `findings.reference_collisions`). A dataset reference folder whose parent
    is not a concept (it holds no image directly, or it is the source root, decision 307) is warned and ignored, never
    dropped silently. Returns (references, notes)."""
    ref = rules.folder_mode.reference
    by_concept: dict[str, list[ReferenceFile]] = defaultdict(list)
    by_info: dict[str, list[ReferenceFile]] = defaultdict(list)
    for row in rows:
        (by_info if row.origin == ORIGIN_INFO_TREE else by_concept)[row.folder.rpartition("/")[0]].append(row)
    info_of = {} if match is None else match.by_concept
    out: list[ConceptReferences] = []
    notes: list[str] = []
    for folder in sorted(set(by_concept) | {c for c, i in info_of.items() if i in by_info}, key=_utf8):
        origin, chosen = ORIGIN_DATASET, by_concept.get(folder, [])
        info_rows = by_info.get(info_of.get(folder, ""), []) if folder in info_of else []
        if info_rows:
            if chosen and {f.content_id for f in chosen} != {f.content_id for f in info_rows}:
                if findings is not None:
                    findings.reference_collisions.append(folder)
            origin, chosen = ORIGIN_INFO_TREE, info_rows
        files = sorted(
            chosen,
            key=lambda f: (
                natural_key(f.folder.rpartition("/")[2]),
                natural_key(f.relative_path.rpartition("/")[2]),
            ),
        )
        images = tuple(f for f in files if f.status == OK)
        unusable = tuple(f for f in files if f.status != OK)
        if folder not in known:
            # the root may hold images and still is never a concept (decision 307): say why it is not
            why = (
                "the source root is never a concept (decision 307)"
                if folder == ROOT_FOLDER
                else "that folder holds no image directly, so it is not a concept"
            )
            notes.append(f"reference folder of {folder or '<root>'!r} ignored: {why} ({len(files)} files)")
            continue
        used = len(images) if ref.max_images is None else min(ref.max_images, len(images))
        out.append(ConceptReferences(folder, images, used, unusable, origin))
    return tuple(out), tuple(notes)


def _folder_keywords(name: str, settings: FolderModeSettings) -> tuple[str, ...]:
    return folder_keywords(name, settings.folder_name_format, settings.separator, settings.compare)


def discover(
    view: InputView,
    source: SourceInput,
    rules: FolderRules,
    folder_counts: Mapping[str, int],
    references: Sequence[ReferenceFile] = (),
    info_view: InfoView | None = None,
    generated: Mapping[str, Any] | None = None,
) -> Discovery:
    """The concepts of one source from the folders S0 listed (`folder_counts`: relative folder -> image files), the
    concept files in the source and the files of its reference shards (`references`, empty when the reference folder
    is disabled). With an info tree (`info_view`; decision 274) each concept takes the info tree's text file and
    reference folder first, then the dataset folder's, then the CSV and the folder name. Raises `ConceptsInputError`
    for a configured CSV that is missing or cannot be decoded."""
    fm = rules.folder_mode
    notes: list[str] = []

    def leaf_of(folder: str) -> str:
        return folder.rpartition("/")[2]

    folders = concept_folders(folder_counts)
    if ROOT_FOLDER in folder_counts:
        notes.append(
            f"{folder_counts[ROOT_FOLDER]} image file(s) directly in the source root are free-style (decision 307): the "
            "root is never a concept"
        )
    if fm.text_enabled:
        ignored = [name for name in fm.text_names if view.stat(name) is not None]
        if ignored:
            notes.append(
                f"concept text file(s) in the source root ignored ({', '.join(ignored)}): the root is never a concept "
                "(decision 307)"
            )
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
    match: InfoMatch | None = None
    if info_view is not None:
        info_folders = info_text_folders(info_view, fm)
        info_folders |= {r.folder.rpartition("/")[0] for r in references if r.origin == ORIGIN_INFO_TREE}
        match = match_info(rules, folders, info_folders)
    findings = InfoFindings()
    concepts: list[Concept] = []
    for folder in folders:
        problems: list[str] = []
        row = _match_row(rules.csv_match, folder, leaf_of(folder), leaf_counts, by_path, by_leaf, problems)
        keywords: tuple[str, ...] = ()
        chosen = "folder_name"
        description = ""
        parsed = None
        text_checked = False
        gen = None if generated is None else generated.get(folder)
        for choice in fm.precedence:
            if choice == "text_file" and fm.text_enabled:
                info_folder = None if match is None else match.by_concept.get(folder)
                parsed = _read_text_of(view, info_view, folder, info_folder, fm, problems, findings)
                text_checked = True
                if parsed is not None and parsed[0]:
                    keywords, chosen, description = parsed[0], "text_file", parsed[1]
                    # decision 330 Q4: a file with exactly the bytes the stage stored (an in-place write or a copied
                    # export) keeps its provenance; an edited file is the user's own text
                    if gen is not None and gen.raw is not None and gen.raw == parsed[2]:
                        chosen = GENERATED
                    break
            elif choice == "folder_name" and gen is not None:
                if gen.status == "ok" and gen.keywords:
                    keywords, chosen, description = tuple(gen.keywords), GENERATED, gen.description
                    break
                problems.append(
                    f"generated:{gen.status}"
                )  # a failed answer: the folder name, with its reason
                keywords, chosen = _folder_keywords(leaf_of(folder), fm), "folder_name"
                break
            elif choice == "csv" and row is not None and fm.csv_name_column_enabled:
                split = split_keywords(row.name, fm.separator, fm.compare)
                problems += [f"csv:{p}" for p in split.problems]
                if split.keywords:
                    keywords, chosen, description = split.keywords, "csv", row.description.strip()
                    break
                problems.append("csv:no_keyword")
            elif choice == "folder_name":
                keywords, chosen = _folder_keywords(leaf_of(folder), fm), "folder_name"
                break
        if not keywords:
            problems.append("no_source_gave_a_keyword")
            keywords, chosen = _folder_keywords(leaf_of(folder), fm), "folder_name"
        if chosen in ("text_file", GENERATED) and row is not None:
            csv_keywords = split_keywords(row.name, fm.separator, fm.compare).keywords
            name_conflict = (
                fm.csv_name_column_enabled
                and csv_keywords
                and ({fm.compare.fold(k) for k in keywords} != {fm.compare.fold(k) for k in csv_keywords})
            )
            description_conflict = (
                bool(row.description.strip()) and row.description.strip() != description.strip()
            )
            if name_conflict or description_conflict:
                problems.append("text_csv:conflict")
        elif chosen == "csv" and fm.text_enabled and "text_file" in fm.precedence:
            if not text_checked:
                info_folder = None if match is None else match.by_concept.get(folder)
                parsed = _read_text_of(view, info_view, folder, info_folder, fm, problems, findings)
            if parsed is not None and (
                (
                    parsed[0]
                    and {fm.compare.fold(k) for k in keywords} != {fm.compare.fold(k) for k in parsed[0]}
                )
                or (parsed[1].strip() and parsed[1].strip() != description.strip())
            ):
                problems.append("text_csv:conflict")
        if chosen == "folder_name":
            problems.extend(
                folder_keyword_parse(
                    leaf_of(folder), fm.folder_name_format, fm.separator, fm.compare
                ).problems
            )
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
    refs, ref_notes = attach_references(rules, {c.folder for c in concepts}, references, match, findings)
    return Discovery(
        tuple(concepts),
        tuple(notes),
        content_digest(concepts),
        refs,
        ref_notes,
        findings.warning_lines(match),
    )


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


def _first_text(view: InputView, folder: str, fm: FolderModeSettings) -> tuple[str, bytes] | None:
    """(name, bytes) of the first present name of `concept_text_file.names` in one folder of one origin."""
    for name in fm.text_names:
        key = f"{folder}/{name}" if folder else name
        if view.stat(key) is not None:
            return name, view.read(key)
    return None


def _read_text_of(
    view: InputView,
    info_view: InputView | None,
    folder: str,
    info_folder: str | None,
    fm: FolderModeSettings,
    problems: list[str],
    findings: InfoFindings,
) -> tuple[tuple[str, ...], str, bytes] | None:
    """(keywords, description, raw bytes of the winning file). The concept text file of one concept: the info tree's (first present name) wins over the dataset folder's, no
    merge (decision 274). Both present with other bytes: a finding (never a keyword problem, so the content digest
    stays what the winning file says and a file moved between origins recomputes nothing). An info-tree file that
    cannot be decoded never hides the dataset's: it is a finding with its path and the dataset's file, then the CSV and
    the folder name take over (a problem is recorded only when no dataset file is left to read)."""
    found = _first_text(view, folder, fm)
    if info_view is not None and info_folder is not None:
        info_found = _first_text(info_view, info_folder, fm)
        if info_found is not None:
            info_key = f"{info_folder}/{info_found[0]}" if info_folder else info_found[0]
            try:
                info_text = read_concept_text(info_found[1], fm.text_encoding)
            except UnicodeDecodeError:
                findings.unreadable.append(info_key)
                if found is None:
                    problems.append(f"text_file:unreadable:{info_found[0]}")
            else:
                # T-REFINFO B3 (R3, PM decision pending user review): an info file that decodes but gives no keyword
                # never hides the dataset's keywords either (same rule as an unreadable one); warned and counted
                if not split_keywords(info_text.first_line, fm.separator, fm.compare).keywords:
                    findings.no_keyword.append(info_key)
                    if found is None:  # nothing left in the dataset folder: its problems are the concept's
                        found = info_found
                else:
                    if found is not None and found[1] != info_found[1]:
                        findings.text_collisions.append(folder)
                    found = info_found
    if found is None:
        return None
    parsed = _parse_text(found[0], found[1], fm, problems)
    return None if parsed is None else (parsed[0], parsed[1], found[1])


def _parse_text(
    name: str, raw: bytes, fm: FolderModeSettings, problems: list[str]
) -> tuple[tuple[str, ...], str] | None:
    """Keywords and description of a concept text file; any other text file is ignored."""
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
