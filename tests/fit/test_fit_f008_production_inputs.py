"""F-008, R-007 and decision 629: production scenarios allow distinct per-source builds, refuse mixing."""

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

# adjusted parents[2] -> parents[1] for tests/fit/ location (from tests/audit_repro/av10/)
TESTS = Path(__file__).resolve().parents[1]
for part in ("stages", "fit"):
    if str(TESTS / part) not in sys.path:
        sys.path.insert(0, str(TESTS / part))
from cal_helpers import cal_settings  # noqa: E402
from test_fit_inputs import NoConfig, loaded  # noqa: E402

from curation.fit import cal_inputs, inputs  # noqa: E402
from curation.fit.errors import FitInputError  # noqa: E402


def test_distinct_production_fingerprints_reach_data_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenarios = {
        name: replace(
            loaded(name, "gold_baseline", [], fingerprint=fp),
            report={
                "schema": "production_scenario.v1",
                "snapshot_id": name,
                "production_provenance_digests": [],
            },
        )
        for name, fp in (("source-a", "fingerprint-a"), ("source-b", "fingerprint-b"))
    }
    # test double: supply synthetic producer records and stop at the first real loader's data read.
    monkeypatch.setattr(inputs, "load_scenario", lambda store, name: scenarios[name])

    class ReachedRead(Exception):
        pass

    def read_files(store: Any, name: str) -> list[dict[str, Any]]:
        raise ReachedRead(name)

    monkeypatch.setattr(inputs, "_read_files", read_files)
    with pytest.raises(ReachedRead, match="source-a"):
        inputs.load_inputs(None, NoConfig(), list(scenarios), families=("technical",))


def test_mixed_dev_and_production_scenarios_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    scenarios = {
        "prod": replace(
            loaded("prod", "gold_baseline", [], fingerprint="fp-1"),
            report={
                "schema": "production_scenario.v1",
                "snapshot_id": "prod",
                "production_provenance_digests": [],
            },
        ),
        "dev": loaded("dev", "gold_baseline", [], fingerprint="fp-2"),
    }
    monkeypatch.setattr(inputs, "load_scenario", lambda store, name: scenarios[name])
    with pytest.raises(FitInputError, match="cannot be mixed"):
        inputs.load_inputs(None, NoConfig(), ["prod", "dev"], families=("technical",))


def test_dev_scenarios_still_refuse_different_fingerprints(monkeypatch: pytest.MonkeyPatch) -> None:
    scenarios = {
        "dev-a": loaded("dev-a", "gold_baseline", [], fingerprint="fp-a"),
        "dev-b": loaded("dev-b", "gold_baseline", [], fingerprint="fp-b"),
    }
    monkeypatch.setattr(inputs, "load_scenario", lambda store, name: scenarios[name])
    with pytest.raises(FitInputError, match="gold fingerprints differ"):
        inputs.load_inputs(None, NoConfig(), ["dev-a", "dev-b"], families=("technical",))


def test_cal_inputs_allows_distinct_production_and_refuses_mixed_or_dev_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prod = {
        name: replace(
            loaded(name, "gold_baseline", [], fingerprint=fp),
            report={
                "schema": "production_scenario.v1",
                "snapshot_id": name,
                "production_provenance_digests": [],
            },
        )
        for name, fp in (("source-a", "fp-a"), ("source-b", "fp-b"))
    }
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda store, ids: {i: prod[i] for i in ids})

    class ReachedRead(Exception):
        pass

    monkeypatch.setattr(
        cal_inputs, "_read_files", lambda store, name: (_ for _ in ()).throw(ReachedRead(name))
    )
    settings = cal_settings()
    with pytest.raises(ReachedRead, match="source-a"):
        cal_inputs.load_cal_inputs(
            None, NoConfig(), tmp_path, list(prod), settings, router=True, vlm=False, production=True
        )

    with pytest.raises(FitInputError, match="production calibration mode"):
        cal_inputs.load_cal_inputs(
            None, NoConfig(), tmp_path, list(prod), settings, router=True, vlm=False, production=False
        )

    mixed = {**prod, "dev": loaded("dev", "gold_baseline", [], fingerprint="fp-c")}
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda store, ids: {i: mixed[i] for i in ids})
    with pytest.raises(FitInputError, match="cannot be mixed"):
        cal_inputs.load_cal_inputs(
            None, NoConfig(), tmp_path, ["source-a", "dev"], settings, router=True, vlm=False, production=True
        )

    dev_only = {"dev": loaded("dev", "gold_baseline", [], fingerprint="fp-d")}
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda store, ids: {i: dev_only[i] for i in ids})
    with pytest.raises(FitInputError, match="cannot be loaded in production calibration mode"):
        cal_inputs.load_cal_inputs(
            None, NoConfig(), tmp_path, ["dev"], settings, router=True, vlm=False, production=True
        )
