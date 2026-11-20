"""Tests of the active-learning driver: configuration refusals, the selectors and the leak guard (with Hypothesis property
tests), the filtered key install on the tiny corpus, the loop with a LABELLED DOUBLE of the stages (resume, paid-call guard,
shared round 0), and the live command construction with a recorded runner. No model, GPU, network or paid call runs here;
a double is never live evidence."""

from __future__ import annotations

import contextlib
import dataclasses
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from curation.export import manifest_schema
from curation.export import publish as export_publish
from curation.ground_truth import load_scenario
from curation.storage import StorageSettings
from experiments.e2elarge import active_learning as al
from experiments.e2elarge.__main__ import main
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.install import install_key_tables, open_store
from experiments.e2elarge.spec import spec_from_mapping
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values

HERE = Path(__file__).parent


# ---- fixtures: a tiny project with every file the configuration names --------------------------------------------------
def _config_dict() -> dict[str, Any]:
    root = {"ledger_dir": "led", "allowance": 0, "paid_backend": "cloud_claude", "other_backends": ["main"]}
    return {
        "schema_version": 1,
        "pool": {"label_tables": ["labels.parquet"], "s7_exports": ["cal_calls.parquet"], "side": "calibration",
                 "fit_split": "dev", "kinds": ["own", "keyword"]},
        "rules": ["uncertainty", "random", "monitor_stratified"], "initial_size": 4, "batch_size": 3, "rounds": 2,
        "seeds": [1, 2], "confidence": 0.9, "fixed_test_labels": "free", "paid_call_cap": 10,
        "roots": {"cal": {**root, "source": "rootcal", "scratch": "al/cal"},
                  "held": {**root, "source": "roothel", "scratch": "al/held", "baseline_export": "base"}},
        "key_sources": ["built"], "cal_profile": "cal.yaml", "held_profile": "held.yaml", "base_overlay": "overlay.yaml",
        "scenarios": ["s-cal"], "output_dir": "al/out", "metrics": ["uncertain_share_of_kept", "wrong_reject_rate"],
        "reference_uncertain_share": 0.3, "command_timeout_s": 60,
    }  # fmt: skip


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "p"
    for d in ("rootcal/led", "roothel/led", "base", "built/key"):
        (root / d).mkdir(parents=True)
    for f in ("labels.parquet", "cal_calls.parquet"):
        pq.write_table(pa.table({"x": [1]}), root / f)
    (root / "built" / "key_index.json").write_text("{}", encoding="utf-8")
    (root / "overlay.yaml").write_text(
        "# head\nextends: ../cfg/base.yaml\nstatus: ready\n# --- below\n", encoding="utf-8"
    )
    (root / "cal.yaml").write_text(
        yaml.safe_dump({"extends": "overlay.yaml", "input": {"sources": []}}), encoding="utf-8"
    )
    (root / "held.yaml").write_text(
        yaml.safe_dump({"extends": "held-layer.yaml", "status": "ready"}), encoding="utf-8"
    )
    (root / "held-layer.yaml").write_text(
        yaml.safe_dump({"extends": "overlay.yaml", "router": {"x": 1}}), encoding="utf-8"
    )
    return root


def write_cfg(root: Path, **changes: Any) -> Path:
    d = _config_dict()
    for k, v in changes.items():
        d[k] = v
    path = root / "al.yaml"
    path.write_text(yaml.safe_dump(d), encoding="utf-8")
    return path


def cfg_of(root: Path, **changes: Any) -> al.AlConfig:
    return al.load_config(write_cfg(root, **changes), root)


# ---- configuration: override and refusal per key -----------------------------------------------------------------------
def test_shipped_example_has_exactly_the_validated_keys() -> None:
    raw = yaml.safe_load((HERE / "al.example.yaml").read_text(encoding="utf-8"))
    assert set(raw) == set(_config_dict())
    assert raw["paid_call_cap"] <= al.PAID_CALL_CEILING and set(raw["rules"]) <= set(al.RULES)


def test_non_default_values_are_taken(project: Path) -> None:
    cfg = cfg_of(
        project,
        batch_size=7,
        rounds=1,
        seeds=[5],
        rules=["random"],
        confidence=0.8,
        fixed_test_labels="counted",
    )
    assert (cfg.batch_size, cfg.rounds, cfg.seeds, cfg.rules, cfg.confidence) == (
        7,
        1,
        (5,),
        ("random",),
        0.8,
    )
    assert cfg.fixed_test_labels == "counted" and cfg.cal.scratch == (project / "al" / "cal").resolve()


@pytest.mark.parametrize(
    "changes",
    [
        {"rounds": 0}, {"batch_size": 0}, {"initial_size": 0}, {"seeds": []}, {"seeds": [1, 1]}, {"confidence": 1.0},
        {"confidence": 0.0}, {"rules": ["nope"]}, {"rules": ["random", "random"]}, {"fixed_test_labels": "x"},
        {"paid_call_cap": al.PAID_CALL_CEILING + 1}, {"metrics": []}, {"command_timeout_s": 0}, {"schema_version": 2},
        {"reference_uncertain_share": 1.5}, {"output_dir": "../out"}, {"key_sources": ["missing"]},
        {"cal_profile": "missing.yaml"}, {"scenarios": []},
    ],
)  # fmt: skip
def test_bad_values_are_refused(project: Path, changes: dict[str, Any]) -> None:
    with pytest.raises(al.AlError):
        cfg_of(project, **changes)


def test_nested_bad_values_are_refused(project: Path) -> None:
    base = _config_dict()
    cases = []
    for edit in (
        lambda d: d["pool"].update(side="held_out"), lambda d: d["pool"].update(fit_split="held_out"),
        lambda d: d["pool"].pop("kinds"), lambda d: d["pool"].update(extra=1),
        lambda d: d["roots"]["cal"].update(allowance=-1), lambda d: d["roots"]["held"].update(scratch="roothel"),
        lambda d: d["roots"]["held"].update(scratch="al/cal/inner"), lambda d: d["roots"]["cal"].update(source="../out"),
        lambda d: d["roots"]["cal"].update(allowance=6, ) or d["roots"]["held"].update(allowance=5),
        lambda d: d.pop("seeds"), lambda d: d.update(unknown=1),
    ):  # fmt: skip
        d = yaml.safe_load(yaml.safe_dump(base))
        edit(d)
        cases.append(d)
    for d in cases:
        path = project / "bad.yaml"
        path.write_text(yaml.safe_dump(d), encoding="utf-8")
        with pytest.raises(al.AlError):
            al.load_config(path, project)


