"""T-KWREFIT (decisions 552, 561): the VLM fit leaves out the keyword pairs of `fit.vlm_label_exclusions.file`, and nothing
else: concept rows with the same text, other kinds, the test split and a pair a user verdict judged keep their labels."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, cast

import pytest
from cal_helpers import GROUPS, ROLES, cal_settings, cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError
from curation.fit.label_exclusions import (
    REASON_NOT_BUILT,
    REASON_TEST,
    REASON_USER_WINS,
    VlmLabelExclusions,
)
from curation.fit.pairs import POP_USER_VERDICT, ImageTruth, vlm_rows
from curation.fit.user_verdicts import UserVerdicts
from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import FORMAT_VERSION as UV_VERSION
from curation.ground_truth.vlm_label_exclusions import (
    FORMAT_VERSION,
    REASON_TWO_FAMILY,
    load_judge_evidence,
)
from curation.storage import Storage

COMPARE = Compare("NFC", True)
# `m` sits in `dogs`, the key supports `dog` and `goat` (a single-keyword concept); `t` is the same on the test split
HOME = ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset())
TEST_HOME = ImageTruth("test", "dogs", frozenset({"dog", "puppy"}), frozenset())
KW = {("s", 0): ("dog", "puppy"), ("s", 1): ("goat",), ("s", 2): ("plant",)}


def xrow(content: str, asked: str, n: int = 1, kind: str = "keyword") -> dict[str, Any]:
    return {
        "version": FORMAT_VERSION,
        "source_id": "s",
        "relative_path": f"dogs/{content}.jpg",
        "content_id": content,
        "request_kind": kind,
        "keywords": [asked],
        "decision": 552,
        "reason": REASON_TWO_FAMILY,
        "evidence_sha256": ["a" * 64, "b" * 64],
        "source_sha256": "0" * 64,
        "source_row": n,
    }


def table(*rows: dict[str, Any]) -> VlmLabelExclusions:
    return VlmLabelExclusions("ex", list(rows), "sha256:x", COMPARE)


def call(**over: Any) -> dict[str, Any]:
    base = {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "m",
        "request_kind": "keyword",
        "concept_source_id": "s",
        "concept_ordinal": 2,
        "concept_folder": "plants",
        "relative_path": "dogs/m.jpg",
        "keyword_index": 0,
        "prompt_id": "p-keyword",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.9,
        "p_present": None,
        "ask_key": "ak-0",
    }
    if over.get("request_kind") in ("own", "candidate"):
        base.update(prompt_id="p-scorer", keyword_index=None)
    return {**base, **over}


def test_an_excluded_keyword_pair_leaves_the_keyword_rows_and_is_counted() -> None:  # (1)
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "PLANT"))  # folded like the user verdicts (case_fold)
    rows, counts = vlm_rows([call()], truth, KW, ROLES, GROUPS, None, ex)
    assert rows == [] and counts["excluded_ground_truth_error"] == 1
    assert counts["excluded_ground_truth_error_construction"] == 1
    plain, _ = vlm_rows([call()], truth, KW, ROLES, GROUPS)
    assert [(r.label, r.population) for r in plain] == [(False, "construction")]
    report = ex.report()
    assert (report["file"], report["digest"], report["rows"], report["used"], report["unused"]) == (
        "ex",
        "sha256:x",
        1,
        1,
        [],
    )


def test_a_concept_row_with_the_same_text_keeps_its_label() -> (
    None
):  # (2) the spill case of a single-keyword concept
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "goat"))
    calls = [
        call(
            call_id="k1", ask_key="ak-0", request_kind="candidate", concept_ordinal=1, concept_folder="goats"
        ),
        call(call_id="k2", ask_key="ak-1", concept_ordinal=1, concept_folder="goats"),
    ]
    rows, counts = vlm_rows(calls, truth, KW, ROLES, GROUPS, None, ex)
    assert [(r.ask_key, r.kind) for r in rows] == [("ak-0", "candidate")]
    assert counts["excluded_ground_truth_error"] == 1


def test_a_user_verdict_on_the_same_pair_wins() -> None:  # (3)
    truth = {"s": {"m": HOME}}
    verdict = {
        "version": UV_VERSION,
        "content_id": "m",
        "gold_source_relative_path": "g/m.jpg",
        "source_id": "s",
        "relative_path": "dogs/m.jpg",
        "keywords": ["plant"],
        "verdict": "absent",
        "origin": "asked",
        "asked_kind": "keyword",
        "user_words": "no",
        "source_sha256": "0" * 64,
        "source_row": 1,
    }
    user = {
        "s": UserVerdicts("uv", [verdict], "sha256:u", COMPARE).for_scenario(
            "s", [list(v) for v in KW.values()], ("m",), {}
        )
    }
    ex = table(xrow("m", "plant"))
    rows, counts = vlm_rows([call()], truth, KW, ROLES, GROUPS, user, ex)
    assert [(r.label, r.population) for r in rows] == [(False, POP_USER_VERDICT)]
    assert "excluded_ground_truth_error" not in counts
    assert ex.report()["unused"][0]["reason"] == REASON_USER_WINS


def test_the_test_split_is_never_corrected() -> None:
    truth = {"s": {"t": TEST_HOME}}
    ex = table(xrow("t", "plant"))
    rows, counts = vlm_rows([call(content_id="t")], truth, KW, ROLES, GROUPS, None, ex)
    assert [(r.split, r.label) for r in rows] == [("test", False)]
    assert counts["vlm_label_exclusion_test_kept"] == 1 and "excluded_ground_truth_error" not in counts
    assert ex.report()["unused"][0]["reason"] == REASON_TEST


def test_a_row_matching_nothing_is_reported_unused() -> None:  # (8)
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "plant", 1), xrow("zz", "plant", 2))
    vlm_rows([call()], truth, KW, ROLES, GROUPS, None, ex)
    report = ex.report()
    assert report["used"] == 1
    assert [(u["source_row"], u["reason"]) for u in report["unused"]] == [(2, REASON_NOT_BUILT)]


def test_a_stored_row_of_another_kind_is_refused_at_load() -> None:
    with pytest.raises(ValueError, match="request kind"):
        table(xrow("m", "plant", kind="own"))


def test_the_block_is_required_for_the_vlm_fit_and_null_means_none() -> None:  # (9)
    assert cal_settings().vlm_label_exclusions_file is None
    values = cal_values()
    del values["fit"]["vlm_label_exclusions"]
    with pytest.raises(FitConfigError, match="fit.vlm_label_exclusions"):
        CalSettings.from_values(values, router=False, vlm=True)
    CalSettings.from_values(values, router=True, vlm=False)  # the router fit does not read it
    values = cal_values()
    values["fit"]["vlm_label_exclusions"] = {"file": "ex"}
    values["input"] = {
        "folder_mode": {"keyword_compare": {"unicode_normalization": "NFKC", "case_fold": False}}
    }
    s = CalSettings.from_values(values, router=False, vlm=True)
    assert s.vlm_label_exclusions_file == "ex" and s.keyword_compare == Compare("NFKC", False)
    assert s.view()["vlm_label_exclusions"] == {"file": "ex", "keyword_compare": ["NFKC", False]}
    assert "vlm_label_exclusions" not in cal_settings().view()  # `file: null` keeps the stage hashes
    for bad in ({"file": "../ex"}, {"file": "ex", "other": 1}, "ex"):
        values["fit"]["vlm_label_exclusions"] = bad
        with pytest.raises(FitConfigError, match="fit.vlm_label_exclusions"):
            CalSettings.from_values(values, router=False, vlm=True)


def test_the_table_report_enters_the_vlm_digest_only(monkeypatch: pytest.MonkeyPatch) -> None:  # (10)
    from cv_helpers import INFO

    from curation.fit import run as fit_run
    from curation.fit.cal_inputs import CalData
    from curation.fit.inputs import FitInputs
    from curation.fit.run import RULE_REVISIONS, run_experiments
    from fit_helpers import fit_settings

    assert RULE_REVISIONS["vlm"] == 3
    seen: dict[str, Any] = {}

    def fake(store: Any, view: Any, name: str, digest: Any, info: Any) -> list[Any]:
        seen[name] = digest
        return []

    monkeypatch.setattr(fit_run, "_plan_experiment", fake)
    rows, _ = vlm_rows([call()], {"s": {"m": HOME}}, KW, ROLES, GROUPS)

    def digest(extra: dict[str, Any]) -> dict[str, Any]:
        seen.clear()
        inputs = FitInputs(None, None, None, {**INFO, **extra}, cal=CalData(vlm=rows, roles=ROLES, info={}))
        run_experiments(
            cast(Storage, SimpleNamespace(lease=nullcontext)),
            fit_settings(),
            inputs,
            cal_settings=cal_settings(router=False),
        )
        return dict(seen)

    base = digest({})
    report = {"file": "ex", "digest": "sha256:1", "rows": 9}
    got = digest({"vlm_label_exclusions": report})
    assert "vlm_label_exclusions" not in base["vlm"] and got["vlm"]["vlm_label_exclusions"] == report
    assert got["vlm"]["rows"] == base["vlm"]["rows"]


# ---- review fixes (S31): the public loader, the job digest, the evidence line and the import command ---------------------
# One image `c1` (`dogs/1.jpg`, gold: dog and puppy present) of scenario `s`: the `_loaded` double of the keyword-label tests.
CSV_HEADER_LINE = "source_id,relative_path,request_kind,asked,decision,reason"
CSV_TEXT = f"{CSV_HEADER_LINE}\ns,dogs/1.jpg,keyword,PUPPY,552,{REASON_TWO_FAMILY}\n"
LOAD_FILES = {"s": [{"source_id": "s", "relative_path": "dogs/1.jpg", "status": "ok", "content_id": "c1"}]}


def _judges(tmp_path: Any, suffix: str = "") -> tuple[Any, ...]:
    return tuple(
        load_judge_evidence(_sealed_verdict(tmp_path, agent + suffix, model, family), {model: family})
        for agent, model, family in (
            ("claude_cli", "claude-opus", "anthropic"),
            ("codex_cli", "gpt-5", "openai"),
        )
    )


def _named(name: str | None) -> CalSettings:
    values = cal_values(**{"fit.vlm_label_exclusions": {"file": name}})
    values["input"] = {
        "folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": True}}
    }
    return CalSettings.from_values(values, router=False, vlm=True)


def _keyword_calls() -> list[dict[str, Any]]:
    from test_fit_keyword_labels import _vlm_call

    return [
        _vlm_call(
            call_id=f"k{k}",
            request_kind="keyword",
            prompt_id="p-keyword",
            keyword_index=k,
            ask_key=f"ak-{k}",
        )
        for k in (0, 1)
    ]


def _load(monkeypatch: pytest.MonkeyPatch, store: Any, name: str | None) -> Any:
    from test_fit_keyword_labels import _load_vlm

    return _load_vlm(monkeypatch, _keyword_calls(), "structured_answer", store=store, settings=_named(name))


def test_the_loader_reads_the_named_table_and_leaves_its_rows_out(
    monkeypatch: pytest.MonkeyPatch, project: Any, tmp_path: Any
) -> None:
    """F2: `load_cal_inputs` itself (not `vlm_rows`) reads a stored table, passes it to the row builder and reports it. A
    loader that dropped the table (mutant: `None` for `exclusions`) keeps both keyword rows. Store: real; roles: doubles."""
    from curation.ground_truth.vlm_label_exclusions import import_exclusions
    from fit_helpers import fit_open_store

    store = fit_open_store(project)
    try:
        report = import_exclusions(store, "ex", CSV_TEXT, LOAD_FILES, COMPARE, "|", _judges(tmp_path))
        plain = _load(monkeypatch, store, None)
        assert len(plain.vlm) == 2 and "vlm_label_exclusions" not in plain.info
        data = _load(monkeypatch, store, "ex")
        assert len(data.vlm) == 1  # `puppy` (keyword index 1) is gone, `dog` stays
        info = data.info["vlm_label_exclusions"]
        assert (info["file"], info["digest"], info["rows"], info["used"], info["unused"]) == (
            "ex",
            report.digest,
            1,
            1,
            [],
        )
        counts = data.info["calibration"]["vlm_rows"]["per_run_rows"]["main"]
        assert counts["excluded_ground_truth_error"] == 1
    finally:
        store.close("run-1")


def test_a_table_name_never_imported_is_a_fit_input_error_naming_the_setting(
    monkeypatch: pytest.MonkeyPatch, project: Any
) -> None:
    """F2: the `ExclusionError` -> `FitInputError` mapping of the loader (the fit stops before any row is read)."""
    from curation.fit.errors import FitInputError
    from fit_helpers import fit_open_store

    store = fit_open_store(project)
    try:
        with pytest.raises(FitInputError, match=r"fit\.vlm_label_exclusions\.file.*no imported table"):
            _load(monkeypatch, store, "never-imported")
    finally:
        store.close("run-1")


def test_a_stored_table_with_one_judge_digest_is_refused_by_the_wrapper() -> None:
    """F3: the fit-side table object refuses a stored row with fewer than two distinct digests too."""
    with pytest.raises(ValueError, match="distinct"):
        table({**xrow("m", "plant"), "evidence_sha256": ["a" * 64]})


def test_another_stored_table_digest_changes_the_vlm_job_digest_end_to_end(
    monkeypatch: pytest.MonkeyPatch, project: Any, tmp_path: Any
) -> None:
    """F4: import, load and `run_experiments` with no hand-made report: the same rows re-imported under other evidence
    digests give another table digest, and the VLM job digest (the resume key) moves with it. The job runner `_experiment`
    is a labelled double that records the digest it is given."""
    from cv_helpers import INFO

    from curation.fit import run as fit_run
    from curation.fit.inputs import FitInputs
    from curation.fit.run import run_experiments
    from curation.ground_truth.vlm_label_exclusions import import_exclusions
    from fit_helpers import fit_open_store, fit_settings

    seen: dict[str, Any] = {}

    def fake(store: Any, view: Any, name: str, digest: Any, info: Any) -> list[Any]:
        seen[name] = digest
        return []

    monkeypatch.setattr(fit_run, "_plan_experiment", fake)
    store = fit_open_store(project)

    def vlm_digest() -> Any:
        seen.clear()
        data = _load(monkeypatch, store, "ex")
        inputs = FitInputs(None, None, None, {**INFO, **data.info}, cal=data)
        run_experiments(store, fit_settings(), inputs, cal_settings=_named("ex"))
        return seen["vlm"], data.info["vlm_label_exclusions"]["digest"]

    try:
        import_exclusions(store, "ex", CSV_TEXT, LOAD_FILES, COMPARE, "|", _judges(tmp_path))
        first, first_table = vlm_digest()
        again, _ = vlm_digest()
        assert again == first  # the same bytes give the same digest
        other = _judges(tmp_path, "2")
        import_exclusions(store, "ex", CSV_TEXT, LOAD_FILES, COMPARE, "|", other)
        second, second_table = vlm_digest()
        assert second_table != first_table and second != first
        assert second["rows"] == first["rows"]  # only the table's identity moved
        assert second["vlm_label_exclusions"]["digest"] == second_table
    finally:
        store.close("run-1")


def test_the_evidence_report_states_the_exclusions_and_stays_silent_without_them() -> None:
    """The Markdown line the reviewer reads (`render_markdown`): table, digest, rows, used and unused."""
    from curation.fit.evidence import render_markdown
    from curation.fit.result import FitResult
    from fit_helpers import fit_settings

    def text(info: dict[str, Any]) -> str:
        return render_markdown(
            [FitResult("x", "not_run", "r")],
            run_id="r",
            config_hash="c",
            settings=fit_settings(),
            info=info,
            overlay="o",
            bulk="b",
        )

    ex = table(xrow("m", "plant"), xrow("zz", "plant", 2))
    vlm_rows([call()], {"s": {"m": HOME}}, KW, ROLES, GROUPS, None, ex)
    got = text({"vlm_label_exclusions": ex.report()})
    assert "VLM label exclusions" in got and "table `ex`" in got and "digest `sha256:x`" in got
    assert "2 rows, 1 keyword rows" in got and REASON_NOT_BUILT in got
    assert "VLM label exclusions" not in text({})


def _cli(monkeypatch: pytest.MonkeyPatch, project: Any, tmp_path: Any) -> Any:
    """The import command over the real parser and a real store (opened per call, the command closes it); the profile loader
    and the scenario readers are doubles."""
    import types

    from curation.fit import cal_inputs, inputs
    from curation.ground_truth import vlm_label_exclusions_cli as cli
    from fit_helpers import fit_open_store

    values = {
        "fit": {"vlm_label_exclusions": {"file": "ex"}},
        "ground_truth": {"silver": {"families": {"claude-opus": "anthropic", "gpt-5": "openai"}}},
        "input": {
            "folder_mode": {
                "keyword_separator": "|",
                "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
            }
        },
    }
    monkeypatch.setattr(cli, "load_profile", lambda *a, **k: types.SimpleNamespace(values=values))
    monkeypatch.setattr(cli, "StorageSettings", types.SimpleNamespace(from_config=lambda c: None))
    monkeypatch.setattr(
        cli,
        "Storage",
        types.SimpleNamespace(open=lambda settings, root, run_id: fit_open_store(project, run_id)),
    )
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda s, ids: {i: None for i in ids})
    monkeypatch.setattr(inputs, "_read_files", lambda s, sid: LOAD_FILES[sid])
    csv_file = tmp_path / "x.csv"
    csv_file.write_text(CSV_TEXT, encoding="utf-8")
    return csv_file


def _argv(csv_file: Any, tmp_path: Any, evidence: list[Any]) -> list[str]:
    out = [
        "vlm-exclusions-import",
        "--profile",
        str(tmp_path / "p.yaml"),
        "--project-root",
        str(tmp_path),
        "--run-id",
        "r",
        "--scenario",
        "s",
        "--from",
        str(csv_file),
    ]
    for e in evidence:
        out += ["--evidence", str(e)]
    return out


def _sealed_verdict(directory: Any, agent: str, model: str, family: str) -> Any:
    from datetime import UTC, datetime

    import pyarrow as pa
    import pyarrow.parquet as pq

    from curation.ground_truth.judgment_seal import SEAL_SUFFIX, make_seal
    from curation.ground_truth.keyword_judge import JUDGMENT_SCHEMA, SCHEMA_ID, VISIBLE

    path = directory / f"keyword-verdicts-1-{agent}.parquet"
    rows = [
        {
            "batch_id": "1",
            "sheet_index": 1,
            "source_id": "s",
            "relative_path": "dogs/1.jpg",
            "split": "dev",
            "keyword_index": 0,
            "keyword": "PUPPY",
            "value": VISIBLE,
            "agent": agent,
            "model": model,
            "family": family,
            "effort": None,
            "prompt_id": "kw_v0",
            "prompt_hash": "h" * 64,
            "schema_id": SCHEMA_ID,
            "sheet_file": "review/r/sheet-1.png",
            "keyword_run_id": "r",
            "content_id": "c1",
            "judged_at": datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
            "evidence": None,
        }
    ]
    table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
    pq.write_table(table, path)
    answer = {
        "batch_id": "1",
        "binding": "b",
        "judgments": [{"sheet_index": 1, "answers": [{"keyword_index": 0, "value": VISIBLE}]}],
    }
    seal = make_seal(
        run_id="r",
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


def test_the_import_command_commits_the_table_with_hashed_evidence_and_refuses_one_judge(
    monkeypatch: pytest.MonkeyPatch, project: Any, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command end to end through `main`: the digests recorded are those of the verified sealed judge files' bytes
    (never typed), the table reads back, and one judge file is refused with exit 2 and nothing committed (F3)."""
    import hashlib

    from curation.ground_truth.__main__ import main
    from curation.ground_truth.vlm_label_exclusions import ExclusionError, read_exclusions
    from fit_helpers import fit_open_store

    csv_file = _cli(monkeypatch, project, tmp_path)
    a = _sealed_verdict(tmp_path, "claude_cli", "claude-opus", "anthropic")
    b = _sealed_verdict(tmp_path, "codex_cli", "gpt-5", "openai")
    assert main(_argv(csv_file, tmp_path, [a])) == 2
    assert "two distinct" in capsys.readouterr().err
    store = fit_open_store(project, "r2")
    try:
        with pytest.raises(ExclusionError, match="no imported table"):
            read_exclusions(store, "ex", COMPARE)
    finally:
        store.close("r2")
    assert main(_argv(csv_file, tmp_path, [a, b])) == 0
    assert "1 row(s)" in capsys.readouterr().out
    store = fit_open_store(project, "r2")
    try:
        rows, record = read_exclusions(store, "ex", COMPARE)
    finally:
        store.close("r2")
    assert rows[0]["evidence_sha256"] == [hashlib.sha256(p.read_bytes()).hexdigest() for p in (a, b)]
    assert [e["file"] for e in record["evidence"]] == [a.name, b.name]
