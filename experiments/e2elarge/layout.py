"""The corpus layout plan (R-011, R-013): which source image becomes which output file, in which source and folder.

Pure planning, no image is read. Three sources are laid out here (the gold copy is built by `build.py` through
`composed_crawl`): a folder-mode source of concept folders named as a crawler might (numbered, plain, translated,
ambiguous or multi-keyword), a free-style source whose folder names carry no meaning, and a source of root-level files.
Folder keywords come from a text file, the mapping CSV or the folder name alone, in the spec's shares. Translated and
ambiguous names are test data read from the names file, never logic. Every output file is one `Out`.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from curation.ground_truth.rng import Stream

from .augment import plan_chain
from .sources import POOL, SrcItem, discover_pool, discover_set, fold, humanize
from .spec import CorpusSpec, SpecError

BASE, OFF, COPY, DEFECT, FREE, ROOT = "base", "off_topic", "near_dup_copy", "defect", "free_style", "root"
EDITABLE = (BASE, OFF, FREE, ROOT)
MODE_FOLDER, MODE_FREE = "folder", "free_style"


@dataclass
class Folder:
    name: str
    cls_key: tuple[str, str]
    kind: str  # numbered | plain | translated | ambiguous
    keywords: tuple[str, ...]
    origin: str  # text_file | csv | folder_name
    true_tags: tuple[str, ...]
    description: str
    n_own: int = 0


@dataclass
class Out:
    out_id: str
    source_id: str
    source_mode: str
    folder: str  # "" for a file at the source root
    stem: str
    src: SrcItem
    kind: str
    topic: str  # "<set>/<class>" or "pool:<name>"
    true_tags: tuple[str, ...]
    folder_name_kind: str
    folder_keywords: tuple[str, ...]
    keyword_origin: str
    chain: list[dict[str, Any]] = field(default_factory=list)
    defect: str = "none"
    copy_transform: dict[str, Any] | None = None
    group: str | None = None
    is_rep: bool = False
    off_topic: bool = False
    folder_correct: bool = False
    side: str = ""  # calibration | held_out, set by the build before any file is written
    unit: str = (
        ""  # the split unit (near-duplicate group, source item, or the content-merged unit containing it)
    )
    fit: str = ""  # dev | test on the calibration side (its own split), "" on the held-out side


@dataclass
class Plan:
    folders: list[Folder]
    outs: list[Out]
    notes: dict[str, Any]


def load_names(path: Path) -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) != {"translated", "ambiguous"}:
        raise SpecError("names file must hold exactly the keys 'translated' and 'ambiguous'")
    for kind, fields in (("translated", {"language", "name"}), ("ambiguous", {"folder", "keywords"})):
        for key, entry in raw[kind].items():
            if not isinstance(entry, dict) or set(entry) != fields or not all(entry.values()):
                raise SpecError(f"names file {kind}.{key}: needs exactly the fields {sorted(fields)}")
    return {k: dict(v) for k, v in raw.items()}


def _folder_meta(
    kind: str, key: str, cls: str, dataset: str, entry: Any, origin: str, template: str
) -> Folder:
    english = humanize(cls)
    with_text: tuple[str, ...]
    if kind == "numbered":
        name, with_text = cls, (english,)
    elif kind == "plain":
        name = re.sub(r"-101$", "", re.sub(r"^\d+\.", "", cls))
        with_text = (english,)
    elif kind == "translated":
        name, with_text = entry["name"], (entry["name"], english)
    else:
        name, with_text = entry["folder"], tuple(entry["keywords"])
    keywords = (name,) if origin == "folder_name" else with_text
    desc = template.format(dataset=dataset, keywords=", ".join(keywords))
    return Folder(name, (dataset, cls), kind, keywords, origin, (english,), desc)


def _weighted_origin(stream: Stream, shares: dict[str, float], allowed: tuple[str, ...]) -> str:
    pool = {k: v for k, v in shares.items() if k in allowed and v > 0}
    if not pool:
        raise SpecError(
            f"layout.folder_source.keyword_origin_shares has no positive share among {list(allowed)}"
        )
    x = stream.below(1_000_000) / 1_000_000 * sum(pool.values())
    acc = 0.0
    for k in sorted(pool):
        acc += pool[k]
        if x < acc:
            return k
    return sorted(pool)[-1]


def plan_corpus(spec: CorpusSpec, names: dict[str, dict[str, Any]]) -> Plan:
    seed = spec["seed"]
    lay = spec["layout"]
    fs = lay["folder_source"]
    take = {s["name"]: s["take_per_class"] for s in spec["public_sets"]}
    classes: dict[tuple[str, str], list[SrcItem]] = {}
    for entry in spec["public_sets"]:
        for cls, items in discover_set(spec, entry).items():
            classes[(entry["name"], cls)] = Stream(seed, "items", entry["name"], cls).shuffled(items)
    pool_items: list[SrcItem] = []
    for entry in spec["defect_pools"]:
        pool_items.extend(discover_pool(spec, entry))
    pool_items = Stream(seed, "pool-order").shuffled(pool_items)

    # ---- folders ----------------------------------------------------------------------------------------------
    used: set[tuple[str, str]] = set()
    folder_names: set[str] = set()
    folders: list[Folder] = []
    keys_all = sorted(classes)
    eligible = {
        "translated": [k for k in keys_all if f"{k[0]}/{k[1]}" in names["translated"]],
        "ambiguous": [k for k in keys_all if f"{k[0]}/{k[1]}" in names["ambiguous"]],
        # a caltech-style `001.name` or a bare number (Flowers 102 has numbers only: deliberately ambiguous folders)
        "numbered": [k for k in keys_all if re.match(r"^\d+(\.|$)", k[1])],
        "plain": keys_all,
    }
    for kind in ("translated", "ambiguous", "numbered", "plain"):
        want = fs["folders"][kind]
        got = 0
        for key in Stream(seed, "folders", kind).shuffled(eligible[kind]):
            if got >= want:
                break
            if key in used:
                continue
            entry = names.get(kind, {}).get(f"{key[0]}/{key[1]}")
            origin = _weighted_origin(
                Stream(seed, "origin", key[0], key[1]),
                fs["keyword_origin_shares"],
                ("text_file", "csv") if kind == "ambiguous" else ("text_file", "csv", "folder_name"),
            )
            f = _folder_meta(
                kind, f"{key[0]}/{key[1]}", key[1], key[0], entry, origin, fs["description_template"]
            )
            if f.name.casefold() in folder_names:
                continue
            used.add(key)
            folder_names.add(f.name.casefold())
            folders.append(f)
            got += 1
        if got < want:
            raise SpecError(
                f"layout.folder_source.folders.{kind}: asked for {want}, only {got} eligible classes on disk "
                "(names file entries need their class folder; numbered folders need a numeric class prefix)"
            )

    outs: list[Out] = []

    def make(
        src: SrcItem, source: str, mode: str, folder: str, kind: str, f: Folder | None, **kw: Any
    ) -> Out:
        topic = f"{src.dataset}/{src.cls}" if src.cls != POOL else f"pool:{src.dataset}"
        tags = (humanize(src.cls),) if src.cls != POOL else ()
        return Out(
            "", source, mode, folder, "", src, kind, topic, tags,
            f.kind if f else "none", f.keywords if f else (), f.origin if f else "none", **kw,
        )  # fmt: skip

    leftover: list[SrcItem] = []
    n_own_total = 0
    by_folder: dict[str, list[Out]] = {}
    for f in folders:
        items = classes[f.cls_key]
        n = take[f.cls_key[0]]
        own, rest = items[:n], items[n:]
        classes[f.cls_key] = rest
        f.n_own = len(own)
        n_own_total += len(own)
        by_folder[f.name] = [
            make(s, fs["name"], MODE_FOLDER, f.name, BASE, f, folder_correct=True) for s in own
        ]
    for key in sorted(classes):
        leftover.extend(classes[key])
    leftover = Stream(seed, "leftover").shuffled(leftover)

    def take_item(folder: Folder | None) -> SrcItem:
        """The next unused image; for an off-topic image of `folder`, one whose class keyword (folded) is none of the
        folder's keywords, so the key never has to say that the folder concept is present in a foreign image (F2)."""
        words = {fold(k) for k in folder.keywords} | {fold(humanize(folder.cls_key[1]))} if folder else set()
        for i, it in enumerate(leftover):
            if folder is None or (it.key != folder.cls_key and fold(humanize(it.cls)) not in words):
                return leftover.pop(i)
        raise SpecError("the public sets do not hold enough unused images for the planned counts")

    # off-topic images in each folder: from other topics or the defect pools
    ot = spec["off_topic"]
    for f in folders:
        st = Stream(seed, "off", f.name)
        for j in range(round(ot["share_per_folder"] * f.n_own)):
            from_pool = (
                pool_items and st.child("pool", str(j)).below(1_000_000) / 1_000_000 < ot["pool_share"]
            )
            src = pool_items.pop(0) if from_pool else take_item(f)
            by_folder[f.name].append(make(src, fs["name"], MODE_FOLDER, f.name, OFF, f, off_topic=True))
    n_folder_images = sum(len(v) for v in by_folder.values())

    # near-duplicate groups across folders
    nd = spec["near_duplicates"]
    originals = [(f.name, o) for f in folders for o in by_folder[f.name] if o.kind == BASE]
    n_groups = round(nd["share"] * n_own_total)
    copies: list[Out] = []
    for gi, (fname, orig) in enumerate(Stream(seed, "nd-select").sample(originals, n_groups)):
        st = Stream(seed, "nd", orig.src.item_id)
        gid = "nd-" + st.token(12)
        size = nd["group_size"][0] + st.below(nd["group_size"][1] - nd["group_size"][0] + 1)
        orig.group, orig.is_rep = gid, True
        others = [f for f in folders if f.name != fname]
        for j, dest in enumerate(st.child("dest").sample(others, size - 1)):
            t = nd["transforms"][(gi + j) % len(nd["transforms"])]
            c = make(
                orig.src, fs["name"], MODE_FOLDER, dest.name, COPY, dest, group=gid, copy_transform=dict(t)
            )
            c.topic, c.true_tags = orig.topic, orig.true_tags
            copies.append(c)

    # technical defects, as files of concept folders
    d = spec["defects"]
    for kind in sorted(d["shares"]):
        for j in range(round(d["shares"][kind] * n_folder_images)):
            dest = Stream(seed, "defect-dest", kind, str(j)).choice(folders)
            o = make(take_item(None), fs["name"], MODE_FOLDER, dest.name, DEFECT, dest, defect=kind)
            by_folder[dest.name].append(o)

    # free-style and root-level sources
    free = spec["layout"]["free_style_source"]
    subs = [f"sub-{Stream(seed, 'sub', str(i)).token(8)}" for i in range(free["subfolders"])]
    free_outs = [
        make(take_item(None), free["name"], MODE_FREE, subs[i % len(subs)], FREE, None)
        for i in range(free["images"])
    ]
    root = spec["layout"]["root_source"]
    root_outs: list[Out] = []
    for _ in range(root["images"]):
        src = pool_items.pop(0) if pool_items else take_item(None)
        root_outs.append(make(src, root["name"], MODE_FOLDER, "", ROOT, None))
    notes: dict[str, Any] = {
        "unused_pool_images": len(pool_items),
        "names_without_class": sorted(
            k
            for kind in ("translated", "ambiguous")
            for k in names[kind]
            if (k.split("/", 1)[0], k.split("/", 1)[1]) not in classes
        ),
        "folders": {
            k: sum(1 for f in folders if f.kind == k)
            for k in ("numbered", "plain", "translated", "ambiguous")
        },
    }

    outs = [o for v in by_folder.values() for o in v] + copies + free_outs + root_outs

    # ---- edit chains for the configured share of the non-gold images ------------------------------------------
    outs.sort(key=lambda o: (o.source_id, o.folder, o.src.item_id, o.kind, o.group or "", o.defect))
    for i, o in enumerate(outs):
        o.out_id = f"o{i:06d}"
        o.stem = Stream(seed, "name", o.out_id).token(12)
    aug = spec["augment"]
    pool_ids = [o.out_id for o in outs if o.kind in EDITABLE and o.group is None]
    # the share is of ALL non-gold files (decision 361); near-duplicate members and defect files are never edited
    n_edit = round(aug["share"] * len(outs))
    if n_edit > len(pool_ids):
        raise SpecError(
            f"augment.share {aug['share']} needs {n_edit} editable files, the plan has {len(pool_ids)} "
            "(near-duplicate members and technical defects are not edited); lower the shares"
        )
    for oid in Stream(seed, "edit-select").sample(pool_ids, n_edit):
        o = outs[int(oid[1:])]
        text = o.folder_keywords[0] if o.folder_keywords else o.src.dataset
        o.chain = plan_chain(aug, Stream(seed, "chain", oid), text)
    stems = [(o.source_id, o.folder, o.stem) for o in outs]
    if len(set(stems)) != len(stems):  # 48-bit tokens: a collision is possible in principle, never silently
        raise SpecError("file name collision in the plan; change the seed")
    return Plan(folders, outs, notes)