@pytest.mark.parametrize("root_name", ["cal", "held"])
@pytest.mark.parametrize("bad", ["main", 5, None, {"main": 0}, [1], [""], ["main", "main"]])
def test_other_backends_must_be_a_list_of_distinct_names(project: Path, root_name: str, bad: Any) -> None:
    roots = _config_dict()["roots"]
    roots[root_name]["other_backends"] = bad
    with pytest.raises(al.AlError, match=f"{root_name}.other_backends"):
        cfg_of(project, roots=roots)


def test_other_backends_may_be_an_empty_list(project: Path) -> None:
    roots = _config_dict()["roots"]
    roots["cal"]["other_backends"] = []
    assert cfg_of(project, roots=roots).cal.other_backends == ()


def test_a_linked_scratch_that_leaves_the_project_is_refused(project: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (project / "al").mkdir()
        (project / "al" / "cal").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable on this machine")
    with pytest.raises(al.AlError, match="outside the project"):
        cfg_of(project)


# ---- pool, guard, selectors ----------------------------------------------------------------------------------------------
def items(n: int, raws: Sequence[float] | None = None) -> list[al.PoolItem]:
    return [
        al.PoolItem(("src", f"p{i:03d}"), f"c{i}", (raws[i],) if raws else ((i + 1) / (n + 1),), ("own",))
        for i in range(n)
    ]


def labels_for(pool: Sequence[al.PoolItem], **row: Any) -> dict[al.ItemId, dict[str, Any]]:
    base = {
        "split": "calibration",
        "fit_split": "dev",
        "expected_outcome": "keep",
        "_row": {"off_topic": False},
    }
    return {p.key: {**base, **row} for p in pool}


@pytest.mark.parametrize("rule", al.RULES)
def test_selection_size_subset_no_repeat_and_determinism(rule: str) -> None:
    pool = items(30)
    done = frozenset(p.key for p in pool[:5])
    a = al.select(rule, pool, done, 7, 3, 1, (0.8, 0.1))
    assert len(a) == 7 and len(set(a)) == 7 and not set(a) & done and set(a) <= {p.key for p in pool}
    assert a == al.select(rule, pool, done, 7, 3, 1, (0.8, 0.1))
    assert len(al.select(rule, pool, done, 99, 3, 1)) == 25  # at most the free items


def test_random_depends_on_seed_and_uncertainty_ranks_by_distance_to_the_cuts() -> None:
    pool = items(30)
    assert al.select("random", pool, frozenset(), 8, 1, 1) != al.select("random", pool, frozenset(), 8, 2, 1)
    raws = [0.01, 0.2, 0.5, 0.81, 0.9, 0.99]
    got = al.select("uncertainty", items(6, raws), frozenset(), 2, 1, 1, (0.8, 0.2))
    assert got == [("src", "p001"), ("src", "p003")]  # 0.2 sits on a cut, then 0.81 next to the other
    assert al.select("uncertainty", items(6, raws), frozenset(), 1, 1, 1, ()) == [
        ("src", "p002")
    ]  # fallback: 0.5 ranking


def test_round_zero_is_shared_and_seeded() -> None:
    pool = items(30)
    assert al.select_initial(pool, 4, 6) == al.select_initial(pool, 4, 6) != al.select_initial(pool, 5, 6)
    assert len(al.select_initial(pool, 4, 99)) == 30


def test_unknown_rule_is_refused() -> None:
    with pytest.raises(al.AlError):
        al.select("nope", items(3), frozenset(), 1, 1, 1)


pool_sizes = st.integers(min_value=1, max_value=40)


@given(
    n=pool_sizes,
    raws=st.lists(st.floats(min_value=0.0, max_value=1.0), min_size=40, max_size=40),
    taken=st.sets(st.integers(min_value=0, max_value=39), max_size=40),
    k=st.integers(min_value=1, max_value=25),
    seed=st.integers(min_value=0, max_value=10**6),
    rule=st.sampled_from(al.RULES),
    cuts=st.lists(st.floats(min_value=0.001, max_value=0.999), max_size=2),
)
def test_selector_invariants(
    n: int, raws: list[float], taken: set[int], k: int, seed: int, rule: str, cuts: list[float]
) -> None:
    pool = items(n, raws[:n])
    done = frozenset(pool[i].key for i in taken if i < n)
    got = al.select(rule, pool, done, k, seed, 1, cuts)
    free = n - len(done)
    assert len(got) == min(k, free) and len(set(got)) == len(got)
    assert not set(got) & done and set(got) <= {p.key for p in pool}
    assert sorted(got) == sorted(
        al.select(rule, list(reversed(pool)), done, k, seed, 1, cuts)
    )  # pool order is irrelevant


@given(side=st.sampled_from(["calibration", "held_out", "x"]), fit=st.sampled_from(["dev", "test", ""]))
def test_guard_accepts_only_the_pools_side_and_fit_split(side: str, fit: str) -> None:
    pool = items(2)
    labels = labels_for(pool, split=side, fit_split=fit)
    if (side, fit) == ("calibration", "dev"):
        al.assert_selectable([p.key for p in pool], labels, "calibration", "dev")
    else:
        with pytest.raises(al.AlError):
            al.assert_selectable([p.key for p in pool], labels, "calibration", "dev")
    with pytest.raises(al.AlError):
        al.assert_selectable([("src", "ghost")], labels, "calibration", "dev")  # no key row, no oracle


def _export(path: Path, rows: Sequence[tuple[str, str, str, float | None]]) -> Path:
    cols = ["source_id", "relative_path", "request_kind", "raw_p_present"]
    t = {c: [r[i] for r in rows] for i, c in enumerate(cols)} | {"content_id": [f"c-{r[1]}" for r in rows]}
    pq.write_table(pa.table(t), path)
    return path


def test_pool_join_filters_kinds_counts_and_refuses_a_held_out_export(tmp_path: Path) -> None:
    labels = {
        ("a", "1"): {"split": "calibration", "fit_split": "dev"}, ("a", "2"): {"split": "calibration", "fit_split": "test"},
        ("a", "3"): {"split": "calibration", "fit_split": "dev"},
    }  # fmt: skip
    f = _export(tmp_path / "e.parquet", [("a", "1", "own", 0.4), ("a", "1", "keyword", 0.9), ("a", "2", "own", 0.5),
                                         ("a", "3", "candidate", 0.5), ("a", "9", "own", 0.5), ("a", "1", "own", None)])  # fmt: skip
    pool, stats = al.build_pool([f], labels, "calibration", "dev", ["own", "keyword"])
    assert [p.key for p in pool] == [("a", "1")] and pool[0].raws == (0.4, 0.9)
    assert stats == {"items_with_answer": 3, "no_key_row": 1, "other_split": 1, "pool": 1}
    held = {("a", "1"): {"split": "held_out", "fit_split": ""}}
    with pytest.raises(al.AlError, match="held-out"):
        al.build_pool([f], held, "calibration", "dev", ["own"])


def test_spend_guard_boundary_and_offline_ask_count(tmp_path: Path) -> None:
    al.check_spend(4, 6, 10)  # exactly the cap passes
    with pytest.raises(al.PaidCallRefused):
        al.check_spend(4, 7, 10)
    pq.write_table(pa.table({"ask_key": ["a", "b", "c"]}), tmp_path / al.EXPORT_CALLS)
    pq.write_table(pa.table({"ask_key": ["a", "c"]}), tmp_path / al.EXPORT_ANSWERS)
    assert al.offline_new_asks(tmp_path) == 1


# ---- the loop with a labelled double of the stages -------------------------------------------------------------------------
class FakeStages:
    """TEST DOUBLE: records what the loop asks of it; the 'fit' writes cuts and a calibration sha from the label count."""

    def __init__(self, asks: int = 0, sent: int = 0, tag: str = "") -> None:
        self.asks, self.sent, self.tag, self.fits, self.prepared = asks, sent, tag, [], 0

    def prepare(self) -> None:
        self.prepared += 1

    def new_asks(self) -> int:
        return self.asks

    def fit(self, labelled: frozenset[al.ItemId], round_dir: Path, tag: str) -> al.FitOutput:
        self.fits.append((tag, labelled))
        round_dir.mkdir(parents=True, exist_ok=True)
        (round_dir / al.OVERLAY_FILE).write_text(
            yaml.safe_dump({"decision": {"vlm_present_p_min": 0.8, "vlm_absent_p_max": 0.1}}),
            encoding="utf-8",
        )
        return al.FitOutput(round_dir / al.OVERLAY_FILE, f"sha{self.tag}-{len(labelled)}")

    def evaluate(self, fit: al.FitOutput, round_dir: Path, tag: str) -> al.Evaluation:
        n = len(self.fits)
        return al.Evaluation(
            {"uncertain_share_of_kept": (n, 100), "wrong_reject_rate": (0, 50)}, self.sent, 0
        )


def loop_setup(
    project: Path, **changes: Any
) -> tuple[al.AlConfig, list[al.PoolItem], dict[al.ItemId, dict[str, Any]]]:
    pool = items(60)
    return cfg_of(project, **changes), pool, labels_for(pool)


def test_loop_runs_every_track_with_dev_only_growing_subsets(project: Path) -> None:
    cfg, pool, labels = loop_setup(project)
    fake = FakeStages()
    rows = al.run_simulation(cfg, fake, pool, labels, log=lambda s: None)
    assert fake.prepared == 1 and len(fake.fits) == 2 * 3 * 3  # seeds x rules x (round 0..2)
    keys = {p.key for p in pool}
    for tag, labelled in fake.fits:
        r = int(tag.rsplit("-r", 1)[1])
        assert labelled <= keys and len(labelled) == 4 + 3 * r  # initial 4, batch 3 each round
    first = {}
    for rule in cfg.rules:  # round 0 is the same seeded set for every rule
        first[rule] = pq.read_table(
            cfg.output_dir / "state" / rule / "seed-1" / "round-0" / "selected.parquet"
        ).to_pylist()
    assert (
        first["random"] == first["uncertainty"] == first["monitor_stratified"] and len(first["random"]) == 4
    )
    assert {r["labelled_dev"] for r in rows} == {4, 7, 10} and (cfg.output_dir / "report.md").is_file()
    assert all(r["calibration_adopted"] for r in rows)  # the double's fit always writes a calibration sha
    assert "Wrong rejects above 0" in (cfg.output_dir / "report.md").read_text(encoding="utf-8")


def test_rerun_resumes_every_round_without_a_second_fit_and_gives_the_same_rows(project: Path) -> None:
    cfg, pool, labels = loop_setup(project)
    first = al.run_simulation(cfg, FakeStages(), pool, labels, log=lambda s: None)
    logs: list[str] = []
    again = FakeStages()
    assert al.run_simulation(cfg, again, pool, labels, log=logs.append) == first
    assert not again.fits and len(logs) == 18 and all(m.endswith("resumed") for m in logs)


def test_stop_after_round_one_continues_at_the_first_unfinished_round(project: Path) -> None:
    cfg, pool, labels = loop_setup(project, seeds=[1], rules=["uncertainty"])
    al.run_simulation(cfg, FakeStages(), pool, labels, log=lambda s: None)
    rd = cfg.output_dir / "state" / "uncertainty" / "seed-1"
    before = pq.read_table(rd / "round-2" / "selected.parquet").to_pylist()
    (rd / "round-2" / "state.parquet").unlink()  # an interrupted round has no state
    again = FakeStages()
    al.run_simulation(cfg, again, pool, labels, log=lambda s: None)
    assert [t for t, _ in again.fits] == ["al-uncertainty-s1-r2"]
    assert (
        pq.read_table(rd / "round-2" / "selected.parquet").to_pylist() == before
    )  # the same items are picked


def test_a_changed_config_hash_or_calibration_sha_recomputes_the_dependent_rounds(project: Path) -> None:
    cfg, pool, labels = loop_setup(project, seeds=[1], rules=["uncertainty"])
    al.run_simulation(cfg, FakeStages(), pool, labels, log=lambda s: None)
    other = FakeStages()
    al.run_simulation(dataclasses.replace(cfg, digest="changed"), other, pool, labels, log=lambda s: None)
    assert len(other.fits) == 3  # a new config hash invalidates every round
    rd = cfg.output_dir / "state" / "uncertainty" / "seed-1"
    (rd / "round-0" / "state.parquet").unlink()
    stale = FakeStages(tag="-new")
    al.run_simulation(dataclasses.replace(cfg, digest="changed"), stale, pool, labels, log=lambda s: None)
    assert [t for t, _ in stale.fits] == [
        "al-uncertainty-s1-r0",
        "al-uncertainty-s1-r1",
        "al-uncertainty-s1-r2",
    ]


def test_a_round_is_refused_before_any_fit_when_the_new_ask_count_passes_the_cap(project: Path) -> None:
    cfg, pool, labels = loop_setup(project)  # cap 10
    fake = FakeStages(asks=11)
    with pytest.raises(al.PaidCallRefused):
        al.run_simulation(cfg, fake, pool, labels, log=lambda s: None)
    assert not fake.fits
    ok = FakeStages(asks=10)
    al.run_simulation(cfg, ok, pool, labels, log=lambda s: None)  # exactly the cap is allowed


def test_requests_actually_sent_are_added_up_and_stop_the_run_at_the_cap(project: Path) -> None:
    cfg, pool, labels = loop_setup(project, seeds=[1], rules=["random"])
    fake = FakeStages(sent=4)  # 3 rounds x 4 = 12 > 10
    with pytest.raises(al.PaidCallRefused):
        al.run_simulation(cfg, fake, pool, labels, log=lambda s: None)
    assert len(fake.fits) == 3 and not (cfg.output_dir / "spend.parquet").exists()
    cfg2, _, _ = loop_setup(project, seeds=[1], rules=["random"], paid_call_cap=12)
    al.run_simulation(cfg2, FakeStages(sent=4), pool, labels, log=lambda s: None)
    assert pq.read_table(cfg2.output_dir / "spend.parquet").to_pylist()[-1]["spent_total"] == 12


def test_a_pool_item_of_another_side_stops_the_loop_before_any_work(project: Path) -> None:
    cfg, pool, labels = loop_setup(project)
    labels[pool[3].key] = {**labels[pool[3].key], "split": "held_out", "fit_split": ""}
    fake = FakeStages()
    with pytest.raises(al.AlError):
        al.run_simulation(cfg, fake, pool, labels, log=lambda s: None)
    assert fake.prepared == 0 and not fake.fits


def test_labels_to_reach_and_report_use_the_seed_mean() -> None:
    rows = [{"rule": "random", "metric": "uncertain_share_of_kept", "labelled_dev": n, "value": v}
            for n, a, b in ((100, 0.5, 0.3), (200, 0.2, 0.2)) for v in (a, b)]  # fmt: skip
    assert (
        al.labels_to_reach(rows, "random", 0.25) == 200 and al.labels_to_reach(rows, "random", 0.05) is None
    )


# ---- filtered key install on the tiny corpus (real storage) -----------------------------------------------------------------
@pytest.fixture(scope="module")
def built() -> dict[str, Any]:
    root = short_project_root()
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    build_corpus(spec, log=lambda s: None)
    return {"root": root, "spec": spec}


def settings_for(spec: Any, name: str) -> StorageSettings:
    values = {**spec["storage"], "data_root": f"run/{name}"}
    values["scratch"] = {**spec["storage"]["scratch"], "path": f"scratch/{name}"}
    return StorageSettings.from_values(values, resume=True)


def test_filtered_key_keeps_every_test_row_and_only_the_revealed_dev_rows(built: dict[str, Any]) -> None:
    spec, root = built["spec"], built["root"]
    full = settings_for(spec, "full")
    ids = [r["scenario_id"] for r in install_key_tables(spec.output_root, "calibration", full, root)]
    store = open_store(full, root, "read")
    try:
        rows = {sid: load_scenario(store, sid).labels for sid in ids}  # type: ignore[union-attr]
    finally:
        store.close("read")
    dev = [
        (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])
        for sid in ids
        for r in rows[sid]
        if r["split"] == "dev"
    ]
    test_n = {sid: sum(1 for r in rows[sid] if r["split"] == "test") for sid in ids}
    assert dev and any(test_n.values())
    target = settings_for(spec, "al")
    for picked in (
        frozenset(dev[:2]),
        frozenset(dev[:1]),
        frozenset(dev),
    ):  # 2nd and 3rd go through the replace path
        res = al.install_filtered_key(spec.output_root, target, root, picked, ids, run_id="al-key")
        assert {r["scenario_id"] for r in res} == set(ids)
        s = open_store(target, root, "check")
        try:
            for sid in ids:
                got = load_scenario(s, sid)
                assert got is not None
                n_dev = sum(1 for r in got.labels if r["split"] == "dev")
                assert n_dev == sum(1 for i in picked if i[0] == sid)
                assert sum(1 for r in got.labels if r["split"] == "test") == test_n[sid]
                assert got.scenario["n_rows"] == len(got.labels)
        finally:
            s.close("check")
    assert (
        al.install_filtered_key(
            spec.output_root, target, root, frozenset(), ["not-a-scenario"], run_id="al-key2"
        )
        == []
    )


