"""PF-018: worker changes preserve S8 identity and decision results."""

from copy import deepcopy
from pathlib import Path

from curation.decision import DecisionSettings, Facts, decide
from curation.decision.policy import Policy
from curation.decision.tags import TagBook
from profile_helpers import load_data, make_root, ready_data, set_path


def test_worker_count_preserves_s8_hash(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    first = ready_data(root)
    second = deepcopy(first)
    set_path(first, "decision.run.workers", 1)
    set_path(second, "decision.run.workers", 3)
    one = DecisionSettings.from_config(load_data(root, first, "decide"))
    three = DecisionSettings.from_config(load_data(root, second, "decide"))
    assert (one.workers, three.workers) == (1, 3)
    assert one.stage_hash == three.stage_hash
    facts = Facts(status="ok", source_mode="free_style", zero_variance=False, below_min_side=False)

    def decision(settings: DecisionSettings) -> object:
        p = Policy(
            settings.vlm_present_p_min,
            settings.vlm_absent_p_max,
            settings.vlm_candidate_present_p_min,
            settings.vlm_candidate_absent_p_max,
            settings.router_absent_p_max,
            settings.candidate_strong_p_min,
            settings.keyword_auto_accept,
            settings.max_tags,
            settings.add_parent_tag,
            TagBook({}, settings.compare),
            uncertain_action=settings.uncertain_action,
        )
        return decide(facts, p)

    assert decision(one) == decision(three)


def test_production_salt_ignores_full_profile_hash(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    data = ready_data(root)
    config = load_data(root, data, "decide")
    values = deepcopy(data)
    values["purpose"] = "production"
    one = DecisionSettings.from_values(values, config_hash="first", stage_input=config.stage_hash_input("S8"))
    two = DecisionSettings.from_values(
        values, config_hash="second", stage_input=config.stage_hash_input("S8")
    )
    assert one.stage_hash == two.stage_hash
