"""Pair CLI validation and interruption paths with labelled doubles."""

from types import SimpleNamespace

import pytest
from s8_helpers import set_in, values
from test_rvw_keyword_judge import provider, review_values

from curation.ground_truth import concept_judge_cli, concept_review
from curation.review.settings import ReviewSettings


def test_pair_export_uses_profile_overrides(monkeypatch, tmp_path):
    config_values = set_in(set_in(values(), "review.batch_size", 1), "review.contact_sheet.format", "jpeg")
    config = SimpleNamespace(values=config_values, get=lambda key: 73)
    store = SimpleNamespace(close=lambda run: None)
    seen = []
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: config)
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli.Storage, "open", lambda *a: store)
    monkeypatch.setattr(
        concept_judge_cli.pq, "read_table", lambda path: seen.append(("path", path.name)) or None
    )
    monkeypatch.setattr(
        concept_judge_cli,
        "validate_against_build",
        lambda table, store, config, ids: seen.append(("scenarios", ids)) or [],
    )
    monkeypatch.setattr(concept_judge_cli, "load_scenario", lambda *a: SimpleNamespace(root="crawl"))
    monkeypatch.setattr(concept_judge_cli, "image_reader", lambda *a: None)
    monkeypatch.setattr(
        concept_judge_cli,
        "export_pairs",
        lambda store, settings, run, rows, seed, reader: (
            seen.append(("export", settings.batch_size, settings.format, run, seed)) or []
        ),
    )
    assert (
        concept_judge_cli.run_command(
            "pair-export",
            tmp_path / "p",
            tmp_path,
            "other-run",
            scenarios=["other-s"],
            pairs="other.parquet",
            plan_only=False,
        )
        == 0
    )
    assert ("path", "other.parquet") in seen and ("scenarios", ["other-s"]) in seen
    assert ("export", 1, "jpeg", "other-run", 73) in seen


def test_pair_cli_refuses_invalid_run_id(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: object())
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    assert (
        concept_judge_cli.run_command(
            "pair-export", tmp_path / "p", tmp_path, "../bad", scenarios=["s"], pairs="x", plan_only=True
        )
        == 2
    )
    assert "run id" in capsys.readouterr().err


def test_pair_cli_refuses_outside_pair_path_and_missing_scenario(monkeypatch, tmp_path, capsys):
    from curation.fit import cal_inputs

    config = SimpleNamespace(values={}, get=lambda key: 0)
    store = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: config)
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli.Storage, "open_read_only", lambda *a: store)
    assert (
        concept_judge_cli.run_command(
            "pair-export", tmp_path / "p", tmp_path, "r", scenarios=["s"], pairs="../outside", plan_only=True
        )
        == 2
    )
    assert "outside" in capsys.readouterr().err
    monkeypatch.setattr(concept_judge_cli.pq, "read_table", lambda *a: None)
    monkeypatch.setattr(cal_inputs, "load_scenario", lambda *a: None)
    assert (
        concept_judge_cli.run_command(
            "pair-export",
            tmp_path / "p",
            tmp_path,
            "r",
            scenarios=["missing"],
            pairs="pairs.parquet",
            plan_only=True,
        )
        == 2
    )
    assert "not built" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("key", "invalid"), [("review.batch_size", 0), ("review.contact_sheet.format", "bad")]
)
def test_pair_export_refuses_invalid_sheet_settings(monkeypatch, tmp_path, key, invalid, capsys):
    config = SimpleNamespace(values=set_in(values(), key, invalid), get=lambda key: 7)
    store = SimpleNamespace(close=lambda run: None)
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: config)
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli.Storage, "open", lambda *a: store)
    monkeypatch.setattr(concept_judge_cli.pq, "read_table", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli, "validate_against_build", lambda *a: [])
    monkeypatch.setattr(concept_judge_cli, "load_scenario", lambda *a: SimpleNamespace(root="crawl"))
    monkeypatch.setattr(concept_judge_cli, "image_reader", lambda *a: None)
    monkeypatch.setattr(
        concept_judge_cli.ReviewSettings, "from_config", lambda cfg: ReviewSettings.from_values(cfg.values)
    )
    result = concept_judge_cli.run_command(
        "pair-export", tmp_path / "p", tmp_path, "r", scenarios=["s"], pairs="x", plan_only=False
    )
    assert result == 2 and key.split(".")[-1] in capsys.readouterr().err


def test_pair_judge_refuses_fewer_than_two_families(monkeypatch, tmp_path, capsys):
    providers = {name: provider(name, "ok", tmp_path / "log") for name in ("A", "B")}
    config = SimpleNamespace(values=review_values(providers, min_judges=1))
    store = SimpleNamespace(close=lambda run: None)
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: config)
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli.Storage, "open", lambda *a: store)
    assert concept_judge_cli.run_command("pair-judge", tmp_path / "p", tmp_path, "r", plan_only=False) == 2
    assert "at least two" in capsys.readouterr().err


