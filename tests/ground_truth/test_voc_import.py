"""T-CANDEXT: the VOC-layout importer on a tiny synthetic dataset (made-up class names: no name list exists in the importer).
Parsers (Hypothesis `ci` profile), the seeded selection, the written folders and sidecar, resume, and every refusal."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pyarrow.parquet as pq
import pytest
from gt_helpers import folder_mode_values, make_image, settings_of, tree_signature
from hypothesis import given
from hypothesis import strategies as st
from test_gt_config import baseline_only, run

from curation.ground_truth.config import FolderModeSettings
from curation.ground_truth.errors import GroundTruthConfigError
from curation.ground_truth.gold import scan_gold
from curation.ground_truth.gold_labels import check_against_gold, read_gold_labels
from curation.ground_truth.voc_import import (
    VocImportSettings,
    _rank,
    import_voc,
    parse_annotation,
    parse_id_list,
    parse_label_lines,
    read_labels,
    select_subset,
    sidecar_rows,
)
from curation.storage import Storage

# image id -> {class: label}; classes are invented. 4 classes x 12 owned images is more than the tests ask for.
CLASSES = ("alpha", "beta", "gamma", "delta")


def make_spec() -> dict[str, dict[str, int]]:
    spec: dict[str, dict[str, int]] = {}
    for n in range(48):
        own = CLASSES[n % 4]
        labels = {c: -1 for c in CLASSES}
        labels[own] = 1
        if (
            n % 2 == 0
        ):  # half the images also show another class, rotating over the three others (so any 3 of 4 pair up)
            labels[CLASSES[(n + 1 + (n // 4) % 3) % 4]] = 1
        if n % 6 == 0:  # a difficult-only class
            labels[CLASSES[(n + 2) % 4]] = (
                0 if labels[CLASSES[(n + 2) % 4]] == -1 else labels[CLASSES[(n + 2) % 4]]
            )
        spec[f"img{n:03d}"] = labels
    return spec


def xml_of(per: dict[str, int]) -> str:
    objects = "".join(
        f"<object><name>{c}</name><difficult>{0 if v == 1 else 1}</difficult></object>"
        for c, v in per.items()
        if v != -1
    )
    return f"<annotation><filename>x.jpg</filename>{objects}</annotation>"


def make_voc(
    root: Path,
    spec: dict[str, dict[str, int]],
    image_set: str = "trainval",
    classes: tuple[str, ...] = CLASSES,
) -> Path:
    src = root / "voc"
    (src / "JPEGImages").mkdir(parents=True)
    (src / "Annotations").mkdir()
    sets = src / "ImageSets" / "Main"
    sets.mkdir(parents=True)
    (sets / f"{image_set}.txt").write_text("\n".join(spec) + "\n", encoding="utf-8")
    for image, per in spec.items():
        make_image(src / "JPEGImages" / f"{image}.jpg", image)
        (src / "Annotations" / f"{image}.xml").write_text(xml_of(per), encoding="utf-8")
    for c in classes:
        (sets / f"{c}_{image_set}.txt").write_text(
            "".join(f"{i} {per[c]:>2}\n" for i, per in spec.items()), encoding="utf-8"
        )
    return src


def block(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_root": "voc",
        "target_root": "voc_gold",
        "labels_file": "out/labels.parquet",
        "images_dir": "JPEGImages",
        "annotations_dir": "Annotations",
        "image_sets_dir": "ImageSets/Main",
        "image_set": "trainval",
        "image_suffix": ".jpg",
        "label_source": "class_files",
        "classes": 3,
        "images_per_class": 5,
        "multi_label_fraction": 0.4,
        "seed": 1,
        "workers": 2,
        "timeout_s": 60,
    }
    return {**base, **over}


def settings(**over: Any) -> VocImportSettings:
    return VocImportSettings.from_values(
        {"runtime": {"teardown_timeout_s": 5}, "ground_truth": {"voc_import": block(**over)}},
        FolderModeSettings.from_values(folder_mode_values()),
    )


def test_voc_timeout_override_and_missing_refused() -> None:
    assert settings(timeout_s=0.02).timeout_s == 0.02
    partial = block()
    del partial["timeout_s"]
    with pytest.raises(GroundTruthConfigError, match="timeout_s.*missing"):
        VocImportSettings.from_values(
            {"runtime": {"teardown_timeout_s": 5}, "ground_truth": {"voc_import": partial}},
            FolderModeSettings.from_values(folder_mode_values()),
        )
    for value in (0, -1, float("inf"), True):
        with pytest.raises(GroundTruthConfigError, match="timeout_s"):
            settings(timeout_s=value)


def test_voc_teardown_timeout_override_and_missing_refused() -> None:
    values: dict[str, Any] = {"runtime": {"teardown_timeout_s": 2.5}, "ground_truth": {"voc_import": block()}}
    fm = FolderModeSettings.from_values(folder_mode_values())
    assert VocImportSettings.from_values(values, fm).teardown_timeout_s == 2.5
    del values["runtime"]["teardown_timeout_s"]
    with pytest.raises(GroundTruthConfigError, match="runtime.teardown_timeout_s"):
        VocImportSettings.from_values(values, fm)


def test_voc_supervised_child_timeout_leaves_no_completion_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys
    import time

    import curation.ground_truth.voc_import as module
    from curation.review.process import run_child as real_run_child

    def stuck_child(_argv: Any, **kwargs: Any) -> Any:
        # Labelled double: a worker that never returns during the configured budget.
        return real_run_child([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)

    monkeypatch.setattr(module, "run_child", stuck_child)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="VOC import timed out"):
        import_voc(settings(timeout_s=0.2), tmp_path)
    assert time.monotonic() - started < 5
    assert not (tmp_path / "out" / "labels.parquet").exists()


@pytest.mark.parametrize("huge", [10**400, -(10**400)])
def test_voc_multi_label_fraction_huge_int_is_refused_with_the_key(huge: int) -> None:
    with pytest.raises(GroundTruthConfigError, match="multi_label_fraction"):
        settings(multi_label_fraction=huge)


@pytest.fixture
def voc(project: Path) -> Path:
    return make_voc(project, make_spec())


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---- parsers ------------------------------------------------------------------------------------------------------------
ids = st.text(alphabet="abcdefXYZ0123456789_", min_size=1, max_size=8)


@given(st.dictionaries(ids, st.sampled_from([1, -1, 0]), max_size=12))
def test_label_lines_round_trip(per: dict[str, int]) -> None:
    text = "".join(f"{i} {v:>2}\n" for i, v in per.items())
    assert parse_label_lines(text, "t") == per


@given(st.text(max_size=60))
def test_label_lines_either_parse_into_the_closed_label_set_or_are_refused(text: str) -> None:
    try:
        got = parse_label_lines(text, "t")
    except GroundTruthConfigError:
        return
    assert set(got.values()) <= {1, -1, 0}


@pytest.mark.parametrize("line", ["a 2", "a", "a 1 1", "a x", "a 01", "a +1", "a 1.0"])
def test_a_label_line_outside_the_devkit_codes_is_refused(line: str) -> None:
    with pytest.raises(GroundTruthConfigError):
        parse_label_lines(line + "\n", "t")


def test_a_repeated_id_is_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="twice"):
        parse_label_lines("a 1\na -1\n", "t")
    with pytest.raises(GroundTruthConfigError, match="twice"):
        parse_id_list("a\nb\na\n", "t")


@given(st.text(max_size=80))
def test_an_annotation_either_parses_into_present_or_unknown_or_is_refused(text: str) -> None:
    try:
        got = parse_annotation(text.encode("utf-8"), "t")
    except GroundTruthConfigError:
        return
    assert set(got.values()) <= {1, 0}


def test_an_annotation_is_present_unless_every_object_of_the_class_is_difficult() -> None:
    xml = (
        "<annotation>"
        "<object><name>a</name><difficult>1</difficult></object>"
        "<object><name>a</name><difficult>0</difficult></object>"
        "<object><name>b</name><difficult>1</difficult></object>"
        "<object><name>c</name></object>"
        "</annotation>"
    )
    assert parse_annotation(xml.encode(), "t") == {"a": 1, "b": 0, "c": 1}


@pytest.mark.parametrize(
    "xml",
    [
        b'<!DOCTYPE a [<!ENTITY x "y">]><annotation/>',
        b"<annotation><object><name>a</name><difficult>2</difficult></object></annotation>",
        b"<annotation><object><difficult>0</difficult></object></annotation>",
        b"<annotation",
    ],
)
def test_an_unsafe_or_malformed_annotation_is_refused(xml: bytes) -> None:
    with pytest.raises(GroundTruthConfigError):
        parse_annotation(xml, "t")


def test_the_two_label_layouts_give_the_same_labels(voc: Path, project: Path) -> None:
    out = {}
    for mode in ("class_files", "xml"):
        s = settings(label_source=mode)
        out[mode], _ = read_labels(voc, s, lambda fn, items: [fn(i) for i in items])
    assert out["class_files"] == out["xml"] == make_spec()


def test_an_id_missing_from_a_class_file_is_unknown_never_absent(voc: Path) -> None:
    file = voc / "ImageSets" / "Main" / "alpha_trainval.txt"
    file.write_text("".join(f"{i} 1\n" for i in list(make_spec())[:-1]), encoding="utf-8")
    labels, counts = read_labels(voc, settings(), lambda fn, items: [fn(i) for i in items])
    assert labels["img047"]["alpha"] == 0 and counts["missing_as_unknown"] == 1


# ---- selection ----------------------------------------------------------------------------------------------------------
def test_the_selection_is_deterministic_seeded_and_meets_the_multi_label_share() -> None:
    s = settings()
    a, b = select_subset(make_spec(), s), select_subset(make_spec(), s)
    assert a == b and len(a.folders) == 3 and all(len(v) == 5 for v in a.folders.values())
    spec = make_spec()
    for ids_ in a.folders.values():
        # ceil(0.4 x 5), counted over the chosen classes only (F4)
        assert sum(1 for i in ids_ if sum(spec[i][c] == 1 for c in a.folders) >= 2) >= 2
    assert len({i for v in a.folders.values() for i in v}) == 15  # an image sits in one folder
    others = {
        tuple(sorted(select_subset(make_spec(), settings(seed=n)).folders.items())) for n in range(2, 8)
    }
    assert others != {tuple(sorted(a.folders.items()))}


def test_a_count_the_data_cannot_fill_is_refused_with_the_numbers() -> None:
    with pytest.raises(GroundTruthConfigError, match=r"4 of 4 classes can fill a folder.*but classes is 5"):
        select_subset(make_spec(), settings(classes=5))
    with pytest.raises(GroundTruthConfigError, match="can fill a folder"):
        select_subset(make_spec(), settings(images_per_class=40))
    with pytest.raises(GroundTruthConfigError, match="can fill a folder"):
        select_subset(make_spec(), settings(multi_label_fraction=1.0, images_per_class=10))


def test_the_sidecar_rows_hold_every_chosen_class_with_unknown_kept_apart() -> None:
    spec = make_spec()
    sel = select_subset(spec, settings())
    rows = sidecar_rows(sel, spec, ".jpg")
    assert len(rows) == 15 * 3
    by = {(p, t): v for p, t, v in rows}
    for folder, members in sel.folders.items():
        for image in members:
            assert by[(f"{folder}/{image}.jpg", folder)] == 1
            for tag in sel.folders:
                assert by[(f"{folder}/{image}.jpg", tag)] == spec[image][tag]
    assert {v for *_, v in rows} <= {1, -1, 0}


# ---- the import ---------------------------------------------------------------------------------------------------------
def test_the_import_copies_the_subset_writes_folder_mode_gold_and_leaves_the_source_alone(
    voc: Path, project: Path
) -> None:
    before = tree_signature(voc)
    report = import_voc(settings(), project)
    assert tree_signature(voc) == before  # the source is never modified
    target = project / "voc_gold"
    assert sorted(p.name for p in target.iterdir()) == report["classes"] and report["images"] == 15
    for folder in report["classes"]:
        text = (target / folder / "info.txt").read_text(encoding="utf-8")
        assert text == f"{folder}\n{folder}\n"  # the class name verbatim: keyword and description
        for image in (target / folder).glob("*.jpg"):
            assert sha(image) == sha(voc / "JPEGImages" / image.name)  # byte-identical
    gold = scan_gold(target, (), settings_of(baseline_only()).folder_mode)
    assert {f.name: f.keywords for f in gold.folders} == {c: (c,) for c in report["classes"]}
    labels, digest = read_gold_labels(project, "out/labels.parquet")
    check_against_gold(labels, gold, "t")
    assert digest.startswith("sha256:") and set(report["labels"]) <= {1, -1, 0}
    table = pq.read_table(project / "out" / "labels.parquet")
    assert table.num_rows == 15 * 3 and set(table.column("label").to_pylist()) <= {1, -1, 0}


def test_a_rerun_resumes_and_a_changed_setting_never_overwrites(voc: Path, project: Path) -> None:
    first = import_voc(settings(), project)
    again = import_voc(settings(), project)
    assert (
        again["resumed"] is True and again["files"] == {"kept": 15} and again["classes"] == first["classes"]
    )
    with pytest.raises(GroundTruthConfigError, match="would not write|exists with other rows"):
        import_voc(settings(seed=9, images_per_class=6), project)


def test_an_interrupted_copy_is_completed_by_the_next_run(voc: Path, project: Path) -> None:
    import_voc(settings(), project)
    victim = next((project / "voc_gold").rglob("*.jpg"))
    victim.unlink()
    (project / "out" / "labels.parquet").unlink()  # the sidecar goes last: an interrupted run has none
    report = import_voc(settings(), project)
    assert victim.is_file() and report["files"]["copied"] == 1 and report["resumed"] is False


def test_import_refuses_linked_destination_folder(voc: Path, project: Path) -> None:
    report = import_voc(settings(), project)
    folder = project / "voc_gold" / report["classes"][0]
    outside = project / "outside"
    folder.rename(outside)
    text = outside / "info.txt"
    stamp = 1_000_000_000
    os.utime(text, ns=(stamp, stamp))
    original = text.read_bytes()
    try:
        if os.name == "nt":
            import _winapi

            cast(Any, _winapi).CreateJunction(str(outside), str(folder))
        else:
            folder.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create task-owned destination link: {exc}")
    try:
        import_voc(settings(), project)
    except GroundTruthConfigError as exc:
        assert "link" in str(exc) or "outside" in str(exc)
    else:
        pytest.fail(
            f"import accepted destination link; external mtime changed: {text.stat().st_mtime_ns != stamp}"
        )
    assert text.read_bytes() == original and text.stat().st_mtime_ns == stamp


def test_import_refuses_linked_destination_text(voc: Path, project: Path) -> None:
    report = import_voc(settings(), project)
    text = project / "voc_gold" / report["classes"][0] / "info.txt"
    text.unlink()
    outside = project / "outside"
    outside.mkdir()
    try:
        if os.name == "nt":
            import _winapi

            cast(Any, _winapi).CreateJunction(str(outside), str(text))
        else:
            text.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot create task-owned destination link: {exc}")
    with pytest.raises(GroundTruthConfigError, match="info.txt.*link"):
        import_voc(settings(), project)
    assert list(outside.iterdir()) == []


def test_the_other_label_layout_imports_the_same_subset(voc: Path, project: Path) -> None:
    a = import_voc(settings(), project)
    b = import_voc(
        settings(label_source="xml", target_root="voc_gold_xml", labels_file="out/xml.parquet"), project
    )
    assert a["classes"] == b["classes"] and a["images_per_folder"] == b["images_per_folder"]
    assert pq.read_table(project / "out" / "labels.parquet").equals(
        pq.read_table(project / "out" / "xml.parquet")
    )


@pytest.mark.parametrize(
    ("over", "text"),
    [
        ({"target_root": "voc/sub"}, "contain each other"),
        ({"target_root": "."}, "contain each other"),
        ({"source_root": "missing"}, "not a directory"),
        ({"labels_file": "voc_gold/labels.parquet"}, "inside target_root"),
        ({"image_set": "nope"}, "not a file"),
        ({"images_dir": "../x"}, "project-relative"),
        ({"image_sets_dir": "/abs"}, "project-relative"),
    ],
)
def test_a_bad_layout_is_refused_before_anything_is_written(
    voc: Path, project: Path, over: dict[str, Any], text: str
) -> None:
    with pytest.raises(GroundTruthConfigError, match=text):
        import_voc(settings(**over), project)
    assert not (project / "voc_gold").exists() or not any((project / "voc_gold").rglob("*.jpg"))
    assert not (project / "out" / "labels.parquet").exists()


def test_a_target_holding_foreign_files_is_refused(voc: Path, project: Path) -> None:
    (project / "voc_gold").mkdir()
    (project / "voc_gold" / "stray.txt").write_text("x", encoding="utf-8")
    with pytest.raises(GroundTruthConfigError, match="would not write"):
        import_voc(settings(), project)


def test_an_interrupted_import_leaves_part_files_that_the_rerun_resumes_over(
    voc: Path, project: Path
) -> None:
    """Fix round 1, F2: `<image>.part` is this importer's own temp file, so it is resumable, not foreign (R-031)."""
    import_voc(settings(), project)
    images = sorted((project / "voc_gold").rglob("*.jpg"))
    victim, kept = images[0], images[1]
    expected = sha(victim)
    victim.unlink()
    leftover = victim.with_name(victim.name + ".part")
    leftover.write_bytes(b"half a copy")
    kept_part = kept.with_name(kept.name + ".part")  # a leftover beside a finished image is dropped too
    kept_part.write_bytes(b"stale")
    (project / "out" / "labels.parquet").unlink()
    report = import_voc(settings(), project)
    assert not leftover.exists() and not kept_part.exists() and sha(victim) == expected
    assert report["files"]["copied"] == 1 and report["files"]["stale_part_files_removed"] == 2
    assert not list((project / "voc_gold").rglob("*.part"))
    assert import_voc(settings(), project)["files"] == {"kept": 15}  # and the next run is a plain resume


