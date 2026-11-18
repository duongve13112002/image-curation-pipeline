"""T-CTXGEN stage `concept_context`, discovery source `generated`, S3 refusal and the export step (decisions 326, 327,
330). Every answer comes from the loopback OpenAI-compatible server of `tests/vlm/doubles.py`: a LABELLED TEST DOUBLE,
never live evidence of a model. Images are tiny synthetic JPEGs (`c_helpers.tinted_jpeg`)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from c_helpers import Project, build_project, tinted_jpeg
from curation.concepts.context import (
    ContextSettings,
    _local_root,
    export_concept_context,
    run_concept_context,
)
from curation.concepts.errors import ConceptsConfigError, ConceptsInputError
from curation.concepts.run import prepare_source
from curation.profile import thaw
from curation.profile.sentinels import Sentinel
from curation.vlm import VlmClient
from curation.vlm.settings import VlmSettings
from doubles import Received, Reply, openai_reply
from vlm_helpers import make_profile, new_root

REPO = Path(__file__).resolve().parents[2]
CTX: dict[str, Any] = {
    "enabled": True,
    "reference_images": 3,
    "folder_images": 3,
    "output": "export",
    "export_dir": "context-export",
    "block_folders": 8,
    "max_calls": 20,
    "failed_reasks": 0,
}


def files() -> dict[str, bytes]:
    """`x` and `zz` have no text and no CSV row (targets); `zz` has a reference folder; `y` has a text file and `c` a
    CSV row (never targets)."""
    out: dict[str, bytes] = {}
    for i, name in enumerate(("p1.jpg", "p2.jpg", "p10.jpg")):
        out[f"x/{name}"] = tinted_jpeg((60 + 30 * i, 90, 200), 500 + i)
        out[f"zz/{name}"] = tinted_jpeg((200, 60 + 30 * i, 90), 510 + i)
    out["zz/reference/r1.jpg"] = tinted_jpeg((10, 10, 10), 520)
    out["zz/reference/r2.jpg"] = tinted_jpeg((20, 20, 20), 521)
    out["y/p1.jpg"] = tinted_jpeg((90, 200, 60), 530)
    out["y/info.txt"] = b"Yaks | Oxen\nLarge animals.\n"
    out["c/p1.jpg"] = tinted_jpeg((150, 150, 150), 540)
    out["mapping.csv"] = b"folder,name,description\nc,Cups,Drinking cups\n"
    return out


def folder_of(rec: Received) -> str:
    text = "".join(p["text"] for p in rec.json["messages"][0]["content"] if p.get("type") == "text")
    start = text.index('{"folder_name"')
    return str(json.loads(text[start : text.index("}", start) + 1])["folder_name"])


def n_images(rec: Received) -> int:
    return sum(1 for p in rec.json["messages"][0]["content"] if p.get("type") == "image_url")


def writer(
    keywords: Callable[[str], list[str]] = lambda f: [f"kw-{f}", "second"],
) -> Callable[[Received], Reply]:
    def handle(rec: Received) -> Reply:
        f = folder_of(rec)
        body = {"keywords": keywords(f), "description": f"About {f}.", "language": "English"}
        return Reply(200, openai_reply(None, content=json.dumps(body)))

    return handle


class Rig:
    def __init__(self, p: Project, double: Any, base: Path) -> None:
        self.p, self.double, self.vroot = p, double, new_root(base)
        for rel in ("prompts/concept_context_v0.md", "contracts/schemas/concept_context.v0.schema.json"):
            (p.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(
                REPO / rel, p.root / rel
            )  # the repository's own artifacts, read from the project root

    def parts(
        self, tweak: Callable[[dict[str, Any]], None] | None = None, **ctx: Any
    ) -> tuple[Any, VlmSettings]:
        cfg = make_profile(self.vroot, urls={"main": self.double.url}, budgets={"main": 100}, tweak=tweak)
        vlm = VlmSettings.from_config(cfg, self.vroot, ("context_writer",))
        block = {**CTX, **ctx}
        s = self.p.settings(**{"input.folder_mode.create_context": block, "vlm": thaw(cfg.values)["vlm"]})
        return s, vlm

    def run(self, tweak: Callable[[dict[str, Any]], None] | None = None, **ctx: Any) -> Any:
        s, vlm = self.parts(tweak, **ctx)
        client = VlmClient(vlm, self.p.store, sleep=lambda _: None)
        try:
            return run_concept_context(self.p.store, s, s.create_context, vlm, client, run_id="run-ctx")
        finally:
            client.close()

    def concepts(self, **ctx: Any) -> dict[str, Any]:
        s, _ = self.parts(**ctx)
        return {c.folder: c for c in prepare_source(self.p.store, s, s.sources[0]).discovery.concepts}


@pytest.fixture
def rig(root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    return Rig(build_project(root, files()), make_double(writer()), tmp_path_factory.mktemp("v"))


def test_targets_get_a_generated_text_s3_reads_it_and_a_rerun_sends_nothing(rig: Rig) -> None:
    rep = rig.run()
    src = rep.sources["main"]
    assert (src.n_targets, src.n_generated, src.n_failed, rig.double.count) == (2, 2, 0, 2)
    asked = {folder_of(r): n_images(r) for r in rig.double.received}
    assert asked == {"x": 3, "zz": 2}  # zz: its 2 references; x: its 3 stills
    lines = rep.lines()
    assert "role context_writer: backend main (no backend set: vlm.backends.main, decision 327)" in lines
    assert any(
        ln.strip().startswith("x: generated from 3 folder image(s), language 'English'") for ln in lines
    )
    assert any(
        "zz: generated from 2 reference image(s)" in ln and "prompt concept_context_v0" in ln for ln in lines
    )
    concepts = rig.concepts()
    assert concepts["x"].keywords_source == "generated" and concepts["x"].keywords == ("kw-x", "second")
    assert concepts["x"].description == "About x."
    assert (concepts["y"].keywords_source, concepts["c"].keywords_source) == ("text_file", "csv")
    again = rig.run()
    assert rig.double.count == 2 and again.sources["main"].blocks_done_before == 1  # zero calls on a rerun


def test_s3_refuses_while_a_target_waits_and_disabled_changes_nothing(rig: Rig) -> None:
    with pytest.raises(ConceptsInputError, match="2 concept folder.*run concept_context"):
        rig.concepts()
    off = rig.concepts(enabled=False)
    assert off["x"].keywords_source == "folder_name" and off["x"].keywords == ("x",)
    with pytest.raises(ConceptsConfigError, match="enabled is false"):
        rig.run(enabled=False)
    assert rig.double.count == 0


def test_image_counts_k_and_m_change_the_request_and_recompute_only_that_folder(rig: Rig) -> None:
    rig.run()
    rig.run(folder_images=2)  # x's key changes (2 stills, natural order p1, p2), zz's does not (references)
    assert rig.double.count == 3 and n_images(rig.double.received[-1]) == 2
    assert folder_of(rig.double.received[-1]) == "x"
    rig.run(folder_images=2, reference_images=1)
    assert rig.double.count == 4 and (
        folder_of(rig.double.received[-1]),
        n_images(rig.double.received[-1]),
    ) == (
        "zz",
        1,
    )


def test_a_changed_prompt_id_or_sampling_recomputes_and_block_size_reuses(rig: Rig) -> None:
    rig.run()
    rig.run(block_folders=1)  # other shards, same rows: reused by folder key
    assert rig.double.count == 2

    def sampling(data: dict[str, Any]) -> None:
        data["vlm"]["roles"]["context_writer"]["sampling"]["temperature"] = 0.7

    rig.run(tweak=sampling)
    assert rig.double.count == 4

    def other_prompt(data: dict[str, Any]) -> None:
        data["vlm"]["roles"]["context_writer"]["prompt_id"] = "concept_context_v9"

    with pytest.raises(ConceptsConfigError, match="prompt_id"):
        rig.run(tweak=other_prompt)  # a prompt id the step has no template of is refused before any call
    assert rig.double.count == 4


def test_template_bytes_enter_the_stage_hash(rig: Rig) -> None:
    rig.run()
    path = rig.p.root / "prompts/concept_context_v0.md"
    path.write_bytes(path.read_bytes() + b"\n")
    rig.run()
    assert rig.double.count == 4


def test_max_calls_stops_cleanly_and_ask_user_refuses_every_call(rig: Rig) -> None:
    rep = rig.run(max_calls=1, block_folders=1)
    assert rig.double.count == 1 and rep.stopped and "max_calls 1" in str(rep.sources["main"].stopped)
    with pytest.raises(ConceptsInputError, match="1 concept folder"):
        rig.concepts()  # the second target still waits
    with pytest.raises(ConceptsConfigError, match="ask_user"):
        rig.run(max_calls=Sentinel("ask_user"))
    assert rig.double.count == 1
    rig.run(max_calls=5)
    assert rig.double.count == 2  # the committed block is reused, only the stopped one is asked


@pytest.mark.parametrize(("reasks", "calls"), [(0, 2), (1, 4)])
def test_an_unserializable_answer_is_reasked_then_the_folder_name_with_a_reason(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory, reasks: int, calls: int
) -> None:
    bad = make_double(writer(lambda f: [f"a|{f}"]))  # a keyword holding the separator cannot round-trip
    rig = Rig(build_project(root, files()), bad, tmp_path_factory.mktemp("v"))
    rep = rig.run(failed_reasks=reasks)
    assert bad.count == calls and rep.sources["main"].n_failed == 2
    x = rig.concepts(failed_reasks=reasks)["x"]
    assert x.keywords_source == "folder_name" and "generated:unserializable" in x.keyword_problems


def test_export_mirrors_the_texts_and_is_idempotent(rig: Rig) -> None:
    rig.run()
    s, _ = rig.parts(export_dir="my-ctx")
    first = export_concept_context(rig.p.store, s, s.create_context)
    data = rig.p.store.local_root()
    assert data is not None
    assert sorted(first.written) == ["main/x/info.txt", "main/zz/info.txt"]
    assert (data / "my-ctx/main/x/info.txt").read_bytes() == b"kw-x|second\nAbout x.\n"
    index = json.loads((data / "my-ctx/context_export.json").read_text("utf-8"))
    assert {f["folder"] for f in index["files"]} == {"x", "zz"}
    assert not (rig.p.root / "in/x/info.txt").exists()  # the input root is untouched
    second = export_concept_context(rig.p.store, s, s.create_context)
    assert second.written == [] and len(second.unchanged) == 2


def test_in_place_writes_never_overwrites_and_keeps_generated_provenance(rig: Rig) -> None:
    rig.run()
    (rig.p.root / "in/zz/info.txt").write_bytes(b"Mine\n")  # the user's file: skipped, never overwritten
    s, _ = rig.parts(output="in_place")
    rep = export_concept_context(rig.p.store, s, s.create_context)
    # fix round 1 (F1): zz's own file gives the concept now, so its stored text is superseded, never written
    assert rep.written == ["main/x/info.txt"] and rep.superseded == ["main/zz/info.txt"] and rep.skipped == []
    assert (rig.p.root / "in/zz/info.txt").read_bytes() == b"Mine\n"
    assert not any(p.name.endswith(".ctxgen.tmp") for p in (rig.p.root / "in/x").iterdir())
    concepts = rig.concepts(output="in_place")
    assert concepts["x"].keywords_source == "generated"  # byte-equal file keeps its provenance (Q4)
    assert concepts["zz"].keywords_source == "text_file"
    again = export_concept_context(rig.p.store, s, s.create_context)
    assert again.written == [] and again.skipped == ["main/x/info.txt"]
    assert again.superseded == ["main/zz/info.txt"]


def test_in_place_refuses_a_link_on_the_path(rig: Rig) -> None:
    rig.run()
    # a link that stays inside the root (one outside it is already refused by the input view while discovery reads)
    elsewhere = rig.p.root / "in" / "moved-x"
    shutil.move(str(rig.p.root / "in/x"), str(elsewhere))
    link = rig.p.root / "in/x"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(elsewhere), str(link))  # no privilege needed, unlike a symlink
        else:
            os.symlink(elsewhere, link, target_is_directory=True)
    except OSError as exc:  # pragma: no cover - platform without links
        pytest.skip(f"cannot create a link here: {exc}")
    s, _ = rig.parts(output="in_place")
    rep = export_concept_context(rig.p.store, s, s.create_context)
    assert "main/x/info.txt" in rep.refused and not (elsewhere / "info.txt").exists()


def test_in_place_refuses_an_object_store_root(rig: Rig) -> None:
    with pytest.raises(ConceptsConfigError, match="object store"):
        _local_root(rig.p.store, "s3://bucket/data", "input.sources[main].root")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("enabled", "yes"),
        ("reference_images", 0),
        ("folder_images", 0),
        ("output", "overwrite"),
        ("export_dir", "a/b"),
        ("export_dir", ".."),
        ("block_folders", 0),
        ("max_calls", -1),
        ("failed_reasks", -1),
        ("folder_images", None),
    ],
)
def test_bad_create_context_values_are_refused(key: str, value: Any) -> None:
    block = {**CTX, key: value}
    with pytest.raises(ConceptsConfigError, match=f"create_context.{key}"):
        ContextSettings.from_values({"input": {"folder_mode": {"create_context": block}}, "vlm": {}})


def test_a_missing_create_context_key_is_refused() -> None:
    block = {k: v for k, v in CTX.items() if k != "failed_reasks"}
    with pytest.raises(ConceptsConfigError, match="failed_reasks is missing"):
        ContextSettings.from_values({"input": {"folder_mode": {"create_context": block}}})
