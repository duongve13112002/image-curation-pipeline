"""Read-only reader of the gold folders (decision 90): listing, concept files, side files and the fingerprint.

The reader opens gold files only for reading and never writes, renames, moves or deletes under the gold root. A
link or junction anywhere in the gold tree is refused (a copy must be a real copy, never a link, and a link could
lead outside the gold set). Images are told from other files by their content, not their extension (R-019): the
image library reads the header (`Image.open` without loading pixels). A side file is a non-image file whose name
starts with an image's stem and a dot, in the same folder: structure only, no name list.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from curation.naturalorder import natural_key

from .config import FolderModeSettings, ReferenceFolder
from .errors import GoldChangedError, GoldError
from .keywords import ConceptText, folder_keyword_parse, folder_keywords, read_concept_text, split_keywords

_CHUNK = 1 << 20


@dataclass(frozen=True)
class GoldFile:
    folder: str
    name: str
    path: Path
    size: int
    sha256: str
    mtime_ns: int
    is_image: bool
    format: str | None  # the image library's format name for an image, else None

    @property
    def rel(self) -> str:
        """Relative path inside the gold root, forward slashes (the gold occurrence's `relative_path`)."""
        return f"{self.folder}/{self.name}"

    @property
    def suffix(self) -> str:
        return os.path.splitext(self.name)[1]


@dataclass(frozen=True)
class GoldFolder:
    name: str
    images: tuple[GoldFile, ...]
    sides: Mapping[str, tuple[GoldFile, ...]]  # image name -> its side files
    orphans: tuple[GoldFile, ...]  # non-image files that belong to no image
    concept_file: GoldFile | None  # the text file the keywords came from (None: folder-name fallback)
    concept_text: ConceptText | None
    keywords: tuple[str, ...]
    keywords_source: str  # text_file | folder_name
    description: str
    folds: frozenset[str]  # keywords made comparable (normalisation and case folding)
    # images of the folder's reference subfolder(s) in natural order (decisions 273, 274): trusted examples, never rows
    references: tuple[GoldFile, ...] = ()
    keyword_problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class GoldSet:
    root: Path
    folders: tuple[GoldFolder, ...]
    fingerprint: str
    n_files: int

    def folder(self, name: str) -> GoldFolder:
        for f in self.folders:
            if f.name == name:
                return f
        raise KeyError(name)


def is_link_like(entry: os.DirEntry[str]) -> bool:
    """A symbolic link, or on Windows any reparse point (junction, mount point)."""
    if entry.is_symlink():
        return True
    attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def hash_file(path: Path) -> tuple[str, int]:
    """SHA-256 and size of a file, read in chunks (read only)."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def sniff_image(path: Path) -> str | None:
    """The image format by content (header only, no pixel decode), or None for a non-image file."""
    try:
        with Image.open(path) as im:
            return im.format
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _scan_folder(
    root: Path, name: str, reference: ReferenceFolder | None = None, subfolders: list[str] | None = None
) -> list[GoldFile]:
    """The files directly in `root/name`. A subfolder is refused (layout 'folder' is one level), except a reference
    folder (`reference.is_reference`), whose name is appended to `subfolders` for the caller to read."""
    files: list[GoldFile] = []
    with os.scandir(root / name) as it:
        for entry in sorted(it, key=lambda e: e.name):
            if is_link_like(entry):
                raise GoldError(f"gold path {name}/{entry.name} is a link; links are refused")
            if entry.is_dir(follow_symlinks=False):
                if reference is not None and subfolders is not None and reference.is_reference(entry.name):
                    subfolders.append(entry.name)
                    continue
                raise GoldError(
                    f"gold folder {name} holds a folder {entry.name}; layout 'folder' is one level of folders "
                    "(only a reference folder, input.folder_mode.reference_folder, may sit in it)"
                )
            path = Path(entry.path)
            sha, size = hash_file(path)
            fmt = sniff_image(path)
            files.append(
                GoldFile(
                    name,
                    entry.name,
                    path,
                    size,
                    sha,
                    entry.stat(follow_symlinks=False).st_mtime_ns,
                    fmt is not None,
                    fmt,
                )
            )
    return files


def _read_references(root: Path, name: str, subfolders: list[str]) -> tuple[GoldFile, ...]:
    """The images of the reference subfolder(s) of gold folder `name`, in natural order (folder, then file). A folder or
    a non-image inside a reference folder is refused: the gold set is the user's labelled truth, kept exact."""
    out: list[GoldFile] = []
    for sub in sorted(subfolders, key=natural_key):
        for f in sorted(_scan_folder(root, f"{name}/{sub}"), key=lambda f: natural_key(f.name)):
            if not f.is_image:
                raise GoldError(f"gold reference file {f.rel} is not an image")
            out.append(f)
    return tuple(out)


def _read_folder(root: Path, name: str, fm: FolderModeSettings) -> GoldFolder:
    subfolders: list[str] = []
    files = _scan_folder(root, name, fm.reference, subfolders)
    references = _read_references(root, name, subfolders)
    concept_names = set(fm.text_names) | {fm.csv_name}
    concept_file: GoldFile | None = None
    if fm.text_enabled:  # names are in order of precedence
        by_name = {f.name: f for f in files if not f.is_image}
        for text_name in fm.text_names:
            if text_name in by_name:
                concept_file = by_name[text_name]
                break
    images = tuple(f for f in files if f.is_image)
    rest = [f for f in files if not f.is_image and f.name not in concept_names]
    stems = sorted({os.path.splitext(i.name)[0] for i in images}, key=len, reverse=True)  # longest stem wins
    owner = {os.path.splitext(i.name)[0]: i.name for i in images}
    sides: dict[str, list[GoldFile]] = {}
    orphans: list[GoldFile] = []
    for f in rest:
        stem = next((s for s in stems if f.name.startswith(s + ".")), None)
        if stem is None:
            orphans.append(f)
        else:
            sides.setdefault(owner[stem], []).append(f)
    keywords: tuple[str, ...] = ()
    source = "folder_name"
    description = ""
    text: ConceptText | None = None
    for choice in fm.precedence:
        if choice == "text_file" and concept_file is not None:
            text = read_concept_text(concept_file.path.read_bytes(), fm.text_encoding)
            parsed = split_keywords(text.first_line, fm.separator, fm.compare)
            if parsed.keywords:
                keywords, source, description = parsed.keywords, "text_file", text.description
                break
        elif choice == "folder_name":
            keywords, source = (
                folder_keywords(name, fm.folder_name_format, fm.separator, fm.compare),
                "folder_name",
            )
            break
    if not keywords:
        keywords = folder_keywords(name, fm.folder_name_format, fm.separator, fm.compare)
    return GoldFolder(
        name=name,
        images=images,
        sides={k: tuple(v) for k, v in sides.items()},
        orphans=tuple(orphans),
        concept_file=concept_file if source == "text_file" else None,
        concept_text=text if source == "text_file" else None,
        keywords=keywords,
        keywords_source=source,
        description=description,
        folds=frozenset(fm.compare.fold(k) for k in keywords),
        references=references,
        keyword_problems=(
            folder_keyword_parse(name, fm.folder_name_format, fm.separator, fm.compare).problems
            if source == "folder_name"
            else ()
        ),
    )


def scan_gold(root: Path, exclude: tuple[str, ...], fm: FolderModeSettings) -> GoldSet:
    """List the gold folders below `root` (already resolved and checked by the caller)."""
    if not root.is_dir():
        raise GoldError(f"gold root {root} is not a directory")
    names: list[str] = []
    with os.scandir(root) as it:
        for entry in it:
            if is_link_like(entry):
                raise GoldError(f"gold path {entry.name} is a link; links are refused")
            if entry.is_dir(follow_symlinks=False) and entry.name not in exclude:
                names.append(entry.name)
    folders = tuple(_read_folder(root, n, fm) for n in sorted(names))
    digest = hashlib.sha256()
    n_files = 0
    for folder in folders:
        # references enter the digest (a gold set without them hashes exactly as before)
        everything = [
            *folder.images,
            *(s for v in folder.sides.values() for s in v),
            *folder.orphans,
            *folder.references,
        ]
        if folder.concept_file is not None:
            everything.append(folder.concept_file)
        for f in sorted(everything, key=lambda x: x.rel):
            digest.update(f.rel.encode("utf-8", errors="surrogatepass") + b"\0")
            digest.update(f.size.to_bytes(8, "big") + bytes.fromhex(f.sha256))
            n_files += 1
    return GoldSet(root, folders, "sha256:" + digest.hexdigest(), n_files)


def read_verified(f: GoldFile) -> bytes:
    """The bytes of a gold file, read only; a change since the listing raises `GoldChangedError`."""
    data = f.path.read_bytes()
    if len(data) != f.size or hashlib.sha256(data).hexdigest() != f.sha256:
        raise GoldChangedError(f"gold file {f.rel} changed while the build was running")
    return data


def listing_signature(gold: GoldSet) -> list[tuple[str, int, int]]:
    """(path, size, mtime_ns) of every file now on disk below the gold root, for a before/after comparison."""
    out: list[tuple[str, int, int]] = []
    for folder in gold.folders:
        with os.scandir(gold.root / folder.name) as it:
            for entry in it:
                st = entry.stat(follow_symlinks=False)
                out.append((f"{folder.name}/{entry.name}", st.st_size, st.st_mtime_ns))
    return sorted(out)