def test_a_key_row_of_an_unknown_split_is_refused() -> None:
    with pytest.raises(al.AlError):
        al.keep_row(
            {"split": "held_out", "occurrence_id": {"source_id": "a", "relative_path": "b"}}, frozenset()
        )


# ---- live command construction with a recorded runner ----------------------------------------------------------------------
def _manifest_row(label_row: dict[str, Any], uncertain: bool = False) -> dict[str, Any]:
    return {
        "relative_path": label_row["relative_path"],
        "remove": False,
        "tags": list(label_row["expected_tags"]),
        "uncertain": uncertain,
        "generated_tags": [],
    }


class S9World:
    """TEST DOUBLE of what `decide` leaves behind: a REAL Storage holding a committed S9 shard that is published as in
    production (`curation.export.run.publish`), so the real `exports/latest.json` layout is what gets read."""

    STAGE_HASH = "sha256:test-export-block"

    def __init__(self, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch, name: str) -> None:
        self.root, self.settings = built["root"], settings_for(built["spec"], name)
        monkeypatch.setattr(
            al.CommandStages,
            "_export_view",
            lambda stages, profile, tag: (self.store(f"{tag}-s9"), self.STAGE_HASH),
        )

    def store(self, run_id: str) -> Any:
        return open_store(self.settings, self.root, run_id)

    @contextlib.contextmanager
    def opened(self) -> Iterator[Any]:
        store = self.store("check")
        try:
            yield store
        finally:
            store.close("check")

    def publish(
        self, run_id: str, manifests: dict[str, list[dict[str, Any]]], *, write_latest: bool = True
    ) -> None:
        store = self.store(f"{run_id}-w")
        try:
            with store.shard_writer(
                al.S9_STAGE, al.S9_SHARD, self.STAGE_HASH, f"sha256:digest-{run_id}"
            ) as w:
                for sid, rows in manifests.items():
                    table = pa.Table.from_pylist(rows, schema=manifest_schema())
                    w.write_parquet(f"{sid}/manifest.parquet", table)
                w.write_bytes(
                    "report.json", json.dumps({"built_by_run": run_id, "format": "parquet"}).encode()
                )
            if write_latest:  # False: a committed shard whose publish never ran
                export_publish(store, store.read_state(al.S9_STAGE, al.S9_SHARD))
        finally:
            store.close(f"{run_id}-w")

    def overwrite(self, store: Any, key: str, data: bytes) -> None:
        writer = store.open_writer(key)
        writer.write(data)
        writer.commit()

    def export_runs(self) -> set[str]:
        folder = self.root / self.settings.data_root / "exports"
        return {p.name for p in folder.iterdir() if p.is_dir()} if folder.is_dir() else set()