def test_a_part_file_that_is_not_a_planned_images_leftover_is_still_foreign(voc: Path, project: Path) -> None:
    import_voc(settings(), project)
    stray = next((project / "voc_gold").rglob("*.jpg")).with_name("not_planned.jpg.part")
    stray.write_bytes(b"x")
    with pytest.raises(GroundTruthConfigError, match="would not write"):
        import_voc(settings(), project)
    assert stray.read_bytes() == b"x"  # a foreign file is never touched


def guarded(**over: Any) -> VocImportSettings:
    """Settings of a profile whose gold is `dataset/real` and whose input source is `crawl` (and one placeholder root)."""
    return VocImportSettings.from_values(
        {
            "ground_truth": {"voc_import": block(**over), "gold_source": {"root": "dataset/real"}},
            "runtime": {"teardown_timeout_s": 5},
            "input": {"sources": [{"root": "crawl"}, {"root": 7}]},
        },
        FolderModeSettings.from_values(folder_mode_values()),
    )


@pytest.mark.parametrize(
    ("target", "key"),
    [
        ("dataset/real/voc", "ground_truth.gold_source.root"),
        ("dataset/real", "ground_truth.gold_source.root"),
        ("dataset", "ground_truth.gold_source.root"),  # a target that would contain the gold
        ("crawl/voc", r"input.sources\[0\].root"),
    ],
)
def test_a_target_inside_the_gold_or_an_input_root_is_refused(
    voc: Path, project: Path, target: str, key: str
) -> None:
    """Fix round 1, F3 (R-007, AGENTS 6): the import never writes into the user's gold or an input root."""
    assert guarded().protected == (
        ("ground_truth.gold_source.root", "dataset/real"),
        ("input.sources[0].root", "crawl"),
    )
    with pytest.raises(GroundTruthConfigError, match=key):
        import_voc(guarded(target_root=target), project)
    assert not (project / target).exists() and not (project / "out" / "labels.parquet").exists()
    assert import_voc(guarded(target_root="voc_gold"), project)["images"] == 15  # a sibling folder is allowed


