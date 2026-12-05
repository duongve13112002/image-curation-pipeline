"""PF-013: begin the first group before preparing every input for the shard."""

import threading
from pathlib import Path
from typing import Any

from test_shared_preparation import _host, _settings

from curation.gpu_pass import shard
from curation.gpu_pass.host import pack_groups
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.preprocess import prepare as original_prepare
from curation.gpu_pass.stagehash import stage_hash_of
from gp_helpers import build_decoded


def test_multigroup_starts_before_all_inputs_prepared(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 3)
    settings = _settings(root, 2)
    groups = pack_groups(settings.models(), 2)
    assert len(groups) > 1
    host = _host(root, settings)
    prepared: list[int] = []
    before_first_use: list[int] = []
    original_use = host.use

    def observe_prepare(*args: Any, **kwargs: Any) -> Any:
        result = original_prepare(*args, **kwargs)
        prepared.append(1)
        return result

    def observe_use(group: Any) -> Any:
        before_first_use.append(len(prepared))
        return original_use(group)

    monkeypatch.setattr(shard, "prepare", observe_prepare)
    monkeypatch.setattr(host, "use", observe_use)
    try:
        job = plan_jobs(store, settings)[0]
        shard.ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        host.close()
        store.close()
    assert len(prepared) == 3 * len(settings.models())
    assert before_first_use[0] < len(prepared)


def test_first_inference_overlaps_later_preparation(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = _settings(root, 2)
    groups = pack_groups(settings.models(), 2)
    host = _host(root, settings)
    job = plan_jobs(store, settings)[0]
    count_in_job = len(shard.read_thumbnails(store, job))
    first_forward = threading.Event()
    count_lock = threading.Lock()
    count = 0
    original_batches = shard.ShardProcessor._run_batches
    first_chunk_calls = max(model.batch_size for model in settings.models()) * len(settings.models())
    assert count_in_job * len(settings.models()) > first_chunk_calls

    def prepare(*args: Any, **kwargs: Any) -> Any:
        nonlocal count
        with count_lock:
            count += 1
            ordinal = count
        if ordinal > first_chunk_calls:
            assert first_forward.wait(10), "later preparation blocked the first inference"
        return original_prepare(*args, **kwargs)

    def batches(*args: Any, **kwargs: Any) -> Any:
        first_forward.set()
        return original_batches(*args, **kwargs)

    monkeypatch.setattr(shard, "prepare", prepare)
    monkeypatch.setattr(shard.ShardProcessor, "_run_batches", staticmethod(batches))
    try:
        shard.ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        host.close()
        store.close()
    assert first_forward.is_set()
    assert count == count_in_job * len(settings.models())
