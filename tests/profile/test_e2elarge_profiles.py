"""T-E2ELARGE run profiles (configs/curation.dev.e2elarge*.yaml): they load in every run mode, hold the Haiku backend and the
safe extremes, keep the three data roots and ledgers apart and the call caps under decision 364's 50,000, and every key they
set has a non-default override test and a refusal test. Profiles are loaded in place (they are new files, so the tracked-copy
root of the other profile tests does not hold them); overrides are child profiles written under `.tmp/` and removed again."""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from curation.profile import ProfileError, load_profile, thaw
from profile_helpers import READY_VALUES

REPO = Path(__file__).resolve().parents[2]
BASE = "curation.dev.e2elarge.yaml"
CAL = "curation.dev.e2elarge.cal.yaml"
SMOKE = "curation.dev.e2elarge.smoke.yaml"
PROFILES = (BASE, CAL, SMOKE)
MODES = ("score", "route", "decide", "review-export", "apply", "fit")
PAID_CAP_TOTAL = 50000  # decision 364 (replaces 359's 30,000): Haiku calls in total for T-E2ELARGE
SCRATCH = REPO / ".tmp" / "e2elarge-profile-tests"
CLOCKS = {key: READY_VALUES[key] for key in ("runtime.teardown_timeout_s", "storage.map_timeout_s")}


def _values(name: str) -> dict[str, Any]:
    cfg = load_profile(f"configs/{name}", project_root=REPO)
    return dict(thaw(cfg.values))


