"""F-027, R-031/R-034: an incomplete imported agent batch must remain actionable or be refused."""

from s8_helpers import jpeg
from test_rvw_import import RS, D, judged, put, ready, stored

import curation.decode
from curation.decision import run_decisions
from curation.review import export_review, import_verdicts


def test_partial_agent_file_does_not_strand_other_item(root, monkeypatch):
    # test double: thumbnail IO only; review import, decision and export are real.
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, world = ready(root)
    try:
        put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg")])
        try:
            import_verdicts(store, D, RS, world, "run-a")
        except Exception as exc:
            assert "missing" in str(exc).lower() or "incomplete" in str(exc).lower()
            return
        world.verdict_rows, world.digest = stored(store), "new-verdict"
        run_decisions(store, D, world, run_id="r2")
        assert export_review(store, D, RS, world, "run-a").items >= 1
    finally:
        store.close()