class Recorder:
    """TEST DOUBLE of the subprocess runner: records argv and answers like the real commands' logs (never a model)."""

    def __init__(
        self, stages_root: Path, sent_line: str = "S7 vlm: done: 9 queued, 0 request(s) sent"
    ) -> None:
        self.calls: list[list[str]] = []
        self.root, self.sent_line = stages_root, sent_line

    def __call__(self, argv: Sequence[str], cwd: Path, env: Any, timeout: float) -> Any:
        self.calls.append(list(argv))
        out = self.sent_line if "route" in argv else "ok"
        return type("Done", (), {"returncode": 0, "stdout": out, "stderr": ""})()


def test_prepare_copies_the_roots_once_and_refuses_a_foreign_scratch(project: Path) -> None:
    cfg = cfg_of(project)
    (project / "rootcal" / "marker.txt").write_text("x", encoding="utf-8")
    stages = al.CommandStages(cfg, project, run=Recorder(project))
    stages.prepare()
    assert (cfg.cal.scratch / "marker.txt").is_file() and (cfg.held.scratch / ".al-copied").is_file()
    assert (cfg.output_dir / "key-src" / "0" / "key_index.json").is_file()
    (cfg.cal.scratch / "marker.txt").unlink()
    stages.prepare()  # a finished copy is not copied again
    assert not (cfg.cal.scratch / "marker.txt").exists()
    cfg2 = dataclasses.replace(cfg, cal=dataclasses.replace(cfg.cal, scratch=project / "rootcal2"))
    (project / "rootcal2").mkdir()
    (project / "rootcal2" / "foreign").write_text("x", encoding="utf-8")
    with pytest.raises(al.AlError, match="not empty"):
        al.CommandStages(cfg2, project, run=Recorder(project)).prepare()


