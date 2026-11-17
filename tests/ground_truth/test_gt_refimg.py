"""T-REFINFO B5: the scenario parameter `reference_images` (decisions 273-276; R-007, R-011, R-013). Gold images of a crawl
folder become `<folder>/<reference name>/` entries of role `reference` (no row), and every row, copy, transform and
defect file whose content is or derives from a reference is dropped from the scenario. The Hypothesis property drives
`with_references` on synthetic plans (a labelled double of `Ctx`: only the fields the function reads)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from gt_helpers import gt_values, only, open_store, settings_of
from hypothesis import given
from hypothesis import strategies as st

from curation.ground_truth import build_all, load_scenario
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.gold import GoldFile
from curation.ground_truth.plan import KEEP, DefectLabel, Entry, Plan, Row
from curation.ground_truth.rng import Stream
from curation.ground_truth.scenarios import with_references

REF = "reference"


def gold_file(folder: str, name: str, sha: str) -> GoldFile:
    return GoldFile(folder, name, Path(name), 1, sha, 0, True, "PNG")


def row(source_rel: str, certainty: str = "gold_exact") -> Row:
    return Row(source_rel, KEEP if certainty == "gold_exact" else None, (), (), (), (), certainty, "dev", "g")


def fake_ctx(images: list[GoldFile]) -> Any:
    folders: dict[str, list[GoldFile]] = {}
    for img in images:
        folders.setdefault(img.folder, []).append(img)
    return SimpleNamespace(
        settings=SimpleNamespace(folder_mode=SimpleNamespace(reference=SimpleNamespace(name=REF))),
        folders=[SimpleNamespace(images=v) for v in folders.values()],
    )


@st.composite
def plans(draw: Any) -> tuple[Any, Plan, int]:
    n_folders = draw(st.integers(1, 4))
    shas = [f"{i:064x}" for i in range(draw(st.integers(1, 8)))]
    images = [
        gold_file(f"f{draw(st.integers(0, n_folders - 1))}", f"g{i}.png", draw(st.sampled_from(shas)))
        for i in range(draw(st.integers(1, 12)))
    ]
    entries: list[Entry] = []
    for j, img in enumerate(images):
        kind = draw(st.sampled_from(["own", "foreign", "transform", "defect", "own"]))
        dest = draw(st.sampled_from([img.folder, f"f{draw(st.integers(0, n_folders - 1))}", "x"]))
        path = f"{dest}/{j:03d}.png"
        if kind == "own":
            entries.append(Entry(f"{img.folder}/{j:03d}.png", "image", img, None, row(img.rel)))
        elif kind == "foreign":
            entries.append(Entry(path, "image", img, None, row(img.rel, "gold_partial")))
        elif kind == "transform":
            entries.append(
                Entry(path, "image", None, b"t" + img.sha256.encode(), row(img.rel, "construction_only"))
            )
        else:
            label = DefectLabel("blur", "high", "{}", {}, img.rel, "dev", "g")
            entries.append(Entry(path, "image", None, b"d" + img.sha256.encode(), None, (label,)))
    entries.append(Entry("f0/info.txt", "concept", None, b"cat"))
    return fake_ctx(images), Plan(entries=entries), draw(st.integers(1, 3))


def contents(entry: Entry, gold: dict[str, str]) -> set[str]:
    """Independent re-derivation (the oracle): own bytes, the gold source of the row and of every defect label."""
    out = set()
    if entry.source is not None:
        out.add(entry.source.sha256)
    if entry.data is not None:
        out.add(hashlib.sha256(entry.data).hexdigest())
    rels = ([entry.row.source_rel] if entry.row else []) + [d.source_rel for d in entry.defects]
    return out | {gold[r] for r in rels}


@given(plans())
def test_ban(case: tuple[Any, Plan, int]) -> None:
    ctx, plan, count = case
    gold = {img.rel: img.sha256 for f in ctx.folders for img in f.images}
    out = with_references(ctx, plan, count, Stream(3, "plan"))
    refs = [e for e in out.entries if e.role == REF]
    banned = {e.source.sha256 for e in refs if e.source is not None}
    for e in out.entries:
        if e.role != REF and (e.row is not None or e.defects):
            assert not contents(e, gold) & banned, e.dest  # no row, copy, transform or defect of a reference
    for e in refs:
        assert e.row is None and e.data is None and e.dest.split("/")[1] == REF
    by_folder: dict[str, int] = {}
    for e in refs:
        by_folder[e.dest.split("/")[0]] = by_folder.get(e.dest.split("/")[0], 0) + 1
    # the oracle: eligible entries, byte-identical copies counted once (the first in folder and name order)
    candidates: dict[str, list[Entry]] = {}
    for e in plan.entries:
        if (
            e.role == "image"
            and e.source is not None
            and e.row is not None
            and e.row.certainty == "gold_exact"
        ):
            candidates.setdefault(e.dest.split("/")[0], []).append(e)
    eligible: dict[str, int] = {}
    seen: set[str] = set()
    dropped = 0
    for folder in sorted(candidates):
        for e in sorted(candidates[folder], key=lambda x: x.dest):
            assert e.source is not None
            if e.source.sha256 in seen:
                dropped += 1
            else:
                seen.add(e.source.sha256)
                eligible[folder] = eligible.get(folder, 0) + 1
    assert out.report["references"]["reference_duplicates_dropped"] == dropped
    for folder, n in eligible.items():
        assert by_folder.get(folder, 0) == (count if n > count else 0)
        assert (folder in out.report["references"]["reference_short_folders"]) == (n <= count)
    # nothing else is lost: every entry is kept, became a reference, or derives from a reference
    ref_sources = {id(e.source) for e in refs}
    out_dests = {e.dest for e in out.entries if e.role != REF}
    for e in plan.entries:
        if e.dest not in out_dests and id(e.source) not in ref_sources:
            assert contents(e, gold) & banned
    again = with_references(ctx, plan, count, Stream(3, "plan"))
    assert [e.dest for e in again.entries] == [e.dest for e in out.entries]  # seeded


def test_short() -> None:
    img = gold_file("f0", "a.png", "1" * 64)
    ctx = fake_ctx([img])
    plan = Plan(entries=[Entry("f0/a.png", "image", img, None, row(img.rel))])
    out = with_references(ctx, plan, 1, Stream(1, "plan"))
    assert [e.dest for e in out.entries] == ["f0/a.png"]
    assert out.report["references"]["reference_short_folders"] == ["f0"]
    assert (
        "selected no reference" in out.report["references"]["warning"]
    )  # reported, not refused (decision 290)


@pytest.mark.parametrize("seed", range(12))
def test_byte_identical_gold_images_are_one_reference_candidate(seed: int) -> None:
    """T-P3BATCH2 item 9: two copies of one image never both become references (S2 embeds one vector per content id)."""
    shas = ["1" * 64, "1" * 64, "2" * 64, "3" * 64]
    imgs = [gold_file("f0", f"{n}.png", sha) for n, sha in zip("abcd", shas, strict=True)]
    plan = Plan(entries=[Entry(f"f0/{g.rel.rpartition('/')[2]}", "image", g, None, row(g.rel)) for g in imgs])
    out = with_references(fake_ctx(imgs), plan, 2, Stream(seed, "plan"))
    chosen = [e.source.sha256 for e in out.entries if e.role == REF and e.source is not None]
    assert len(chosen) == 2 and len(set(chosen)) == 2
    assert out.report["references"]["reference_duplicates_dropped"] == 1


def test_a_scenario_with_references_has_no_warning() -> None:
    imgs = [gold_file("f0", f"{i}.png", f"{i:064x}") for i in range(3)]
    plan = Plan(entries=[Entry(f"f0/{i}.png", "image", g, None, row(g.rel)) for i, g in enumerate(imgs)])
    out = with_references(fake_ctx(imgs), plan, 1, Stream(1, "plan"))
    assert out.report["references"]["images"] == 1 and "warning" not in out.report["references"]


# ---- config: override and refusal -------------------------------------------------------------------------------
def test_param() -> None:
    s = settings_of(gt_values(scenarios=only("wrong_folder", reference_images=2)))
    assert s.scenarios["wrong_folder"].params["reference_images"] == 2
    plain = settings_of(gt_values(scenarios=only("wrong_folder")))
    assert "reference_images" not in plain.scenarios["wrong_folder"].params
    assert s.stage_hash("wrong_folder") != plain.stage_hash("wrong_folder")
    assert s.stage_hash("merged_folders") == plain.stage_hash("merged_folders")


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "2", None])
def test_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="reference_images"):
        settings_of(gt_values(scenarios=only("wrong_folder", reference_images=bad)))


def test_disabled() -> None:
    from gt_helpers import folder_mode_values

    fm = folder_mode_values()
    fm["reference_folder"]["enabled"] = False
    with pytest.raises(GroundTruthConfigError, match="reference_folder.enabled is false"):
        settings_of(gt_values(scenarios=only("wrong_folder", reference_images=1)), fm)


# ---- end to end: a built scenario --------------------------------------------------------------------------------
def test_build(project: Path) -> None:
    store = open_store(project)
    try:
        # every image gets copies, so every reference has copies and transforms the ban must drop
        values = gt_values(scenarios=only("near_duplicates", reference_images=1, copies_fraction=1.0))
        results = build_all(settings_of(values), store, project)
        res = next(r for r in results if r.kind == "near_duplicates")
        loaded = load_scenario(store, res.scenario_id)
        assert loaded is not None
        files = {f["relative_path"]: f for f in loaded.files}
        refs = {p: f for p, f in files.items() if f["role"] == REF}
        assert refs and all(p.split("/")[-2] == REF for p in refs)
        banned = {f["sha256"] for f in refs.values()}
        ref_sources = {f["source_relative_path"] for f in refs.values()}
        for r in loaded.labels:
            path = r["occurrence_id"]["relative_path"]
            assert files[path]["sha256"] not in banned and REF not in path.split("/")[:-1]
            # no copy or transform of one
            assert r["source_occurrence_id"]["relative_path"] not in ref_sources
        report = loaded.report["plan"]["references"]
        assert report["images"] == len(refs) and report["rows_removed"] > 0
    finally:
        store.close()
