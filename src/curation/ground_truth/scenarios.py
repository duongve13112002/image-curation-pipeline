"""The scenarios of docs/stages/G-ground-truth.md as pure plan functions: structure and seed in, `Plan` out.

Selection uses gold structure only (folder layout, concept files, keyword sets through hash-map indexes) and the
seeded stream; no keyword text rule, no model, no all-pairs search (S36, R-032). An operation combines only folders
of one split side. An instance that finds no structure returns a plan with `skipped_reason` (not a failure).
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
from collections.abc import Callable, Collection, Sequence
from typing import Any

from .config import BASELINE, DEFECT_LEVELS, Defect, ScenarioSettings
from .errors import BuildError
from .gold import GoldFile, GoldFolder, read_verified
from .keywords import folder_keyword_parse, folder_keywords, render_concept_text
from .plan import (
    CONSTRUCTION_ONLY,
    GOLD_EXACT,
    GOLD_PARTIAL,
    OPAQUE_HEX_DIGITS,
    REFERENCE,
    Ctx,
    DefectLabel,
    Entry,
    FolderOut,
    Item,
    Plan,
    Row,
    count_of,
    csv_metadata_entry,
    finish_opaque,
    foreign_row,
    non_image_row,
    own_row,
)
from .rng import NameSource, Stream
from .split import DEV, TEST, FolderUnit, components_of
from .transforms import TransformSkip, apply_transform

SIDES = (DEV, TEST)
RowFn = Callable[[GoldFolder, GoldFile], Row]


def skipped(reason: str) -> Plan:
    return Plan(skipped_reason=reason)


def units_of(folders: Sequence[GoldFolder]) -> list[FolderUnit]:
    return [
        FolderUnit(f.name, f.folds, len(f.images), frozenset(i.sha256 for i in f.images)) for f in folders
    ]


def concept_out(folder: GoldFolder) -> FolderOut:
    if folder.concept_file is None:
        return FolderOut(
            csv_metadata=(folder.keywords, folder.description)
            if folder.keywords_source == "csv"
            or (folder.keywords_source == "folder_name" and folder.description)
            else None
        )
    return FolderOut(folder.concept_file.name, folder.concept_file)


def all_side_files(folders: Sequence[GoldFolder]) -> list[GoldFile]:
    return [s for f in folders for v in f.sides.values() for s in v] + [o for f in folders for o in f.orphans]


# ---- scenarios that keep the gold layout and names (side files and orphans travel, verbatim) -----------------
def plain_plan(
    ctx: Ctx,
    folders: Sequence[GoldFolder],
    *,
    row_fn: RowFn | None = None,
    drop_concept: Collection[str] = (),
    extra: Sequence[Entry] = (),
    report: dict[str, Any] | None = None,
    ops: Sequence[dict[str, Any]] = (),
) -> Plan:
    """Copy whole folders under their gold names; names and layout are unchanged, so nothing can leak."""
    plan = Plan(report=report or {}, ops=list(ops))
    for folder in folders:
        for img in folder.images:
            row = row_fn(folder, img) if row_fn else own_row(ctx, folder, img)
            plan.entries.append(Entry(f"{folder.name}/{img.name}", "image", img, None, row))
            for side in folder.sides.get(img.name, ()):
                plan.entries.append(
                    Entry(f"{folder.name}/{side.name}", "side", side, None, non_image_row(ctx, folder, side))
                )
        for orphan in folder.orphans:
            plan.entries.append(
                Entry(
                    f"{folder.name}/{orphan.name}", "orphan", orphan, None, non_image_row(ctx, folder, orphan)
                )
            )
        kept = folder.concept_file is not None and folder.name not in drop_concept
        if kept and folder.concept_file is not None:
            plan.entries.append(
                Entry(f"{folder.name}/{folder.concept_file.name}", "concept", folder.concept_file)
            )
        plan.ops.append(
            {"op": "copy_folder", "folder": folder.name, "images": len(folder.images), "concept_file": kept}
        )
    plan.entries.extend(extra)
    csv_rows = {
        folder.name: (folder.keywords, folder.description)
        for folder in folders
        if (
            folder.keywords_source == "csv"
            or (folder.keywords_source == "folder_name" and folder.description)
        )
        and folder.name not in drop_concept
    }
    if csv_rows and not any(entry.role == "csv" for entry in extra):
        plan.entries.append(csv_metadata_entry(ctx.settings.folder_mode, csv_rows))
    return plan


def gold_baseline(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    return plain_plan(ctx, ctx.folders)


def no_text_file(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    eligible = [f for f in ctx.folders if f.concept_file is not None]
    if not eligible:
        return skipped("no gold folder has a concept text file")
    k = min(len(eligible), count_of(s.params["folders_fraction"], len(ctx.folders)))
    chosen = {f.name for f in stream.sample(eligible, k)}

    def row_fn(folder: GoldFolder, img: GoldFile) -> Row:
        row = own_row(ctx, folder, img)
        if folder.name in chosen:
            fm = ctx.settings.folder_mode
            row = dataclasses.replace(
                row, expected=folder_keywords(folder.name, fm.folder_name_format, fm.separator, fm.compare)
            )
        return row

    return plain_plan(
        ctx,
        ctx.folders,
        row_fn=row_fn,
        drop_concept=chosen,
        report={
            "folders_without_text_file": sorted(chosen),
            "folder_keyword_fallbacks": {
                name: list(parsed.problems)
                for name in sorted(chosen)
                if (
                    parsed := folder_keyword_parse(
                        name,
                        ctx.settings.folder_mode.folder_name_format,
                        ctx.settings.folder_mode.separator,
                        ctx.settings.folder_mode.compare,
                    )
                ).problems
            },
        },
        ops=[{"op": "remove_concept_file", "folder": n} for n in sorted(chosen)],
    )


def csv_mapping(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    fm = ctx.settings.folder_mode
    if not fm.csv_name_column_enabled:
        raise BuildError("csv_mapping needs input.folder_mode.concept_csv.name_column_enabled to be true")
    k = count_of(s.params["folders_fraction"], len(ctx.folders))
    chosen = sorted(f.name for f in stream.sample(list(ctx.folders), k))
    width = max(fm.csv_folder_column, fm.csv_name_column, fm.csv_description_column)

    def line(folder: str, keywords: str, description: str) -> list[str]:
        cells = [""] * width
        cells[fm.csv_folder_column - 1] = folder
        cells[fm.csv_name_column - 1] = keywords
        cells[fm.csv_description_column - 1] = description
        return cells

    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    if fm.csv_header:  # the header text is ignored by position (S3 reads columns by index)
        writer.writerow(line("folder", "keywords", "description"))
    csv_folders = sorted(
        set(chosen)
        | {
            f.name
            for f in ctx.folders
            if f.keywords_source == "csv" or (f.keywords_source == "folder_name" and f.description)
        }
    )
    for name in csv_folders:
        folder = ctx.gold.folder(name)
        writer.writerow(line(name, fm.separator.join(folder.keywords), folder.description))
    csv_entry = Entry(fm.csv_name, "csv", None, buf.getvalue().encode(fm.csv_encoding))
    drop = set() if s.params["write_text_files"] else set(chosen)
    return plain_plan(
        ctx,
        ctx.folders,
        drop_concept=drop,
        extra=[csv_entry],
        report={"folders_in_csv": chosen, "text_files_written": s.params["write_text_files"]},
        ops=[{"op": "write_csv_row", "folder": n} for n in chosen],
    )


def shared_keyword_folders(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    shared = [
        n for comp in components_of(units_of(ctx.folders), content=False) if len(comp) > 1 for n in comp
    ]
    if not shared:
        return skipped("no two gold folders share a keyword")
    folders = [ctx.gold.folder(n) for n in sorted(shared)]
    distinct = {k for f in folders for k in f.folds}
    return plain_plan(
        ctx, folders, report={"folders": sorted(shared), "distinct_keyword_texts": len(distinct)}
    )


# ---- scenarios with opaque names -----------------------------------------------------------------------------
def free_style_mix(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    k = count_of(s.params["folders_fraction"], len(ctx.folders))
    chosen = sorted(stream.sample(list(ctx.folders), k), key=lambda f: f.name)
    items: list[Item] = []
    for folder in chosen:
        for img in folder.images:  # expected_tags is empty: no concept is known to the pipeline in free-style
            row = dataclasses.replace(own_row(ctx, folder, img, certainty=GOLD_PARTIAL), expected=())
            items.append(Item(img, "", row, "flat_copy"))
    return finish_opaque(
        stream,
        items,
        {},
        folder_mode=ctx.settings.folder_mode,
        mixed_folders=set(),
        omitted=all_side_files(chosen),
        ops=[],
        report={"folders": [f.name for f in chosen]},
    )


def _folders_out(ctx: Ctx, names: Sequence[str]) -> dict[str, FolderOut]:
    return {n: concept_out(ctx.gold.folder(n)) for n in names if ctx.gold.folder(n).images}


def merged_folders(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    m = s.params["folders_per_merge"]
    merges: list[tuple[GoldFolder, list[GoldFolder]]] = []
    for side in SIDES:
        candidates = ctx.side_folders(side)
        if len(candidates) >= m:
            group = stream.child("merge", side).sample(candidates, m)
            merges.append((group[0], group[1:]))
    if not merges:
        return skipped(f"no split side holds {m} folders")
    target = {b.name: a for a, bs in merges for b in bs}
    items: list[Item] = []
    for f in ctx.folders:
        t = target.get(f.name)
        for img in f.images:
            if t is None:
                items.append(Item(img, f.name, own_row(ctx, f, img), "copy"))
            else:
                items.append(Item(img, t.name, foreign_row(ctx, f, t, img), "move"))
    gone = set(target)
    return finish_opaque(
        stream,
        items,
        _folders_out(ctx, [f.name for f in ctx.folders if f.name not in gone]),
        folder_mode=ctx.settings.folder_mode,
        mixed_folders={a.name for a, _ in merges},
        omitted=all_side_files(ctx.folders),
        ops=[{"op": "merge", "into": a.name, "from": [b.name for b in bs]} for a, bs in merges],
        report={"merges": [{"into": a.name, "from": [b.name for b in bs]} for a, bs in merges]},
    )


def wrong_folder(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    moves: dict[str, GoldFolder] = {}  # gold image rel -> receiving folder
    for side in SIDES:
        folders = ctx.side_folders(side)
        pool = [(f, img) for f in folders for img in f.images]
        if len(folders) < 2 or not pool:
            continue
        st = stream.child("wrong", side)
        for f, img in st.sample(pool, count_of(s.params["images_moved_fraction"], len(pool))):
            moves[img.rel] = st.choice([x for x in folders if x.name != f.name])
    if not moves:
        return skipped("no split side holds two folders with images")
    items = []
    for f in ctx.folders:
        for img in f.images:
            dest = moves.get(img.rel)
            items.append(
                Item(img, dest.name, foreign_row(ctx, f, dest, img), "move")
                if dest
                else Item(img, f.name, own_row(ctx, f, img), "copy")
            )
    return finish_opaque(
        stream,
        items,
        _folders_out(ctx, [f.name for f in ctx.folders]),
        folder_mode=ctx.settings.folder_mode,
        mixed_folders={d.name for d in moves.values()},
        omitted=all_side_files(ctx.folders),
        ops=[],
        report={"images_moved": len(moves)},
    )


def split_folder(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    parts = s.params["parts"]
    picked: list[GoldFolder] = []
    for side in SIDES:
        eligible = [
            f
            for f in ctx.side_folders(side)
            if (f.concept_file is not None or f.keywords_source == "csv" or f.description)
            and len(f.images) >= parts
        ]
        if eligible:
            picked.append(stream.child("split", side).choice(eligible))
    if not picked:
        return skipped(f"no gold folder with a concept text file holds {parts} images")
    names = NameSource(stream.child("part-names"), 12)
    items: list[Item] = []
    folders = _folders_out(ctx, [f.name for f in ctx.folders if f not in picked])
    report: list[dict[str, Any]] = []
    for f in picked:
        part_names = [names.next() for _ in range(parts)]
        for p in part_names:
            folders[p] = concept_out(f)
        for i, img in enumerate(stream.child("deal", f.name).shuffled(f.images)):
            items.append(
                Item(
                    img, part_names[i % parts], own_row(ctx, f, img), "split_part", detail={"part": i % parts}
                )
            )
        report.append({"folder": f.name, "parts": parts})
    for f in ctx.folders:
        if f not in picked:
            items.extend(Item(img, f.name, own_row(ctx, f, img), "copy") for img in f.images)
    return finish_opaque(
        stream,
        items,
        folders,
        folder_mode=ctx.settings.folder_mode,
        mixed_folders=set(),
        omitted=all_side_files(ctx.folders),
        ops=[{"op": "split_folder", "folder": r["folder"], "parts": parts} for r in report],
        report={"split": report},
    )


def near_duplicates(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    p = s.params
    transforms = p["transforms"]
    pool = [(f, img) for f in ctx.folders for img in f.images]
    if not pool:
        return skipped("the gold set holds no image")
    want = count_of(p["copies_fraction"], len(pool))
    tstream = stream.child("transform")
    originals = {img.rel: Item(img, f.name, own_row(ctx, f, img), "copy") for f, img in pool}
    items: list[Item] = []
    copied: set[str] = set()
    skipped_sources: list[dict[str, str]] = []
    counter = 0
    mixed: set[str] = set()
    for f, img in stream.child("select").shuffled(pool):
        if len(copied) >= want:
            break
        data = read_verified(img)
        made = []
        try:
            for j in range(p["copies_per_image"]):
                t = transforms[(counter + j) % len(transforms)]
                dest = tstream.choice(ctx.side_folders(ctx.split.side[f.name]))
                made.append((dest, *apply_transform(t.op, t.params, data, tstream)))
        except TransformSkip as exc:
            skipped_sources.append({"source": img.rel, "reason": str(exc)})
            continue
        counter += p["copies_per_image"]
        copied.add(img.rel)
        gid = "nd-" + stream.child("group", img.rel).token(12)
        original = originals[img.rel]
        original.row.near_dup_group, original.row.expected_outcome = gid, None
        for j, (dest, out, ext, record) in enumerate(made, start=1):
            row = foreign_row(ctx, f, dest, img, certainty=CONSTRUCTION_ONLY)
            if dest.name == f.name:  # a copy beside its original: nothing foreign about its place
                row = dataclasses.replace(
                    own_row(ctx, f, img, certainty=CONSTRUCTION_ONLY), expected_outcome=None
                )
            else:
                mixed.add(dest.name)
            row.near_dup_group = gid
            items.append(
                Item(
                    img,
                    dest.name,
                    row,
                    "transform_copy",
                    order=j,
                    data=out,
                    ext=ext,
                    detail={"near_dup_group": gid, "transform": record},
                )
            )
    if not copied:
        return skipped("no image could be transformed")
    return finish_opaque(
        stream,
        [*originals.values(), *items],
        _folders_out(ctx, [f.name for f in ctx.folders]),
        folder_mode=ctx.settings.folder_mode,
        mixed_folders=mixed,
        omitted=all_side_files(ctx.folders),
        ops=[],
        report={"images_copied": len(copied), "transform_skipped": skipped_sources},
    )


NONE_LEVEL = (
    "none"  # protocol-bound: the level of a field the file does not show (`teacher_label.v0` vocabulary)
)


def defect_positives(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    """Labelled defect copies (T-SYNTH, decision 221). `images_fraction` of the gold images each give the untouched
    file (a negative for every defect field) and one copy per configured defect entry (a positive for that entry's
    field only, with the profile's level). Labels come from provenance: the op, its parameters and the seed. The
    crawl is flat with opaque names (no answer leak); a copy keeps the split side of its source image, so no
    pair straddles dev and test. There are no `labels_gt` rows: gold is not extended by a synthetic label (R-007)."""
    defects = s.params["defects"]
    pool = [(f, img) for f in ctx.folders for img in f.images]
    if not pool:
        return skipped("the gold set holds no image")
    want = count_of(s.params["images_fraction"], len(pool))
    names = NameSource(stream.child("names"), OPAQUE_HEX_DIGITS)
    made: list[
        tuple[str, int, str, Entry]
    ] = []  # (source rel, order, extension, entry) before names are drawn
    skipped_sources: list[dict[str, str]] = []
    chosen = 0
    for f, img in stream.child("select").shuffled(pool):
        if chosen >= want:
            break
        data = read_verified(img)
        side, group = ctx.split.side[f.name], ctx.split.group[f.name]
        copies: list[tuple[int, Defect, bytes, str, dict[str, Any]]] = []
        try:
            for j, d in enumerate(defects):
                out, ext, record = apply_transform(
                    d.op, d.params, data, stream.child("defect", img.rel, str(j))
                )
                copies.append((j, d, out, ext, record))
        except TransformSkip as exc:
            skipped_sources.append({"source": img.rel, "reason": str(exc)})
            continue
        chosen += 1
        base = {"source": img.rel, "stream": "defect"}
        negatives = tuple(
            DefectLabel(
                field,
                NONE_LEVEL,
                None,
                {**base, "op": "none", "note": "the untouched gold file"},
                img.rel,
                side,
                group,
            )
            for field in DEFECT_LEVELS
        )
        made.append((img.rel, 0, img.suffix, Entry("", "image", img, None, None, negatives)))
        for j, d, out, ext, record in copies:
            strength = json.dumps({"op": d.op, **d.params}, sort_keys=True, ensure_ascii=False)
            label = DefectLabel(
                d.field,
                d.level,
                strength,
                {**base, "defect_index": j, "transform": record},
                img.rel,
                side,
                group,
            )
            made.append((img.rel, j + 1, ext, Entry("", "image", None, out, None, (label,))))
    if not chosen:
        return skipped("no image could be transformed")
    plan = Plan(report={"images_used": chosen, "transform_skipped": skipped_sources})
    for rel, order, ext, entry in sorted(made, key=lambda m: (m[0], m[1])):
        entry.dest = f"{names.next()}{ext}"
        plan.entries.append(entry)
        plan.ops.append({"op": "defect_copy" if order else "original", "source": rel, "dest": entry.dest})
    return plan


def composite_receives_single(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    fold = ctx.settings.folder_mode.compare.fold
    moves: dict[str, GoldFolder] = {}
    pairs_report: list[dict[str, str]] = []
    for side in SIDES:
        folders = ctx.side_folders(side)
        composites_with: dict[
            str, list[GoldFolder]
        ] = {}  # keyword -> composite folders holding it (hash map)
        for c in folders:
            if len(c.keywords) >= 2:
                for k in c.folds:
                    composites_with.setdefault(k, []).append(c)
        pairs = [
            (single, c)
            for single in folders
            if len(single.keywords) == 1 and single.images
            for c in composites_with.get(fold(single.keywords[0]), [])
        ]
        if not pairs:
            continue
        single, comp = stream.child("receives", side).choice(pairs)
        st = stream.child("moved", side)
        for img in st.sample(single.images, count_of(s.params["images_moved_fraction"], len(single.images))):
            moves[img.rel] = comp
        pairs_report.append({"single": single.name, "composite": comp.name})
    if not moves:
        return skipped("no single-keyword folder lies inside a composite folder's keywords")
    items = []
    for f in ctx.folders:
        for img in f.images:
            dest = moves.get(img.rel)
            items.append(
                Item(img, dest.name, foreign_row(ctx, f, dest, img), "move")
                if dest
                else Item(img, f.name, own_row(ctx, f, img), "copy")
            )
    return finish_opaque(
        stream,
        items,
        _folders_out(ctx, [f.name for f in ctx.folders]),
        folder_mode=ctx.settings.folder_mode,
        mixed_folders={d.name for d in moves.values()},
        omitted=all_side_files(ctx.folders),
        ops=[],
        report={"pairs": pairs_report, "images_moved": len(moves)},
    )


def composite_split_by_keyword(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    fm = ctx.settings.folder_mode
    picked: list[GoldFolder] = []
    for side in SIDES:
        eligible = [
            f
            for f in ctx.side_folders(side)
            if len(f.keywords) >= 2
            and (f.concept_text is not None or f.keywords_source == "csv")
            and len(f.images) >= len(f.keywords)
        ]
        if eligible:
            picked.append(stream.child("composite", side).choice(eligible))
    if not picked:
        return skipped("no composite folder with a text file holds one image per keyword")
    names = NameSource(stream.child("part-names"), 12)
    folders = _folders_out(ctx, [f.name for f in ctx.folders if f not in picked])
    items: list[Item] = []
    for f in picked:
        part_names = [names.next() for _ in f.keywords]
        for p, keyword in zip(part_names, f.keywords, strict=True):
            if f.keywords_source == "csv":
                folders[p] = FolderOut(csv_metadata=((keyword,), f.description))
            else:
                assert f.concept_file is not None and f.concept_text is not None
                data = render_concept_text(keyword, f.concept_text, fm.text_encoding)
                folders[p] = FolderOut(f.concept_file.name, None, data)
        for i, img in enumerate(stream.child("deal", f.name).shuffled(f.images)):
            k = i % len(f.keywords)
            row = dataclasses.replace(own_row(ctx, f, img), expected=(f.keywords[k],))
            items.append(Item(img, part_names[k], row, "split_by_keyword", detail={"keyword_index": k}))
    for f in ctx.folders:
        if f not in picked:
            items.extend(Item(img, f.name, own_row(ctx, f, img), "copy") for img in f.images)
    return finish_opaque(
        stream,
        items,
        folders,
        folder_mode=ctx.settings.folder_mode,
        mixed_folders=set(),
        omitted=all_side_files(ctx.folders),
        ops=[{"op": "split_by_keyword", "folder": f.name, "keywords": len(f.keywords)} for f in picked],
        report={"composites": [f.name for f in picked]},
    )


# ---- T-REFINFO B5: reference images of a scenario (decisions 273-276; R-007, R-011, R-013) -------------------------
def _eligible_reference(entry: Entry) -> bool:
    """An untouched gold image that is a known member of its crawl folder (an own row, certainty `gold_exact`; a
    near-duplicate original keeps it): only such an image may become a trusted reference of that folder. Moved,
    foreign, free-style, transformed and defect files never do."""
    return (
        entry.role == "image"
        and entry.source is not None
        and entry.data is None
        and not entry.defects
        and entry.row is not None
        and entry.row.certainty == GOLD_EXACT
        and "/" in entry.dest  # a root image of a flat crawl has no concept folder to hold references
    )


def _derived_from(entry: Entry, gold_sha: dict[str, str]) -> set[str]:
    """Every content id (gold SHA-256) an entry's bytes are or derive from: its own bytes, the gold image of its row
    (copies and transforms) and of its defect labels."""
    out: set[str] = set()
    if entry.source is not None:
        out.add(entry.source.sha256)
    if entry.data is not None:
        out.add(hashlib.sha256(entry.data).hexdigest())
    rels = ([entry.row.source_rel] if entry.row is not None else []) + [d.source_rel for d in entry.defects]
    out.update(gold_sha[r] for r in rels if r in gold_sha)
    return out


def with_references(ctx: Ctx, plan: Plan, count: int, stream: Stream) -> Plan:
    """Move `count` eligible images of every crawl folder into `<folder>/<reference_folder.name>/` (seeded per folder by
    `stream`), as entries of role `reference` with no row, then drop every other entry whose content is, or derives
    from, a chosen reference: all folders, copies, transforms and defect files of the scenario (no row may score a
    reference against itself). A folder with no more than `count` eligible images gets no reference folder (it keeps
    its rows; R-001) and is listed in the report under `reference_short_folders`."""
    if plan.skipped_reason is not None:
        return plan
    name = ctx.settings.folder_mode.reference.name
    gold_sha = {img.rel: img.sha256 for f in ctx.folders for img in f.images}
    by_folder: dict[str, list[int]] = {}
    for i, entry in enumerate(plan.entries):
        if _eligible_reference(entry):
            by_folder.setdefault(entry.dest.rpartition("/")[0], []).append(i)
    chosen: dict[int, str] = {}  # entry index -> reference destination
    short: list[str] = []
    # byte-identical gold images are one candidate (the first in folder and name order): S2 embeds one vector per content
    # id, so two chosen copies would list one reference more than is embedded (T-P3BATCH2 item 9). The other copies keep
    # their rows unless their content is chosen (the ban below)
    seen_content: set[str] = set()
    duplicates = 0
    for folder in sorted(by_folder):
        idx = []
        for i in sorted(by_folder[folder], key=lambda i: plan.entries[i].dest):
            source = plan.entries[i].source
            assert source is not None  # `_eligible_reference`
            if source.sha256 in seen_content:
                duplicates += 1
                continue
            seen_content.add(source.sha256)
            idx.append(i)
        if len(idx) <= count:
            short.append(folder)
            continue
        for i in stream.child(REFERENCE, folder).sample(idx, count):
            chosen[i] = f"{folder}/{name}/{plan.entries[i].dest.rpartition('/')[2]}"
    banned = {sha for i in chosen for sha in _derived_from(plan.entries[i], gold_sha)}
    out = Plan(ops=list(plan.ops), report=dict(plan.report), skipped_reason=plan.skipped_reason)
    removed = 0
    for i, entry in enumerate(plan.entries):
        if i in chosen:
            assert entry.source is not None
            out.entries.append(Entry(chosen[i], REFERENCE, entry.source))
            out.ops.append({"op": "reference", "source": entry.source.rel, "dest": chosen[i]})
        elif (entry.row is not None or entry.defects) and _derived_from(entry, gold_sha) & banned:
            removed += 1
            out.ops.append({"op": "omit_reference_content", "dest": entry.dest})
        else:
            out.entries.append(entry)
    out.report["references"] = {
        "per_folder": count,
        "folders": len({d.rpartition("/")[0].rpartition("/")[0] for d in chosen.values()}),
        "images": len(chosen),
        "rows_removed": removed,
        "reference_short_folders": short,
        "reference_duplicates_dropped": duplicates,
        # decision 290: a scenario that asked for references and got none is reported, never refused
        **(
            {
                "warning": f"reference_images={count} selected no reference: no folder has more than {count} "
                "eligible images, so this scenario measures no reference behaviour"
            }
            if not chosen
            else {}
        ),
    }
    return out


def _composed(ctx: Ctx, s: ScenarioSettings, stream: Stream) -> Plan:
    from .composed import composed_crawl  # local import: composed.py builds on this module

    return composed_crawl(ctx, s, stream)


SCENARIO_FUNCS: dict[str, Callable[[Ctx, ScenarioSettings, Stream], Plan]] = {
    "composed_crawl": _composed,
    BASELINE: gold_baseline,
    "merged_folders": merged_folders,
    "wrong_folder": wrong_folder,
    "split_folder": split_folder,
    "near_duplicates": near_duplicates,
    "no_text_file": no_text_file,
    "csv_mapping": csv_mapping,
    "free_style_mix": free_style_mix,
    "composite_receives_single": composite_receives_single,
    "composite_split_by_keyword": composite_split_by_keyword,
    "shared_keyword_folders": shared_keyword_folders,
    "defect_positives": defect_positives,
}
