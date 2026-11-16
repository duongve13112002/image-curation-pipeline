"""T-LABELFIX: the user verdict table (decisions 270-272, 277): the Markdown import by structure, the key, the refusals, the
committed table and its digest. Plain rows and a real temporary store; no model, no network."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import (
    FORMAT_VERSION,
    ORIGIN_ASKED,
    ORIGIN_NAMED,
    PRESENT,
    SCHEMA,
    UserVerdictError,
    build_rows,
    canonical_digest,
    check_rows,
    compare_of,
    fold_key,
    import_user_verdicts,
    parse_tables,
    read_user_verdicts,
)

NFC = Compare("NFC", True)
TEXT = """# User verdicts (free prose is ignored)

| # | Kind | Path | Asked | User answer (verbatim) | Verdict |
|---|---|---|---|---|---|
| 1 | own | `sc-a/crawl-x/Sen/1.jpg` | Sen | Có sen nha | present (label wrong) |
| 2 | keyword | `sc-a/crawl-x/Luc/2.jpg` | Đồng phục xuân hè | Đồng phục lễ phục | absent (label right) |
| 3 | candidate | `sc-a/crawl-x/Pho/3.jpg` | Phở bò | Hủ tiếu mà ta | unsure |

Another table that is not ours:

| a | b |
|---|---|
| 1 | 2 |

The concept the user named, verbatim.