def test_the_multi_label_quota_counts_only_the_classes_chosen_as_concepts() -> None:
    """Fix round 1, F4: `zeta` cannot fill a folder, so it is no concept and never makes an image multi-label."""
    spec: dict[str, dict[str, int]] = {}
    for n in range(24):
        image, own = f"img{n:03d}", "alpha" if n % 2 == 0 else "beta"
        # `zeta` is positive only where it loses the seeded ownership to the image's own class, so it owns nothing
        with_zeta = _rank(1, image, own) < _rank(1, image, "zeta")
        spec[image] = {
            "alpha": int(own == "alpha") or -1,
            "beta": int(own == "beta") or -1,
            "zeta": 1 if with_zeta else -1,
        }
    zeta_images = {
        c: sum(1 for i, per in spec.items() if per[c] == 1 and per["zeta"] == 1) for c in ("alpha", "beta")
    }
    assert (
        min(zeta_images.values()) >= 2
    )  # counted over all three classes, each folder would meet ceil(0.4 x 5)
    with pytest.raises(
        GroundTruthConfigError, match=r"0 of 2 classes can fill a folder.*among the chosen classes"
    ):
        select_subset(spec, settings(classes=2, images_per_class=5, multi_label_fraction=0.4))
    # no quota: the two real concepts fill their folders, `zeta` stays out
    sel = select_subset(spec, settings(classes=2, images_per_class=5, multi_label_fraction=0))
    assert set(sel.folders) == {"alpha", "beta"} and all(len(v) == 5 for v in sel.folders.values())
    assert sel.feasible == 2 and sel.discovered == 3