def test_extends_is_made_absolute_and_nothing_else_changes(tmp_path: Path) -> None:
    text = "# header\nextends: ../cfg/base.yaml\nstatus: ready\n# --- below\nx: 1\n"
    out = al.rewrite_extends(text, tmp_path / "runs")
    assert out.splitlines()[0] == "# header" and out.splitlines()[2:] == text.splitlines()[2:]
    assert yaml.safe_load(out)["extends"] == (tmp_path / "cfg" / "base.yaml").resolve().as_posix()
    with pytest.raises(al.AlError):
        al.rewrite_extends("status: ready\n", tmp_path)


def test_generated_profiles_point_into_the_scratch_roots_with_budgets_at_used_plus_allowance(
    project: Path,
) -> None:
    cfg = cfg_of(
        project,
        roots={**_config_dict()["roots"], "held": {**_config_dict()["roots"]["held"], "allowance": 3}},
    )
    stages = al.CommandStages(cfg, project, run=Recorder(project))
    rd = cfg.output_dir / "r"
    rd.mkdir(parents=True)
    overlay = rd / "overlay.yaml"
    overlay.write_text("extends: x\n", encoding="utf-8")
    fit = yaml.safe_load(stages.fit_profile(rd, overlay).read_text(encoding="utf-8"))
    assert fit["storage"]["data_root"] == "al/cal" and fit["vlm"]["budget_calls"] == {
        "main": 0,
        "cloud_claude": 0,
    }
    assert (
        fit["fit"]["evidence_root"].startswith("al/out/r") and fit["extends"] == overlay.resolve().as_posix()
    )
    held = yaml.safe_load(stages.held_profiles(rd, overlay).read_text(encoding="utf-8"))
    assert held["storage"]["data_root"] == "al/held" and held["vlm"]["budget_calls"]["cloud_claude"] == 3
    layer = yaml.safe_load((rd / "held-layer.yaml").read_text(encoding="utf-8"))
    assert layer["extends"] == overlay.resolve().as_posix() and layer["router"] == {"x": 1}