| # | Named concept (verbatim) |
|---|---|
| 2 | Đồng phục lễ phục |
"""


def files() -> dict[str, list[dict[str, Any]]]:
    return {
        "sc-a": [
            {"source_id": "sc-a", "relative_path": p, "status": "ok", "content_id": c}
            for p, c in (("Sen/1.jpg", "c1"), ("Luc/2.jpg", "c2"), ("Pho/3.jpg", "c3"))
        ]
    }


def labels() -> dict[str, list[dict[str, Any]]]:
    return {
        "sc-a": [
            {
                "occurrence_id": {"source_id": "sc-a", "relative_path": p},
                "source_occurrence_id": {"source_id": "gold", "relative_path": f"gold/{p}"},
            }
            for p in ("Sen/1.jpg", "Luc/2.jpg", "Pho/3.jpg")
        ]
    }


def rows_of(text: str = TEXT) -> list[dict[str, Any]]:
    return build_rows(text, files(), labels(), NFC)[0]


def test_both_tables_are_read_by_their_headers_and_other_tables_are_ignored() -> None:
    asked, named = parse_tables(TEXT)
    assert [r["#"] for r in asked] == ["1", "2", "3"] and [r["#"] for r in named] == ["2"]
    assert (
        asked[0]["Path"] == "`sc-a/crawl-x/Sen/1.jpg`"
        and named[0]["Named concept (verbatim)"] == "Đồng phục lễ phục"
    )


def test_rows_are_resolved_to_content_and_gold_source_and_words_stay_verbatim() -> None:
    rows, counts = build_rows(TEXT, files(), labels(), NFC)
    assert counts == {"asked": 3, "named_concept": 1}
    by = {(r["content_id"], r["origin"]): r for r in rows}
    sen = by[("c1", ORIGIN_ASKED)]
    assert sen["verdict"] == PRESENT and sen["keywords"] == ["Sen"] and sen["user_words"] == "Có sen nha"
    assert sen["gold_source_relative_path"] == "gold/Sen/1.jpg" and sen["relative_path"] == "Sen/1.jpg"
    assert sen["version"] == FORMAT_VERSION and sen["asked_kind"] == "own" and sen["source_row"] == 1
    assert by[("c3", ORIGIN_ASKED)]["verdict"] == "unsure"
    named = by[("c2", ORIGIN_NAMED)]
    assert (
        named["verdict"] == PRESENT
        and named["keywords"] == ["Đồng phục lễ phục"]
        and named["asked_kind"] is None
    )
    assert len({r["source_sha256"] for r in rows}) == 1  # one file, one digest


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("present (label wrong)", "maybe (label wrong)", "starts with 'maybe'"),
        ("| Sen | Có sen nha |", "| Sen | a | b |", "cells"),
        ("`sc-a/crawl-x/Sen/1.jpg`", "`sc-a/1.jpg`", "not <scenario>"),
        ("`sc-a/crawl-x/Sen/1.jpg`", "`sc-zz/crawl-x/Sen/1.jpg`", "not among the scenarios"),
        ("`sc-a/crawl-x/Sen/1.jpg`", "`sc-a/crawl-x/Sen/9.jpg`", "not one decoded image"),
        ("| 3 | candidate |", "| 2 | candidate |", "appears twice"),
        ("| 2 | Đồng phục lễ phục |", "| 7 | Đồng phục lễ phục |", "lacks"),
        ("| 2 | Đồng phục lễ phục |", "| two | Đồng phục lễ phục |", "not an integer"),
    ],
)
def test_a_row_that_cannot_be_read_or_resolved_refuses_the_import(old: str, new: str, message: str) -> None:
    with pytest.raises(UserVerdictError, match=message):
        build_rows(TEXT.replace(old, new), files(), labels(), NFC)


def test_a_file_without_the_asked_table_and_an_undecoded_or_unkeyed_image_are_refused() -> None:
    with pytest.raises(UserVerdictError, match="no table"):
        build_rows("| a |\n|---|\n| 1 |\n", files(), labels(), NFC)
    broken = files()
    broken["sc-a"][0]["status"] = "undecodable"
    with pytest.raises(UserVerdictError, match="not one decoded image"):
        build_rows(TEXT, broken, labels(), NFC)
    unkeyed = labels()
    unkeyed["sc-a"] = unkeyed["sc-a"][1:]
    with pytest.raises(UserVerdictError, match="answer-key rows"):
        build_rows(TEXT, files(), unkeyed, NFC)


def test_one_image_and_one_text_have_one_verdict_whatever_the_unicode_form() -> None:
    dup = TEXT.replace(
        "| 2 | Đồng phục lễ phục |", f"| 2 | {unicodedata.normalize('NFD', 'Đồng phục xuân hè')} |"
    )  # the named text equals row 2's asked text after normalisation
    with pytest.raises(UserVerdictError, match="same image and keyword text"):
        build_rows(dup, files(), labels(), NFC)


def test_the_digest_depends_on_the_rows_and_not_on_their_order() -> None:
    rows = rows_of()
    assert canonical_digest(rows) == canonical_digest(list(reversed(rows)))
    flipped = [dict(r) for r in rows]
    flipped[0]["verdict"] = "absent"
    assert canonical_digest(flipped) != canonical_digest(rows)


def test_a_malformed_table_is_refused_on_load() -> None:
    rows = rows_of()
    bad_version = [{**rows[0], "version": "old"}, *rows[1:]]
    with pytest.raises(UserVerdictError, match="version"):
        check_rows(bad_version, NFC, "t")
    named_absent = [{**r, "verdict": "absent"} if r["origin"] == ORIGIN_NAMED else r for r in rows]
    with pytest.raises(UserVerdictError, match="only present"):
        check_rows(named_absent, NFC, "t")
    with pytest.raises(UserVerdictError, match="columns"):
        check_rows([{"version": FORMAT_VERSION}], NFC, "t")


def test_the_table_is_committed_read_back_and_resumed(store: Any) -> None:
    report = import_user_verdicts(store, "uv", TEXT, files(), labels(), NFC)
    assert (report.rows, report.by_verdict, report.resumed) == (
        4,
        {"present": 2, "absent": 1, "unsure": 1},
        False,
    )
    rows, record = read_user_verdicts(store, "uv", NFC)
    assert record["digest"] == report.digest == canonical_digest(rows) and len(rows) == 4
    assert set(rows[0]) == set(SCHEMA.names)
    again = import_user_verdicts(store, "uv", TEXT, files(), labels(), NFC)
    assert again.resumed and again.digest == report.digest
    changed = import_user_verdicts(
        store, "uv", TEXT.replace("| unsure |", "| absent |"), files(), labels(), NFC
    )
    assert not changed.resumed and changed.digest != report.digest
    assert (
        read_user_verdicts(store, "uv", NFC)[1]["digest"] == changed.digest
    )  # other rows under one name replace it


def test_a_name_that_was_never_imported_is_refused_not_read_as_empty(store: Any) -> None:
    with pytest.raises(UserVerdictError, match="no imported table"):
        read_user_verdicts(store, "missing", NFC)


def test_the_comparison_is_the_profiles_and_a_bad_one_is_refused() -> None:
    ok = {
        "input": {"folder_mode": {"keyword_compare": {"unicode_normalization": "NFKC", "case_fold": False}}}
    }
    assert compare_of(ok) == Compare("NFKC", False)
    for bad in (
        {},
        {"input": {"folder_mode": {"keyword_compare": {"unicode_normalization": "NFX", "case_fold": True}}}},
        {"input": {"folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": "yes"}}}},
    ):
        with pytest.raises(UserVerdictError):
            compare_of(bad)


def test_the_import_command_refuses_a_profile_without_a_table_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.ground_truth import user_verdicts_cli as cli

    values = {"fit": {"user_verdicts": {"file": None}}}
    monkeypatch.setattr(cli, "load_profile", lambda *a, **k: SimpleNamespace(values=values))
    code = cli.run_import_command(tmp_path / "p.yaml", tmp_path, "r", ["s"], tmp_path / "v.md")
    assert code == 2 and "fit.user_verdicts.file" in capsys.readouterr().err


forms = st.sampled_from(["NFC", "NFD", "NFKC", "NFKD"])
words = st.text(alphabet="ĐđơưấầẩẫậAaBbÀàé Tt-,", min_size=1, max_size=12).filter(lambda t: t.strip() != "")


@given(st.lists(words, min_size=1, max_size=4), forms, forms, st.booleans())
def test_the_key_ignores_the_unicode_form_the_order_and_repeats(
    texts: list[str], form_a: str, form_b: str, case_fold: bool
) -> None:
    compare = Compare("NFC", case_fold)
    a = [unicodedata.normalize(cast(Any, form_a), t) for t in texts]
    b = [unicodedata.normalize(cast(Any, form_b), t) for t in reversed(texts)] + texts[:1]
    assert fold_key(a, compare) == fold_key(b, compare)


@given(words, words)
def test_texts_that_differ_after_normalisation_are_different_keys(a: str, b: str) -> None:
    compare = Compare("NFC", True)
    same = compare.fold(a.strip()) == compare.fold(b.strip())
    assert (fold_key([a], compare) == fold_key([b], compare)) == same