def _get(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def _set(data: dict[str, Any], dotted: str, value: Any) -> None:
    *head, last = dotted.split(".")
    for part in head:
        data = data.setdefault(part, {})
    data[last] = value


@pytest.fixture
def scratch() -> Iterator[Path]:
    folder = SCRATCH / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
    try:
        SCRATCH.rmdir()  # only when empty: never remove a sibling test's folder
    except OSError:
        pass


def _child(scratch: Path, parent: str, override: dict[str, Any], mode: str | None = "route") -> list[Any]:
    """Problems of a child profile of `configs/<parent>` with the dotted `override` applied ([] = accepted)."""
    tree: dict[str, Any] = {}
    for dotted, value in (CLOCKS | override).items():
        _set(tree, dotted, value)
    rel = os.path.relpath(REPO / "configs" / parent, scratch).replace("\\", "/")
    doc = {"schema_version": 1, "extends": rel, "status": "ready", "purpose": "smoke", **tree}
    path = scratch / "child.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    try:
        load_profile(path, project_root=REPO, mode=mode)
    except ProfileError as exc:
        return list(exc.problems)
    return []


def _value_of(scratch: Path, parent: str, override: dict[str, Any], dotted: str) -> Any:
    tree: dict[str, Any] = {}
    for key, value in (CLOCKS | override).items():
        _set(tree, key, value)
    rel = os.path.relpath(REPO / "configs" / parent, scratch).replace("\\", "/")
    path = scratch / "child.yaml"
    doc = {"schema_version": 1, "extends": rel, "status": "ready", "purpose": "smoke", **tree}
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return _get(dict(thaw(load_profile(path, project_root=REPO, mode="route").values)), dotted)


@pytest.mark.parametrize("name", PROFILES)
@pytest.mark.parametrize("mode", MODES)
def test_each_profile_loads_in_every_run_mode(name: str, mode: str, scratch: Path) -> None:
    if mode == "decide":
        # T-VLMCAL (decision 513): the shipped e2elarge profiles are collection profiles (`calibration_use: collect`,
        # digest `fit_from_gt`); `decide` runs only on the fit overlay that sets the fitted file, its digest and
        # `adjudicate`, so the profile alone is refused, naming the digest key
        with pytest.raises(ProfileError, match=r"vlm\.stage\.calibration_sha256"):
            load_profile(f"configs/{name}", project_root=REPO, mode=mode)
        return
    config = load_profile(f"configs/{name}", project_root=REPO, mode=mode)
    assert (config.get("runtime.teardown_timeout_s"), config.get("storage.map_timeout_s")) == (0.3, 1.7)
    refused = _child(scratch, name, dict.fromkeys(CLOCKS, "deploy_required"), mode)
    assert {(p.path, p.code) for p in refused} == {(key, "sentinel") for key in CLOCKS}


def test_the_haiku_backend_serves_both_scoring_roles_at_1024_pixels() -> None:
    for name in PROFILES:
        v = _values(name)
        claude = v["vlm"]["backends"]["cloud_claude"]
        assert (claude["provider"], claude["model"]["id"]) == ("anthropic", "claude-haiku-5-5"), name
        assert claude["thinking_off_wire"] == {"thinking": {"type": "disabled"}}, name
        assert v["vlm"]["image_max_side"] == 1024, name
        for role in ("scorer", "keyword_scorer"):
            r = v["vlm"]["roles"][role]
            assert r["backend"] == "cloud_claude", (name, role)
            # the API takes only `stop` (N127): every other sampling key is null
            assert all(r["sampling"][k] is None for k in r["sampling"] if k != "stop"), (name, role)
        assert v["vlm"]["backends"]["main"]["base_urls"] == [
            "http://127.0.0.1:8080/v1"
        ]  # load-only: no local server runs


def test_haiku_transport_values_follow_the_earlier_runs() -> None:
    full = _values(BASE)["vlm"]["backends"]["cloud_claude"]
    # max_concurrency 8: decision 388
    assert (full["max_concurrency"], full["timeout_s"], full["structured_max_tokens"]) == (8, 120, 128)
    assert full["retries"] == {
        **full["retries"],
        "max": 2,
        "backoff_s": 2.0,
        "max_retry_after_s": 30,
        "jitter": 0.1,
    }
    smoke = _values(SMOKE)["vlm"]["backends"]["cloud_claude"]
    assert (smoke["max_concurrency"], smoke["timeout_s"], smoke["retries"]["max"]) == (
        1,
        60,
        1,
    )  # T-ROW8B smoke values


def test_every_unfitted_cut_sits_at_its_recall_first_extreme() -> None:
    for name in PROFILES:
        v = _values(name)
        r, d = v["router"], v["decision"]
        assert (r["present_p_min"], r["absent_p_max"], r["absent_proto_cos_max"]) == (1.0, 0.0, -1.0), name
        assert (r["keyword_present_p_min"], r["candidate_strong_p_min"]) == (1.0, 1.0), name
        assert (d["vlm_present_p_min"], d["vlm_absent_p_max"]) == (1.0, 0.0), name
        assert (d["vlm_candidate_present_p_min"], d["vlm_candidate_absent_p_max"]) == (1.0, 0.0), name
        assert v["vlm"]["keyword_verification"]["p_min"] == 1.0, name
        assert v["integrity"]["min_side_px"] == 1, name
        assert not any(
            v["filters"][f]["enabled"]
            for f in ("blur", "compression", "watermark", "text_heavy", "ai_detected")
        )
        assert r["present_auto_accept"] is False and r["keyword_auto_accept"] is False, name


def test_no_fitted_key_of_the_accepted_configuration_is_overridden() -> None:
    fitted = _values("curation.dev.siglip.fitted.yaml")
    for name in PROFILES:
        v = _values(name)
        for key in fitted["fitted"]["keys"]:
            assert _get(v, key) == _get(fitted, key), (name, key)


def test_roots_ledgers_and_caps_keep_the_three_runs_apart_under_the_total() -> None:
    held, cal, smoke = _values(BASE), _values(CAL), _values(SMOKE)
    roots = [Path(p["storage"]["data_root"]) for p in (held, cal, smoke)]
    assert len({r.as_posix() for r in roots}) == 3
    for a in roots:
        for b in roots:
            assert a == b or a not in b.parents, (a, b)  # no data root inside another
    for p in (held, cal, smoke):
        for src in p["input"]["sources"]:
            assert not any(r in Path(src["root"]).parents or r == Path(src["root"]) for r in roots), src
        assert p["vlm"]["budget_ledger"] == "vlm-budget-e2elarge"  # dedicated: not the shared `vlm-budget`
        assert p["vlm"]["budget_calls"]["main"] == 0 and p["vlm"]["budget_calls"]["cloud_gemini"] == 0
    caps = [p["vlm"]["budget_calls"]["cloud_claude"] for p in (held, cal, smoke)]
    assert caps == [36000, 10000, 200]
    assert sum(caps) <= PAID_CAP_TOTAL
    scratches = {p["storage"]["scratch"]["path"] for p in (held, cal, smoke)}
    assert len(scratches) == 3


def test_chunk_sets_differ_and_the_fit_reads_the_calibration_set() -> None:
    held, cal, smoke = _values(BASE), _values(CAL), _values(SMOKE)
    sets = [p["vlm"]["stage"]["chunk_set"] for p in (held, cal, smoke)]
    assert len(set(sets)) == 3
    assert held["fit"]["vlm_runs"] == [
        {"id": "cal", "data_root": None, "chunk_set": cal["vlm"]["stage"]["chunk_set"]}
    ]
    assert (
        held["fit"]["vlm_artifact"] != held["vlm"]["stage"]["calibration_artifact"]
    )  # the fit may not overwrite the identity map
    assert held["fit"]["report_root"].startswith("runs/") and held["fit"]["evidence_root"].startswith("runs/")


def test_source_ids_follow_the_split_and_modes_follow_the_corpus_plan() -> None:
    ids = {n: [s["id"] for s in _values(n)["input"]["sources"]] for n in PROFILES}
    # the gold copy is a fourth source of the split profiles; the smoke spec has none (experiments/e2elarge/test_integration.py
    # checks every id and root against the builder's layout)
    assert ids[BASE] == ["web-folders", "mixed-crawl", "root-files", "gold-copy"]
    assert ids[CAL] == ["web-folders-cal", "mixed-crawl-cal", "root-files-cal", "gold-copy-cal"]
    assert ids[SMOKE] == ["web-folders-smoke", "mixed-crawl-smoke", "root-files-smoke"]
    for n in PROFILES:
        modes = [s["mode"] for s in _values(n)["input"]["sources"]]
        assert modes == ["folder", "free_style", "folder"] + (["folder"] if n != SMOKE else [])


def test_a_fit_overlay_that_adopts_nothing_changes_no_value(scratch: Path) -> None:
    """The generated chain: overlay (the dev-fitted header, extends the cal profile) <- held profile. With no fit adopted it
    must resolve to the held-out base, so the safe extremes stay in force until a key is fitted and confirmed."""
    text = (REPO / "configs" / "curation.dev.siglip.fitted.yaml").read_text(encoding="utf-8")
    cal_rel = os.path.relpath(REPO / "configs" / CAL, scratch).replace("\\", "/")
    overlay = text.replace("extends: curation.dev.siglip.example.yaml", f"extends: {cal_rel}", 1)
    assert overlay != text
    (scratch / "overlay.yaml").write_text(overlay, encoding="utf-8")
    held = {
        "schema_version": 1,
        "extends": "overlay.yaml",
        "status": "ready",
        "purpose": "smoke",
        "input": {"sources": _values(BASE)["input"]["sources"]},
        "storage": {"data_root": "data/e2elarge-run", "scratch": {"path": ".tmp/e2elarge-scratch"}},
        "vlm": {
            "budget_calls": {"main": 0, "cloud_claude": 36000, "cloud_gemini": 0},
            "stage": {"chunk_set": "e2e-held"},
        },
    }
    expected = _values(BASE)
    for key, value in CLOCKS.items():
        _set(held, key, value)
        _set(expected, key, value)
    (scratch / "held.yaml").write_text(yaml.safe_dump(held, sort_keys=False), encoding="utf-8")
    for mode in ("score", "route", "apply"):
        got = load_profile(scratch / "held.yaml", project_root=REPO, mode=mode)
        assert dict(thaw(got.values)) == expected, mode
    # T-VLMCAL (decision 513): with no VLM file adopted the chain is still a collection profile, so `decide` refuses it
    with pytest.raises(ProfileError, match=r"vlm\.stage\.calibration_sha256"):
        load_profile(scratch / "held.yaml", project_root=REPO, mode="decide")


# (key, a non-default value the profile accepts, a value it refuses): the Configuration audit rows of T-E2ELARGE-cfg
OVERRIDES: tuple[tuple[str, Any, Any], ...] = (
    ("vlm.budget_calls.cloud_claude", 123, -1),
    ("vlm.budget_calls.main", 7, "many"),
    ("vlm.budget_ledger", "vlm-budget-other", "a/b"),
    ("vlm.stage.chunk_set", "e2e-other", "12345"),
    ("vlm.backends.cloud_claude.max_concurrency", 2, 0),
    ("vlm.backends.cloud_claude.timeout_s", 30, 0),
    ("vlm.backends.cloud_claude.retries.max", 0, -1),
    ("vlm.backends.cloud_claude.structured_max_tokens", 64, 0),
    ("vlm.max_calls_per_cluster", 2, 0),
    ("vlm.keyword_verification.p_min", 0.9, 1.5),
    ("integrity.min_side_px", 8, 0),
    ("runtime.shard_size", 500, 0),
    ("review.monitor_sample_max", 50, -1),
    ("router.present_p_min", 0.9, 1.5),
    ("router.keyword_present_p_min", 0.9, 1.5),
    ("router.candidate_strong_p_min", 0.9, 1.5),
    ("decision.vlm_present_p_min", 0.9, 1.5),
    ("decision.vlm_absent_p_max", 0.1, -0.5),
    ("decision.vlm_candidate_present_p_min", 0.9, 1.5),
    ("decision.vlm_candidate_absent_p_max", 0.1, -0.5),
)


@pytest.mark.parametrize(("key", "good", "bad"), OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_a_non_default_value_is_accepted_and_reaches_the_profile(
    scratch: Path, key: str, good: Any, bad: Any
) -> None:
    assert _child(scratch, BASE, {key: good}) == []
    assert _value_of(scratch, BASE, {key: good}, key) == good


@pytest.mark.parametrize(("key", "good", "bad"), OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_a_refused_value_names_its_key(scratch: Path, key: str, good: Any, bad: Any) -> None:
    problems = _child(scratch, BASE, {key: bad})
    assert problems, f"{key}={bad!r} was accepted"
    assert any(p.path.startswith(key.rsplit(".", 1)[0]) for p in problems), [
        (p.path, p.message) for p in problems
    ]


def test_the_image_resample_override_reaches_the_client_and_a_bad_filter_is_refused(scratch: Path) -> None:
    """The profile schema takes any string; the S7 client settings (`VlmSettings.from_config`) name the filter or refuse."""
    from curation.vlm.errors import VlmConfigError
    from curation.vlm.settings import VlmSettings

    def settings(name: str) -> VlmSettings:
        tree: dict[str, Any] = {}
        for dotted, value in CLOCKS.items():
            _set(tree, dotted, value)
        _set(tree, "vlm.image_resample", name)
        rel = os.path.relpath(REPO / "configs" / BASE, scratch).replace("\\", "/")
        doc = {"schema_version": 1, "extends": rel, "status": "ready", "purpose": "smoke", **tree}
        (scratch / "child.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
        cfg = load_profile(scratch / "child.yaml", project_root=REPO, mode="route")
        return VlmSettings.from_config(cfg, REPO, ["scorer"])

    default = settings("LANCZOS")
    assert settings("BICUBIC").image_resample != default.image_resample
    assert default.image_max_side == 1024
    with pytest.raises(VlmConfigError):
        settings("NOT_A_FILTER")


def test_a_relative_data_root_outside_the_project_is_refused(scratch: Path) -> None:
    assert _child(scratch, BASE, {"storage.data_root": "../outside-the-project"})


def test_an_absolute_data_root_elsewhere_is_accepted_by_design(scratch: Path) -> None:
    """Decision 56: a data root may be any absolute location; only a relative one is held inside the project. Host-native
    absolute path, so the result is the same on Windows and Linux."""
    assert _child(scratch, BASE, {"storage.data_root": str(REPO.parent / "e2e-outside-data")}) == []


def test_a_rooted_data_root_follows_the_path_flavour_of_the_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Why `/` was refused on Windows only (CI run 44593822473): `/` is absolute on POSIX, so decision 56 accepts it
    there, and a drive-less rooted path of another operating system on Windows. The flavour is simulated, so this
    runs the same on every host."""
    from pathlib import PurePosixPath, PureWindowsPath

    from curation.profile import paths

    monkeypatch.setattr(paths, "Path", PurePosixPath)
    assert paths.check_data_path(REPO, "/") is None
    assert paths.check_data_path(REPO, "/srv/data") is None
    assert paths.check_data_path(REPO, "C:\\data") is not None  # a drive path is foreign on POSIX
    monkeypatch.setattr(paths, "Path", PureWindowsPath)
    assert "another operating system" in (paths.check_data_path(REPO, "/") or "")
    assert paths.check_data_path(REPO, "C:\\data") is None


def test_a_data_root_inside_an_input_root_is_refused(scratch: Path) -> None:
    problems = _child(scratch, BASE, {"storage.data_root": "data/e2elarge/crawl/heldout/web-folders/work"})
    assert problems