def test_a_subset_reachable_only_after_a_class_leaves_is_not_refused() -> None:
    """Fix round 2, RR3: over all three classes only `gamma` can fill a folder (it owns the shared images), so the old
    selection refused `classes: 2`; once `gamma` leaves, `alpha` and `beta` own their shared images and both fill."""
    spec = {
        "a1": {"alpha": 1, "beta": -1, "gamma": -1},
        "a2": {"alpha": 1, "beta": -1, "gamma": 1},  # shared with gamma
        "b1": {"alpha": -1, "beta": 1, "gamma": -1},
        "b2": {"alpha": -1, "beta": 1, "gamma": 1},  # shared with gamma
        "g1": {"alpha": -1, "beta": -1, "gamma": 1},
    }
    stuck = 0
    for seed in range(64):
        s = settings(classes=2, images_per_class=2, multi_label_fraction=0, seed=seed)
        sel = select_subset(spec, s)  # no seed may refuse: the subset {alpha, beta} always exists
        assert len(sel.folders) == 2 and all(len(v) == 2 for v in sel.folders.values())
        if sel.feasible < 2:  # the seeds where the old first pass refused
            stuck += 1
            assert set(sel.folders) == {"alpha", "beta"}
            assert sel.folders["alpha"] == ("a1", "a2") and sel.folders["beta"] == ("b1", "b2")
    assert stuck >= 1
    with pytest.raises(GroundTruthConfigError, match="can fill a folder"):
        select_subset(
            spec, settings(classes=3, images_per_class=2, multi_label_fraction=0)
        )  # nothing is left to remove: still a refusal


