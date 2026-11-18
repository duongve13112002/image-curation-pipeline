"""T-CTXGEN fix round 1 regressions (review findings F1, F2, F4; the reviewers' probes P1-P4 with the expectations
reversed). Every answer comes from the loopback OpenAI-compatible server of `tests/vlm/doubles.py`: a LABELLED TEST
DOUBLE, never live evidence of a model."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_ctxgen_stage import Rig, files, folder_of, writer

import curation.concepts.context as ctxmod
from c_helpers import build_project
from curation.cli.outcome import from_context_export
from curation.concepts.errors import ConceptsInputError
from curation.vlm import ImageError
from curation.vlm.errors import RequestTooLarge
from doubles import Received, Reply, openai_reply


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
    assert (
        "no hard link" in rep.reasons["main/x/info.txt"] and "test double" in rep.reasons["main/x/info.txt"]
    )
    assert _temps(rig) == [] and not (rig.p.root / "in/x/info.txt").exists()
    out = from_context_export(rep)
    assert out.sub_not_run == 2 and any("no hard link" in ln for ln in out.lines)
