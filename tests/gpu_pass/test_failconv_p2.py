"""T-FAILCONV part 2 (decision 523, S31): supervision sites outside storage rank a caught exception by its real type and
MRO and render it through the one total conversion. `isinstance` consults an overridable `__class__` when the real
type does not match, and raises when that getter raises; the doubles below are labelled test doubles."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, external
from curation.gpu_pass import ArtifactError, modelstore
from curation.gpu_pass import host as host_module
from curation.gpu_pass.channel import _read_failure
from curation.gpu_pass.errors import GpuPassError, ModelLoadError
from curation.gpu_pass.worker import _text
from gp_helpers import MODELS_DIR, settings_of, write_model_files


def _claiming(base: type[BaseException], claimed: type) -> type[BaseException]:
    """Test double: a real `base` whose `__class__` claims `claimed`."""
    return type(f"Claims{claimed.__name__}", (base,), {"__class__": property(lambda self: claimed)})


def _raising_getter(base: type[BaseException]) -> type[BaseException]:
    """Test double: a real `base` whose `__class__` getter raises."""

    def getter(self: object) -> type:
        raise RuntimeError("class getter")

    return type("RaisingClass", (base,), {"__class__": property(getter)})


def _outcome(call: Callable[[], Any]) -> tuple[str, Any]:
    try:
        return "returned", call()
    except BaseException as exc:  # noqa: BLE001 - the test records what escaped
        return "raised", type(exc)


# ---- gpu_pass/channel `_read_failure` ----------------------------------------------------------------------------------


# parameters are factories: pytest's collection reads `__class__` of a parameter value, which a raising getter breaks
@pytest.mark.parametrize(
    "make",
    [
        lambda: _claiming(ValueError, SystemExit)("x"),
        lambda: _claiming(ValueError, cancel.Cancelled)("x"),
        lambda: _raising_getter(ValueError)("x"),
    ],
    ids=["claims-exit", "claims-cancelled", "raising-getter"],
)
def test_channel_read_failure_ranks_an_ordinary_failure_by_its_real_type(
    make: Callable[[], BaseException],
) -> None:
    exc = make()
    published: list[BaseException] = []
    kind, value = _outcome(lambda: _read_failure(exc, published.append))
    assert (kind, type(value[0]) if kind == "returned" else value) == ("returned", GpuPassError)
    assert published == []


# ---- external.project_error --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "make",
    [
        lambda: _claiming(KeyboardInterrupt, ValueError)(),
        lambda: _claiming(KeyboardInterrupt, SystemExit)(),
        lambda: _raising_getter(BaseException)(),
    ],
    ids=["interrupt-claims-value", "interrupt-claims-exit", "base-raising-getter"],
)
def test_project_error_keeps_an_interrupt_terminal(make: Callable[[], BaseException]) -> None:
    exc = make()
    published: list[BaseException] = []
    kind, value = _outcome(lambda: external.project_error(exc, published.append))
    assert (kind, type(value) if kind == "returned" else value) == ("returned", KeyboardInterrupt)
    assert [type(p) for p in published] == [KeyboardInterrupt]


def test_project_error_does_not_promote_a_value_error_claiming_uncontained() -> None:
    projected = external.project_error(_claiming(ValueError, cancel.Uncontained)("x"))
    assert type(projected) is OSError


# ---- gpu_pass/host `ModelHost.use` -------------------------------------------------------------------------------------


class _Adapter:
    """Test double: an adapter whose `load` raises the given failure."""

    def __init__(self, failure: BaseException) -> None:
        self.failure = failure

    def load(self, files: Any, device: str) -> None:
        raise self.failure

    def unload(self) -> None:
        pass


def _load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: BaseException) -> tuple[str, Any]:
    monkeypatch.setattr(host_module, "resolve_files", lambda root, models_dir, spec: {})
    # The double implements only what `use` calls; typed as Any so the full `ModelAdapter` protocol is not required.
    adapter: Any = _Adapter(failure)
    host = host_module.ModelHost(lambda spec: adapter, tmp_path, "models", "cpu", verify=False)
    return _outcome(lambda: host.use([SimpleNamespace(model_id="m")]))  # type: ignore[list-item]


def test_host_reraises_an_interrupt_claiming_value_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    failure = _claiming(KeyboardInterrupt, ValueError)()
    assert _load(monkeypatch, tmp_path, failure) == ("raised", type(failure))


def test_host_converts_an_ordinary_failure_with_a_raising_getter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert _load(monkeypatch, tmp_path, _raising_getter(ValueError)("x")) == ("raised", ModelLoadError)


# ---- gpu_pass/worker `_text` -------------------------------------------------------------------------------------------


class _BadStr(ValueError):
    """Test double: `__str__` raises."""

    def __str__(self) -> str:
        raise RuntimeError("no text")


@pytest.mark.parametrize(
    ("make", "expected"),
    [(lambda: _raising_getter(ValueError)("x"), "RaisingClass: x"), (lambda: _BadStr("x"), "_BadStr: x")],
    ids=["raising-getter", "raising-str"],
)
def test_worker_text_is_total(make: Callable[[], BaseException], expected: str) -> None:
    exc = make()
    assert _outcome(lambda: _text(exc)) == ("returned", expected)


# ---- gpu_pass/modelstore `ensure_models` -------------------------------------------------------------------------------


def test_ensure_models_wraps_a_failure_claiming_artifact_error(
    monkeypatch: pytest.MonkeyPatch, root: Path
) -> None:
    registry = write_model_files(root)
    for mid, entry in registry.items():
        entry["repository"], entry["revision"] = f"acme/{mid}", "a" * 40
        (root / MODELS_DIR / mid / "weights.bin").unlink()
    # never reached: `fetch_file` is a double
    endpoint = {"model_store.download.hub_endpoint": "http://127.0.0.1:9"}
    settings = settings_of(root, models=registry, **endpoint)
    liar = _claiming(ValueError, ArtifactError)

    def fetch(*args: Any, **kwargs: Any) -> Any:
        raise liar("x")

    monkeypatch.setattr(modelstore, "fetch_file", fetch)
    outcome = _outcome(lambda: modelstore.ensure_models(root, settings, settings.models()))
    assert outcome == ("raised", ArtifactError)
