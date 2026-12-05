"""T-CTXGEN fix round 1 regressions (review findings F1, F2, F4; the reviewers' probes P1-P4 with the expectations
reversed). Every answer comes from the loopback OpenAI-compatible server of `tests/vlm/doubles.py`: a LABELLED TEST
DOUBLE, never live evidence of a model."""

from __future__ import annotations

import base64
import dataclasses
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_ctxgen_stage import Rig, files, folder_of, writer

import curation.concepts.context as ctxmod
from c_helpers import build_project, s3_values
from curation.cli.outcome import from_context_export
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.concepts.settings import ConceptsSettings
from curation.vlm import ImageError
from curation.vlm.errors import RequestTooLarge
from doubles import Received, Reply, openai_reply


def test_unsafe_concept_name_is_refused_before_context_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = s3_values(tmp_path)
    values["input"]["folder_mode"]["concept_text_file"]["names"] = ["../outside.txt"]
    calls: list[bool] = []
    monkeypatch.setattr(ctxmod, "export_concept_context", lambda *_: calls.append(True))
    with pytest.raises(ConceptsConfigError, match="concept_text_file.names"):
        ctxmod.export_concept_context(None, ConceptsSettings.from_values(values), None)
    assert calls == [] and not (tmp_path / "outside.txt").exists()


