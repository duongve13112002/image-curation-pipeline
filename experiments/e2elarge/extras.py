"""Calibration-only extra items (T-E2EX, decisions 365, 367): a small folder-mode source whose images are MISPLACED into
another folder of the same source, so the VLM calibration gets the pairs the corpus has too few of.

Why: the VLM fit needs `ground_truth.min_items_per_class` items in each class of each split for every request kind. A
misplaced image yields an own-absent request (the host folder's concept), a host-keyword-absent request (each keyword of
the host folder) and, when the router offers the image's true folder, a candidate-present request. The corpus held 29/4
candidate-present and 24/10 keyword-absent (dev/test) rows, so the kinds stayed below the floor.

Design (every number is a validated value of the extras spec; legacy specs omit the paired merged keys):
- a SEPARATE spec and output root: the main corpus spec, its digest and its build are untouched; the extras read the main
  spec (`base_spec`) for the public sets, names file, storage and layout, and its built label table for what is used;
- images are unused public-set items of the classes the folders stand for; an item the corpus uses, or whose bytes equal a
  used item's bytes on EITHER side, is never taken (`verify_unique` re-checks the finished table);
- the whole source sits on ONE side, the spec's `side`: `calibration` (the T-E2EX builds) or `held_out` (T-KWHOLD,
  decisions 549, 565, 570: a fresh test set of never-seen public items; every row is `test` in its key, none is `dev`);
- `used_inputs` (T-KWHOLD) lists more earlier builds whose items are used too: a label table (item ids and file hashes,
  gold rows by hash) or a content-id column (file hashes only, e.g. the S1 export of a run root); an item of any of them,
  by item id or by file sha256, is never taken, and the build reports both overlap counts (they must be 0);
- dev/test is an explicit balanced split (`split.assign_split`, systematic per stratum, so a stratum of n units gives
  floor or ceil of `dev_share * n` dev units): test is the binding side of the floor, so the share is a spec value;
- `plan_extras_report` counts the expected pairs per kind, class and split from the key alone (no model, no call, no image
  read); the candidate-present count is an upper bound (it needs the router to offer the true folder).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import yaml

from curation.fit.pairs import label_concept, label_keyword, own_wrong_folder, truth_of
from curation.fspath import resolve
from curation.ground_truth.build import FILES_FILE, LABELS_FILE, REPORT_FILE, SCENARIOS_FILE, STAGE
from curation.ground_truth.rng import Stream
from curation.ground_truth.tables import FILES_SCHEMA, LABELS_SCHEMA, SCENARIOS_SCHEMA, make_table
from curation.storage import shard_id_for

from .label_table import (
    KEY_INDEX,
    expectation,
    key_label_row,
    open_key_store,
    write_label_table,
)
from .layout import (
    BASE,
    MODE_FOLDER,
    OFF,
    Folder,
    Out,
    Plan,
    _folder_meta,
    _weighted_origin,
    load_names,
    metadata_files,
)
from .realize import _dims, atomic_write
from .sources import SrcItem, discover_set, fold, humanize
from .spec import (
    NAMING_KINDS,
    SOURCE_KINDS,
    CorpusSpec,
    SpecError,
    inside,
    load_spec,
    v_enum,
    v_float,
    v_int,
    v_obj,
    v_str,
    v_suffix,
    v_weights,
)
from .split import CALIBRATION, DEV, FIT_LABEL, HELD_OUT, TEST, assign_split

LABEL_FILE, REPORT = "label_table.parquet", "build_report.json"
SIDES = (CALIBRATION, HELD_OUT)  # protocol-bound: the two sides of the corpus (`split.py`)
USED_LABEL_TABLE, USED_CONTENT_IDS = (
    "label_table",
    "content_ids",
)  # protocol-bound: the kinds of `used_inputs` entries
LABEL_TABLE_COLUMNS = ("source_item_id", "sha256", "is_gold_copy")  # artifact-bound: the label table's schema
_HEX64 = frozenset("0123456789abcdef")
# artifact-bound: the spec keys a calibration build of T-E2EX did not have; left out of the digest while they hold the
# value those builds mean (calibration, no more used inputs), so `data/e2elarge-x2/build_state.json` still matches
_DIGEST_STABLE = {"side": CALIBRATION, "used_inputs": []}
KINDS = (
    "own",
    "keyword",
    "candidate",
)  # protocol-bound: the VLM request kinds of `vlm.stage.calibration_kinds`
CLASSES = ("present", "absent")


def v_name(value: Any, path: str) -> str:
    """A source name: a non-empty, path-safe string (it becomes a folder and a source id)."""
    text = v_suffix(value, path)
    if not text:
        raise SpecError(f"{path}: must be a non-empty string without separators or blanks")
    return text


_DEV_SHARE = v_float(0.01, 0.99)


def v_dev_share(value: Any, path: str) -> float | None:
    """null (the held-out side has no dev rows) or a share in [0.01, 0.99]; which one the side needs is checked after."""
    return None if value is None else _DEV_SHARE(value, path)


def v_used_inputs(value: Any, path: str) -> list[dict[str, Any]]:
    """A list of `{kind, path, column}`: `label_table` (column null: the label table's own columns) or `content_ids`
    (column: the name of a column of file sha256 values, bare or `sha256:`-prefixed). No entry twice."""
    if not isinstance(value, list):
        raise SpecError(f"{path}: must be a list (empty for none)")
    check = v_obj(
        {"kind": v_enum(USED_LABEL_TABLE, USED_CONTENT_IDS), "path": v_str, "column": lambda v, p: v}
    )
    out: list[dict[str, Any]] = []
    for i, item in enumerate(value):
        got = check(item, f"{path}[{i}]")
        if got["kind"] == USED_LABEL_TABLE and got["column"] is not None:
            raise SpecError(f"{path}[{i}].column: must be null for a label_table (its columns are fixed)")
        if got["kind"] == USED_CONTENT_IDS:
            got["column"] = v_str(got["column"], f"{path}[{i}].column")
        out.append(got)
    keys = [(u["kind"], u["path"]) for u in out]
    if len(set(keys)) != len(keys):
        raise SpecError(f"{path}: an entry is listed twice")
    return out


_SCHEMA: dict[str, Any] = {
    "side": v_enum(*SIDES),  # the side the whole source sits on (and the key the build writes)
    "used_inputs": v_used_inputs,  # earlier builds whose items are used besides the main corpus
    "base_spec": v_str,  # the main corpus spec; a relative value is taken from this file's folder
    "output_root": v_str,
    "seed": v_int(0, 2**62),
    "workers": v_int(1, 64),
    "source": {"name": v_name, "key_kind": v_enum(*SOURCE_KINDS)},
    "folders": v_obj({k: v_int(0) for k in NAMING_KINDS}),
    "keyword_origin_shares": v_weights(("text_file", "csv", "folder_name")),
    "own_per_folder": v_int(1),  # unused images of a folder's own class that sit in that folder
    "misplaced_per_folder": v_int(1),  # images of OTHER folders' classes that sit in each folder
    "dev_share": v_dev_share,  # calibration: share of each stratum that is `dev` (the rest `test`); held_out: null
}


@dataclass(frozen=True)
class ExtrasSpec:
    values: Mapping[str, Any]
    base: CorpusSpec
    view: CorpusSpec  # the base spec with this source as the folder source and the extras output root
    digest: str

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    @property
    def output_root(self) -> Path:
        return self.view.output_root

    @property
    def side(self) -> str:
        return str(self["side"])

    @property
    def scenario_id(self) -> str:
        return self.view.source_id(self["source"]["name"], self.side)

    @property
    def prefix(self) -> str:
        return self.view.prefix(self["source"]["name"], self.side)


def digest_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """The spec values the digest covers: the T-KWHOLD keys are left out while they hold `_DIGEST_STABLE`."""
    return {k: v for k, v in values.items() if not (k in _DIGEST_STABLE and v == _DIGEST_STABLE[k])}


def spec_from_mapping(raw: Mapping[str, Any], base_dir: Path, base: CorpusSpec | None = None) -> ExtrasSpec:
    raw = dict(raw)
    folders = raw.get("folders")
    has_count = isinstance(folders, dict) and "merged" in folders
    has_size = "merged_keywords_per_folder" in raw
    if has_count != has_size:
        raise SpecError("folders.merged and merged_keywords_per_folder must be supplied together")
    merged = None
    if has_count:
        folders = dict(folders)
        count = v_int(1)(folders.pop("merged"), "folders.merged")
        size = v_int(2)(raw.pop("merged_keywords_per_folder"), "merged_keywords_per_folder")
        raw["folders"] = folders
        merged = (count, size)
    values: dict[str, Any] = v_obj(_SCHEMA)(raw, "")
    if merged is not None:
        values["folders"]["merged"], values["merged_keywords_per_folder"] = merged
        if values["own_per_folder"] % merged[1]:
            raise SpecError("own_per_folder must be divisible by merged_keywords_per_folder")
        if not any(values["keyword_origin_shares"][k] > 0 for k in ("text_file", "csv")):
            raise SpecError("merged folders need a positive text_file or csv origin share")
    if sum(values["folders"].values()) < 2:
        raise SpecError("folders: a misplaced image needs at least two folders in the source")
    if values["side"] == CALIBRATION and values["dev_share"] is None:
        raise SpecError("dev_share: the calibration side needs a share in [0.01, 0.99]")
    if values["side"] == HELD_OUT and values["dev_share"] is not None:
        raise SpecError("dev_share: must be null on the held_out side (every held-out row is `test`)")
    if values["side"] == HELD_OUT and not values["used_inputs"]:
        raise SpecError(
            "used_inputs: a held_out build must list every earlier build it must not repeat (decision 549)"
        )
    if base is None:
        bp = Path(values["base_spec"])
        base = load_spec(bp if bp.is_absolute() else base_dir / bp)
    lay = base["layout"]
    taken = {lay[k]["name"] for k in ("folder_source", "free_style_source", "root_source")}
    taken |= {s["name"] for s in base["public_sets"]} | {p["name"] for p in base["defect_pools"]}
    taken |= {base["gold_copy"]["name"]} if base["gold_copy"]["enabled"] else set()
    if values["source"]["name"] in taken:
        raise SpecError(
            f"source.name {values['source']['name']!r} is a source of the main corpus; use another name"
        )
    out = inside(base.project_root, values["output_root"], "output_root", must_exist=False)
    if (
        out == base.output_root
        or out.is_relative_to(base.output_root)
        or base.output_root.is_relative_to(out)
    ):
        raise SpecError("output_root overlaps the main corpus's output_root: the extras are a separate build")
    for i, u in enumerate(values["used_inputs"]):
        got = inside(base.project_root, u["path"], f"used_inputs[{i}].path", must_exist=True)
        if not got.is_file():
            raise SpecError(f"used_inputs[{i}].path: {u['path']!r} is not a file")
    fs = {**lay["folder_source"], "name": values["source"]["name"]}
    view = replace(
        base,
        values={**base.values, "layout": {**lay, "folder_source": fs}},
        output_root=out,
        digest=hashlib.sha256(
            (json.dumps(digest_values(values), sort_keys=True, ensure_ascii=False) + base.digest).encode(
                "utf-8"
            )
        ).hexdigest(),
    )
    return ExtrasSpec(values, base, view, view.digest)


def load_extras_spec(path: Path) -> ExtrasSpec:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise SpecError("the extras specification must be a YAML mapping")
    return spec_from_mapping(raw, Path(path).resolve().parent)


# ---- what the main corpus uses ---------------------------------------------------------------------------------------
def used_items(base: CorpusSpec) -> dict[str, set[str]]:
    """The main corpus's built label table: source item id -> the sides that hold it, for every non-gold row. A corpus that
    was not built is refused: the extras must know what it uses."""
    table = base.output_root / LABEL_FILE
    if not table.is_file():
        raise SpecError(
            f"{str(table)!r} is missing: build the main corpus first (the extras take only unused items)"
        )
    rows = pq.read_table(table, columns=["source_item_id", "is_gold_copy", "split"]).to_pylist()
    out: dict[str, set[str]] = {}
    for r in rows:
        if not r["is_gold_copy"]:
            out.setdefault(r["source_item_id"], set()).add(r["split"])
    return out


def _hex(value: Any, origin: str) -> str:
    text = value[len("sha256:") :] if isinstance(value, str) and value.startswith("sha256:") else value
    if not isinstance(text, str) or len(text) != 64 or not set(text) <= _HEX64:
        raise SpecError(
            f"{origin}: {value!r} is not a file sha256 (64 lowercase hex digits, optionally `sha256:`)"
        )
    return text


def read_used_inputs(xs: ExtrasSpec) -> tuple[dict[str, set[str]], dict[str, str]]:
    """(source item id -> the inputs that hold it, file sha256 -> the first input that holds it) of `used_inputs`. A label
    table gives the item ids of its non-gold rows and the hashes of all its rows (a gold copy's bytes count); a content-id
    column gives hashes only. A missing column or a value that is not a sha256 is refused, never skipped."""
    ids: dict[str, set[str]] = {}
    hashes: dict[str, str] = {}
    for i, u in enumerate(xs["used_inputs"]):
        origin = f"used_inputs[{i}] {u['path']}"
        path = inside(xs.base.project_root, u["path"], f"used_inputs[{i}].path", must_exist=True)
        columns = list(LABEL_TABLE_COLUMNS) if u["kind"] == USED_LABEL_TABLE else [u["column"]]
        missing = [c for c in columns if c not in pq.read_schema(path).names]
        if missing:
            raise SpecError(f"{origin}: lacks the column(s) {missing}")
        for r in pq.read_table(path, columns=columns).to_pylist():
            if u["kind"] == USED_LABEL_TABLE and not r["is_gold_copy"]:
                ids.setdefault(str(r["source_item_id"]), set()).add(origin)
            hashes.setdefault(
                _hex(r[columns[1] if u["kind"] == USED_LABEL_TABLE else columns[0]], origin), origin
            )
    return ids, hashes


def all_used_ids(xs: ExtrasSpec) -> dict[str, set[str]]:
    """Item id -> where it is used: the main corpus's sides and every `used_inputs` table."""
    out = {k: set(v) for k, v in used_items(xs.base).items()}
    for item, origins in read_used_inputs(xs)[0].items():
        out.setdefault(item, set()).update(origins)
    return out


def overlap_counts(
    rows: Sequence[Mapping[str, Any]], used_ids: Collection[str], used_hashes: Collection[str]
) -> dict[str, int]:
    """Rows of the finished build whose item id, or whose file sha256, an earlier build holds (both must be 0)."""
    ids, hashes = set(used_ids), set(used_hashes)
    return {
        "by_item_id": sum(1 for r in rows if r["source_item_id"] in ids),
        "by_sha256": sum(1 for r in rows if r["sha256"] in hashes),
    }


def source_path(base: CorpusSpec, item_id: str) -> Path:
    """The file of a source item id (`<set or pool>/<rest>`), read in place."""
    name, rest = item_id.split("/", 1)
    return base.source_roots[name] / rest


def hash_files(paths: Mapping[str, Path], workers: int) -> dict[str, str]:
    def one(path: Path) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip(paths, pool.map(one, paths.values()), strict=True))


# ---- the plan --------------------------------------------------------------------------------------------------------
def plan_extras(
    xs: ExtrasSpec,
    names: Mapping[str, Mapping[str, Any]],
    used: Mapping[str, Any],
    banned: frozenset[str] = frozenset(),
) -> Plan:
    """Folders and files of the extras source (pure: no image is read). `used`: item ids the corpus holds; `banned`: more
    item ids to skip (items whose bytes the build found equal to another item's)."""
    base, seed = xs.base, xs["seed"]
    own_n, mis_n = xs["own_per_folder"], xs["misplaced_per_folder"]
    merged_size = xs.values.get("merged_keywords_per_folder")
    minimum = own_n // merged_size + mis_n if merged_size is not None else own_n + mis_n
    free: dict[tuple[str, str], list[SrcItem]] = {}
    for entry in base["public_sets"]:
        for cls, items in discover_set(base, entry).items():
            left = [i for i in items if i.item_id not in used and i.item_id not in banned]
            if len(left) >= minimum:
                free[(entry["name"], cls)] = Stream(seed, "x-items", entry["name"], cls).shuffled(left)
    keys_all = sorted(k for k, items in free.items() if len(items) >= own_n + mis_n)
    eligible = {
        "translated": [k for k in keys_all if f"{k[0]}/{k[1]}" in names["translated"]],
        "ambiguous": [k for k in keys_all if f"{k[0]}/{k[1]}" in names["ambiguous"]],
        "numbered": [k for k in keys_all if k[1][:1].isdigit()],
        "plain": keys_all,
    }
    template = base["layout"]["folder_source"]["description_template"]
    folders: list[Folder] = []
    used_keys: set[tuple[str, str]] = set()
    seen_names: set[str] = set()
    members: dict[str, list[tuple[str, str]]] = {}
    if merged_size is not None:
        candidates = Stream(seed, "x-merged-members").shuffled(sorted(free))
        used_words: set[str] = set()
        for index in range(xs["folders"]["merged"]):
            chosen: list[tuple[str, str]] = []
            words: set[str] = set()
            for key in candidates:
                word = fold(humanize(key[1]))
                if key not in used_keys and word not in words and word not in used_words:
                    chosen.append(key)
                    words.add(word)
                    if len(chosen) == merged_size:
                        break
            if len(chosen) != merged_size:
                raise SpecError(
                    f"folders.merged: asked for {xs['folders']['merged']}, only {index} folders have enough eligible classes"
                )
            used_keys.update(chosen)
            used_words.update(words)
            keywords = tuple(
                Stream(seed, "x-merged-keywords", str(index)).shuffled([humanize(k[1]) for k in chosen])
            )
            name = f"merged-{Stream(seed, 'x-merged-name', str(index)).token(12)}"
            origin = _weighted_origin(
                Stream(seed, "x-merged-origin", str(index)), xs["keyword_origin_shares"], ("text_file", "csv")
            )
            description = template.format(
                dataset=", ".join(k[0] for k in chosen), keywords=", ".join(keywords)
            )
            folders.append(Folder(name, chosen[0], "merged", keywords, origin, keywords, description))
            members[name] = chosen
            seen_names.add(name.casefold())
    for kind in ("translated", "ambiguous", "numbered", "plain"):
        got = 0
        for key in Stream(seed, "x-folders", kind).shuffled(eligible[kind]):
            if got >= xs["folders"][kind]:
                break
            if key in used_keys:
                continue
            origin = _weighted_origin(
                Stream(seed, "x-origin", *key),
                xs["keyword_origin_shares"],
                ("text_file", "csv") if kind == "ambiguous" else ("text_file", "csv", "folder_name"),
            )
            f = _folder_meta(
                kind,
                f"{key[0]}/{key[1]}",
                key[1],
                key[0],
                names.get(kind, {}).get(f"{key[0]}/{key[1]}"),
                origin,
                template,
            )
            if f.name.casefold() in seen_names:
                continue
            used_keys.add(key)
            seen_names.add(f.name.casefold())
            folders.append(f)
            got += 1
        if got < xs["folders"][kind]:
            raise SpecError(
                f"folders.{kind}: asked for {xs['folders'][kind]}, only {got} classes have {own_n + mis_n} unused images "
                "(lower own_per_folder, misplaced_per_folder or the counts)"
            )
    name = xs["source"]["name"]

    def make(item: SrcItem, f: Folder, true_tags: tuple[str, ...], kind: str) -> Out:
        return Out(
            "", name, MODE_FOLDER, f.name, "", item, kind, f"{item.dataset}/{item.cls}", true_tags,
            f.kind, f.keywords, f.origin, off_topic=kind == OFF, folder_correct=kind == BASE, side=xs.side,
            unit=item.item_id,
        )  # fmt: skip

    pools = {
        f.name: [item for key in members.get(f.name, [f.cls_key]) for item in free[key]] for f in folders
    }
    outs: list[Out] = []
    for f in folders:
        if f.name in members:
            per_member = own_n // len(members[f.name])
            own = [item for key in members[f.name] for item in free[key][:per_member]]
            pools[f.name] = [item for key in members[f.name] for item in free[key][per_member:]]
        else:
            own, pools[f.name] = pools[f.name][:own_n], pools[f.name][own_n:]
        f.n_own = len(own)
        outs += [
            make(s, f, (humanize(s.cls),), BASE) for s in own
        ]  # an own image's tags are the layout's (BASE rows)
    for f in sorted(folders, key=lambda x: x.name):
        # a folder that shares a keyword with the host would make the image present for that keyword, not misplaced
        others = [
            g
            for g in folders
            if g.name != f.name and not {fold(k) for k in g.keywords} & {fold(k) for k in f.keywords}
        ]
        if not others:
            raise SpecError(
                f"folder {f.name!r} shares a keyword with every other folder: no image can be misplaced into it"
            )
        shift = Stream(seed, "x-shift", f.name).below(len(others))
        for j in range(mis_n):
            for step in range(len(others)):
                g = others[(shift + j + step) % len(others)]
                pool = pools[g.name]
                eligible_items = (
                    [
                        i
                        for i, item in enumerate(pool)
                        if fold(humanize(item.cls)) not in {fold(k) for k in f.keywords}
                    ]
                    if f.kind == "merged" or g.kind == "merged"
                    else list(range(len(pool)))
                )
                if eligible_items:
                    item = pool.pop(eligible_items[0])
                    tags = (humanize(item.cls),) if f.kind == "merged" or g.kind == "merged" else g.keywords
                    outs.append(make(item, f, tags, OFF))
                    break
            else:
                raise SpecError(
                    "the unused images of the folders' classes ran out: lower misplaced_per_folder"
                )
    outs.sort(key=lambda o: (o.folder, o.src.item_id))
    for i, o in enumerate(outs):
        o.out_id = f"x{i:05d}"
        o.stem = Stream(seed, "x-name", o.out_id).token(12)
    ids = [o.src.item_id for o in outs]
    if len(set(ids)) != len(ids):
        raise SpecError("an item was planned twice")
    if xs.side == CALIBRATION:  # the held-out side has no dev/test split of its own: every key row is `test`
        side = _fit_split(xs, outs)
        for o in outs:
            o.fit = side[o.unit]
    return Plan(folders, outs, {"unused_classes": len(free)})


def _fit_split(xs: ExtrasSpec, outs: Sequence[Out]) -> dict[str, str]:
    """unit -> dev | test, balanced inside each stratum (own images; misplaced images by the host's keyword count, so the
    keyword-absent requests are balanced as well)."""
    units = [
        (o.unit, "own" if o.kind == BASE else f"misplaced/{len(o.folder_keywords)}", (o.src.item_id,))
        for o in outs
    ]
    return assign_split(units, xs["dev_share"], xs["seed"], FIT_LABEL, (DEV, TEST))


# ---- rows, expected pairs ----------------------------------------------------------------------------------------------
def extra_rows(
    xs: ExtrasSpec, plan: Plan, realized: Mapping[str, Mapping[str, Any]] | None
) -> list[dict[str, Any]]:
    """One label-table row per file. `realized` (out id -> path suffix, size, sha256, width, height) comes from the build;
    without it (the dry plan) the hash is a stand-in of the item id, so no image is read."""
    seen = {s["name"]: s["seen_by_earlier_fits"] for s in xs.base["public_sets"]}
    mixed = {o.folder for o in plan.outs if o.kind == OFF}
    prefix = xs.prefix
    rows: list[dict[str, Any]] = []
    for o in plan.outs:
        r = realized[o.out_id] if realized is not None else {
            "suffix": Path(o.src.item_id).suffix, "size_bytes": 0,
            "sha256": hashlib.sha256(o.src.item_id.encode("utf-8")).hexdigest(), "width": None, "height": None,
        }  # fmt: skip
        e = expectation(o, (), ())
        if o.folder_name_kind == "merged" and o.kind == BASE:
            e = {**e, "expected": o.true_tags, "known": o.true_tags, "unknown": ()}
        in_src = f"{o.folder}/{o.stem}{r['suffix']}"
        rows.append(
            {
                "relative_path": prefix + in_src, "source_id": xs.scenario_id, "source_name": o.source_id,
                "source_mode": o.source_mode, "relative_path_in_source": in_src, "source_dataset": o.src.dataset,
                "source_item_id": o.src.item_id, "seen_by_earlier_fits": bool(seen.get(o.src.dataset, False)),
                "true_topic": o.topic, "true_tags": list(o.true_tags), "folder_name": o.folder,
                "folder_name_kind": o.folder_name_kind, "keyword_origin": o.keyword_origin,
                "folder_concept_tags": list(o.folder_keywords), "folder_correct": o.kind == BASE,
                "off_topic": o.kind == OFF, "is_gold_copy": False, "near_dup_group": None,
                "is_dup_representative": False, "edit_chain": "[]", "edit_ops": [], "edit_count": 0,
                "soft_edit": False, "defect": "none", "pool_defect": "none", "hard_reason_expected": "",
                "expected_outcome": e["expected_outcome"], "forbidden_outcomes": list(e["forbidden"]),
                "expected_tags": list(e["expected"]), "known_present_tags": list(e["known"]),
                "unknown_tags": list(e["unknown"]), "certainty": e["certainty"], "annotator": "benchmark",
                "mixed_folder": o.folder in mixed, "gold_folder": "", "split": xs.side, "fit_split": o.fit,
                "split_group": o.unit, "seed": xs["seed"], "config_hash": xs.digest,
                "size_bytes": r["size_bytes"], "sha256": r["sha256"], "width": r["width"], "height": r["height"],
            }
        )  # fmt: skip
    return rows


def key_rows(
    xs: ExtrasSpec, rows: Sequence[Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    labels = [key_label_row(r, xs.scenario_id, None, r["expected_outcome"]) for r in rows]
    files = [
        {"relative_path": r["relative_path_in_source"], "role": "image", "size": r["size_bytes"],
         "sha256": r["sha256"], "source_relative_path": r["source_item_id"]}
        for r in rows
    ]  # fmt: skip
    labels.sort(key=lambda r: r["occurrence_id"]["relative_path"])
    files.sort(key=lambda r: r["relative_path"])
    return labels, files


def expected_pairs(xs: ExtrasSpec, rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, dict[str, int]]]:
    """`{kind: {split: {class: n}}}` of the requests the key implies for these rows, by the fit's own label functions
    (`truth_of`, `label_concept`, `label_keyword`, `own_wrong_folder`). `own`: the host folder's concept; `keyword`: each
    keyword of the host folder (an upper bound: S7 asks keywords only in the partial band); `candidate`: the true folder of
    a misplaced image, present only (an upper bound: the router must offer the folder; candidate-absent depends on the
    router's candidates and is not counted here)."""
    labels, _ = key_rows(xs, rows)
    files = [
        {"source_id": xs.scenario_id, "relative_path": r["relative_path_in_source"], "status": "ok",
         "content_id": "sha256:" + r["sha256"], "folder": r["folder_name"]}
        for r in rows
    ]  # fmt: skip
    truth, _ = truth_of(xs.scenario_id, labels, files)
    out: dict[str, dict[str, dict[str, int]]] = {
        k: {DEV: dict.fromkeys(CLASSES, 0), TEST: dict.fromkeys(CLASSES, 0)} for k in KINDS
    }

    def add(kind: str, split: str, label: bool) -> None:
        out[kind][split]["present" if label else "absent"] += 1

    for r in rows:
        t = truth.get("sha256:" + r["sha256"])
        if t is None:
            continue
        host = r["folder_concept_tags"]
        lab = label_concept(host, t)
        if lab is None and own_wrong_folder(host, t):
            lab = False
        if lab is not None:
            add("own", t.split, lab)
        for k in host:
            kl = False if k in t.unknown else label_keyword(k, t)
            if kl is not None:
                add("keyword", t.split, kl)
        if r["off_topic"] and label_concept(r["true_tags"], t):
            add("candidate", t.split, True)
    return out


def balance_table(
    existing: Iterable[Mapping[str, Any]], extras: Mapping[str, Any], floor: int
) -> list[dict[str, Any]]:
    """Per (kind, split, class): rows of the earlier collection (`vlm_kind_balance.parquet`: kind, split, class, n), the extras'
    upper bound, the shortfall to `floor` and the yield the extras must reach to close it (None: nothing to close)."""
    have: Counter[tuple[str, str, str]] = Counter()
    for r in existing:
        have[(r["kind"], r["split"], r["class"])] += int(r["n"])
    out: list[dict[str, Any]] = []
    for kind in KINDS:
        for split in (DEV, TEST):
            for cls in CLASSES:
                n_old, n_new = have[(kind, split, cls)], extras.get(kind, {}).get(split, {}).get(cls, 0)
                short = max(0, floor - n_old)
                out.append(
                    {
                        "kind": kind, "split": split, "class": cls, "existing": n_old, "extras_upper_bound": n_new,
                        "short": short, "needed_yield": None if short == 0 else (round(short / n_new, 3) if n_new else float("inf")),
                    }
                )  # fmt: skip
    return out


def plan_extras_report(
    xs: ExtrasSpec, *, existing: Iterable[Mapping[str, Any]] | None = None, floor: int | None = None
) -> dict[str, Any]:
    """The dry build: counts of files, folders, splits and expected pairs from the key alone (no image read, no model, no call)."""
    plan = plan_extras(xs, load_names(xs.base.names_file), all_used_ids(xs))
    rows = extra_rows(xs, plan, None)
    pairs = expected_pairs(xs, rows)
    report: dict[str, Any] = {
        "source_id": xs.scenario_id,
        "folders": {
            k: sum(1 for f in plan.folders if f.kind == k)
            for k in (*NAMING_KINDS, *(["merged"] if "merged" in xs["folders"] else []))
        },
        "multi_keyword_folders": sum(1 for f in plan.folders if len(f.keywords) > 1),
        "files": len(plan.outs),
        "own": sum(1 for o in plan.outs if o.kind == BASE),
        "misplaced": sum(1 for o in plan.outs if o.kind == OFF),
        "by_fit_split": dict(Counter(o.fit for o in plan.outs)),
        "misplaced_by_fit_split": dict(Counter(o.fit for o in plan.outs if o.kind == OFF)),
        "expected_pairs": pairs,
        "content_check": "not run in the dry plan (no image is read); `build-extras` hashes every source file and refuses an overlap",
        "side": xs.side,
        "held_out_files": len(plan.outs) if xs.side == HELD_OUT else 0,
    }
    if existing is not None and floor is not None:
        report["floor"] = floor
        report["balance"] = balance_table(existing, pairs, floor)
    return report


# ---- the build -------------------------------------------------------------------------------------------------------
def verify_unique(
    rows: Sequence[Mapping[str, Any]], used_hash: Mapping[str, str], sides: Mapping[str, Collection[str]]
) -> dict[str, int]:
    """Content uniqueness of the finished extras against both sides of the main corpus. `rows`: extras rows (item id, sha256 of
    the source bytes); `used_hash`: used item id -> source-bytes hash; `sides`: used item id -> {side: ...}. Equal bytes inside
    the extras count too. Raises `SpecError` on any overlap; returns the counts checked per side."""
    by_hash: dict[str, list[str]] = {}
    for item, h in used_hash.items():
        by_hash.setdefault(h, []).append(item)
    clash: list[str] = []
    for r in rows:
        for item in by_hash.get(r["sha256"], ()):
            clash.append(f"{r['source_item_id']} == {item} ({','.join(sorted(sides.get(item, {})))})")
    own = Counter(r["sha256"] for r in rows)
    clash += [f"extras repeat content {h[:12]} x{n}" for h, n in own.items() if n > 1]
    if clash:
        raise SpecError(f"extras are not content-unique ({len(clash)} overlaps): {clash[:3]}")
    return {side: sum(1 for v in sides.values() if side in v) for side in ("calibration", "held_out")}


def _banned(
    xs: ExtrasSpec, plan: Plan, used_hash: Mapping[str, str], hashes: Mapping[str, str]
) -> frozenset[str]:
    by_hash = set(used_hash.values())
    seen: set[str] = set()
    bad: set[str] = set()
    for o in plan.outs:
        h = hashes[o.src.item_id]
        if h in by_hash or h in seen:
            bad.add(o.src.item_id)
        seen.add(h)
    return frozenset(bad)


def build_extras(xs: ExtrasSpec, log: Any = print) -> dict[str, Any]:
    t0 = time.time()
    out = xs.output_root
    state = out / "build_state.json"
    if state.is_file() and json.loads(state.read_text(encoding="utf-8"))["spec_digest"] != xs.digest:
        raise SpecError(f"{str(out)!r} holds a build of another specification; use another output_root")
    out.mkdir(parents=True, exist_ok=True)
    atomic_write(state, json.dumps({"spec_digest": xs.digest}).encode("utf-8"))
    base, workers = xs.base, xs["workers"]
    names = load_names(base.names_file)
    main_rows = pq.read_table(base.output_root / LABEL_FILE, columns=["sha256", "split"]).to_pylist()
    used_hash = {f"main#{i}": _hex(row["sha256"], f"main label row {i}") for i, row in enumerate(main_rows)}
    more_ids, more_hashes = read_used_inputs(xs)
    used = all_used_ids(xs)
    # the hashes of `used_inputs` join the main corpus's under keys of their own (an input row may have no public item)
    sides: dict[str, Collection[str]] = dict(used)
    sides.update({f"main#{i}": {str(row["split"])} for i, row in enumerate(main_rows)})
    for h, origin in more_hashes.items():
        used_hash[f"{origin}#{h}"] = h
        sides[f"{origin}#{h}"] = {origin}
    banned: frozenset[str] = frozenset()
    while (
        True
    ):  # an item whose bytes a used item (or an earlier extra) has is skipped and the plan is made again
        plan = plan_extras(xs, names, used, banned)
        hashes = hash_files({o.src.item_id: Path(o.src.path) for o in plan.outs}, workers)
        more = _banned(xs, plan, used_hash, hashes)
        if not more:
            break
        banned |= more
    log(
        f"plan: {len(plan.outs)} files, {len(plan.folders)} folders, {len(banned)} items skipped for equal bytes"
    )
    prefix = xs.prefix
    crawl = xs.view.crawl_root

    def write(o: Out) -> tuple[str, dict[str, Any]]:
        src = Path(o.src.path)
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != hashes[o.src.item_id]:
            raise SpecError(f"source changed after planning: {o.src.item_id}")
        suffix = src.suffix.lower()
        dest = crawl / f"{prefix}{o.folder}/{o.stem}{suffix}"
        if not (dest.is_file() and dest.read_bytes() == data):
            atomic_write(dest, data)
        w, h = _dims(data)
        return o.out_id, {
            "suffix": suffix,
            "size_bytes": len(data),
            "sha256": hashes[o.src.item_id],
            "width": w,
            "height": h,
        }

    meta = metadata_files(xs.view, plan)
    for rel, data in meta.items():
        atomic_write(crawl / rel, data)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        realized = dict(pool.map(write, plan.outs))
    rows = extra_rows(xs, plan, realized)
    overlap = overlap_counts(rows, set(used) | set(more_ids), set(used_hash.values()))
    log(f"overlap with earlier builds: by item id {overlap['by_item_id']}, by sha256 {overlap['by_sha256']}")
    if overlap["by_item_id"]:
        raise SpecError(f"{overlap['by_item_id']} extras rows repeat an item id an earlier build holds")
    checked = verify_unique(rows, used_hash, sides)
    write_label_table(rows, out / LABEL_FILE)
    on_disk = {p.relative_to(crawl).as_posix() for p in crawl.rglob("*") if p.is_file()}
    listed = {r["relative_path"] for r in rows} | set(meta)
    if on_disk != listed:
        raise SpecError(f"extras on disk differ from the label table: {sorted(on_disk ^ listed)[:3]}")
    _write_key(xs, rows)
    shutil.rmtree(out / ".scratch", ignore_errors=True)
    report: dict[str, Any] = {
        "spec_digest": xs.digest, "label_rows": len(rows), "files_on_disk": len(on_disk),
        "by_fit_split": dict(Counter(r["fit_split"] for r in rows)),
        "expected_pairs": expected_pairs(xs, rows), "content_checked_against": checked,
        "items_skipped_for_equal_bytes": len(banned), "seconds": round(time.time() - t0, 1),
        "side": xs.side, "overlap": overlap, "used_inputs": len(xs["used_inputs"]),
    }  # fmt: skip
    atomic_write(
        out / REPORT, json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
    )
    return report


def rekey_extras(xs: ExtrasSpec, log: Any = print) -> dict[str, Any]:
    """Rewrite ONLY the calibration key (and its index) of a finished extras build from its own label table, after
    re-verifying the files: the output root must hold a build of this very spec (`build_state.json`), every label row's
    file must exist under the crawl root with the recorded size and sha256, and the row count must equal the build
    report's. Nothing else is touched (no image, no label table, no report), and no public-set source is read. Use it for
    a build whose key carries another `gold_fingerprint` than the base corpus's (the build of T-E2EX did)."""
    out = xs.output_root
    state, table, report_path = out / "build_state.json", out / LABEL_FILE, out / REPORT
    if not (state.is_file() and table.is_file() and report_path.is_file()):
        raise SpecError(
            f"{str(out)!r} holds no finished extras build (needs build_state.json, {LABEL_FILE}, {REPORT})"
        )
    if json.loads(state.read_text(encoding="utf-8"))["spec_digest"] != xs.digest:
        raise SpecError(f"{str(out)!r} holds a build of another specification; refusing to re-key it")
    rows = pq.read_table(table).to_pylist()
    built = json.loads(report_path.read_text(encoding="utf-8"))["label_rows"]
    if len(rows) != built:
        raise SpecError(
            f"the label table has {len(rows)} rows, the build report {built}: rebuild with `build-extras`"
        )
    crawl = xs.view.crawl_root
    bad: list[str] = []
    for r in rows:
        path = crawl / r["relative_path"]
        data = path.read_bytes() if path.is_file() else None
        if data is None or len(data) != r["size_bytes"] or hashlib.sha256(data).hexdigest() != r["sha256"]:
            bad.append(r["relative_path"])
    if bad:
        raise SpecError(
            f"{len(bad)} extras files are missing or changed ({bad[:3]}): rebuild with `build-extras`"
        )
    _write_key(xs, rows)
    log(f"re-keyed {len(rows)} rows of {xs.scenario_id!r}; gold_fingerprint {xs.base.digest[:12]}")
    return {"scenario_id": xs.scenario_id, "rows": len(rows), "gold_fingerprint": xs.base.digest}


def _write_key(xs: ExtrasSpec, rows: Sequence[Mapping[str, Any]]) -> None:
    """The key of the spec's side only (one scenario): `calibration` rows carry their dev/test split, `held_out` rows are
    all `test` (`label_table.key_split`), so `install-key --side held_out` installs a fresh test set (T-KWHOLD).

    `gold_fingerprint` is the BASE corpus's spec digest, as in the main key (`label_table.write_key_tables`) and the soft
    labels: the extras extend that one build, and `fit.inputs.one_build` refuses scenarios whose fingerprints differ, so
    an extras fingerprint of its own would split every pooled calibration fit. `config_hash` stays the extras digest."""
    sid, view = xs.scenario_id, xs.view
    labels, files = key_rows(xs, rows)
    fingerprint = xs.base.digest
    scenario = {
        "scenario_id": sid, "kind": xs["source"]["key_kind"], "instance_index": 0, "seed": xs["seed"],
        "config_hash": xs.digest, "gold_fingerprint": fingerprint,
        "steps": json.dumps([{"op": "e2elarge_extras", "split": xs.side}]), "materialise": "copies",
        "root": f"{view.crawl_root}/{xs.prefix}".rstrip("/"),
        "n_rows": len(labels), "skipped_reason": None,
    }  # fmt: skip
    store = open_key_store(view, xs.side, "extras-key")
    try:
        with store.shard_writer(STAGE, shard_id_for(sid), f"{xs.digest}:{sid}", fingerprint) as w:
            w.write_parquet(LABELS_FILE, make_table(labels, LABELS_SCHEMA))
            w.write_parquet(FILES_FILE, make_table(files, FILES_SCHEMA))
            w.write_parquet(SCENARIOS_FILE, make_table([scenario], SCENARIOS_SCHEMA))
            report = {
                "kind": scenario["kind"],
                "split": xs.side,
                "images": len(labels),
                "source": "e2elarge.extras",
            }
            w.write_bytes(REPORT_FILE, json.dumps(report, sort_keys=True).encode("utf-8"))
    finally:
        store.close("extras-key")
    index = {xs.side: {"root": f"key/{xs.side}", "scenarios": {sid: scenario["kind"]}}}
    atomic_write(view.output_root / KEY_INDEX, json.dumps(index, sort_keys=True, indent=1).encode("utf-8"))


def read_balance(path: Path, project_root: Path) -> list[dict[str, Any]]:
    got = resolve(path if path.is_absolute() else project_root / path)
    return list(pq.read_table(got, columns=["kind", "split", "class", "n"]).to_pylist())
