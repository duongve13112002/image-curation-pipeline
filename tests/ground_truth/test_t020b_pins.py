"""T-020b: the pinned split (`ground_truth.split.pinned`, `pin-split`). Pinned folders keep their side when gold grows;
no pin gives exactly the earlier assignment and stage hash; a bad pin file or a pin gold cannot keep is refused."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from gt_helpers import make_image, settings_of
from test_gt_config import baseline_only, run

from curation.ground_truth.build import build_context
from curation.ground_truth.config import GroundTruthSettings
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.gold import scan_gold
from curation.ground_truth.pins import read_pins, write_pins
from curation.ground_truth.rng import Stream
from curation.ground_truth.split import FolderUnit, PinError, assign_split
from curation.storage import Storage

PIN = "pins/run1.parquet"


def units() -> list[FolderUnit]:
    """Six folders; `a` and `b` share a keyword (one component)."""
    spec = {"a": {"k1"}, "b": {"k1", "k2"}, "c": {"k3"}, "d": {"k4"}, "e": {"k5"}, "f": {"k6"}}
    return [FolderUnit(n, frozenset(k), 10 + i) for i, (n, k) in enumerate(spec.items())]


def test_no_pin_gives_exactly_the_earlier_assignment() -> None:
    plain = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"))
    empties: tuple[dict[str, str] | None, ...] = (None, {})
    for empty in empties:
        again = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"), empty)
        assert (again.side, again.group, again.components) == (plain.side, plain.group, plain.components)


def test_pinned_folders_keep_their_side_and_new_folders_are_split() -> None:
    plain = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"))
    # the opposite of the side the seed gives
    flipped = {n: ("test" if plain.side[n] == "dev" else "dev") for n in ("a", "c")}
    got = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"), flipped)
    assert got.side["a"] == flipped["a"] and got.side["c"] == flipped["c"]
    assert got.side["b"] == got.side["a"]  # the component of a pinned folder follows it
    assert set(got.side.values()) == {"dev", "test"} and set(got.side) == {u.name for u in units()}


def test_pinned_dev_images_count_toward_the_dev_fraction() -> None:
    # `big` alone is past half of all images: every free folder goes to test
    sized = [FolderUnit("big", frozenset({"k0"}), 100)]
    sized += [FolderUnit(n, frozenset({f"k{i}"}), 10) for i, n in enumerate("bcde", 1)]
    got = assign_split(sized, "per_folder", 0.5, Stream(3, "split"), {"big": "dev"})
    assert got.side == {"big": "dev", "b": "test", "c": "test", "d": "test", "e": "test"}


def test_a_component_joining_pinned_folders_of_both_sides_is_refused() -> None:
    with pytest.raises(PinError, match="both sides"):
        assign_split(units(), "keyword_components", 0.5, Stream(3, "split"), {"a": "dev", "b": "test"})
    # per_folder has no shared-keyword blocks: the same pin is kept
    got = assign_split(units(), "per_folder", 0.5, Stream(3, "split"), {"a": "dev", "b": "test"})
    assert (got.side["a"], got.side["b"]) == ("dev", "test")


def test_a_pinned_folder_missing_from_gold_is_refused() -> None:
    with pytest.raises(PinError, match="not in the gold set"):
        assign_split(units(), "keyword_components", 0.5, Stream(3, "split"), {"gone": "dev"})


# ---- the pin file -------------------------------------------------------------------------------------------------
def test_write_then_read_round_trips_and_never_overwrites(project: Path) -> None:
    split = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"))
    path = write_pins(project, PIN, split)
    pins, digest = read_pins(project, PIN)
    assert pins == dict(split.side) and digest.startswith("sha256:") and path.is_file()
    assert pq.read_table(path).column_names == ["folder", "split", "split_group"]
    with pytest.raises(GroundTruthConfigError, match="never overwritten"):
        write_pins(project, PIN, split)


def test_a_pin_created_by_a_concurrent_run_is_never_overwritten(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.ground_truth.pins as pins_module

    split = assign_split(units(), "keyword_components", 0.5, Stream(3, "split"))
    target = project / PIN
    real_table = pins_module.pin_table

    def racing_table(s: Any) -> pa.Table:  # another run creates the file while this one builds its table
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"the other run's pin")
        return real_table(s)

    monkeypatch.setattr(pins_module, "pin_table", racing_table)
    with pytest.raises(GroundTruthConfigError, match="never overwritten"):
        write_pins(project, PIN, split)
    assert target.read_bytes() == b"the other run's pin"
    assert sorted(p.name for p in target.parent.iterdir()) == ["run1.parquet"]  # no temporary file left


def test_a_failed_write_removes_only_its_own_partial_pin(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    def broken_fsync(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", broken_fsync)  # restored by monkeypatch when the test ends
    with pytest.raises(OSError, match="disk full"):
        write_pins(project, PIN, assign_split(units(), "keyword_components", 0.5, Stream(3, "split")))
    assert not (project / PIN).exists()


@pytest.mark.parametrize(
    ("table", "needle"),
    [
        ({"folder": ["a"], "side": ["dev"]}, "column 'split'"),
        ({"folder": ["a"], "split": ["train"]}, "not dev or test"),
        ({"folder": ["a", "a"], "split": ["dev", "test"]}, "listed twice"),
        ({"folder": [], "split": []}, "lists no folder"),
        ({"folder": [""], "split": ["dev"]}, "empty or null"),
    ],
)
def test_a_bad_pin_table_is_refused(project: Path, table: dict[str, list[Any]], needle: str) -> None:
    target = project / PIN
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({k: pa.array(v, type=pa.string()) for k, v in table.items()}), target)
    with pytest.raises(GroundTruthConfigError, match=needle):
        read_pins(project, PIN)


def test_a_missing_unreadable_or_outside_pin_file_is_refused(project: Path) -> None:
    with pytest.raises(GroundTruthConfigError, match="does not exist"):
        read_pins(project, PIN)
    (project / "pins").mkdir()
    (project / PIN).write_bytes(b"not parquet")
    with pytest.raises(GroundTruthConfigError, match="not a Parquet table"):
        read_pins(project, PIN)
    with pytest.raises(GroundTruthConfigError, match="outside the project root"):
        read_pins(project / "pins", "../../x.parquet")


# ---- settings and the build ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["C:/x.parquet", "/abs/x.parquet", "a\\b.parquet", "../x.parquet", "", 3])
def test_a_pinned_value_that_is_not_a_project_relative_path_is_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="split.pinned"):
        settings_of(
            baseline_only(split={"strategy": "keyword_components", "dev_fraction": 0.5, "pinned": bad})
        )


@pytest.mark.parametrize("kind", ["gold_baseline", "merged_folders", "composed_crawl"])
def test_no_pin_keeps_the_stage_hash_written_before_the_pinned_key_existed(kind: str) -> None:
    # before T-020b the split block had no `pinned` key; `pinned: null` must hash exactly as that block did, so
    # scenarios built earlier stay current (review F1)
    current = settings_of(baseline_only())
    assert current.raw["split"]["pinned"] is None
    before = replace(
        current,
        raw={**current.raw, "split": {k: v for k, v in current.raw["split"].items() if k != "pinned"}},
    )
    assert "pinned" not in before.raw["split"]
    assert current.stage_hash(kind) == before.stage_hash(kind)


def test_a_missing_pinned_key_is_refused_not_defaulted() -> None:
    with pytest.raises(GroundTruthConfigError, match="split.pinned: missing"):
        settings_of(baseline_only(split={"strategy": "keyword_components", "dev_fraction": 0.5}))


def _pinned_values() -> dict[str, Any]:
    return baseline_only(split={"strategy": "keyword_components", "dev_fraction": 0.5, "pinned": PIN})


def _sides(snap_labels: list[dict[str, Any]]) -> dict[str, str]:
    return {r["source_occurrence_id"]["relative_path"].split("/")[0]: r["split"] for r in snap_labels}


def test_a_build_keeps_the_pinned_sides_after_gold_grows_and_the_pin_enters_the_stage_hash(
    project: Path, store: Storage
) -> None:
    plain_settings = settings_of(baseline_only())
    gold = scan_gold(project / "gold", (), plain_settings.folder_mode)
    before = run(project, store, baseline_only())["gold_baseline"][0][1]
    write_pins(project, PIN, build_context(plain_settings, gold).split)
    for i in range(1, 4):  # the user adds a labelled folder with a new keyword
        (project / "gold" / "Folder_moi").mkdir(exist_ok=True)
        make_image(project / "gold" / "Folder_moi" / f"{i:02d}.png", f"new-{i}")
    after = run(project, store, _pinned_values())["gold_baseline"][0][1]
    old_sides, new_sides = _sides(before.labels), _sides(after.labels)
    assert {f: new_sides[f] for f in old_sides} == old_sides and "Folder_moi" in new_sides
    assert after.report["split"]["pinned_sha256"] == read_pins(project, PIN)[1]
    assert before.report["split"]["pinned_sha256"] is None
    pinned = settings_of(_pinned_values())
    assert pinned.split_pinned == PIN
    assert pinned.stage_hash("gold_baseline", "sha256:a") != pinned.stage_hash("gold_baseline", "sha256:b")
    assert plain_settings.stage_hash("gold_baseline") != pinned.stage_hash("gold_baseline", "sha256:a")


def test_a_build_with_a_pin_gold_cannot_keep_is_refused_before_any_write(
    project: Path, store: Storage
) -> None:
    target = project / PIN
    target.parent.mkdir(parents=True)
    pq.write_table(pa.table({"folder": ["No_such_folder"], "split": ["dev"]}), target)
    with pytest.raises(GroundTruthConfigError, match="not in the gold set"):
        run(project, store, _pinned_values())
    assert not (project / "data" / "gt").exists()


def test_the_pin_split_command_writes_the_current_split(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.ground_truth import __main__ as cli

    class _Config:  # labelled double of a loaded profile: only what the command reads
        pass

    monkeypatch.setattr(cli, "load_profile", lambda path, project_root: _Config())
    monkeypatch.setattr(
        GroundTruthSettings, "from_config", classmethod(lambda cls, c: settings_of(baseline_only()))
    )
    assert cli.main(["pin-split", "--profile", "p.yaml", "--project-root", str(project), "--out", PIN]) == 0
    pins, _ = read_pins(project, PIN)
    gold = scan_gold(project / "gold", (), settings_of(baseline_only()).folder_mode)
    assert pins == dict(build_context(settings_of(baseline_only()), gold).split.side)
    assert cli.main(["pin-split", "--profile", "p.yaml", "--project-root", str(project), "--out", PIN]) == 2
