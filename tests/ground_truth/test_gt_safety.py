"""Safety properties: gold stays untouched, nothing leaks into names, builds are reproducible, resumable and
atomic (a killed build leaves nothing a reader takes for a finished scenario)."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from gt_helpers import (
    crawl_files,
    gt_values,
    open_store,
    override,
    settings_of,
    tree_signature,
)
from gt_world import World, build_world, folder_of

import curation.ground_truth.build as build_mod
from curation.ground_truth import (
    GoldChangedError,
    GoldError,
    build_all,
    concept_reference_rows,
    invariance_pairs,
    jobs_of,
    load_scenario,
    scenario_id_for,
    without_annotators,
)
from curation.ground_truth.build import sweep_crawls
from curation.ground_truth.gold import scan_gold
from curation.storage import Storage, shard_id_for
from curation.storage.shards import ShardWriter

NONE_ENABLED = {k: {**v, "enabled": False} for k, v in gt_values()["scenarios"].items()}
MOVING = (
    "merged_folders",
    "wrong_folder",
    "split_folder",
    "near_duplicates",
    "composite_receives_single",
    "composite_split_by_keyword",
    "free_style_mix",
)


class Kill(BaseException):
    """A simulated process kill: not an `Exception`, so no cleanup handler of the builder runs."""


def gold_state(project: Path) -> dict[str, tuple[int, int, bytes]]:
    base = project / "gold"
    return {
        p.relative_to(base).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes())
        for p in sorted(base.rglob("*"))
        if p.is_file()
    }


# ---- gold is read only; writes stay in data_root -----------------------------------------------------------------
def test_gt_gold_tree_is_byte_identical_after_every_build(project: Path) -> None:
    before = gold_state(project)
    world = build_world(project)
    try:
        assert gold_state(project) == before, "bytes, sizes and modification times of gold are unchanged"
        build_all(settings_of(gt_values(seed=9)), world.store, project)  # a second build with other values
        assert gold_state(project) == before
        assert [p for p in (project / "gold").rglob("*") if p.name.endswith(".tmp")] == []
    finally:
        world.store.close()


def test_gt_nothing_is_written_outside_data_root(project: Path) -> None:
    store = open_store(project)  # opening the store creates its own scratch and records
    outside_before = {
        k: v for k, v in tree_signature(project).items() if not k.startswith(("data/", "scratch/"))
    }
    try:
        results = build_all(settings_of(gt_values()), store, project)
    finally:
        store.close()
    after = tree_signature(project)
    assert {k: v for k, v in after.items() if not k.startswith(("data/", "scratch/"))} == outside_before
    tops = {k.split("/")[1] for k in after if k.startswith("data/")}
    assert tops == {"gt", "shards", "registry"}, (
        "crawls under the output root, tables and states in the storage layout"
    )
    crawl_dirs = {tuple(k.split("/")[2:4]) for k in after if k.startswith("data/gt/")}
    assert crawl_dirs and all(c[1].startswith("crawl-") for c in crawl_dirs)
    assert {c[0] for c in crawl_dirs} == {r.scenario_id for r in results if r.n_rows}
    assert not [k for k in after if k.startswith("data/gt/") and k.endswith((".parquet", "report.json"))], (
        "no key in a crawl"
    )


def test_gt_symlink_and_nested_folder_in_gold_are_refused(project: Path, store: Storage) -> None:
    (project / "gold" / "Xe" / "sub").mkdir()
    with pytest.raises(GoldError, match="holds a folder"):
        build_all(settings_of(gt_values(scenarios=NONE_ENABLED)), store, project)
    shutil.rmtree(project / "gold" / "Xe" / "sub")
    try:
        os.symlink(project / "gold" / "Xe" / "01.jpg", project / "gold" / "Xe" / "link.jpg")
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot create symbolic links")
    with pytest.raises(GoldError, match="link"):
        build_all(settings_of(gt_values(scenarios=NONE_ENABLED)), store, project)
    assert not (project / "data" / "gt").exists()


# ---- no leak ----------------------------------------------------------------------------------------------------
def test_gt_no_name_or_path_reveals_the_answer(world: World) -> None:
    for kind in MOVING:
        crawl = world.crawl(kind)
        scenario_id = world.one(kind).scenario_id
        root = world.one(kind).root or ""
        assert (
            kind not in root
            and "seed" not in root
            and re.fullmatch(r"gt/sc-[0-9a-f]{16}/crawl-[0-9a-f]{16}", root)
        )
        assert not any(p.endswith((".json", ".parquet", ".csv")) for p in crawl), (
            "side files and tables stay out"
        )
        for row in world.one(kind).labels:
            path = row["occurrence_id"]["relative_path"]
            name = path.rsplit("/", 1)[-1]
            stem, _, ext = name.rpartition(".")
            assert re.fullmatch(r"[0-9a-f]{20}", stem), f"{kind}: {path} is not an opaque name"
            src_folder = folder_of(row["source_occurrence_id"]["relative_path"])
            src_stem = row["source_occurrence_id"]["relative_path"].rsplit("/", 1)[-1].rpartition(".")[0]
            if src_folder != folder_of(path):
                assert src_folder not in path, f"{kind}: the source folder name is in {path}"
            assert src_stem != stem, "the original stem is not reused"
        assert scenario_id not in "".join(crawl)
    ids = {world.one(k).scenario_id for k in world.loaded}
    assert len(ids) == len(world.loaded) and all(re.fullmatch(r"sc-[0-9a-f]{16}", i) for i in ids)
    a, b = world.crawl("wrong_folder"), world.crawl("merged_folders")
    assert not {p.rsplit("/", 1)[-1] for p in a if not p.endswith(".txt")} & {
        p.rsplit("/", 1)[-1] for p in b if not p.endswith(".txt")
    }, "two scenarios share no opaque name"


def test_gt_moved_and_unmoved_files_look_alike(world: World) -> None:
    rows = world.rows("wrong_folder")
    moved = [
        p for p, r in rows.items() if folder_of(r["source_occurrence_id"]["relative_path"]) != folder_of(p)
    ]
    kept = [p for p in rows if p not in moved]
    assert moved and kept

    def style(path: str) -> tuple[int, bool]:
        stem = path.rsplit("/", 1)[-1].rpartition(".")[0]
        return len(stem), bool(re.fullmatch(r"[0-9a-f]+", stem))

    assert {style(p) for p in moved} == {style(p) for p in kept} == {(20, True)}


def test_gt_merging_folders_with_equal_file_names_loses_nothing(world: World) -> None:
    crawl = world.crawl("merged_folders")
    images = [p for p in crawl if not p.endswith(".txt")]
    n_gold = sum(1 for p in world.gold.files if p.endswith((".png", ".jpg", ".webp")))
    assert len(images) == n_gold == len(world.rows("merged_folders")), (
        "equal gold names (01.jpg ...) never overwrite"
    )
    assert len({p.rsplit("/", 1)[-1] for p in images}) == n_gold
    assert (
        len(
            {
                world.gold.files[r["source_occurrence_id"]["relative_path"]]
                for r in world.one("merged_folders").labels
            }
        )
        < n_gold + 1
    )


def test_gt_side_files_travel_only_where_nothing_moves(world: World) -> None:
    gold_side = {p for p in world.gold.files if p.endswith(".json")}
    for kind in world.loaded:
        crawl_json = {p for p in world.crawl(kind) if p.endswith(".json")}
        steps = world.steps(kind)
        omitted = {s["source"] for s in steps if s["op"] == "omit_side_file"}
        if kind in ("gold_baseline", "no_text_file", "csv_mapping"):
            assert crawl_json == gold_side and not omitted
        elif kind == "shared_keyword_folders":
            assert crawl_json == {p for p in gold_side if p.startswith(("Hoa_sen/", "Lotus_don/"))}
        else:
            chosen = set(world.one(kind).report["plan"]["folders"]) if kind == "free_style_mix" else None
            expected = {p for p in gold_side if chosen is None or folder_of(p) in chosen}
            assert crawl_json == set() and omitted == expected, "side files are left out and listed in steps"


# ---- reproducibility ---------------------------------------------------------------------------------------------
def snapshot(world: World) -> dict[str, Any]:
    return {
        kind: [
            (
                s.scenario_id,
                s.labels,
                s.scenario["steps"],
                crawl_files(world.project, s.root) if s.root else {},
            )
            for s in loaded
        ]
        for kind, loaded in world.loaded.items()
    }


def test_gt_same_profile_seed_and_gold_give_the_same_build(tmp_path_factory: pytest.TempPathFactory) -> None:
    worlds = []
    for i in range(2):
        root = tmp_path_factory.mktemp(f"d{i}") / "p"
        root.mkdir()
        from gt_helpers import make_gold

        make_gold(root)
        worlds.append(build_world(root))
    try:
        a, b = (snapshot(w) for w in worlds)
        assert a == b, (
            "ids, rows, steps, names and bytes (transformed files too, on one platform) are identical"
        )
    finally:
        for w in worlds:
            w.store.close()


def test_gt_scenario_id_depends_on_seed_kind_instance_and_gold(project: Path) -> None:
    s = settings_of(gt_values())
    base = scenario_id_for(s, "wrong_folder", 0, "sha256:aa")
    assert base == scenario_id_for(s, "wrong_folder", 0, "sha256:aa")
    assert (
        len(
            {
                base,
                scenario_id_for(s, "wrong_folder", 1, "sha256:aa"),
                scenario_id_for(s, "merged_folders", 0, "sha256:aa"),
                scenario_id_for(s, "wrong_folder", 0, "sha256:bb"),
                scenario_id_for(settings_of(gt_values(seed=8)), "wrong_folder", 0, "sha256:aa"),
            }
        )
        == 5
    )
    assert jobs_of(s)[0][0].kind == "gold_baseline" and len(jobs_of(s)) == 12


# ---- resume and atomicity -----------------------------------------------------------------------------------------
def crawl_dirs(project: Path) -> set[str]:
    base = project / "data" / "gt"
    return {f"{a.name}/{b.name}" for a in base.iterdir() for b in a.iterdir()} if base.exists() else set()


def test_gt_rerun_resumes_and_a_changed_block_rebuilds_only_itself(project: Path, store: Storage) -> None:
    values = gt_values()
    first = build_all(settings_of(values), store, project)
    assert {r.status for r in first} <= {"built", "skipped"}
    dirs = crawl_dirs(project)
    second = build_all(settings_of(values), store, project)
    assert [r.status for r in second] == ["skipped" if r.skipped_reason else "resumed" for r in first]
    assert crawl_dirs(project) == dirs, "a resumed build writes nothing"
    changed = override(values, "scenarios.wrong_folder.images_moved_fraction", 0.5)
    third = build_all(settings_of(changed), store, project)
    assert {r.kind: r.status for r in third if r.status == "built"} == {"wrong_folder": "built"}
    assert [r.scenario_id for r in third] == [r.scenario_id for r in first], (
        "ids do not depend on the scenario's block"
    )
    new_root = next(r.root for r in third if r.kind == "wrong_folder")
    assert new_root != next(r.root for r in first if r.kind == "wrong_folder")
    assert load_scenario(store, next(r.scenario_id for r in third if r.kind == "wrong_folder")) is not None


def test_gt_a_damaged_crawl_is_rebuilt_not_trusted(project: Path, store: Storage) -> None:
    values = gt_values(scenarios=NONE_ENABLED)
    first = build_all(settings_of(values), store, project)[0]
    assert first.root is not None
    victim = next((project / "data" / first.root).rglob("*.png"))
    victim.unlink()
    again = build_all(settings_of(values), store, project)[0]
    assert again.status == "built" and again.root != first.root, (
        "a missing crawl file means the scenario is redone"
    )
    assert len(crawl_files(project, again.root or "")) == len(crawl_files(project, first.root)) + 1


def kill_after(store: Storage, monkeypatch: pytest.MonkeyPatch, n: int) -> None:
    real = store.open_writer
    count = {"n": 0}

    def flaky(key: str) -> Any:
        if "/crawl-" in key:
            count["n"] += 1
            if count["n"] == n:
                raise Kill()
        return real(key)

    monkeypatch.setattr(store, "open_writer", flaky)


def test_gt_killed_during_the_crawl_is_unfinished_and_a_rerun_finishes(
    project: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = gt_values(scenarios=NONE_ENABLED)
    settings = settings_of(values)
    scenario_id = scenario_id_for(
        settings,
        "gold_baseline",
        0,
        scan_gold(project / "gold", (), settings.folder_mode).fingerprint,
    )
    from curation.teardown import RecordedInterrupt

    kill_after(store, monkeypatch, 10)
    with pytest.raises(RecordedInterrupt, match="Kill"):
        build_all(settings, store, project)
    partial = crawl_dirs(project)
    assert len(partial) == 1, "the killed attempt left a partial crawl directory"
    assert load_scenario(store, scenario_id) is None, "no reader takes it for a finished scenario"
    assert store.read_state(build_mod.STAGE, shard_id_for(scenario_id)) is None
    monkeypatch.undo()
    result = build_all(settings, store, project)[0]
    assert result.status == "built" and result.root is not None
    loaded = load_scenario(store, scenario_id)
    assert loaded is not None and loaded.root == result.root
    assert set(crawl_files(project, result.root)) == {f["relative_path"] for f in loaded.files}
    assert len(crawl_dirs(project)) == 2, "a young orphan is not swept: its writer may still be progressing"
    old_clock = store.store_time
    monkeypatch.setattr(store, "store_time", lambda: old_clock() + 3600)
    assert sweep_crawls(store, "gt", scenario_id, result.root) > 0
    assert crawl_dirs(project) == {f"{scenario_id}/{result.root.rsplit('/', 1)[-1]}"}, (
        "only the named crawl remains"
    )
    assert load_scenario(store, scenario_id) is not None


def test_gt_killed_before_the_state_file_is_unfinished(
    project: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = gt_values(scenarios=NONE_ENABLED)
    settings = settings_of(values)

    def die(self: ShardWriter) -> Any:
        raise Kill()

    monkeypatch.setattr(ShardWriter, "commit", die)
    with pytest.raises(Kill):
        build_all(settings, store, project)
    assert crawl_dirs(project), "the crawl is complete but nothing names it"
    gold = scan_gold(project / "gold", (), settings.folder_mode)
    assert load_scenario(store, scenario_id_for(settings, "gold_baseline", 0, gold.fingerprint)) is None
    monkeypatch.undo()
    assert build_all(settings, store, project)[0].status == "built"


def test_gt_a_gold_file_changing_during_the_build_aborts_without_commit(
    project: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_scan = scan_gold

    def scan_then_edit(*args: Any, **kwargs: Any) -> Any:
        gold = real_scan(*args, **kwargs)
        (project / "gold" / "Xe" / "01.jpg").write_bytes(b"changed after the listing")
        return gold

    monkeypatch.setattr(build_mod, "scan_gold", scan_then_edit)
    with pytest.raises(GoldChangedError):
        build_all(settings_of(gt_values(scenarios=NONE_ENABLED)), store, project)
    assert [p for p in (project / "data" / "gt").rglob("*") if p.is_file()] == [], (
        "the partial crawl is removed"
    )
    assert not (project / "data" / "registry" / "state").exists() or not list(
        (project / "data" / "registry" / "state").rglob("*.json")
    ), "no state file: the scenario is unfinished"


def test_gt_a_gold_timestamp_change_after_reading_aborts(
    project: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = build_mod._realise

    def touch_after(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        target = project / "gold" / "Xe" / "info.txt"
        os.utime(target, ns=(target.stat().st_atime_ns, target.stat().st_mtime_ns + 5_000_000_000))
        return out

    monkeypatch.setattr(build_mod, "_realise", touch_after)
    with pytest.raises(GoldChangedError):
        build_all(settings_of(gt_values(scenarios=NONE_ENABLED)), store, project)


# ---- A10 hooks ----------------------------------------------------------------------------------------------------
def test_without_annotators_treats_a_case_or_space_variant_as_one_family() -> None:
    rows = [{"annotator": "Gemini"}, {"annotator": "gemini "}, {"annotator": "user"}]
    assert without_annotators(rows, {" GEMINI"}) == [{"annotator": "user"}]
    assert without_annotators(rows, {"other"}) == rows


def test_gt_hooks_for_the_teacher_panel(world: World) -> None:
    base = world.one("gold_baseline").labels
    ref = concept_reference_rows(base)
    assert ref and all(r["annotator"] == "user" and r["label_certainty"] == "gold_exact" for r in ref)
    assert len(ref) == sum(1 for p in world.gold.files if p.endswith((".png", ".jpg", ".webp")))
    assert not any(r["label_certainty"] == "construction_only" for r in ref), (
        "side-file rows are not concept gold"
    )
    labels = world.one("near_duplicates").labels
    pairs = invariance_pairs(labels)
    groups = {r["near_dup_group"] for r in labels if r["near_dup_group"]}
    assert len(pairs) == 2 * len(groups) and {p["near_dup_group"] for p in pairs} == groups
    by_path = {r["occurrence_id"]["relative_path"]: r for r in labels}
    for p in pairs:
        orig, copy = by_path[p["original"]["relative_path"]], by_path[p["copy"]["relative_path"]]
        assert (
            orig["label_certainty"] != "construction_only" and copy["label_certainty"] == "construction_only"
        )
        assert p["split"] == orig["split"] == copy["split"], "a copy inherits the side of its original"
        assert orig["source_occurrence_id"] == copy["source_occurrence_id"]
    assert without_annotators(labels, {"builder"}) == [r for r in labels if r["annotator"] != "builder"]
    assert without_annotators(labels, {"some-model-family"}) == labels, (
        "builder rows are independent of every model"
    )
    assert {r["annotator"] for r in labels} <= {"user", "builder"}
    assert all(r["tier"] == "gold" for r in labels)
