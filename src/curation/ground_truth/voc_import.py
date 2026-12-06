"""The VOC-layout importer (T-CANDEXT, R-007, R-013, R-037): a multi-label, human-labelled dataset becomes folder-mode gold.

Layout (PASCAL VOC devkit, docs/note/voc-devkit-format.md): `<images_dir>/<id><suffix>`, an id list
`<image_sets_dir>/<image_set>.txt`, and the labels as either the per-class files `<image_sets_dir>/<class>_<image_set>.txt`
(lines `<id> <label>`, label 1 present, -1 absent, 0 only difficult objects) or the per-image XML
`<annotations_dir>/<id>.xml` (an `object` per instance with `name` and `difficult`). The class names are discovered from
the files, never listed here (R-037, no word list); the directory names, suffix, counts and seed are profile values
(`ground_truth.voc_import`).

What it writes, never touching the source: `<target_root>/<class>/<id><suffix>` (a byte-identical copy of the chosen
subset) and, in each class folder, the concept text file (first line the class name as the one keyword, the description the
class name too, verbatim), and last the label sidecar `labels_file` (`gold_labels.py`): one row per (image, chosen class)
with 1, -1 or 0. A 0 (difficult only) stays unknown and is never counted as a negative (R-007).

Selection (deterministic, SHA-256 of the seed and the names): an image belongs to one folder, the one of its positive classes
with the lowest rank; a class can fill a folder when it owns at least `images_per_class` such images, of which at least
`ceil(multi_label_fraction x images_per_class)` show two or more positive classes; the first `classes` such classes by
rank are used, each folder takes the multi-label images first. Every refusal names the numbers that caused it.
Resume (R-031): the selection is a pure function of the dataset and the settings; copying skips a file that is already
there with the same bytes, and the sidecar, written last, marks the import complete.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import shutil
import stat
import sys
import tempfile
import warnings
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

import curation
from curation.fspath import is_nested, is_under, resolve
from curation.review.process import EXIT, TIMEOUT, run_child

from .config import FolderModeSettings, v_int, v_relative, v_text
from .errors import GroundTruthConfigError
from .gold import hash_file
from .gold_labels import LABEL_ABSENT, LABEL_PRESENT, LABEL_UNKNOWN, labels_table

LABEL_SOURCES = ("class_files", "xml")  # protocol-bound: the two label layouts of the devkit
XML_MAX_BYTES = 4 * 1024 * 1024  # protocol-bound: a bounded read of one annotation file
LIST_MAX_BYTES = 256 * 1024 * 1024  # protocol-bound: a bounded read of one id list or class file
XML_DIFFICULT = {"0": False, "1": True}  # protocol-bound: the values of `difficult` in the devkit XML
XML_UNSAFE = (
    b"<!DOCTYPE",
    b"<!ENTITY",
)  # protocol-bound: no entity expansion is ever parsed (a DTD is refused)


@dataclass(frozen=True)
class VocImportSettings:
    source_root: str
    target_root: str
    labels_file: str
    images_dir: str
    annotations_dir: str
    image_sets_dir: str
    image_set: str
    image_suffix: str
    label_source: str
    classes: int
    images_per_class: int
    multi_label_fraction: float
    seed: int
    workers: int
    timeout_s: float
    teardown_timeout_s: float
    text_name: str  # the concept text file name: the first of `input.folder_mode.concept_text.names`
    text_encoding: str
    separator: str
    # (profile key, configured root) of the roots the import must never write into: the user's gold and every input source
    # (R-007, AGENTS 6: input roots are read only); read from `ground_truth.gold_source.root` and `input.sources[].root`
    protected: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_values(cls, values: Mapping[str, Any], folder_mode: FolderModeSettings) -> VocImportSettings:
        p = "ground_truth.voc_import"
        block = values.get("ground_truth", {}).get("voc_import")
        if not isinstance(block, Mapping):
            raise GroundTruthConfigError(f"{p}: the profile has no such block")
        keys = (
            "source_root",
            "target_root",
            "labels_file",
            "images_dir",
            "annotations_dir",
            "image_sets_dir",
            "image_set",
            "image_suffix",
            "label_source",
            "classes",
            "images_per_class",
            "multi_label_fraction",
            "seed",
            "workers",
            "timeout_s",
        )
        extra = sorted(set(block) - set(keys))
        if extra:
            raise GroundTruthConfigError(f"{p}: unknown key(s) {extra}")
        for key in keys:
            if key not in block:
                raise GroundTruthConfigError(f"{p}.{key}: missing")
        suffix = v_text(block["image_suffix"], f"{p}.image_suffix")
        if not suffix.startswith(".") or any(c in suffix for c in "/\\:") or suffix in (".", ".."):
            raise GroundTruthConfigError(
                f"{p}.image_suffix: must start with '.' and hold no separator, got {suffix!r}"
            )
        source = v_text(block["label_source"], f"{p}.label_source")
        if source not in LABEL_SOURCES:
            raise GroundTruthConfigError(
                f"{p}.label_source: must be one of {list(LABEL_SOURCES)}, got {source!r}"
            )
        fraction = block["multi_label_fraction"]
        if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not 0 <= fraction <= 1:
            raise GroundTruthConfigError(
                f"{p}.multi_label_fraction: must be a number in [0, 1], got {fraction!r}"
            )
        if not folder_mode.text_names:
            raise GroundTruthConfigError(
                "input.folder_mode.concept_text.names is empty: no concept file name to write"
            )
        timeout = _positive_seconds(block["timeout_s"], f"{p}.timeout_s")
        runtime = values.get("runtime")
        if not isinstance(runtime, Mapping):
            raise GroundTruthConfigError("runtime.teardown_timeout_s: missing")
        teardown = _positive_seconds(runtime.get("teardown_timeout_s"), "runtime.teardown_timeout_s")
        return cls(
            source_root=v_text(block["source_root"], f"{p}.source_root"),
            target_root=v_text(block["target_root"], f"{p}.target_root"),
            labels_file=v_relative(block["labels_file"], f"{p}.labels_file"),
            images_dir=v_relative(block["images_dir"], f"{p}.images_dir"),
            annotations_dir=v_relative(block["annotations_dir"], f"{p}.annotations_dir"),
            image_sets_dir=v_relative(block["image_sets_dir"], f"{p}.image_sets_dir"),
            image_set=_component(v_text(block["image_set"], f"{p}.image_set"), f"{p}.image_set"),
            image_suffix=suffix,
            label_source=source,
            classes=v_int(1)(block["classes"], f"{p}.classes"),
            images_per_class=v_int(1)(block["images_per_class"], f"{p}.images_per_class"),
            multi_label_fraction=float(fraction),
            seed=v_int(0)(block["seed"], f"{p}.seed"),
            workers=v_int(1)(block["workers"], f"{p}.workers"),
            timeout_s=timeout,
            teardown_timeout_s=teardown,
            text_name=folder_mode.text_names[0],
            text_encoding=folder_mode.text_encoding,
            separator=folder_mode.separator,
            protected=protected_roots(values),
        )

    @classmethod
    def from_config(cls, config: Any) -> VocImportSettings:
        from curation.profile import thaw

        values = thaw(config.values)
        return cls.from_values(values, FolderModeSettings.from_values(values["input"]["folder_mode"]))


def _positive_seconds(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GroundTruthConfigError(f"{path}: expected a finite positive number")
    try:
        seconds = float(value)
    except OverflowError:
        raise GroundTruthConfigError(f"{path}: expected a finite positive number") from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise GroundTruthConfigError(f"{path}: expected a finite positive number")
    return seconds


def protected_roots(values: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """The configured gold root and input source roots that are plain text (a `deploy_required` placeholder is not a path)."""
    out: list[tuple[str, str]] = []
    gold = values.get("ground_truth", {}).get("gold_source")
    if isinstance(gold, Mapping) and isinstance(gold.get("root"), str):
        out.append(("ground_truth.gold_source.root", gold["root"]))
    sources = values.get("input", {}).get("sources")
    for n, item in enumerate(sources if isinstance(sources, (list, tuple)) else ()):
        if isinstance(item, Mapping):
            for key in ("root", "info_root"):
                if isinstance(item.get(key), str):
                    out.append((f"input.sources[{n}].{key}", item[key]))
    return tuple(out)


# ---- pure parsers ---------------------------------------------------------------------------------------------------
def _component(name: str, where: str) -> str:
    """One safe path component: no separator, drive colon, control character, dot name or trailing dot or space."""
    if (
        not name
        or name in (".", "..")
        or any(c in name for c in "/\\:")
        or any(ord(c) < 32 for c in name)
        or name != name.rstrip(". ")
        or name != name.strip()
    ):
        raise GroundTruthConfigError(f"{where}: {name!r} is not a safe single path component")
    return name


def parse_id_list(text: str, where: str) -> list[str]:
    """One id per line; blank lines skipped; an id twice is refused."""
    ids: list[str] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), 1):
        word = line.strip()
        if not word:
            continue
        if len(word.split()) != 1:
            raise GroundTruthConfigError(
                f"{where}, line {number}: an id list line holds one id, got {word!r}"
            )
        if word in seen:
            raise GroundTruthConfigError(f"{where}, line {number}: id {word!r} is listed twice")
        seen.add(word)
        ids.append(word)
    return ids


def parse_label_lines(text: str, where: str) -> dict[str, int]:
    """A per-class file: lines `<id> <label>` with label 1, -1 or 0. Refused: another field count, another label, a repeated id."""
    out: dict[str, int] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 2:
            raise GroundTruthConfigError(
                f"{where}, line {number}: expected '<id> <label>', got {line.strip()!r}"
            )
        word, raw = fields
        try:
            label = int(raw)
        except ValueError:
            raise GroundTruthConfigError(f"{where}, line {number}: label {raw!r} is not an integer") from None
        if label not in (LABEL_PRESENT, LABEL_ABSENT, LABEL_UNKNOWN) or raw != str(label):
            raise GroundTruthConfigError(f"{where}, line {number}: label {raw!r} is not 1, -1 or 0")
        if word in out:
            raise GroundTruthConfigError(f"{where}, line {number}: id {word!r} is listed twice")
        out[word] = label
    return out


def parse_annotation(data: bytes, where: str) -> dict[str, int]:
    """One annotation XML -> {class: 1 | 0}: 1 when some object of the class is not difficult, 0 when all its objects are
    (a class with no object is absent from the result). A DTD or entity is refused; a missing `difficult` counts as 0."""
    if len(data) > XML_MAX_BYTES:
        raise GroundTruthConfigError(f"{where}: larger than {XML_MAX_BYTES} bytes")
    if any(token in data for token in XML_UNSAFE):
        raise GroundTruthConfigError(f"{where}: a DTD or entity declaration is refused")
    try:
        root = ET.fromstring(data)  # noqa: S314 - DTDs and entities are refused above
    except ET.ParseError as exc:
        raise GroundTruthConfigError(f"{where}: not well-formed XML: {exc}") from exc
    plain_object: dict[str, bool] = {}  # class -> some object of it is not difficult
    for obj in root.iter("object"):
        name = (obj.findtext("name") or "").strip()
        if not name:
            raise GroundTruthConfigError(f"{where}: an object has no name")
        raw = (obj.findtext("difficult") or "0").strip()
        if raw not in XML_DIFFICULT:
            raise GroundTruthConfigError(f"{where}: difficult {raw!r} of {name!r} is not 0 or 1")
        plain_object[name] = plain_object.get(name, False) or not XML_DIFFICULT[raw]
    return {n: LABEL_PRESENT if plain else LABEL_UNKNOWN for n, plain in plain_object.items()}


# ---- selection -----------------------------------------------------------------------------------------------------
def _rank(seed: int, *parts: str) -> str:
    return hashlib.sha256("\0".join((str(seed), *parts)).encode("utf-8")).hexdigest()


def _share(fraction: float, total: int) -> int:
    """The least count a share requires (rounded to 9 places first, so 0.3 of 10 is 3)."""
    return math.ceil(round(fraction * total, 9))


@dataclass(frozen=True)
class Selection:
    folders: Mapping[str, tuple[str, ...]]  # class -> chosen image ids, sorted
    feasible: int  # classes that could fill a folder
    discovered: int  # classes found in the labels


def select_subset(labels: Mapping[str, Mapping[str, int]], s: VocImportSettings) -> Selection:
    """`labels` = id -> {class: label} over every discovered class (an absent entry is not positive). Pure and seeded.

    Only the chosen classes become concepts (folders), so ownership and the multi-label quota count positives over those classes
    alone: a class that is not a concept never makes an image multi-label or owns it (T-CANDEXT fix round 1, F4). The chosen
    set is found by shrinking the discovered classes: when at least `classes` stand able, every class that cannot fill a folder
    over the classes still standing leaves at once; when fewer stand able (an unable class may become able once another
    leaves, because its images move to their next owner) or all stand able but more than `classes` remain, the one whose
    leaving keeps the most classes able leaves (ties: the last in the seeded class order). It refuses only when `classes` or
    fewer stand and some cannot fill a folder (T-CANDEXT fix round 2, RR3). An image keeps its owner when other classes leave (the owner is the
    minimum of a fixed ranking) but its positive count can only fall, so every step re-checks."""
    discovered = sorted({c for per in labels.values() for c in per})
    positives = {i: sorted(c for c, v in per.items() if v == LABEL_PRESENT) for i, per in labels.items()}
    need_multi = _share(s.multi_label_fraction, s.images_per_class)

    def analyse(
        live: Sequence[str],
    ) -> tuple[list[str], dict[str, list[str]], dict[str, list[str]]]:
        standing = set(live)
        held = {i: [c for c in pos if c in standing] for i, pos in positives.items()}
        owned: dict[str, list[str]] = {c: [] for c in live}
        for image, pos in held.items():
            if pos:
                owned[min(pos, key=lambda c: (_rank(s.seed, image, c), c))].append(image)
        able = [
            c
            for c in live
            if len(owned[c]) >= s.images_per_class
            and sum(1 for i in owned[c] if len(held[i]) >= 2) >= need_multi
        ]
        return able, owned, held

    live = sorted(discovered, key=lambda c: (_rank(s.seed, "class", c), c))
    first_able: int | None = None
    while True:
        able, owned, held = analyse(live)
        if first_able is None:
            first_able = len(able)
        if len(able) < s.classes and len(live) <= s.classes:
            # no class is left to remove: the standing set is the only one this path can reach
            detail = {c: (len(owned[c]), sum(1 for i in owned[c] if len(held[i]) >= 2)) for c in live}
            raise GroundTruthConfigError(
                f"ground_truth.voc_import: {len(able)} of {len(live)} classes can fill a folder (images_per_class "
                f"{s.images_per_class}, at least {need_multi} with two or more positive classes among the chosen classes) "
                f"but classes is {s.classes}; (images owned, multi-label) per class: {detail}"
            )
        if s.classes <= len(able) < len(live):
            live = able
        elif len(live) > s.classes:
            # also reached when fewer than `classes` stand able: a class that is unable over all of them can become able
            # once another leaves (its images move to their next owner), so one class leaves at a time (RR3)
            best, best_able = None, -1
            for c in reversed(live):
                kept = len(analyse([x for x in live if x != c])[0])
                if kept > best_able:
                    best, best_able = c, kept
            live = [x for x in live if x != best]
        else:
            break
    folders: dict[str, tuple[str, ...]] = {}
    for c in live:
        ordered = sorted(owned[c], key=lambda i: (_rank(s.seed, "image", i), i))
        multi = [i for i in ordered if len(held[i]) >= 2]
        take = multi[:need_multi]
        taken = set(take)
        take += [i for i in ordered if i not in taken][: s.images_per_class - len(take)]
        folders[c] = tuple(sorted(take))
    return Selection(folders, first_able, len(discovered))


def sidecar_rows(
    selection: Selection, labels: Mapping[str, Mapping[str, int]], suffix: str
) -> list[tuple[str, str, int]]:
    """One row per (chosen image, chosen class): the label, with -1 for a class the image has no entry for."""
    rows: list[tuple[str, str, int]] = []
    chosen = sorted(selection.folders)
    for folder in chosen:
        for image in selection.folders[folder]:
            for tag in chosen:
                rows.append((f"{folder}/{image}{suffix}", tag, labels[image].get(tag, LABEL_ABSENT)))
    return rows


# ---- disk ----------------------------------------------------------------------------------------------------------
def _read_text(path: Path, limit: int, what: str) -> str:
    if not path.is_file():
        raise GroundTruthConfigError(f"{what}: {path} is not a file")
    if path.stat().st_size > limit:
        raise GroundTruthConfigError(f"{what}: {path} is larger than {limit} bytes")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise GroundTruthConfigError(f"{what}: {path} is not UTF-8 text: {exc}") from exc


def _inside(root: Path, rel: str, what: str) -> Path:
    target = resolve(root / rel)
    if not is_under(target, root):
        raise GroundTruthConfigError(f"{what}: {rel!r} resolves (links included) outside {root}")
    return target


def read_labels(
    source: Path, s: VocImportSettings, run: Callable[[Callable[[str], Any], Sequence[str]], list[Any]]
) -> tuple[dict[str, dict[str, int]], dict[str, int]]:
    """id -> {class: label} for every id of the image set, and the counts of what was filled in. In `class_files` mode an
    id missing from a class file is unknown (0), never absent; in `xml` mode a class with no object is absent (-1)."""
    sets = _inside(source, s.image_sets_dir, "ground_truth.voc_import.image_sets_dir")
    ids = parse_id_list(
        _read_text(sets / f"{s.image_set}.txt", LIST_MAX_BYTES, "image set"), f"{s.image_set}.txt"
    )
    if not ids:
        raise GroundTruthConfigError(f"image set {s.image_set!r} lists no image")
    counts: Counter[str] = Counter()
    labels: dict[str, dict[str, int]] = {i: {} for i in ids}
    if s.label_source == "class_files":
        tail = f"_{s.image_set}.txt"
        names = sorted(
            e.name
            for e in sets.iterdir()
            if e.is_file() and e.name.endswith(tail) and len(e.name) > len(tail)
        )
        if not names:
            raise GroundTruthConfigError(f"no per-class label file `<class>{tail}` in {sets}")
        for name in names:
            tag = _component(name[: -len(tail)], f"class file {name}")
            per = parse_label_lines(_read_text(sets / name, LIST_MAX_BYTES, "class file"), name)
            counts["ids_not_in_the_set"] += sum(1 for i in per if i not in labels)
            for image in ids:
                if image in per:
                    labels[image][tag] = per[image]
                else:
                    labels[image][tag] = LABEL_UNKNOWN
                    counts["missing_as_unknown"] += 1
    else:
        notes = _inside(source, s.annotations_dir, "ground_truth.voc_import.annotations_dir")

        def one(image: str) -> dict[str, int]:
            path = notes / f"{_component(image, 'image id')}.xml"
            if not path.is_file():
                raise GroundTruthConfigError(f"annotation {path} is missing")
            return parse_annotation(path.read_bytes(), path.name)

        found = run(one, ids)
        tags = sorted({t for per in found for t in per})
        for image, per in zip(ids, found, strict=True):
            labels[image] = {t: per.get(t, LABEL_ABSENT) for t in tags}
        for t in tags:
            _component(t, "class name")
    counts["images"] = len(ids)
    counts["classes"] = len({t for per in labels.values() for t in per})
    return labels, dict(counts)


def _same_table(path: Path, table: pa.Table) -> bool:
    try:
        return bool(pq.read_table(path).equals(table))
    except (pa.ArrowException, OSError):
        return False


def _copy_exact(src: Path, dest: Path, target: Path) -> str:
    """Copy `src` to `dest` unless `dest` already holds the same bytes; a different file there is refused."""
    if _is_link(src):
        raise GroundTruthConfigError(f"{src} is a link; links are refused")
    _safe_destination(dest, target)
    if dest.exists():
        if hash_file(dest)[0] != hash_file(src)[0]:
            raise GroundTruthConfigError(
                f"{dest} exists with other bytes than {src}; it is never overwritten"
            )
        return "kept"
    dest.parent.mkdir(parents=True, exist_ok=True)
    _safe_destination(dest, target)
    part = dest.with_name(dest.name + ".part")
    _safe_destination(part, target)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with open(src, "rb") as source, os.fdopen(os.open(part, flags, 0o666), "wb") as output:
        shutil.copyfileobj(source, output)
    os.replace(part, dest)
    return "copied"


def _is_link(path: Path) -> bool:
    """A symbolic link or, on Windows, any reparse point (the test of `gold.is_link_like`, for one path)."""
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _safe_destination(path: Path, target: Path) -> None:
    folder = path.parent
    if (os.path.lexists(folder) and _is_link(folder)) or resolve(folder).parent != target:
        raise GroundTruthConfigError(f"destination folder {folder} is a link or resolves outside {target}")
    if (os.path.lexists(path) and _is_link(path)) or resolve(path).parent != resolve(folder):
        raise GroundTruthConfigError(f"destination file {path} is a link or resolves outside {folder}")


def import_voc(s: VocImportSettings, project_root: Path) -> dict[str, Any]:
    """Run the importer in a supervised process that owns all output writes."""
    root = project_root.resolve(strict=True)
    scratch_root = root / ".tmp"
    if scratch_root.is_symlink():
        raise GroundTruthConfigError("VOC scratch is a link")
    scratch_root.mkdir(exist_ok=True)
    if not scratch_root.resolve().is_relative_to(root):
        raise GroundTruthConfigError("VOC scratch escapes project root")
    scratch = Path(tempfile.mkdtemp(prefix="voc-", dir=scratch_root))
    gone = False
    try:
        config_file = scratch / "settings.json"
        config_file.write_text(json.dumps(asdict(s)), encoding="utf-8")
        assert curation.__file__ is not None
        env = os.environ.copy()
        import_root = str(Path(curation.__file__).resolve().parent.parent)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (import_root, env.get("PYTHONPATH", ""))))
        result = run_child(
            [
                sys.executable,
                "-P",
                "-c",
                "from curation.ground_truth.voc_import import _child_main; _child_main()",
                str(root),
                str(config_file),
            ],
            cwd=root,
            env=env,
            stdin_file=None,
            stdout_file=scratch / "out",
            stderr_file=scratch / "err",
            timeout_s=s.timeout_s,
            kill_wait_s=s.teardown_timeout_s,
            max_capture_bytes=65536,  # protocol-bound: maximum child response
        )
        gone = result.gone
        if not gone:
            raise RuntimeError("VOC import left a child process running; do not resume until it is stopped")
        if result.outcome == TIMEOUT:
            raise TimeoutError("VOC import timed out; output may be incomplete")
        if result.outcome != EXIT or result.returncode != 0 or result.stdout_truncated:
            raise RuntimeError(
                f"VOC import child failed: {result.error or result.stderr.decode('utf-8', 'replace')}"
            )
        response = json.loads(result.stdout)
        if "error" in response:
            error_type = {"GroundTruthConfigError": GroundTruthConfigError, "OSError": OSError}.get(
                response["type"], RuntimeError
            )
            raise error_type(response["error"])
        report: dict[str, Any] = response["report"]
        report["labels"] = {int(key): value for key, value in report["labels"].items()}
        if not report["resumed"]:
            sidecar = resolve(root / s.labels_file)
            if not is_under(sidecar, root):
                raise GroundTruthConfigError("VOC labels file escapes project root")
            os.replace(sidecar.with_name(sidecar.name + ".part"), sidecar)
        return report
    finally:
        if gone:
            try:
                shutil.rmtree(scratch)
            except OSError as exc:
                warnings.warn(f"VOC scratch cleanup failed: {scratch}: {exc}", stacklevel=2)


def _child_main() -> None:
    try:
        root, path = Path(sys.argv[1]), Path(sys.argv[2])
        values = json.loads(path.read_text(encoding="utf-8"))
        values["protected"] = tuple(tuple(item) for item in values["protected"])
        report = _import_voc(VocImportSettings(**values), root)
        response: dict[str, Any] = {"report": report}
    except Exception as exc:
        response = {"type": type(exc).__name__, "error": str(exc)}
    print(json.dumps(response, ensure_ascii=False))


def _import_voc(s: VocImportSettings, project_root: Path) -> dict[str, Any]:
    """Run the import; returns a plain report. Reads `source_root` only; writes `target_root` and `labels_file`."""
    root = resolve(project_root)
    source, target = resolve(root / s.source_root), resolve(root / s.target_root)
    for what, path in (("source_root", source), ("target_root", target)):
        if not is_under(path, root):
            raise GroundTruthConfigError(
                f"ground_truth.voc_import.{what} {path} lies outside the project root"
            )
    if not source.is_dir():
        raise GroundTruthConfigError(f"ground_truth.voc_import.source_root {source} is not a directory")
    if is_nested(source, target) or is_nested(target, source):
        raise GroundTruthConfigError(
            "ground_truth.voc_import: source_root and target_root must not contain each other"
        )
    sidecar = _inside(root, s.labels_file, "ground_truth.voc_import.labels_file")
    sidecar_part = sidecar.with_name(sidecar.name + ".part")
    for key, configured in (("ground_truth.voc_import.source_root", str(source)), *s.protected):
        held = resolve(Path(configured) if Path(configured).is_absolute() else root / configured)
        if is_nested(target, held):
            raise GroundTruthConfigError(
                f"ground_truth.voc_import.target_root {target} and {key} {held} contain each other: the import writes only "
                "to its own folder, never into the user's gold or an input root (read only, R-007)"
            )
        for destination in (sidecar, resolve(sidecar_part)):
            if is_nested(destination, held):
                raise GroundTruthConfigError(
                    f"ground_truth.voc_import.labels_file overlaps read-only {key} {held}"
                )
    if not is_under(resolve(sidecar_part), sidecar.parent):
        raise GroundTruthConfigError(
            "ground_truth.voc_import.labels_file temporary file resolves outside its directory"
        )
    if is_nested(target, sidecar):
        raise GroundTruthConfigError("ground_truth.voc_import.labels_file must not lie inside target_root")
    images = _inside(source, s.images_dir, "ground_truth.voc_import.images_dir")
    with ThreadPoolExecutor(max_workers=s.workers) as pool:

        def run(fn: Callable[[str], Any], items: Sequence[str]) -> list[Any]:
            return list(pool.map(fn, items))

        labels, counts = read_labels(source, s, run)
        selection = select_subset(labels, s)
        for folder in selection.folders:
            _component(folder, "class name")
            if s.separator in folder:
                raise GroundTruthConfigError(
                    f"class name {folder!r} holds the keyword separator {s.separator!r} (input.folder_mode.keyword_separator): "
                    "the concept file would split it into two keywords"
                )
        folded = Counter(f.casefold() for f in selection.folders)
        clash = sorted(f for f, n in folded.items() if n > 1)
        if clash:
            raise GroundTruthConfigError(
                f"class names {clash} differ only by case; their folders would collide"
            )
        rows = sidecar_rows(selection, labels, s.image_suffix)
        table = labels_table(rows)
        plan = [
            (images / f"{image}{s.image_suffix}", target / folder / f"{image}{s.image_suffix}")
            for folder in sorted(selection.folders)
            for image in selection.folders[folder]
        ]
        destinations = [d for _, d in plan] + [target / f / s.text_name for f in selection.folders]
        destinations += [d.with_name(d.name + ".part") for _, d in plan]
        for destination in destinations:
            if not is_under(resolve(destination), target):
                raise GroundTruthConfigError(
                    f"import destination {destination} is a link or resolves outside target_root"
                )
        for destination in destinations:
            _safe_destination(destination, target)
        wanted = {resolve(d) for _, d in plan} | {
            resolve(target / f / s.text_name) for f in selection.folders
        }
        # an interrupted copy leaves `<image>.part` (`_copy_exact`): this import's own temp file of a planned image is a
        # resumable leftover, not a foreign file (R-031); a link of that name is still foreign
        own_parts = {resolve(d.with_name(d.name + ".part")) for _, d in plan}
        if target.exists():
            extra = sorted(
                p.as_posix()
                for p in target.rglob("*")
                if p.is_file()
                and resolve(p) not in wanted
                and not (resolve(p) in own_parts and not _is_link(p))
            )
            if extra:
                raise GroundTruthConfigError(
                    f"ground_truth.voc_import.target_root {target} holds {len(extra)} file(s) this import would not write, "
                    f"for example {extra[:3]}; choose an empty folder"
                )
        for src, _ in plan:
            if not is_under(resolve(src), source):
                raise GroundTruthConfigError(f"image {src} resolves outside source_root")
        if sidecar.exists() and not _same_table(sidecar, table):
            raise GroundTruthConfigError(
                f"{s.labels_file} exists with other rows than this import would write; it is never overwritten"
            )
        leftovers = [p for p in sorted(own_parts) if p.is_file() and not _is_link(p)]
        for (
            part
        ) in leftovers:  # the copy below starts again from the source, so a half-written leftover is dropped
            part.unlink()
        done = Counter(pool.map(lambda pair: _copy_exact(pair[0], pair[1], target), plan))
        if leftovers:
            done["stale_part_files_removed"] = len(leftovers)
    for folder in selection.folders:
        text = f"{folder}\n{folder}\n".encode(s.text_encoding)
        path = target / folder / s.text_name
        _safe_destination(path, target)
        if path.exists() and path.read_bytes() != text:
            raise GroundTruthConfigError(f"{path} exists with other text; it is never overwritten")
        if not path.exists():
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(path, flags, 0o666), "wb") as handle:
                handle.write(text)
    resumed = sidecar.exists()
    if not resumed:  # written last: its presence marks a complete import
        buf = io.BytesIO()
        pq.write_table(table, buf)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        part = sidecar_part
        part.write_bytes(buf.getvalue())
    multi = {
        c: sum(1 for i in ids if sum(1 for t in selection.folders if labels[i].get(t) == LABEL_PRESENT) >= 2)
        for c, ids in selection.folders.items()
    }
    return {
        "classes": sorted(selection.folders),
        "images": sum(len(v) for v in selection.folders.values()),
        "images_per_folder": {c: len(v) for c, v in sorted(selection.folders.items())},
        "multi_label_images_per_folder": dict(sorted(multi.items())),
        "classes_discovered": selection.discovered,
        "classes_feasible": selection.feasible,
        "labels": dict(Counter(r[2] for r in rows)),
        "files": dict(done),
        "dataset": counts,
        "sidecar": s.labels_file,
        "resumed": resumed,
    }