def test_pair_judge_uses_provider_resource_overrides_and_refuses_invalid(monkeypatch, tmp_path):
    providers = {
        name: provider(name, "ok", tmp_path / "log", timeout_s=31, concurrency=2, call_budget=3, retries=1)
        for name in ("A", "B")
    }
    config = SimpleNamespace(
        values=set_in(review_values(providers, min_judges=2), "review.agents.work_dir", "other-work")
    )
    store = SimpleNamespace(close=lambda run: None)
    seen = []
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *a, **kw: config)
    monkeypatch.setattr(concept_judge_cli.StorageSettings, "from_config", lambda *a: None)
    monkeypatch.setattr(concept_judge_cli.Storage, "open", lambda *a: store)

    def run(store, agents, run_id, root, families):
        seen.extend((p.timeout_s, p.concurrency, p.call_budget, p.retries) for p in agents.providers)
        assert agents.work_dir == tmp_path / "other-work"
        return SimpleNamespace(not_run={}, failed={})

    monkeypatch.setattr(concept_judge_cli, "run_pair_judge", run)
    assert concept_judge_cli.run_command("pair-judge", tmp_path / "p", tmp_path, "r", plan_only=False) == 0
    assert seen == [(31, 2, 3, 1), (31, 2, 3, 1)]
    for key, bad in (("timeout_s", 0), ("concurrency", 0), ("call_budget", -1), ("retries", -1)):
        invalid = {name: {**value, key: bad} for name, value in providers.items()}
        config.values = review_values(invalid, min_judges=2)
        assert (
            concept_judge_cli.run_command("pair-judge", tmp_path / "p", tmp_path, "r", plan_only=False) == 2
        )
    config.values = set_in(review_values(providers, min_judges=2), "review.agents.work_dir", "../outside")
    assert concept_judge_cli.run_command("pair-judge", tmp_path / "p", tmp_path, "r", plan_only=False) == 2


def test_pair_runner_sets_cancel_on_interrupt(monkeypatch, tmp_path):
    seen = []

    class Runner:
        def __init__(self, store, agents, run_id, root, now, cancel, families):
            self.cancel = cancel
            seen.append(cancel)

        def resolve_executables(self):
            pass

        def load(self):
            pass

        def dispatch(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(concept_review, "PairRunner", Runner)
    with pytest.raises(KeyboardInterrupt):
        concept_review.run_pair_judge(None, None, "r", tmp_path, {})
    assert seen[0].is_set()


def _interrupt_owner_wait(monkeypatch, run_module, interrupted):
    """Labelled seam: the dispatch owner wait (`teardown.await_settled` of "agent jobs", T-HANG W4; formerly the
    module's `concurrent.futures.wait`) raises; the failure-path settle stays real."""
    real = run_module.teardown.await_settled

    def owner_wait(stage, operation, *args, **kwargs):
        if operation == "agent jobs":
            return interrupted()
        return real(stage, operation, *args, **kwargs)

    monkeypatch.setattr(run_module.teardown, "await_settled", owner_wait)


def test_pair_runner_joins_owned_worker_on_interrupt(monkeypatch, tmp_path):
    from curation.review import run as run_module

    events = []

    class Runner:
        dispatch = run_module._Runner.dispatch

        def __init__(self, store, agents, run_id, root, now, cancel, families):
            self.cancel = cancel
            self.ags = SimpleNamespace(providers=[SimpleNamespace(concurrency=1)])

        def resolve_executables(self):
            pass

        def load(self):
            pass

        def _assign(self, pool, futures):
            def worker():
                self.cancel.wait(5)
                events.append("finished")
                return ("cancelled", "")

            futures[pool.submit(worker)] = (1, None)

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(concept_review, "PairRunner", Runner)
    _interrupt_owner_wait(monkeypatch, run_module, interrupted)
    with pytest.raises(KeyboardInterrupt):
        concept_review.run_pair_judge(None, None, "r", tmp_path, {})
    assert events == ["finished"]


def test_pair_runner_stops_owned_subprocess_on_interrupt(monkeypatch, tmp_path):
    import sys
    import threading

    from curation.review import run as run_module
    from curation.review.process import run_child

    started = threading.Event()
    results = []
    pids = []

    class Runner:
        dispatch = run_module._Runner.dispatch

        def __init__(self, store, agents, run_id, root, now, cancel, families):
            self.cancel = cancel
            self.ags = SimpleNamespace(providers=[SimpleNamespace(concurrency=1)])

        def resolve_executables(self):
            pass

        def load(self):
            pass

        def _assign(self, pool, futures):
            def on_start(pid, created):
                pids.append(pid)
                started.set()

            def worker():
                result = run_child(
                    [sys.executable, "-X", "faulthandler", "-c", "import time; time.sleep(20)"],
                    cwd=tmp_path,
                    env=None,
                    stdin_file=None,
                    stdout_file=tmp_path / "out",
                    stderr_file=tmp_path / "err",
                    timeout_s=10,
                    kill_wait_s=3,
                    max_capture_bytes=1024,
                    on_start=on_start,
                    cancel=self.cancel,
                )
                results.append(result)
                return (result.outcome, "")

            futures[pool.submit(worker)] = (1, None)

    def interrupted(*args, **kwargs):
        if not started.wait(5):
            raise RuntimeError("test child did not start")
        raise KeyboardInterrupt

    monkeypatch.setattr(concept_review, "PairRunner", Runner)
    _interrupt_owner_wait(monkeypatch, run_module, interrupted)
    with pytest.raises(KeyboardInterrupt):
        concept_review.run_pair_judge(None, None, "r", tmp_path, {})
    assert len(pids) == 1 and len(results) == 1
    assert results[0].outcome == "cancelled" and results[0].gone
