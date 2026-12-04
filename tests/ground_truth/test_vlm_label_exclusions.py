"""T-KWREFIT (decisions 552, 561): the VLM label-exclusion table: the CSV import by header, the refusals (option A: request
kind `keyword` only), the committed table and its digest. Plain rows and a real temporary store; no model, no network."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.ground_truth.judgment_seal import SEAL_SUFFIX, digest, make_seal
from curation.ground_truth.keyword_judge import JUDGMENT_SCHEMA, SCHEMA_ID, VISIBLE
from curation.ground_truth.keywords import Compare
from curation.ground_truth.vlm_label_exclusions import (
    CSV_HEADER,
    FORMAT_VERSION,
    REASON_TWO_FAMILY,
    SCHEMA,
    ExclusionError,
    JudgeEvidence,
    build_rows,
    canonical_digest,
    check_rows,
    import_exclusions,
    load_judge_evidence,
    parse_csv,
    read_exclusions,
)

NFC = Compare("NFC", True)
SEP = "|"
EVIDENCE: tuple[JudgeEvidence, ...] = ()
TEXT = (
    "source_id,relative_path,request_kind,asked,decision,reason\n"
    "sc-a,chó/1.gif,keyword,dog,552,gt_error_two_family_agreement\n"
    "sc-a,カヤック/2.jpg,keyword,159.people,552,gt_error_two_family_agreement\n"
)


@pytest.fixture(autouse=True)
def sealed_evidence(tmp_path: Path) -> None:
    global EVIDENCE
    families = {"model-a": "claude", "model-b": "codex"}
    EVIDENCE = tuple(
        load_judge_evidence(_write_sealed_verdict(tmp_path, agent, model, family), families)
        for agent, model, family in (("a", "model-a", "claude"), ("b", "model-b", "codex"))
    )


def files() -> dict[str, list[dict[str, Any]]]:
    return {
        "sc-a": [
            {"source_id": "sc-a", "relative_path": p, "status": "ok", "content_id": c}
            for p, c in (("chó/1.gif", "c1"), ("カヤック/2.jpg", "c2"), ("x/3.jpg", "c3"))
        ]
    }


def rows_of(text: str = TEXT) -> list[dict[str, Any]]:
    return build_rows(text, files(), NFC, SEP, EVIDENCE)


def test_the_csv_rows_resolve_to_contents_and_keep_the_text_verbatim() -> None:
    rows = rows_of()
    assert [(r["content_id"], r["keywords"], r["request_kind"]) for r in rows] == [
        ("c1", ["dog"], "keyword"),
        ("c2", ["159.people"], "keyword"),
    ]
    assert rows[1]["relative_path"] == "カヤック/2.jpg" and rows[0]["decision"] == 552
    assert rows[0]["reason"] == REASON_TWO_FAMILY and rows[0]["evidence_sha256"] == [
        e.sha256 for e in EVIDENCE
    ]
    assert [r["source_row"] for r in rows] == [1, 2] and len(rows[0]["source_sha256"]) == 64
    assert set(rows[0]) == set(SCHEMA.names) and rows[0]["version"] == FORMAT_VERSION


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            "sc-a,chó/1.gif,keyword,dog",
            "sc-a,chó/9.gif,keyword,dog",
            "not one decoded image",
        ),  # (4) unresolvable path
        ("sc-a,chó/1.gif,keyword,dog", "sc-z,chó/1.gif,keyword,dog", "not among the scenarios"),
        (
            "カヤック/2.jpg,keyword,159.people",
            "chó/1.gif,keyword,DOG",
            "same image, kind and asked text",
        ),  # (5)
        ("chó/1.gif,keyword,dog", "chó/1.gif,own,dog", "request kind"),  # (6) option A: keyword only
        ("chó/1.gif,keyword,dog", "chó/1.gif,candidate,dog", "request kind"),
        ("chó/1.gif,keyword,dog", "chó/1.gif,router,dog", "request kind"),
        ("chó/1.gif,keyword,dog", "chó/1.gif,concept,dog", "request kind"),
        ("dog,552,", "dog,,", "decision"),  # (7) empty decision
        ("dog,552,", "dog,0,", "decision"),
        ("dog,552,gt_error_two_family_agreement", "dog,552,", "reason"),
        ("dog,552,gt_error_two_family_agreement", "dog,552,looks_wrong", "reason"),
        ("keyword,dog,", "keyword,,", "asked"),
        ("keyword,dog,", "keyword,dog|puppy,", "one keyword"),
        ("source_id,relative_path", "source,relative_path", "header"),
    ],
)
def test_a_row_that_cannot_be_read_or_resolved_refuses_the_import(old: str, new: str, message: str) -> None:
    assert old in TEXT
    with pytest.raises(ExclusionError, match=message):
        rows_of(TEXT.replace(old, new, 1))


def test_an_import_without_evidence_or_without_rows_is_refused() -> None:
    with pytest.raises(ExclusionError, match="evidence"):
        build_rows(TEXT, files(), NFC, SEP, ())
    with pytest.raises(ExclusionError, match="no row"):
        build_rows(TEXT.splitlines()[0] + "\n", files(), NFC, SEP, EVIDENCE)


def test_two_distinct_judge_files_are_required_at_import_and_at_load(store: Any, tmp_path: Path) -> None:
    """T-KWREFIT F3 / F-039 (decision 552: two distinct judge families agree): one file, same digest twice, raw hash
    tuples, same judge family, or unattested pairs are refused."""
    one = (EVIDENCE[0],)
    same = (EVIDENCE[0], EVIDENCE[0])
    third = load_judge_evidence(
        _write_sealed_verdict(tmp_path, "c", "model-c", "claude"), {"model-c": "claude"}
    )
    same_family = (EVIDENCE[0], third)
    raw_tuples: Any = (("judge-a.csv", "a" * 64), ("judge-b.txt", "b" * 64))
    for evidence, msg in (
        (one, "two distinct"),
        (same, "two distinct"),
        (same_family, "two distinct judge families|distinct judge family"),
        (raw_tuples, "verified JudgeEvidence"),
    ):
        with pytest.raises(ExclusionError, match=msg):
            build_rows(TEXT, files(), NFC, SEP, evidence)
        with pytest.raises(ExclusionError, match=msg):
            import_exclusions(store, "ex", TEXT, files(), NFC, SEP, evidence)
    row = rows_of()[0]
    for digests in (["a" * 64], ["a" * 64, "a" * 64], []):
        with pytest.raises(ExclusionError, match="distinct"):
            check_rows([{**row, "evidence_sha256": digests}], NFC, "t")
    check_rows([row], NFC, "t")  # two distinct digests pass
    fourth = load_judge_evidence(
        _write_sealed_verdict(tmp_path, "d", "model-d", "gemini"), {"model-d": "gemini"}
    )
    three = (*EVIDENCE, fourth)
    assert len(build_rows(TEXT, files(), NFC, SEP, three)[0]["evidence_sha256"]) == 3


def test_check_rows_refuses_a_kind_other_than_keyword_in_a_stored_table() -> None:
    rows = rows_of()
    with pytest.raises(ExclusionError, match="request kind"):
        check_rows([{**rows[0], "request_kind": "own"}], NFC, "t")
    with pytest.raises(ExclusionError, match="version"):
        check_rows([{**rows[0], "version": "x"}], NFC, "t")
    with pytest.raises(ExclusionError, match="columns"):
        check_rows([{"version": FORMAT_VERSION}], NFC, "t")


def test_the_table_is_committed_read_back_and_resumed(store: Any, tmp_path: Path) -> None:
    report = import_exclusions(store, "ex", TEXT, files(), NFC, SEP, EVIDENCE)
    assert (report.rows, report.by_kind, report.resumed) == (2, {"keyword": 2}, False)
    rows, record = read_exclusions(store, "ex", NFC)
    assert record["digest"] == report.digest == canonical_digest(rows) and len(rows) == 2
    again = import_exclusions(store, "ex", TEXT, files(), NFC, SEP, EVIDENCE)
    assert again.resumed and again.digest == report.digest
    other = import_exclusions(
        store,
        "ex",
        TEXT,
        files(),
        NFC,
        SEP,
        tuple(
            load_judge_evidence(_write_sealed_verdict(tmp_path, agent, model, family), {model: family})
            for agent, model, family in (("c", "model-c", "claude"), ("d", "model-d", "codex"))
        ),
    )
    assert not other.resumed and other.digest != report.digest


def _write_sealed_verdict(directory: Path, agent: str, model: str, family: str) -> Path:
    path = directory / f"keyword-verdicts-1-{agent}.parquet"
    rows = [
        {
            "batch_id": "1",
            "sheet_index": idx,
            "source_id": "sc-a",
            "relative_path": rel,
            "split": "dev",
            "keyword_index": 0,
            "keyword": kw,
            "value": VISIBLE,
            "agent": agent,
            "model": model,
            "family": family,
            "effort": None,
            "prompt_id": "kw_v0",
            "prompt_hash": "h" * 64,
            "schema_id": SCHEMA_ID,
            "sheet_file": "review/r/sheet-1.png",
            "keyword_run_id": "kw-r1",
            "content_id": cid,
            "judged_at": datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
            "evidence": None,
        }
        for idx, (rel, cid, kw) in enumerate(
            (("chó/1.gif", "c1", "dog"), ("カヤック/2.jpg", "c2", "159.people")), 1
        )
    ]
    table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
    pq.write_table(table, path)
    answer = {
        "batch_id": "1",
        "binding": "b",
        "judgments": [
            {"sheet_index": 1, "answers": [{"keyword_index": 0, "value": VISIBLE}]},
            {"sheet_index": 2, "answers": [{"keyword_index": 0, "value": VISIBLE}]},
        ],
    }
    seal = make_seal(
        run_id="kw-r1",
        batch_id="1",
        sheet_file="review/r/sheet-1.png",
        sheet_sha256="s" * 64,
        questions=[],
        judge={"agent": agent, "model": model, "family": family},
        prompt_hash="h" * 64,
        answer=answer,
        rows=table.to_pylist(),
    )
    path.with_name(path.name.removesuffix(".parquet") + SEAL_SUFFIX).write_bytes(seal)
    return path


def test_load_judge_evidence_verifies_parquet_seal_and_refuses_tampering(tmp_path: Path) -> None:
    p1 = _write_sealed_verdict(tmp_path, "claude_cli", "claude-opus", "anthropic")
    p2 = _write_sealed_verdict(tmp_path, "codex_cli", "gpt-5", "openai")
    families = {"claude-opus": "anthropic", "gpt-5": "openai"}
    ev1 = load_judge_evidence(p1, families=families)
    ev2 = load_judge_evidence(p2, families=families)
    assert len(build_rows(TEXT, files(), NFC, SEP, (ev1, ev2))) == 2

    bad_text = tmp_path / "unrelated.txt"
    bad_text.write_bytes(b"unrelated")
    with pytest.raises(ExclusionError, match="not a verified judgment Parquet"):
        load_judge_evidence(bad_text, families=families)

    with pytest.raises(ExclusionError, match="differs from configured registry"):
        load_judge_evidence(p1, families={"claude-opus": "other-family"})
    with pytest.raises(ExclusionError, match="differs from configured registry"):
        load_judge_evidence(p1, families={})
    with pytest.raises(ExclusionError, match="ground_truth.silver.families"):
        load_judge_evidence(p1)

    seal_file = p1.with_name(p1.name.removesuffix(".parquet") + SEAL_SUFFIX)
    tampered = json.loads(seal_file.read_text(encoding="utf-8"))
    tampered["seal"] = "sha256:" + "0" * 64
    seal_file.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ExclusionError, match="seal digest"):
        load_judge_evidence(p1, families=families)

    seal_file.unlink()
    with pytest.raises(ExclusionError, match="missing seal sidecar"):
        load_judge_evidence(p1, families=families)


def test_sealed_answer_without_sheet_index_is_refused(tmp_path: Path) -> None:
    path = _write_sealed_verdict(tmp_path, "judge", "model", "family")
    seal_path = path.with_name(path.name.removesuffix(".parquet") + SEAL_SUFFIX)
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    del seal["answer"]["judgments"][0]["sheet_index"]
    seal["answer_digest"] = digest(seal["answer"])
    seal["seal"] = digest({key: value for key, value in seal.items() if key != "seal"})
    seal_path.write_text(json.dumps(seal), encoding="utf-8")
    with pytest.raises(ExclusionError, match="sheet_index"):
        load_judge_evidence(path, {"model": "family"})


def test_a_name_that_was_never_imported_is_refused_not_read_as_empty(store: Any) -> None:
    with pytest.raises(ExclusionError, match="no imported table"):
        read_exclusions(store, "missing", NFC)


def test_the_import_command_refuses_a_profile_without_a_table_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.ground_truth import vlm_label_exclusions_cli as cli

    values = {"fit": {"vlm_label_exclusions": {"file": None}}}
    monkeypatch.setattr(cli, "load_profile", lambda *a, **k: SimpleNamespace(values=values))
    code = cli.run_exclusions_import(tmp_path / "p.yaml", tmp_path, "r", ["s"], tmp_path / "x.csv", [])
    assert code == 2 and "fit.vlm_label_exclusions.file" in capsys.readouterr().err


# (11) the CSV reader: whatever the cells, a file written by the csv module reads back to the same cells, by header
_SURROGATES: tuple[Literal["Cs"]] = ("Cs",)  # typed so the stub accepts it as a general-category name
_CELL = st.text(st.characters(exclude_categories=_SURROGATES, exclude_characters="\x00"), max_size=12)


@given(st.lists(st.tuples(*[_CELL] * len(CSV_HEADER)), min_size=1, max_size=5), st.permutations(CSV_HEADER))
def test_the_csv_reader_reads_back_any_cells_by_header(
    cells: list[tuple[str, ...]], order: list[str]
) -> None:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(order)
    for row in cells:
        writer.writerow(row)
    try:
        parsed = parse_csv(buf.getvalue())
    except ExclusionError:
        # only a cell holding a bare carriage return (the csv module's own line handling) may refuse
        assert any("\r" in c for row in cells for c in row)
        return
    assert [{k: r[k] for k in CSV_HEADER} for r in parsed] == [
        dict(zip(order, row, strict=True)) for row in cells
    ]


@given(st.text(max_size=200))
def test_the_csv_reader_refuses_or_reads_any_text_and_never_crashes(text: str) -> None:
    try:
        parse_csv(text)
    except ExclusionError:
        pass
