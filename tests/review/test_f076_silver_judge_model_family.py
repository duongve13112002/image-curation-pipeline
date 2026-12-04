"""F-076 / R-007: a silver teacher's model family cannot judge its disagreement."""

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rvw_silver_judge as sj

from curation.ground_truth.errors import SilverError
from curation.ground_truth.keyword_agent_labels import _check_judgments as check_keyword_judgments
from curation.ground_truth.keyword_judge import JUDGMENT_SCHEMA as KW_SCHEMA
from curation.ground_truth.keyword_judge import SCHEMA_ID as KW_SCHEMA_ID
from curation.ground_truth.keyword_judge import agent_key
from curation.ground_truth.silver_agent_labels import _check_judgments as check_silver_judgments
from curation.ground_truth.silver_judge import JUDGMENT_SCHEMA as SILVER_SCHEMA
from curation.ground_truth.silver_judge import SCHEMA_ID as SILVER_SCHEMA_ID
from curation.ground_truth.silver_judge import _SilverRunner, plan_silver_judge
from curation.profile.families import reset_warned
from curation.review.run import _S8Runner, model_family_barred


def test_teacher_family_is_ineligible() -> None:
    # test double: the already-loaded batch and provider isolate the real eligibility caller without launching CLIs.
    provider = SimpleNamespace(agent="claude_cli", model="claude-opus", barred_names=lambda: ["claude_cli"])
    runner: Any = _SilverRunner.__new__(_SilverRunner)
    runner.ags = SimpleNamespace(providers=[provider])
    runner.batches = {1: SimpleNamespace(barred={"vlm:anthropic:claude-sonnet"})}
    runner.families = {"claude-opus": "anthropic", "claude-sonnet": "anthropic"}
    assert runner._eligible(1) == []


def test_colon_in_model_id_and_may_take_and_distinct_family() -> None:
    same = SimpleNamespace(
        name="c", agent="cli_a", model="qwen-32b", retries=0, call_budget=5, barred_names=lambda: ["cli_a"]
    )
    other = SimpleNamespace(
        name="o", agent="cli_b", model="gpt-5", retries=0, call_budget=5, barred_names=lambda: ["cli_b"]
    )
    runner: Any = _SilverRunner.__new__(_SilverRunner)
    runner.ags = SimpleNamespace(providers=[same, other])
    batch = SimpleNamespace(number=1, barred=frozenset({"vlm:local:qwen:7b"}))
    runner.batches = {1: batch}
    runner.families = {"qwen:7b": "qwen", "qwen-32b": "qwen", "gpt-5": "openai"}
    runner.inflight = set()
    runner.stuck = set()
    runner.answered_by = {1: set()}
    runner.failures = {("1", "c"): 0, (1, "c"): 0, (1, "o"): 0}
    runner.spent = {"c": 0, "o": 0}

    assert runner._eligible(1) == [other]
    assert not runner._may_take(same, batch)
    assert runner._may_take(other, batch)


def test_s8_runner_without_families_uses_barred_names_only() -> None:
    provider = SimpleNamespace(agent="claude_cli", model="claude-opus", barred_names=lambda: ["claude_cli"])
    runner: Any = _S8Runner.__new__(_S8Runner)
    runner.ags = SimpleNamespace(providers=[provider])
    runner.batches = {1: SimpleNamespace(barred=frozenset({"vlm:anthropic:claude-sonnet"}))}
    assert runner._eligible(1) == [provider]


def test_decision_235_unmapped_fallback_warns_and_keeps_identity(caplog: pytest.LogCaptureFixture) -> None:
    reset_warned()
    with caplog.at_level("WARNING", logger="curation.profile.families"):
        assert model_family_barred("unmapped-a", {"vlm:prov:unmapped-b"}, {}) is None
    assert "unmapped-a" in caplog.text and "unmapped-b" in caplog.text
    assert model_family_barred("unmapped-same", {"vlm:prov:unmapped-same"}, {}) == "unmapped-same"


def test_plan_silver_judge_respects_configured_model_family(tmp_path: Path) -> None:
    items = [{**sj.ITEMS[0], "annotator": "vlm:anthropic:claude-sonnet"}]
    store = sj.exported(tmp_path / "s", items=items)
    log = tmp_path / "calls.log"
    ags = sj.silver_agents(
        sj.project(tmp_path / "p"),
        {
            "Same": sj.provider("cli_a", "ok", log, model="claude-opus"),
            "Other": sj.provider("cli_b", "ok", log, model="gpt-5"),
        },
    )
    families = {"claude-sonnet": "anthropic", "claude-opus": "anthropic", "gpt-5": "openai"}
    plan = "\n".join(plan_silver_judge(store, ags, sj.RUN, families=families))
    assert "eligible ['Other']" in plan
    assert "still to judge ['Other']" in plan


def test_import_checks_refuse_same_model_family_with_family_name() -> None:
    silver_row = {
        "batch_id": "1",
        "sheet_index": 1,
        "source_id": "s",
        "relative_path": "a.jpg",
        "split": "dev",
        "field": "blur",
        "value": "none",
        "agent": "claude_cli",
        "model": "claude-opus",
        "family": "anthropic",
        "effort": None,
        "prompt_id": "p",
        "prompt_hash": "h",
        "schema_id": SILVER_SCHEMA_ID,
        "sheet_file": "sheet-1.png",
        "silver_run_id": "r1",
        "judged_at": "2026-01-01T00:00:00Z",
        "evidence": None,
    }
    silver_expected = {
        ("s", "a.jpg", "blur"): {
            "number": 1,
            "batch_id": "1",
            "sheet_index": 1,
            "split": "dev",
            "sheet_file": "sheet-1.png",
            "silver_run_id": "r1",
            "barred": frozenset({"vlm:anthropic:claude-sonnet"}),
        }
    }
    families = {"claude-opus": "anthropic", "claude-sonnet": "anthropic"}
    with pytest.raises(SilverError, match=r"judge family 'anthropic'.*R-007"):
        check_silver_judgments(
            "v.parquet",
            1,
            agent_key("claude_cli"),
            pa.Table.from_pylist([silver_row], schema=SILVER_SCHEMA),
            silver_expected,
            families,
        )

    kw_row = {
        "batch_id": "1",
        "sheet_index": 1,
        "source_id": "s",
        "relative_path": "a.jpg",
        "split": "dev",
        "keyword_index": 0,
        "keyword": "dog",
        "value": "visible",
        "agent": "claude_cli",
        "model": "claude-opus",
        "family": "anthropic",
        "effort": None,
        "prompt_id": "p",
        "prompt_hash": "h",
        "schema_id": KW_SCHEMA_ID,
        "sheet_file": "sheet-1.png",
        "keyword_run_id": "r1",
        "content_id": "c1",
        "judged_at": "2026-01-01T00:00:00Z",
        "evidence": None,
    }
    kw_expected = {
        ("s", "a.jpg", 0): {
            "number": 1,
            "batch_id": "1",
            "sheet_index": 1,
            "split": "dev",
            "sheet_file": "sheet-1.png",
            "keyword_run_id": "r1",
            "keyword": "dog",
            "content_id": "c1",
            "barred": frozenset({"vlm:anthropic:claude-sonnet"}),
        }
    }
    with pytest.raises(SilverError, match=r"judge family 'anthropic'.*R-007"):
        check_keyword_judgments(
            "k.parquet",
            1,
            agent_key("claude_cli"),
            pa.Table.from_pylist([kw_row], schema=KW_SCHEMA),
            kw_expected,
            families,
        )