def test_a_class_name_that_would_split_into_two_keywords_is_refused(project: Path) -> None:
    spec = {k: {("a|b" if c == "alpha" else c): v for c, v in per.items()} for k, per in make_spec().items()}
    make_voc(project, spec, classes=())  # the XML layout: a class name is free text, a file name is not
    with pytest.raises(GroundTruthConfigError, match="keyword separator"):
        import_voc(settings(label_source="xml", classes=4, images_per_class=3), project)


@pytest.mark.parametrize(
    ("over", "text"),
    [
        ({"classes": 0}, "classes"),
        ({"images_per_class": 0}, "images_per_class"),
        ({"multi_label_fraction": 1.5}, "multi_label_fraction"),
        ({"multi_label_fraction": True}, "multi_label_fraction"),
        ({"seed": -1}, "seed"),
        ({"workers": 0}, "workers"),
        ({"label_source": "json"}, "label_source"),
        ({"image_suffix": "jpg"}, "image_suffix"),
        ({"image_suffix": ".a/b"}, "image_suffix"),
        ({"image_set": "a/b"}, "image_set"),
        ({"labels_file": "../x"}, "labels_file"),
    ],
)
def test_a_bad_importer_setting_is_refused_with_its_key(over: dict[str, Any], text: str) -> None:
    with pytest.raises(GroundTruthConfigError, match=text):
        settings(**over)


