"""PF-019: reference jobs run the same configured models as ordinary S2 jobs."""

from dataclasses import replace
from pathlib import Path

from curation.gpu_pass.host import ModelHost, pack_groups
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.shard import ShardProcessor, read_thumbnails
from curation.gpu_pass.stagehash import stage_hash_of
from gp_doubles import FaultPlan, factory_for, read_events
from gp_helpers import build_decoded, settings_of


def test_reference_job_runs_all_configured_models(root: Path) -> None:
    store, _, _ = build_decoded(root, 1)
    settings = settings_of(root)
    job = plan_jobs(store, settings)[0]
    content_id = read_thumbnails(store, job)[0].content_id
    job = replace(job, content_ids=(content_id,))
    events = root / "events"
    events.mkdir()
    host = ModelHost(factory_for(FaultPlan(str(events))), root, settings.models_dir, "cpu")
    try:
        groups = pack_groups(settings.models(), settings.vram_budget_gb)
        result = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
        assert not result.skipped
    finally:
        host.close()
        store.close()
    runs = {line.split()[1] for line in read_events(events) if line.startswith("run ")}
    assert runs == {model.model_id for model in settings.models()}
