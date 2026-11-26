"""T-032 step 7 (R-002, R-034): a stored review verdict always wins over every probe outcome. S8 applies a verdict only to
an item it queues (review or kept `uncertain`); use C turned such doubt into a plain keep and use A into a no match, so the
stored verdict was skipped and a model signal undid an imported reject (step 6: 4 held-out review removals kept). The S8
stage on the `world()` fixture; `dogs/2.jpg` (own concept `Dog`, healthy folder unless said) carries the probe value and
the verdicts. The cuts are test values, never fitted ones."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s8_helpers import route_row, routing_table, set_in, settings, values, world
from test_s8_stage import rows_of, verdict

from curation.decision import run_decisions
from curation.decision.tables import DECISIONS_FILE
from stage_helpers import open_store

DOG2 = ("a", "dogs/2.jpg")


def probe_settings(**cuts: float) -> Any:
    """`concepts.probe.enabled` with the given `decision.probe` cuts (dotted below `decision.probe`)."""
    v = set_in(values(), "concepts.probe.enabled", True)
    for dotted, cut in cuts.items():
        v = set_in(v, f"decision.probe.{dotted}", cut)
    return settings(v)


def run(root: Path, s: Any, verdicts: list[dict[str, Any]], **dog2: Any) -> dict[str, Any]:
    """S8 on `world()` with `dogs/2.jpg` routed as `dog2` says (band, folder_review, probe_p, absent_by)."""
    store, w = open_store(root), world()
    rows = [r for r in w.routing_tables[0].to_pylist() if (r["source_id"], r["relative_path"]) != DOG2]
    band = dog2.pop("band")
    folder_review = dog2.pop("folder_review", False)
    rows.append({**route_row("C4", "c4", *DOG2, band, 1, p=0.5, folder_review=folder_review), **dog2})
    w.routing_tables = [routing_table(rows)]
    w.verdict_rows = verdicts
    run_decisions(store, s, w, run_id="r1")
    return rows_of(store, w, DECISIONS_FILE)[DOG2]


def two_rejects() -> list[dict[str, Any]]:
    """A confirmed reject: two independent agent families (decision 375)."""
    base = verdict("dogs/2.jpg", "reject")
    return [{**base, "agent": a, "run_id": f"r-{a}"} for a in ("judge-1", "judge-2")]


C_HEALTHY = {"confirm_p_min.healthy": 0.9}
C_UNHEALTHY = {"confirm_p_min.unhealthy": 0.9}


@pytest.mark.parametrize(
    ("cuts", "route"),
    [
        # use C on an uncertain own concept (step 6's 4 rows), then on the unhealthy-folder flag
        (C_HEALTHY, {"band": "uncertain", "probe_p": 0.95}),
        (C_UNHEALTHY, {"band": "present", "folder_review": True, "probe_p": 0.95}),
    ],
    ids=["c-own-concept", "c-unhealthy-folder"],
)
def test_a_stored_reject_wins_over_a_probe_confirmation(
    root: Path, cuts: dict[str, float], route: Any
) -> None:
    s = probe_settings(**cuts)
    d = run(root / "v", s, two_rejects(), **route)
    assert (d["outcome"], d["reasons"]) == ("reject", ["REVIEW_REJECT"]), d
    # without a stored verdict use C still settles the doubt: only a judged item is exempt
    free = run(root / "n", s, [], **route)
    assert (free["outcome"], "PROBE_CONFIRMED" in free["reasons"], "uncertain" in free["flags"]) == (
        "keep",
        True,
        False,
    )


def test_a_stored_keep_wins_over_a_probe_absent_band(root: Path) -> None:
    """Use A: the S6 band `absent` by the probe (S7 skipped the row) is, probe off, the `uncertain` band, so the stored
    `keep` resolves it; without a verdict the probe's no match stands."""
    route = {"band": "absent", "absent_by": "probe", "probe_p": 0.01}
    s = probe_settings()
    d = run(root / "v", s, [verdict("dogs/2.jpg", "keep", ["dog"])], **route)
    assert (d["outcome"], d["tags"], d["reasons"]) == ("keep", ["Dog"], []), d
    free = run(root / "n", s, [], **route)
    assert (free["outcome"], free["reasons"]) == ("no_match", ["NO_MATCH", "PROBE_ABSENT"])


def test_the_probe_salt_moves_only_a_probe_on_stage_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """The verdict rule is code the keys do not show, so a probe-on S8 hash carries its own salt (cached decisions of the
    old rule are recomputed); a probe-off profile never reads it, so every shipped profile keeps its hash."""
    import curation.decision.settings as s8

    b_on = {"doubt_p_max.healthy": 0.2}
    on, off, inert = probe_settings(**b_on).stage_hash, settings().stage_hash, probe_settings().stage_hash
    monkeypatch.setattr(s8, "PROBE_POLICY_SALT", b"other")
    assert probe_settings(**b_on).stage_hash != on
    assert settings().stage_hash == off
    # fix round 1 (RV2-2): enabled with every B and C cut at its sentinel is inert, so it carries no salt either
    assert probe_settings().stage_hash == inert


def test_a_b_only_review_applies_two_independent_rejects(root: Path) -> None:
    """Fix round 1 (RV2-1): use B alone sent the item to review; the probe-off decision keeps it, which no verdict can
    reach, so the full decision (in review) takes the stored verdicts like any other review: two families reject."""
    route = {"band": "present", "probe_p": 0.1}
    s = probe_settings(**{"doubt_p_max.healthy": 0.2})
    d = run(root / "v", s, two_rejects(), **route)
    assert (d["outcome"], d["reasons"]) == ("reject", ["REVIEW_REJECT"]), d
    # the same item with the probe off is a plain keep the verdicts never reach (unchanged behaviour)
    off = run(root / "o", settings(), two_rejects(), **route)
    assert (off["outcome"], off["reasons"]) == ("keep", []), off


def test_a_stored_keep_wins_over_a_probe_doubt(root: Path) -> None:
    """Use B only adds doubt, so a verdict already reached it; a judged item gets the probe-off decision all the same."""
    route = {"band": "present", "probe_p": 0.1}
    s = probe_settings(**{"doubt_p_max.healthy": 0.2})
    d = run(root / "v", s, [verdict("dogs/2.jpg", "keep", ["dog"])], **route)
    assert (d["outcome"], d["tags"], "PROBE_DOUBT" in d["reasons"], "uncertain" in d["flags"]) == (
        "keep",
        ["Dog"],
        False,
        False,
    )
    free = run(root / "n", s, [], **route)
    assert (free["outcome"], free["reasons"]) == ("review", ["PROBE_DOUBT"])
