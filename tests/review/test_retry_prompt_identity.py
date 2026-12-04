"""F-026, R-031: a changed audit prompt must allow a new attempt while retaining spent quota."""

import shutil

from s8_helpers import jpeg, set_in, settings
from test_rvw_audit import REPO, avals, export_cfg, world
from test_rvw_run import FIXED, project, provider

import curation.decode
from curation.decision import run_decisions
from curation.review import AgentSettings, ReviewSettings, export_review, run_review
from stage_helpers import open_store


def test_new_audit_prompt_resets_retry_not_budget(tmp_path, monkeypatch):
    # test double: thumbnail IO and the CLI judge's invalid response; the runner and attempt storage are real.
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, w = open_store(tmp_path), world()
    try:
        d = settings()
        run_decisions(store, d, w, run_id="r1")
        vals = set_in(avals(per_reason_max=1), "review.cross_family_check_fraction", 0.0)
        export_review(store, d, ReviewSettings.from_values(vals), w, "run-a", export=export_cfg())
        proj = project(tmp_path)
        shutil.copy(REPO / "prompts" / "review_audit_v0.md", proj / "prompts")
        shutil.copy(REPO / "prompts" / "review_audit_v0.md", proj / "prompts" / "audit_fixed.md")
        vals = set_in(
            vals,
            "review.agents",
            {
                "prompt_id": "review_batch_v0",
                "work_dir": "work",
                "max_capture_bytes": 100000,
                "kill_wait_s": 10,
                "providers": {"A": provider("A", "bad_verdict", tmp_path / "calls.log")},
            },
        )
        first = run_review(
            store,
            d,
            AgentSettings.from_values(vals, tmp_path),
            w,
            "run-a",
            project_root=proj,
            now=lambda: FIXED,
        )
        assert first.spent["A"] > 0
        vals = set_in(vals, "review.audit.prompt_id", "audit_fixed")
        second = run_review(
            store,
            d,
            AgentSettings.from_values(vals, tmp_path),
            w,
            "run-a",
            project_root=proj,
            now=lambda: FIXED,
        )
        assert second.spent["A"] > first.spent["A"]
    finally:
        store.close()
