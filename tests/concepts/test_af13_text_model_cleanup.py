"""F-058: a failed text task releases its model."""

from types import SimpleNamespace as NS

import pytest

from curation.concepts import worker
from curation.gpu_pass import host as host_module


def test_failed_text_releases_model(tmp_path, monkeypatch):
    class Host:
        loaded = False

        def use(self, specs):
            self.loaded = True
            return {"text": object()}

        def peak_vram_mb(self):
            return 0

        def close(self):
            self.loaded = False

    def fail(*args, **kwargs):
        raise OSError("synthetic commit failure")

    monkeypatch.setattr(worker, "run_text_task", fail)
    host = Host()
    settings = NS(models=lambda: (), text=NS(model_id="text"), gpu=NS(vram_budget_gb=1))
    args = NS(settings=settings, compute="cpu")
    with pytest.raises(OSError, match="synthetic"):
        worker._handle(worker.TextTask("s", "d", "h", ()), args, None, None, host, worker._Cache())
    assert not host.loaded


def test_failed_text_preserves_primary_when_cleanup_fails(monkeypatch):
    class Host:
        def use(self, specs):
            return {"text": object()}

        def peak_vram_mb(self):
            return 0

        def close(self):
            raise RuntimeError("cleanup")

    def fail(*args, **kwargs):
        raise OSError("original") from LookupError("original cause")

    monkeypatch.setattr(worker, "run_text_task", fail)
    settings = NS(models=lambda: (), text=NS(model_id="text"), gpu=NS(vram_budget_gb=1))
    with pytest.raises(OSError, match="original") as caught:
        worker._handle(
            worker.TextTask("s", "d", "h", ()),
            NS(settings=settings, compute="cpu"),
            None,
            None,
            Host(),
            worker._Cache(),
        )
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert isinstance(caught.value.__cause__.__cause__, LookupError)


def test_failed_model_load_chains_unload_error(monkeypatch, tmp_path):
    class Adapter:
        def load(self, files, device):
            raise OSError("load failed") from LookupError("original cause")

        def unload(self):
            raise RuntimeError("unload failed")

    monkeypatch.setattr(host_module, "resolve_files", lambda *args: {})
    host = host_module.ModelHost(lambda spec: Adapter(), tmp_path, "models", "cpu", verify=False)
    with pytest.raises(host_module.ModelLoadError) as caught:
        host.use([NS(model_id="text")])
    assert isinstance(caught.value.__cause__, OSError)
    assert isinstance(caught.value.__cause__.__cause__, RuntimeError)
    assert isinstance(caught.value.__cause__.__cause__.__cause__, LookupError)


def test_failed_later_model_retains_load_and_prior_unload_errors(monkeypatch, tmp_path):
    class Adapter:
        def __init__(self, fail_load):
            self.fail_load = fail_load

        def load(self, files, device):
            if self.fail_load:
                raise OSError("load failed")

        def unload(self):
            if not self.fail_load:
                raise RuntimeError("prior unload failed")

        def peak_vram_mb(self):  # Adapter protocol: the host reads it after each successful load (T-AF-14)
            return None

    monkeypatch.setattr(host_module, "resolve_files", lambda *args: {})
    host = host_module.ModelHost(
        lambda spec: Adapter(spec.model_id == "second"), tmp_path, "models", "cpu", verify=False
    )
    with pytest.raises(host_module.ModelLoadError) as caught:
        host.use([NS(model_id="first"), NS(model_id="second")])
    assert isinstance(caught.value.__cause__, RuntimeError)
    assert isinstance(caught.value.__cause__.__cause__, OSError)


@pytest.mark.parametrize("terminal", [KeyboardInterrupt, SystemExit])
def test_terminal_unload_outranks_failed_load(monkeypatch, tmp_path, terminal):
    class Adapter:
        def load(self, files, device):
            raise OSError("load")

        def unload(self):
            raise terminal("unload")

    monkeypatch.setattr(host_module, "resolve_files", lambda *args: {})
    host = host_module.ModelHost(lambda spec: Adapter(), tmp_path, "models", "cpu", verify=False)
    with pytest.raises(terminal, match="unload"):
        host.use([NS(model_id="text")])


def test_model_close_attempts_all_unloads_and_ranks_terminal(tmp_path):
    seen = []

    class Adapter:
        def __init__(self, name, error):
            self.name, self.error = name, error

        def unload(self):
            seen.append(self.name)
            raise self.error

    host = host_module.ModelHost(lambda spec: None, tmp_path, "models", "cpu", verify=False)
    host._loaded = {"a": Adapter("a", KeyboardInterrupt("interrupt")), "b": Adapter("b", OSError("ordinary"))}
    with pytest.raises(KeyboardInterrupt, match="interrupt"):
        host.close()
    assert seen == ["b", "a"]


def test_text_cleanup_terminal_outranks_task_error(monkeypatch):
    class Host:
        def use(self, specs):
            return {"text": object()}

        def peak_vram_mb(self):
            return 0

        def close(self):
            raise KeyboardInterrupt("cleanup")

    def fail(*args, **kwargs):
        raise OSError("task")

    monkeypatch.setattr(worker, "run_text_task", fail)
    settings = NS(models=lambda: (), text=NS(model_id="text"), gpu=NS(vram_budget_gb=1))
    with pytest.raises(KeyboardInterrupt, match="cleanup"):
        worker._handle(
            worker.TextTask("s", "d", "h", ()),
            NS(settings=settings, compute="cpu"),
            None,
            None,
            Host(),
            worker._Cache(),
        )
