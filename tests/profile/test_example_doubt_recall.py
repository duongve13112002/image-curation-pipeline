"""AUD1-01, decision 291: a single reject signal must be kept uncertain by the example profile."""

from pathlib import Path

import yaml

from curation.decision import Facts, Policy, TagBook, decide
from curation.decision.policy import FlagFact
from curation.ground_truth.keywords import Compare


def test_single_signal_example_profile(tmp_path: Path) -> None:
    profile = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    )
    p = Policy(
        0.8,
        0.2,
        0.8,
        0.2,
        0.1,
        0.9,
        False,
        None,
        False,
        TagBook({}, Compare("NFC", True)),
        uncertain_action=profile["decision"]["uncertain_action"],
    )
    facts = Facts("ok", "free_style", False, False, flags=(FlagFact("watermark_obvious", "reject"),))
    result = decide(facts, p)
    assert result.outcome == "keep" and result.uncertain and "uncertain" in result.flags
    assert result.reasons


def test_server_proposal_keeps_single_signal_doubt() -> None:
    profile = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.server.proposal.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert profile["decision"]["uncertain_action"]["single_signal_reject"] == "keep_flagged"