def test_a_missing_importer_key_or_block_is_refused() -> None:
    fm = FolderModeSettings.from_values(folder_mode_values())
    partial = block()
    del partial["seed"]
    with pytest.raises(GroundTruthConfigError, match="seed: missing"):
        VocImportSettings.from_values({"ground_truth": {"voc_import": partial}}, fm)
    with pytest.raises(GroundTruthConfigError, match="no such block"):
        VocImportSettings.from_values({"ground_truth": {}}, fm)
    with pytest.raises(GroundTruthConfigError, match="unknown key"):
        VocImportSettings.from_values({"ground_truth": {"voc_import": {**block(), "extra": 1}}}, fm)


def test_the_importer_settings_take_the_concept_file_name_from_the_folder_mode_settings() -> None:
    fm = folder_mode_values()
    s = settings()
    assert s.text_name == FolderModeSettings.from_values(fm).text_names[0] and s.separator == "|"


def test_unsafe_concept_name_is_refused_before_voc_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import curation.ground_truth.voc_import as module

    values = {"input": {"folder_mode": folder_mode_values()}, "ground_truth": {"voc_import": block()}}
    values["input"]["folder_mode"]["concept_text_file"]["names"] = ["../outside.txt"]
    calls: list[bool] = []
    monkeypatch.setattr(module, "import_voc", lambda *_: calls.append(True))
    with pytest.raises(GroundTruthConfigError, match="concept_text_file.names"):
        module.import_voc(VocImportSettings.from_config(SimpleNamespace(values=values)), tmp_path)
    assert calls == [] and not (tmp_path / "outside.txt").exists()


# ---- end to end ---------------------------------------------------------------------------------------------------------
def test_a_multi_label_image_reaches_the_answer_key_with_its_other_classes(
    voc: Path, project: Path, store: Storage
) -> None:
    import_voc(settings(), project)
    values = baseline_only(
        gold_source={"root": "voc_gold", "layout": "folder", "exclude": []},
        gold_labels={"file": "out/labels.parquet"},
    )
    result = run(project, store, values)["gold_baseline"][0]
    side, _ = read_gold_labels(project, "out/labels.parquet")
    rows = {r["source_occurrence_id"]["relative_path"]: r for r in result[1].labels}
    assert len(rows) == 15
    for rel, row in rows.items():
        own = rel.split("/")[0]
        extra = side.get(rel, None)
        assert row["known_present_tags"][0] == own
        assert set(row["known_present_tags"][1:]) == set(extra.present if extra else ()) - {
            own
        }  # the own class is row 1
        assert set(row["unknown_tags"]) == set(extra.unknown if extra else ())
    assert any(len(r["known_present_tags"]) > 1 for r in rows.values())