@pytest.fixture
def rig(root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    return Rig(build_project(root, files()), make_double(writer()), tmp_path_factory.mktemp("v"))


def _answer(f: str, keywords: list[str]) -> Reply:
    body = {"keywords": keywords, "description": f"About {f}.", "language": "English"}
    return Reply(200, openai_reply(None, content=json.dumps(body)))


def _mixed(rec: Received) -> Reply:
    f = folder_of(rec)  # x: unserializable every time (a keyword holding the separator); zz: fine
    return _answer(f, [f"a|{f}"] if f == "x" else [f"kw-{f}"])


# ---- F2 (a): a re-ask round max_calls cannot cover keeps the paid answers --------------------------------------------
def test_a_reask_round_out_of_max_calls_commits_the_paid_answers_and_asks_only_the_rest_later(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    d = make_double(_mixed)
    rig = Rig(build_project(root, files()), d, tmp_path_factory.mktemp("v"))
    rep = rig.run(max_calls=2, failed_reasks=1)
    src = rep.sources["main"]
    assert d.count == 2 and "max_calls 2" in str(src.stopped)
    assert (src.n_generated, src.n_waiting, src.blocks_ran) == (1, 1, 1)  # committed: zz's answer is kept
    with pytest.raises(ConceptsInputError, match="1 concept folder"):
        rig.concepts(failed_reasks=1)  # x's re-ask is still owed: S3 waits, never the folder name silently
    rep2 = rig.run(max_calls=3, failed_reasks=1)
    assert d.count == 3 and not rep2.stopped  # only x's re-ask is paid; zz is never asked again
    assert [folder_of(r) for r in d.received[2:]] == ["x"]
    concepts = rig.concepts(failed_reasks=1)
    assert concepts["zz"].keywords_source == "generated"
    assert (
        concepts["x"].keywords_source == "folder_name"
        and "generated:unserializable" in concepts["x"].keyword_problems
    )
    # raising failed_reasks makes the spent failure unsettled again: S3 waits, the stage asks x once more
    with pytest.raises(ConceptsInputError, match="1 concept folder"):
        rig.concepts(failed_reasks=2)
    rig.run(max_calls=3, failed_reasks=2)
    assert d.count == 4 and folder_of(d.received[-1]) == "x"
    rig.run(max_calls=3, failed_reasks=2)
    assert d.count == 4  # settled now: a rerun sends nothing


# ---- F2 (b): one folder over the byte cap is its own status ----------------------------------------------------------
def _sizes(recs: list[Received]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in recs:
        n = 0
        for p in r.json["messages"][0]["content"]:
            if p.get("type") == "image_url":
                n += len(base64.b64decode(p["image_url"]["url"].split(",", 1)[1]))
        out[folder_of(r)] = n
    return out


def test_one_oversized_folder_gets_its_own_status_and_the_others_are_paid_once(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    d = make_double(writer())
    rig = Rig(build_project(root, files()), d, tmp_path_factory.mktemp("v"))
    rig.run()
    sizes = _sizes(d.received)
    assert sizes["zz"] < sizes["x"], sizes
    tpl = rig.p.root / "prompts" / "concept_context_v0.md"
    tpl.write_bytes(tpl.read_bytes() + b"\n")  # a new stage hash: a fresh run of both folders

    def cap(data: dict[str, Any]) -> None:
        data["vlm"]["backends"]["main"]["max_request_image_bytes"] = sizes["zz"]

    before = d.count
    rep = rig.run(tweak=cap)
    rep2 = rig.run(tweak=cap)
    assert not rep.stopped and not rep2.stopped
    assert [folder_of(r) for r in d.received[before:]] == ["zz"]  # zz paid once over two runs; x never sent
    assert rep.sources["main"].n_failed == 1 and rep.sources["main"].n_generated == 1
    x = rig.concepts(tweak=cap)[
        "x"
    ]  # S3 does not wait for a client-side refusal: the folder name, with the reason
    assert x.keywords_source == "folder_name" and "generated:request_too_large" in x.keyword_problems
    rig.run()  # the cap raised back: the stage checks x again and now pays for it
    assert [folder_of(r) for r in d.received[before:]] == ["zz", "x"]
    assert rig.concepts()["x"].keywords_source == "generated"


@pytest.mark.parametrize(
    ("error", "status"), [(RequestTooLarge("big"), "request_too_large"), (ImageError("bad"), "image_error")]
)
def test_a_client_side_refusal_is_a_per_folder_status_never_a_stage_stop(
    error: Exception, status: str
) -> None:
    outcome = SimpleNamespace(error=error, attempts_sent=0, result=None)  # labelled stand-in for an `Outcome`
    got, filled = ctxmod._classify(outcome, None)  # type: ignore[arg-type]
    assert got == status and type(error).__name__ in filled["error"]


def test_a_stage_wide_stop_after_a_paid_answer_commits_it(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """A provider stop (401) on one request: the answer already paid in the block is committed, the other folder waits."""
    state = {"served": 0, "down": True}

    def handle(rec: Received) -> Reply:
        state["served"] += 1
        if state["down"] and state["served"] > 1:
            return Reply(401, {"error": {"message": "unauthorized (double)"}})
        return writer()(rec)

    d = make_double(handle)
    rig = Rig(build_project(root, files()), d, tmp_path_factory.mktemp("v"))
    rep = rig.run()
    src = rep.sources["main"]
    assert src.stopped and src.blocks_ran == 1 and (src.n_generated, src.n_waiting) == (1, 1)
    first = folder_of(d.received[0])
    with pytest.raises(ConceptsInputError, match="1 concept folder"):
        rig.concepts()
    state["down"] = False
    n = d.count
    rig.run()
    assert {folder_of(r) for r in d.received[n:]} == {"x", "zz"} - {first}  # only the folder never answered


# ---- F1: a CSV row added after generation wins over the export step --------------------------------------------------
@pytest.mark.parametrize("output", ["in_place", "export"])
def test_a_csv_row_added_later_is_never_overridden_by_the_export_step(rig: Rig, output: str) -> None:
    rig.run()
    assert rig.concepts()["x"].keywords_source == "generated"
    csv = rig.p.root / "in" / "mapping.csv"
    assert csv.is_file()
    csv.write_bytes(csv.read_bytes() + b"x,Ex,User description\n")
    assert rig.concepts()["x"].keywords_source == "csv"
    s, _ = rig.parts(output=output)
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert rep.superseded == ["main/x/info.txt"] and rep.written == ["main/zz/info.txt"]
    assert not (rig.p.root / "in/x/info.txt").exists()
    after = rig.concepts(output=output)["x"]
    assert after.keywords_source == "csv" and after.keywords == ("Ex",)
    if output == "export":
        data = rig.p.store.local_root()
        assert data is not None and not (data / "context-export/main/x/info.txt").exists()
        index = json.loads((data / "context-export/context_export.json").read_text("utf-8"))
        assert {f["folder"] for f in index["files"]} == {"zz"}
    assert any("superseded" in ln and "main/x/info.txt" in ln for ln in from_context_export(rep).lines)


# ---- F4: in-place temporary file handling -----------------------------------------------------------------------------
def _temps(rig: Rig) -> list[str]:
    return sorted(p.name for p in (rig.p.root / "in").rglob("*.ctxgen.tmp"))


def test_an_in_place_write_failure_leaves_no_file_in_the_input_root(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.run()
    s, _ = rig.parts(output="in_place")
    real_open = open

    class Boom:
        def __init__(self, fh: Any) -> None:
            self.fh = fh

        def __enter__(self) -> Boom:
            return self

        def __exit__(self, *a: Any) -> None:
            self.fh.close()

        def write(self, _b: bytes) -> int:
            raise OSError(28, "No space left on device (test double)")

    def fake_open(path: Any, mode: str = "r", *a: Any, **k: Any) -> Any:
        fh = real_open(path, mode, *a, **k)
        return Boom(fh) if str(path).endswith(".ctxgen.tmp") else fh

    monkeypatch.setattr(ctxmod, "open", fake_open, raising=False)
    with pytest.raises(OSError, match="test double"):
        ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert _temps(rig) == [] and not (rig.p.root / "in/x/info.txt").exists()


def test_a_stale_temporary_file_of_an_earlier_run_is_neither_a_crash_nor_touched(rig: Rig) -> None:
    rig.run()
    stale = rig.p.root / "in/x" / f".info.txt.{os.getpid()}.ctxgen.tmp"  # the pre-fix name of this process
    stale.write_bytes(b"old")
    s, _ = rig.parts(output="in_place")
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert "main/x/info.txt" in rep.written
    assert stale.read_bytes() == b"old" and _temps(rig) == [stale.name]  # only the earlier file, never ours


def test_a_filesystem_without_hard_links_is_reported_as_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.run()
    s, _ = rig.parts(output="in_place")

    def no_link(src: Any, dst: Any) -> None:  # labelled stand-in for exFAT / FAT / some SMB shares
        raise OSError(1, "Operation not permitted (test double)")

    monkeypatch.setattr(ctxmod.os, "link", no_link)
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert sorted(rep.refused) == ["main/x/info.txt", "main/zz/info.txt"] and rep.written == []
    reason = rep.reasons["main/x/info.txt"]
    assert "hard link refused" in reason and "EPERM" in reason and "test double" in reason
    assert _temps(rig) == [] and not (rig.p.root / "in/x/info.txt").exists()
    out = from_context_export(rep)
    assert out.sub_not_run == 2 and any("EPERM" in ln for ln in out.lines)


# ---- fix round 2 (re-review RR1-RR3) ----------------------------------------------------------------------------------
def _oversized_rig(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Rig, Any, Any, int]:
    """A rig whose second run asks x (over the byte cap, refused client-side, free) and zz (fits, paid)."""
    d = make_double(writer())
    rig = Rig(build_project(root, files()), d, tmp_path_factory.mktemp("v"))
    rig.run()
    sizes = _sizes(d.received)
    tpl = rig.p.root / "prompts" / "concept_context_v0.md"
    tpl.write_bytes(tpl.read_bytes() + b"\n")  # a new stage hash: both folders are asked again

    def cap(data: dict[str, Any]) -> None:
        data["vlm"]["backends"]["main"]["max_request_image_bytes"] = sizes["zz"]

    return rig, d, cap, d.count


def test_max_calls_counts_only_requests_that_reached_the_provider_across_blocks(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """RR2: x is refused by the byte cap (no request), zz is paid: one call of `max_calls` 1 covers the stage."""
    rig, d, cap, before = _oversized_rig(root, make_double, tmp_path_factory)
    rep = rig.run(tweak=cap, max_calls=1, block_folders=1)
    src = rep.sources["main"]
    assert not rep.stopped and src.blocks_ran == 2 and src.n_generated == 1 and src.n_failed == 1
    assert [folder_of(r) for r in d.received[before:]] == ["zz"]


def test_the_room_check_reserves_no_slot_for_a_refusal_the_client_makes_for_free(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """RR2: one block holding x (refused, free) and zz (paid) needs room for one request, not two."""
    rig, d, cap, before = _oversized_rig(root, make_double, tmp_path_factory)
    rep = rig.run(tweak=cap, max_calls=1)
    src = rep.sources["main"]
    assert not rep.stopped and src.blocks_ran == 1 and (src.n_generated, src.n_failed) == (1, 1)
    assert [folder_of(r) for r in d.received[before:]] == ["zz"]


def test_a_block_with_more_requests_than_room_sends_the_room_and_keeps_the_rest_for_the_next_run(
    rig: Rig,
) -> None:
    """The wave never sends more than `max_calls` leaves: one folder is paid and committed, the other waits."""
    rep = rig.run(max_calls=1)
    src = rep.sources["main"]
    assert rig.double.count == 1 and "max_calls 1" in str(src.stopped)
    assert (src.blocks_ran, src.n_generated, src.n_waiting) == (1, 1, 1)
    rig.run(max_calls=1)
    assert rig.double.count == 2 and len({folder_of(r) for r in rig.double.received}) == 2


# ---- RR1: the export step removes the mirror file of a folder that is superseded now ---------------------------------
def _supersede_x(rig: Rig) -> Any:
    csv = rig.p.root / "in" / "mapping.csv"
    csv.write_bytes(csv.read_bytes() + b"x,Ex,User description\n")
    return csv


def test_a_superseded_folders_mirror_file_from_an_earlier_export_is_removed_never_an_input(rig: Rig) -> None:
    rig.run()
    s, _ = rig.parts(output="export")
    rep1 = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    data = rig.p.store.local_root()
    assert data is not None and "main/x/info.txt" in rep1.written
    stale, kept = data / "context-export/main/x/info.txt", data / "context-export/main/zz/info.txt"
    assert stale.is_file()
    csv = _supersede_x(rig)
    csv_before, tree_before = csv.read_bytes(), sorted(p.name for p in (rig.p.root / "in").rglob("*"))
    rep2 = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert rep2.superseded == ["main/x/info.txt"] and rep2.removed == ["main/x/info.txt"]
    assert not stale.exists() and kept.is_file()  # only the superseded folder's file goes
    assert (
        csv.read_bytes() == csv_before
        and sorted(p.name for p in (rig.p.root / "in").rglob("*")) == tree_before
    )
    index = json.loads((data / "context-export/context_export.json").read_text("utf-8"))
    assert {f["folder"] for f in index["files"]} == {"zz"}
    assert any("removed" in ln and "main/x/info.txt" in ln for ln in from_context_export(rep2).lines)
    rep3 = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert rep3.removed == [] and rep3.superseded == ["main/x/info.txt"]  # nothing left to remove: idempotent


def test_a_superseded_mirror_file_that_is_a_link_is_refused_and_its_target_kept(
    rig: Rig, tmp_path: Path
) -> None:
    rig.run()
    s, _ = rig.parts(output="export")
    ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    data = rig.p.store.local_root()
    assert data is not None
    folder = data / "context-export/main/x"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "info.txt").write_bytes(b"not ours")
    (folder / "info.txt").unlink()
    folder.rmdir()
    if os.name == "nt":  # a junction needs no privilege (a symbolic link does)
        import _winapi

        _winapi.CreateJunction(str(outside), str(folder))
    else:
        folder.symlink_to(outside, target_is_directory=True)
    _supersede_x(rig)
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert rep.removed == [] and rep.refused == ["main/x/info.txt"]
    assert (outside / "info.txt").read_bytes() == b"not ours"  # the file behind the link is never touched


# ---- RR3: the real reason of a refused write --------------------------------------------------------------------------
def test_a_link_error_other_than_no_hard_links_is_reported_with_its_real_reason(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.run()
    s, _ = rig.parts(output="in_place")

    def denied(src: Any, dst: Any) -> None:
        raise PermissionError(13, "Permission denied (test double)")

    monkeypatch.setattr(ctxmod.os, "link", denied)
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    reason = rep.reasons["main/x/info.txt"]
    assert "EACCES" in reason and "Permission denied" in reason and "PermissionError" in reason
    assert "no hard link here" not in reason
    assert _temps(rig) == [] and not (rig.p.root / "in/x/info.txt").exists()


def test_a_temporary_file_that_cannot_be_created_is_refused_with_its_reason_and_leaves_no_file(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.run()
    s, _ = rig.parts(output="in_place")
    real_open = open

    def read_only(path: Any, mode: str = "r", *a: Any, **k: Any) -> Any:
        if str(path).endswith(".ctxgen.tmp"):
            raise PermissionError(13, "Permission denied (test double)")
        return real_open(path, mode, *a, **k)

    monkeypatch.setattr(ctxmod, "open", read_only, raising=False)
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)  # no raw exception
    assert sorted(rep.refused) == ["main/x/info.txt", "main/zz/info.txt"] and rep.written == []
    reason = rep.reasons["main/x/info.txt"]
    assert "EACCES" in reason and "cannot be created" in reason
    assert _temps(rig) == [] and not (rig.p.root / "in/x/info.txt").exists()
    assert from_context_export(rep).sub_not_run == 2


# ---- T-P3BATCH3 items 1 and 2 (T-CTXGEN residuals A and B) ------------------------------------------------------------
def test_a_mirror_file_whose_stored_text_is_no_longer_ok_is_removed_and_a_listed_orphan_too(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    mode = {"bad": False}

    def handler(rec: Received) -> Reply:
        f = folder_of(rec)
        return _answer(f, [f"a|{f}"] if mode["bad"] and f == "x" else [f"kw-{f}"])  # "|" is unserializable

    rig = Rig(build_project(root, files()), make_double(handler), tmp_path_factory.mktemp("v"))
    rig.run()
    s, _ = rig.parts(output="export")
    ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    data = rig.p.store.local_root()
    assert data is not None
    mirror = data / "context-export/main"
    assert (mirror / "x/info.txt").is_file() and (mirror / "zz/info.txt").is_file()
    orphan = mirror / "gone/info.txt"  # a folder that left the dataset: no concept, no stored text
    orphan.parent.mkdir()
    orphan.write_bytes(b"old")
    tpl = rig.p.root / "prompts" / "concept_context_v0.md"
    tpl.write_bytes(tpl.read_bytes() + b"\n")  # a new stage hash; x is now answered unserializable
    mode["bad"] = True
    rig.run()
    rep = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert sorted(rep.removed) == ["main/gone/info.txt", "main/x/info.txt"]
    assert not (mirror / "x/info.txt").exists() and not orphan.exists() and (mirror / "zz/info.txt").is_file()
    index = json.loads((data / "context-export/context_export.json").read_text("utf-8"))
    assert {f["folder"] for f in index["files"]} == {"zz"}
    assert any("removed" in ln and "main/x/info.txt" in ln for ln in from_context_export(rep).lines)
    rep2 = ctxmod.export_concept_context(rig.p.store, s, s.create_context)
    assert rep2.removed == []  # idempotent


def test_an_info_folder_that_cannot_be_created_is_refused_with_its_reason_never_raw(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.run()
    s, _ = rig.parts(output="in_place")
    source = dataclasses.replace(s.sources[0], info_root="info")
    real_mkdir = Path.mkdir

    def read_only(self: Path, *a: Any, **k: Any) -> None:
        if self.name in ("x", "zz") and self.parent.name == "info":
            raise PermissionError(13, "Permission denied (test double)")
        real_mkdir(self, *a, **k)

    monkeypatch.setattr(Path, "mkdir", read_only)
    rep = ctxmod.ExportReport("in_place")
    ctxmod._write_in_place(rig.p.store, s, source, "x", b"raw", rep, "main/x/info.txt")  # no raw exception
    assert rep.refused == ["main/x/info.txt"] and rep.written == []
    reason = rep.reasons["main/x/info.txt"]
    assert "EACCES" in reason and "info folder cannot be created" in reason
    assert not (rig.p.root / "info/x").exists()


@pytest.mark.parametrize("info_root", [None, "info"])
def test_in_place_refuses_parent_and_external_junction(rig: Rig, info_root: str | None) -> None:
    rig.run()
    settings, _ = rig.parts(output="in_place")
    source = dataclasses.replace(settings.sources[0], info_root=info_root)
    base = rig.p.root / (info_root or "in")
    base.mkdir(exist_ok=True)
    outside = rig.p.root / "outside"
    outside.mkdir()
    link = base / "redirect"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    for folder in ("../outside", "redirect"):
        rep = ctxmod.ExportReport("in_place")
        ctxmod._write_in_place(rig.p.store, settings, source, folder, b"raw", rep, folder)
        assert rep.refused == [folder] and not rep.written
    assert not list(outside.iterdir())