def metadata_files(spec: CorpusSpec, plan: Plan) -> dict[str, bytes]:
    """Concept text files and the mapping CSV of the folder source: relative path (below the crawl root) -> bytes.

    Written per side for the folders that hold at least one image on that side (a side's source root must not name a
    folder it does not contain). Needs `Out.side` set."""
    fs = spec["layout"]["folder_source"]
    sep = fs["keyword_separator"]
    files: dict[str, bytes] = {}
    sides = sorted({o.side for o in plan.outs})
    present = {(o.side, o.folder) for o in plan.outs if o.source_id == fs["name"]}
    for side in sides:
        base = spec.prefix(fs["name"], side)
        rows: list[list[str]] = []
        for f in sorted(plan.folders, key=lambda x: x.name):
            if (side, f.name) not in present:
                continue
            if f.origin == "text_file":
                files[f"{base}{f.name}/{fs['text_file_name']}"] = (
                    sep.join(f.keywords) + "\n" + f.description
                ).encode("utf-8")
            elif f.origin == "csv":
                rows.append([f.name, sep.join(f.keywords), f.description])
        if rows:
            buf = io.StringIO(newline="")
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(["folder", "keywords", "description"])
            w.writerows(rows)
            files[f"{base}{fs['csv_name']}"] = buf.getvalue().encode("utf-8")
    return files