def test_evaluate_runs_route_then_decide_reads_the_sent_line_and_scores_held_out_rows(
    built: dict[str, Any], project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels_path = built["spec"].output_root / "label_table.parquet"
    table = pq.read_table(labels_path).to_pylist()
    held_rows = [r for r in table if r["split"] == "held_out"]
    cfg = dataclasses.replace(
        cfg_of(project, metrics=["kept_correct_recall", "wrong_reject_rate"]), label_tables=(labels_path,)
    )
    rd = cfg.output_dir / "r0"
    rd.mkdir(parents=True)
    overlay = rd / "overlay.yaml"
    overlay.write_text("extends: x\n", encoding="utf-8")
    rec = Recorder(project)
    s9 = S9World(built, monkeypatch, "s9a")
    man = {"src": [_manifest_row(r) for r in held_rows]}

    def with_manifest(argv: Sequence[str], cwd: Path, env: Any, timeout: float) -> Any:
        if "decide" in argv:
            s9.publish("tag-decide", man)
        return rec(argv, cwd, env, timeout)

    ev = al.CommandStages(cfg, project, run=with_manifest).evaluate(al.FitOutput(overlay, "x"), rd, "tag")
    assert (
        [c[4] for c in rec.calls] == ["route", "decide"] and ev.requests_sent == 0 and ev.wrong_rejects == 0
    )
    keep = sum(1 for r in held_rows if r["expected_outcome"] == "keep")
    assert ev.counts["kept_correct_recall"] == (keep, keep) and ev.counts["wrong_reject_rate"] == (0, keep)
    with pytest.raises(al.AlError, match="request"):
        al.CommandStages(cfg, project, run=Recorder(project, sent_line="no such line")).evaluate(
            al.FitOutput(overlay, "x"), rd, "tag"
        )


def test_a_resumed_decide_publishes_nothing_new_and_the_published_manifests_are_still_read(
    built: dict[str, Any], project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live probe defect: round 1 adopted nothing, S8/S9 resumed, no `exports/<run>-decide/` folder was written."""
    labels_path = built["spec"].output_root / "label_table.parquet"
    held_rows = [r for r in pq.read_table(labels_path).to_pylist() if r["split"] == "held_out"]
    cfg = dataclasses.replace(
        cfg_of(project, metrics=["kept_correct_recall", "wrong_reject_rate"]), label_tables=(labels_path,)
    )
    s9 = S9World(built, monkeypatch, "s9b")
    man = {"src": [_manifest_row(r) for r in held_rows]}
    published: list[str] = []

    def runner(argv: Sequence[str], cwd: Path, env: Any, timeout: float) -> Any:
        if "decide" in argv and not published:  # the second decide is a resume: it writes nothing
            run_id = argv[argv.index("--run-id") + 1]
            s9.publish(run_id, man)
            published.append(run_id)
        return Recorder(project)(argv, cwd, env, timeout)

    counts = []
    for n in (0, 1):
        rd = cfg.output_dir / f"r{n}"
        rd.mkdir(parents=True)
        (rd / "overlay.yaml").write_text("extends: x\n", encoding="utf-8")
        ev = al.CommandStages(cfg, project, run=runner).evaluate(
            al.FitOutput(rd / "overlay.yaml", al.NO_CALIBRATION), rd, f"al-r{n}"
        )
        counts.append(ev.counts)
    assert published == ["al-r0-decide"] and counts[0] == counts[1]
    assert s9.export_runs() == {"al-r0-decide"}  # nothing under the second run id, as live


def test_published_rows_refuse_another_profile_an_altered_latest_and_altered_manifest_bytes(
    built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    s9 = S9World(built, monkeypatch, "s9c")
    rows = {
        "src": [
            {
                "relative_path": "a.jpg",
                "remove": False,
                "tags": ["t"],
                "uncertain": True,
                "generated_tags": [],
            }
        ]
    }
    store = s9.store("probe")
    try:
        with pytest.raises(al.AlError, match="no committed S9 shard"):
            al.published_rows(store, S9World.STAGE_HASH)
    finally:
        store.close("probe")
    s9.publish("run-a", rows)
    with s9.opened() as store:
        got = al.published_rows(store, S9World.STAGE_HASH)
        assert [(r["relative_path"], r["remove"], r["uncertain"]) for r in got] == [("a.jpg", False, True)]
        with pytest.raises(al.AlError, match="another export block"):
            al.published_rows(store, "sha256:other-profile")
        latest = json.loads(store.backend.read(al.LATEST_KEY))
        s9.overwrite(store, al.LATEST_KEY, json.dumps({**latest, "run_id": "run-other"}).encode())
        with pytest.raises(al.AlError, match="does not name the committed"):
            al.published_rows(store, S9World.STAGE_HASH)
        s9.overwrite(store, al.LATEST_KEY, json.dumps(latest).encode())
        original = store.backend.read(latest["manifests"]["src"])
        same_size = original[:-1] + bytes([original[-1] ^ 1])  # one flipped bit: only the sha256 can tell
        assert len(same_size) == len(original)
        s9.overwrite(store, latest["manifests"]["src"], same_size)
        with pytest.raises(al.AlError, match="not the published one"):
            al.published_rows(store, S9World.STAGE_HASH)
        s9.overwrite(store, latest["manifests"]["src"], b"altered bytes")
        with pytest.raises(al.AlError, match="not the published one"):
            al.published_rows(store, S9World.STAGE_HASH)


def test_published_rows_refuse_a_missing_or_unparseable_latest_and_a_manifest_without_a_file_entry(
    built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    s9 = S9World(built, monkeypatch, "s9d")
    row = {"relative_path": "a.jpg", "remove": False, "tags": ["t"], "uncertain": False, "generated_tags": []}
    s9.publish("run-a", {"src": [row]}, write_latest=False)  # committed shard, publish never ran
    with s9.opened() as store:
        with pytest.raises(al.AlError, match="exports/latest.json is missing"):
            al.published_rows(store, S9World.STAGE_HASH)
    s9.publish("run-b", {"src": [row]})
    with s9.opened() as store:
        latest = json.loads(store.backend.read(al.LATEST_KEY))
        for junk in (b"{not json", b"\xff\xfe"):
            s9.overwrite(store, al.LATEST_KEY, junk)
            with pytest.raises(al.AlError, match="is not valid JSON"):
                al.published_rows(store, S9World.STAGE_HASH)
        s9.overwrite(
            store, al.LATEST_KEY, b"[]"
        )  # valid JSON of the wrong shape: refused as not the committed one
        with pytest.raises(al.AlError, match="does not name the committed"):
            al.published_rows(store, S9World.STAGE_HASH)
        # `latest.json` that equals what the shard derives but lists no file entry for a named manifest: an AlError
        key = latest["manifests"]["src"]
        broken = {**latest, "files": {k: v for k, v in latest["files"].items() if k != key}}
        s9.overwrite(store, al.LATEST_KEY, json.dumps(broken).encode())
        monkeypatch.setattr(al, "expected_latest", lambda _store, _state: broken)
        with pytest.raises(al.AlError, match="lists no file entry"):
            al.published_rows(store, S9World.STAGE_HASH)


def test_key_sources_whose_label_table_is_not_listed_in_the_pool_are_refused(project: Path) -> None:
    extra = project / "built2"
    (extra / "key").mkdir(parents=True)
    (extra / "key_index.json").write_text("{}", encoding="utf-8")
    pq.write_table(pa.table({"x": [1]}), project / "built" / al.KEY_LABEL_FILE)
    pq.write_table(pa.table({"x": [1]}), extra / al.KEY_LABEL_FILE)
    pool = {**_config_dict()["pool"], "label_tables": ["built/label_table.parquet"]}
    with pytest.raises(al.AlError, match=r"built2.*does not list"):
        cfg_of(project, pool=pool, key_sources=["built", "built2"])
    with pytest.raises(al.AlError, match=r"built.*does not list"):  # the first build's table unlisted too
        cfg_of(project, pool={**pool, "label_tables": ["labels.parquet"]}, key_sources=["built"])
    both = {**pool, "label_tables": ["built/label_table.parquet", "built2/label_table.parquet"]}
    cfg = cfg_of(project, pool=both, key_sources=["built", "built2"])  # override: every table listed
    assert [p.name for p in cfg.key_sources] == ["built", "built2"]
    # a build without a label table (the tiny fixtures) needs none: the check is about a table that exists
    assert cfg_of(project, key_sources=["built2"], pool=both).key_sources[0].name == "built2"
    (project / "built2" / al.KEY_LABEL_FILE).unlink()
    assert cfg_of(project, pool=pool, key_sources=["built", "built2"]).key_sources


def test_a_linked_label_table_is_listed_whichever_spelling_names_it(project: Path) -> None:
    """The key build's `label_table.parquet` is a link to a file elsewhere in the project: listing the link or its
    target is one location (both sides resolved the same way); an unrelated file is not."""
    (project / "real").mkdir()
    pq.write_table(pa.table({"x": [1]}), project / "real" / "target.parquet")
    try:
        (project / "built" / al.KEY_LABEL_FILE).symlink_to(project / "real" / "target.parquet")
    except OSError:
        pytest.skip("symlinks unavailable on this machine")
    for listed in ("built/label_table.parquet", "real/target.parquet", "built/../real/target.parquet"):
        pool = {**_config_dict()["pool"], "label_tables": [listed]}
        assert cfg_of(project, pool=pool).key_sources[0].name == "built"
    with pytest.raises(al.AlError, match="does not list"):
        cfg_of(project, pool={**_config_dict()["pool"], "label_tables": ["labels.parquet"]})


def test_same_location_compares_resolved_paths_whatever_the_spelling(project: Path) -> None:
    """Every machine (no link privilege needed): a non-canonical spelling of a listed table is that table."""
    table = project / "built" / al.KEY_LABEL_FILE
    pq.write_table(pa.table({"x": [1]}), table)
    listed = [al.resolve(table)]
    assert al.resolve(project / "built" / ".." / "built" / al.KEY_LABEL_FILE) == listed[0]
    for spelling in (
        project
        / "built"
        / ".."
        / "built"
        / al.KEY_LABEL_FILE,  # a `..` segment, never resolved by the caller
        project / "built" / "." / al.KEY_LABEL_FILE,
        table,
    ):
        assert al._same_location(spelling, listed)
    assert not al._same_location(project / "labels.parquet", listed)
    assert not al._same_location(table, [])
    # the config accepts the same table listed through a `..` spelling
    pool = {**_config_dict()["pool"], "label_tables": ["built/../built/label_table.parquet"]}
    assert cfg_of(project, pool=pool).key_sources[0].name == "built"


def test_the_shipped_example_lists_the_label_table_of_every_key_source() -> None:
    raw = yaml.safe_load((HERE / "al.example.yaml").read_text(encoding="utf-8"))
    listed = {Path(p).as_posix() for p in raw["pool"]["label_tables"]}
    assert {f"{Path(k).as_posix()}/{al.KEY_LABEL_FILE}" for k in raw["key_sources"]} <= listed


def test_a_key_source_that_holds_none_of_the_scenarios_is_refused_in_the_fit(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = cfg_of(project)
    stages = al.CommandStages(cfg, project, run=Recorder(project))
    rd = cfg.output_dir / "r"
    monkeypatch.setattr(al, "profile_storage", lambda profile, root: None)
    monkeypatch.setattr(al, "install_filtered_key", lambda *a, **k: [])
    with pytest.raises(al.AlError, match="holds none of the configured"):
        stages.fit(frozenset(), rd, "t")


def test_the_default_log_is_flushed_and_the_simulation_flushes_stdout_before_its_loop(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    flushed: list[bool] = []

    class Out:
        def write(self, s: str) -> int:
            return len(s)

        def flush(self) -> None:
            flushed.append(True)

    monkeypatch.setattr(al.sys, "stdout", Out())
    al.say("x")
    assert flushed == [True]  # print(..., flush=True) reached the stream's flush
    flushed.clear()
    cfg = type("C", (), {"side": "calibration", "fit_split": "dev"})()

    class Stop(Exception):
        pass

    def prepare(_self: object) -> None:  # the first stage call: the flush must have happened before it
        raise Stop

    stages = type("S", (), {"prepare": prepare})()
    with pytest.raises(Stop):
        al.run_simulation(cfg, stages, [], {})  # type: ignore[arg-type]
    assert flushed  # the caller's earlier prints are out before round 0 starts


def test_cli_refuses_a_bad_config_with_exit_2(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_cfg(project, rounds=0)
    assert main(["al", "--config", str(path), "--project-root", str(project)]) == 2
    assert "rounds" in capsys.readouterr().err


# ---- plan step 4: the smoke on the tiny corpus (2 rules, 2 rounds, resume) ------------------------------------------------
def test_smoke_two_rules_two_rounds_on_the_tiny_corpus_then_resume(
    built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real: the tiny corpus key, the label table, the pool join, the filtered key install, the profile and scratch files,
    the held-out scoring. TEST DOUBLES: `profile_storage` (no real profile chain here) and the subprocess runner (no model:
    the 'fit' appends cuts to the overlay, 'route' prints a zero-request line, 'decide' writes a manifest). 0 requests."""
    import json

    root, spec = built["root"], built["spec"]
    monkeypatch.setattr(al, "profile_storage", lambda profile, project: settings_for(spec, "smoke"))
    table = pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    dev = [r for r in table if r["split"] == "calibration" and r["fit_split"] == "dev"]
    held_rows = [r for r in table if r["split"] == "held_out"]
    assert len(dev) >= 8 and held_rows
    smoke = root / "smoke"
    for d in ("src-cal/led", "src-held/led", "base"):
        (smoke / d).mkdir(parents=True, exist_ok=True)
    _export(
        smoke / "pool.parquet",
        [
            (r["source_id"], r["relative_path_in_source"], "own", (i % 10 + 0.5) / 10)
            for i, r in enumerate(dev)
        ],
    )
    pq.write_table(pa.table({"ask_key": ["a"]}), smoke / "base" / al.EXPORT_CALLS)
    pq.write_table(pa.table({"ask_key": ["a"]}), smoke / "base" / al.EXPORT_ANSWERS)
    (smoke / "overlay.yaml").write_text(
        "# head\nextends: ../elsewhere.yaml\nstatus: ready\n# --- below\n", encoding="utf-8"
    )
    (smoke / "cal.yaml").write_text(
        yaml.safe_dump({"extends": "overlay.yaml", "input": {"sources": []}}), encoding="utf-8"
    )
    (smoke / "held.yaml").write_text(yaml.safe_dump({"extends": "layer.yaml"}), encoding="utf-8")
    (smoke / "layer.yaml").write_text(yaml.safe_dump({"extends": "overlay.yaml"}), encoding="utf-8")
    rel = smoke.relative_to(root).as_posix()
    scenarios = sorted(
        json.loads((spec.output_root / "key_index.json").read_text(encoding="utf-8"))["calibration"][
            "scenarios"
        ]
    )
    cfgd = _config_dict()
    rootcfg = {
        "ledger_dir": "led",
        "allowance": 0,
        "paid_backend": "cloud_claude",
        "other_backends": ["main"],
    }
    cfgd.update(
        pool={"label_tables": [(spec.output_root / "label_table.parquet").relative_to(root).as_posix()],
              "s7_exports": [f"{rel}/pool.parquet"], "side": "calibration", "fit_split": "dev", "kinds": ["own"]},
        rules=["uncertainty", "random"], initial_size=3, batch_size=2, rounds=2, seeds=[1], paid_call_cap=5,
        roots={"cal": {**rootcfg, "source": f"{rel}/src-cal", "scratch": f"{rel}/al/cal"},
               "held": {**rootcfg, "source": f"{rel}/src-held", "scratch": f"{rel}/al/held", "baseline_export": f"{rel}/base"}},
        key_sources=[spec.output_root.relative_to(root).as_posix()], cal_profile=f"{rel}/cal.yaml",
        held_profile=f"{rel}/held.yaml", base_overlay=f"{rel}/overlay.yaml", scenarios=scenarios,
        output_dir=f"{rel}/al/out", metrics=["uncertain_share_of_kept", "wrong_reject_rate"],
    )  # fmt: skip
    path = smoke / "al.yaml"
    path.write_text(yaml.safe_dump(cfgd), encoding="utf-8")
    cfg = al.load_config(path, root)
    labels = al.label_index(cfg.label_tables)
    pool, stats = al.build_pool(cfg.s7_exports, labels, cfg.side, cfg.fit_split, cfg.kinds)
    assert stats["pool"] == len(dev) == len(pool)
    seen: list[list[str]] = []
    s9 = S9World(built, monkeypatch, "smoke9")

    def runner(argv: Sequence[str], cwd: Path, env: Any, timeout: float) -> Any:
        seen.append(list(argv))
        out = ""
        if "curation.fit" in argv:
            with Path(argv[argv.index("--overlay") + 1]).open("a", encoding="utf-8") as f:
                f.write("decision:\n  vlm_present_p_min: 0.8\n  vlm_absent_p_max: 0.1\n")
        elif "route" in argv:
            out = "S7 vlm: done: 4 queued, 0 request(s) sent"
        elif "decide" in argv:
            if (
                not s9.export_runs()
            ):  # only the first decide builds an export: the next ones resume (same profile)
                man = [_manifest_row(r, i % 3 == 0) for i, r in enumerate(held_rows)]
                s9.publish(argv[argv.index("--run-id") + 1], {"src": man})
        return type("Done", (), {"returncode": 0, "stdout": out, "stderr": ""})()

    logs: list[str] = []
    rows = al.run_simulation(
        cfg, al.CommandStages(cfg, root, run=runner, log=logs.append), pool, labels, log=logs.append
    )
    assert len([a for a in seen if "curation.fit" in a]) == 6 and {r["labelled_dev"] for r in rows} == {
        3,
        5,
        7,
    }
    fit_args = next(a for a in seen if "curation.fit" in a)
    assert (
        "--vlm-calls" in fit_args
        and "--calibration-only" in fit_args
        and fit_args.count("--scenario") == len(scenarios)
    )
    assert {r["metric"] for r in rows} == {"uncertain_share_of_kept", "wrong_reject_rate"} and all(
        r["wrong_rejects"] == 0 for r in rows
    )
    assert pq.read_table(cfg.output_dir / "spend.parquet").to_pylist()[-1]["spent_total"] == 0
    # the smoke's fit writes no calibration artifact: every point is the uncalibrated one, recorded and not an error
    assert not any(r["calibration_adopted"] for r in rows)
    assert "adopted no calibration" in (cfg.output_dir / "report.md").read_text(encoding="utf-8")
    assert len(s9.export_runs()) == 1  # six decides, one export folder: the later rounds resumed
    before = len(seen)
    logs.clear()
    again = al.run_simulation(cfg, al.CommandStages(cfg, root, run=runner), pool, labels, log=logs.append)
    assert (
        len(seen) == before and again == rows and len(logs) == 6 and all(m.endswith("resumed") for m in logs)
    )
