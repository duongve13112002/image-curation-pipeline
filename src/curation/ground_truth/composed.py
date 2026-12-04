"""`composed_crawl`: one simulated crawl built by chaining steps on one working copy (decision 86).

The user asked for one shuffled, augmented copy of the gold set that a pipeline run can process. The steps are the
building blocks of the single scenarios (merge folders, move images into wrong folders, split a folder, add
transformed near-duplicate copies, flatten some folders into a flat root), run in the order the profile lists them
on the result of the step before. The answer key describes the final tree: every row keeps its gold source
(`source_occurrence_id`) and its chain of steps is listed in `ground_truth_scenarios.steps`. The tags of a row come
only from what gold knows about the image's source folder and from the concept the image now sits under, exactly as
in the single scenarios; the key never claims more than gold supports.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .config import ScenarioSettings
from .gold import GoldFile, GoldFolder, read_verified
from .plan import (
    CONSTRUCTION_ONLY,
    GOLD_EXACT,
    GOLD_PARTIAL,
    KEEP,
    REJECT_NO_MATCH,
    Ctx,
    FolderOut,
    Item,
    Plan,
    Row,
    count_of,
    finish_opaque,
)
from .rng import NameSource, Stream
from .scenarios import SIDES, all_side_files, concept_out, skipped
from .transforms import TransformSkip, apply_transform

STEP_NAMES = ("merged_folders", "wrong_folder", "split_folder", "near_duplicates", "free_style_mix")


@dataclass(eq=False)  # identity, not value: two items with equal fields are still two images
class WItem:
    src: GoldFile
    src_folder: GoldFolder
    copy: bool = False
    group: str | None = None  # near_dup_group
    data: bytes | None = None
    ext: str | None = None
    order: int = 0
    chain: list[str] = field(default_factory=list)  # steps that moved, split, copied or flattened this item
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(eq=False)
class WFolder:
    name: str
    side: str
    origins: frozenset[str]  # gold folders whose concept this folder carries (a part keeps its origin's)
    keywords: tuple[str, ...]
    folds: frozenset[str]
    concept: FolderOut
    items: list[WItem]


@dataclass
class Work:
    folders: dict[str, WFolder]
    flat: list[WItem]
    part_names: NameSource
    ops: list[dict[str, Any]] = field(default_factory=list)
    transform_skipped: list[dict[str, str]] = field(default_factory=list)

    def live(self, side: str | None = None) -> list[WFolder]:
        """Non-empty folders in name order (optionally of one split side)."""
        return sorted(
            (f for f in self.folders.values() if f.items and (side is None or f.side == side)),
            key=lambda f: f.name,
        )


def _skip(work: Work, step: str, reason: str) -> bool:
    work.ops.append({"op": "chain_step", "step": step, "skipped": reason})
    return False


def _merge(ctx: Ctx, work: Work, p: Mapping[str, Any], stream: Stream) -> bool:
    m = p["folders_per_merge"]
    merges: list[dict[str, Any]] = []
    for side in SIDES:
        candidates = work.live(side)
        if len(candidates) >= m:
            group = stream.child("merge", side).sample(candidates, m)
            target = group[0]
            for b in group[1:]:
                for item in b.items:
                    item.chain.append("merged_folders")
                target.items.extend(b.items)
                del work.folders[b.name]
            merges.append({"into": target.name, "from": [b.name for b in group[1:]]})
    if not merges:
        return _skip(work, "merged_folders", f"no split side holds {m} folders")
    work.ops.append({"op": "chain_step", "step": "merged_folders", "merges": merges})
    return True


def _wrong(ctx: Ctx, work: Work, p: Mapping[str, Any], stream: Stream) -> bool:
    moved = 0
    for side in SIDES:
        folders = work.live(side)
        pool = [(f, i) for f in folders for i in f.items]
        if len(folders) < 2 or not pool:
            continue
        st = stream.child("wrong", side)
        for f, item in st.sample(pool, count_of(p["images_moved_fraction"], len(pool))):
            dest = st.choice([x for x in folders if x is not f])
            f.items.remove(item)
            dest.items.append(item)
            item.chain.append("wrong_folder")
            moved += 1
    if not moved:
        return _skip(work, "wrong_folder", "no split side holds two folders with images")
    work.ops.append({"op": "chain_step", "step": "wrong_folder", "images_moved": moved})
    return True


def _split(ctx: Ctx, work: Work, p: Mapping[str, Any], stream: Stream) -> bool:
    parts = p["parts"]
    done: list[str] = []
    for side in SIDES:
        eligible = [
            f
            for f in work.live(side)
            if (f.concept.concept_name is not None or f.concept.csv_metadata is not None)
            and len(f.items) >= parts
        ]
        if not eligible:
            continue
        f = stream.child("split", side).choice(eligible)
        new = [
            WFolder(work.part_names.next(), f.side, f.origins, f.keywords, f.folds, f.concept, [])
            for _ in range(parts)
        ]
        for i, item in enumerate(stream.child("deal", f.name).shuffled(f.items)):
            item.chain.append("split_folder")
            new[i % parts].items.append(item)
        del work.folders[f.name]
        work.folders.update({n.name: n for n in new})
        done.append(f.name)
    if not done:
        return _skip(work, "split_folder", f"no folder with a concept text file holds {parts} images")
    work.ops.append({"op": "chain_step", "step": "split_folder", "folders": done, "parts": parts})
    return True


def _near_duplicates(ctx: Ctx, work: Work, p: Mapping[str, Any], stream: Stream) -> bool:
    pool: list[tuple[WFolder | None, WItem]] = [(f, i) for f in work.live() for i in f.items if not i.copy]
    pool += [(None, i) for i in work.flat if not i.copy]
    if not pool:
        return _skip(work, "near_duplicates", "no image to copy")
    want = count_of(p["copies_fraction"], len(pool))
    tstream = stream.child("transform")
    counter = 0
    copied = 0
    for loc, item in stream.child("select").shuffled(pool):
        if copied >= want:
            break
        data = read_verified(item.src)
        side = ctx.split.side[item.src_folder.name]
        made = []
        try:
            for j in range(p["copies_per_image"]):
                t = p["transforms"][(counter + j) % len(p["transforms"])]
                dest = None if loc is None else tstream.choice(work.live(side))
                made.append((dest, *apply_transform(t.op, t.params, data, tstream)))
        except TransformSkip as exc:
            work.transform_skipped.append({"source": item.src.rel, "reason": str(exc)})
            continue
        counter += p["copies_per_image"]
        copied += 1
        gid = "nd-" + stream.child("group", item.src.rel).token(12)
        item.group = gid
        for j, (dest, out, ext, record) in enumerate(made, start=1):
            copy = WItem(
                item.src, item.src_folder, True, gid, out, ext, j, ["near_duplicates"], {"transform": record}
            )
            (work.flat if dest is None else dest.items).append(copy)
    if not copied:
        return _skip(work, "near_duplicates", "no image could be transformed")
    work.ops.append({"op": "chain_step", "step": "near_duplicates", "images_copied": copied})
    return True


def _flatten(ctx: Ctx, work: Work, p: Mapping[str, Any], stream: Stream) -> bool:
    live = work.live()
    if not live:
        return _skip(work, "free_style_mix", "no folder with images")
    chosen = stream.sample(live, count_of(p["folders_fraction"], len(live)))
    for f in chosen:
        for item in f.items:
            item.chain.append("free_style_mix")
        work.flat.extend(f.items)
        del work.folders[f.name]
    work.ops.append({"op": "chain_step", "step": "free_style_mix", "folders": sorted(f.name for f in chosen)})
    return True


STEPS = {
    "merged_folders": _merge,
    "wrong_folder": _wrong,
    "split_folder": _split,
    "near_duplicates": _near_duplicates,
    "free_style_mix": _flatten,
}


def _row(ctx: Ctx, item: WItem, folder: WFolder | None) -> Row:
    src = item.src_folder
    fold = ctx.settings.folder_mode.compare.fold
    undecided = (
        item.copy or item.group is not None
    )  # the representative of a near-duplicate group is the pipeline's
    foreign = folder is not None and src.name not in folder.origins
    if folder is None:  # the flat root: no concept is known to the pipeline
        certainty = CONSTRUCTION_ONLY if item.copy else GOLD_PARTIAL
    else:
        certainty = CONSTRUCTION_ONLY if item.copy else GOLD_PARTIAL if foreign else GOLD_EXACT
    return Row(
        source_rel=item.src.rel,
        expected_outcome=None if undecided or foreign else KEEP,
        forbidden=REJECT_NO_MATCH if folder is not None and foreign and src.folds & folder.folds else (),
        expected=() if folder is None else src.keywords,
        known=src.keywords,
        unknown=tuple(k for k in folder.keywords if fold(k) not in src.folds)
        if folder is not None and foreign
        else (),
        certainty=certainty,
        side=ctx.split.side[src.name],
        split_group=ctx.split.group[src.name],
        mixed_folder=folder is not None
        and any(i.src_folder.name not in folder.origins for i in folder.items),
        near_dup_group=item.group,
    )


def composed_crawl(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    work = Work(
        {
            f.name: WFolder(
                f.name,
                ctx.split.side[f.name],
                frozenset({f.name}),
                f.keywords,
                f.folds,
                concept_out(f),
                [WItem(img, f) for img in f.images],
            )
            for f in ctx.folders
            if f.images
        },
        [],
        NameSource(stream.child("part-names"), 12),
    )
    changed = [STEPS[step](ctx, work, s.params, stream.child("step", step)) for step in s.params["steps"]]
    if not any(changed):
        return skipped("no step of the chain found structure in the gold set")
    items: list[Item] = []
    placed: list[tuple[WFolder | None, WItem]] = [(f, i) for f in work.live() for i in f.items]
    placed += [(None, i) for i in work.flat]
    for folder, w in placed:
        items.append(
            Item(
                w.src,
                folder.name if folder else "",
                _row(ctx, w, folder),
                "transform_copy" if w.copy else "copy",
                order=w.order,
                data=w.data,
                ext=w.ext,
                detail={"chain": w.chain, **w.detail},
            )
        )
    folders = {f.name: f.concept for f in work.live()}
    return finish_opaque(
        stream,
        items,
        folders,
        folder_mode=ctx.settings.folder_mode,
        mixed_folders=set(),
        omitted=all_side_files(ctx.folders),
        ops=work.ops,
        report={
            "steps": list(s.params["steps"]),
            "transform_skipped": work.transform_skipped,
            "images": len(items),
        },
    )
