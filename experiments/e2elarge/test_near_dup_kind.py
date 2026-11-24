"""T-NDREFIT: `install-key --as-near-duplicates` installs existing source keys with kind `near_duplicates`.

TEST-ONLY: a tiny synthetic project and build; the fit's own `dup_data` reads the installed key, with a TEST DOUBLE for the
S0/S1 `files` rows (a decode pass is not run here; they are derived from the key's own file rows).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from curation.fit.inputs import KIND_NEAR_DUP, ScenarioRows, dup_data
from curation.ground_truth import LoadedScenario, load_scenario
from experiments.e2elarge.__main__ import _parser, main
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.install import (
    InstallError,
    as_near_duplicates,
    digest,
    install_key_tables,
    open_store,
    read_index,
)
from experiments.e2elarge.spec import CorpusSpec
from experiments.e2elarge.spec import spec_from_mapping as corpus_spec
from experiments.e2elarge.split import HELD_OUT
from experiments.e2elarge.test_integration import settings_for
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values


@pytest.fixture(scope="module")
def project() -> tuple[Path, CorpusSpec]:
    root = short_project_root()
    make_project(root)
    base = corpus_spec(tiny_values(root, gold=False), root)
    build_corpus(base, log=lambda s: None)
    return root, base


def _build_key(project: tuple[Path, CorpusSpec]) -> dict[str, LoadedScenario]:
    root, base = project
    src_root, ids = read_index(base.output_root, HELD_OUT, root)
    src = open_store(settings_for(base, "src"), root, "src", data_root=src_root)
    try:
        return {sid: sc for sid in ids if (sc := load_scenario(src, sid)) is not None}
    finally:
        src.close("src")


def _installed(project: tuple[Path, CorpusSpec], name: str) -> dict[str, LoadedScenario]:
    root, base = project
    store = open_store(settings_for(base, name), root, "check")
    try:
        return {sid: sc for sid in _build_key(project) if (sc := load_scenario(store, sid)) is not None}
    finally:
        store.close("check")


def _with_groups(built: dict[str, LoadedScenario]) -> list[str]:
    return sorted(s for s, v in built.items() if any(r["near_dup_group"] is not None for r in v.labels))


def test_a_grouped_scenario_installs_as_near_duplicates_and_the_fit_reader_sees_its_true_pairs(
    project: tuple[Path, CorpusSpec],
) -> None:
    root, base = project
    built = _build_key(project)
    grouped = _with_groups(built)
    assert grouped, "the tiny build must hold near_dup_group rows"
    negatives = sorted(set(built) - set(grouped))
    chosen = [*grouped, *negatives]
    cal = settings_for(base, "ndkind")
    rows = install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=chosen)
    assert {r["kind"] for r in rows if r["scenario_id"] in chosen} == {KIND_NEAR_DUP}
    got = _installed(project, "ndkind")
    for sid in chosen:  # only the kind changed: labels, files and fingerprint are the build's
        assert got[sid].labels == built[sid].labels and got[sid].files == built[sid].files
        assert got[sid].scenario["gold_fingerprint"] == built[sid].scenario["gold_fingerprint"]
        assert got[sid].scenario["kind"] == got[sid].report["kind"] == KIND_NEAR_DUP
    # the fit's own reader turns the group labels into true pairs (TEST DOUBLE: files rows derived from the key)
    sc_rows = [
        ScenarioRows(
            sid,
            str(got[sid].scenario["kind"]),
            got[sid].labels,
            [
                {
                    "source_id": sid,
                    "relative_path": f["relative_path"],
                    "status": "ok",
                    "content_id": f["sha256"],
                }
                for f in got[sid].files
            ],
        )
        for sid in chosen
    ]
    data = dup_data(sc_rows, [])
    assert sum(data.positives.values()) > 0 and data.largest_group >= 2


def test_install_with_the_override_over_the_build_kind_needs_replace_and_restores(
    project: tuple[Path, CorpusSpec],
) -> None:
    root, base = project
    built = _build_key(project)
    chosen = _with_groups(built)
    cal = settings_for(base, "ndrestore")
    install_key_tables(base.output_root, HELD_OUT, cal, root)  # the build's own kinds
    with pytest.raises(InstallError, match=r"--replace"):  # a changed key is never replaced silently
        install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=chosen)
    dry = install_key_tables(
        base.output_root, HELD_OUT, cal, root, near_duplicates=chosen, dry_run=True, replace=True
    )
    assert {r["status"] for r in dry if r["scenario_id"] in chosen} == {"would_replace"}
    assert {r["kind"] for r in dry if r["scenario_id"] in chosen} == {KIND_NEAR_DUP}
    kinds = {sc.scenario["kind"] for sc in _installed(project, "ndrestore").values()}
    assert KIND_NEAR_DUP not in kinds  # the dry run wrote nothing
    replaced = install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=chosen, replace=True)
    assert {r["status"] for r in replaced if r["scenario_id"] in chosen} == {"replaced"}
    again = install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=chosen, replace=True)
    assert {r["status"] for r in again} == {"already_installed"}  # idempotent
    # restore the build's kinds
    back = install_key_tables(base.output_root, HELD_OUT, cal, root, replace=True)
    assert {r["status"] for r in back if r["scenario_id"] in chosen} == {"replaced"}
    got = _installed(project, "ndrestore")
    assert all(digest(got[s]) == digest(built[s]) for s in built)


def test_refusals_unknown_scenario_and_no_group_row(project: tuple[Path, CorpusSpec]) -> None:
    root, base = project
    built = _build_key(project)
    cal = settings_for(base, "ndrefuse")
    with pytest.raises(InstallError, match="lacks"):
        install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=["no-such-source"])
    negatives = sorted(set(built) - set(_with_groups(built)))
    assert negatives, "the tiny build must hold a scenario without a group"
    with pytest.raises(InstallError, match="no true pair"):
        install_key_tables(base.output_root, HELD_OUT, cal, root, near_duplicates=negatives)
    assert _installed(project, "ndrefuse") == {}  # a refusal wrote nothing


def test_only_a_near_dup_group_counts_as_a_true_pair_source() -> None:
    def scenario(near: str | None, dup: str | None) -> LoadedScenario:
        # TEST DOUBLE: a minimal scenario; only the fields `as_near_duplicates` reads
        labels = [{"near_dup_group": near, "dup_group": dup}]
        return LoadedScenario("s", {"scenario_id": "s", "kind": "wrong_folder"}, labels, [], {})

    identical_only = {"s": scenario(None, "dg-1")}  # an identical-content group is not a near group
    with pytest.raises(InstallError, match="no true pair"):
        as_near_duplicates(identical_only, ["s"])
    got = as_near_duplicates({"s": scenario("g1", None)}, ["s"])
    assert got["s"].scenario["kind"] == KIND_NEAR_DUP and got["s"].report == {"kind": KIND_NEAR_DUP}


def test_main_passes_the_flag_to_the_installer(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, object] = {}

    def fake_install(*args: object, **kwargs: object) -> list[dict[str, object]]:
        # TEST DOUBLE: records the call; the real installer is covered by the tests above
        seen.update(kwargs)
        return []

    monkeypatch.setattr("experiments.e2elarge.install.install_key_tables", fake_install)
    monkeypatch.setattr("experiments.e2elarge.install.profile_storage", lambda profile, root: object())
    argv = ["install-key", "--built", "b", "--side", "held_out", "--profile", "p", "--project-root", str(tmp_path)]  # fmt: skip
    assert main([*argv, "--replace", "--as-near-duplicates", "a", "--as-near-duplicates", "b"]) == 0
    assert seen["near_duplicates"] == ["a", "b"] and seen["replace"] is True
    assert main(argv) == 0 and seen["near_duplicates"] == []


def test_cli_flag_repeats() -> None:
    args = _parser().parse_args(
        ["install-key", "--built", "b", "--side", "held_out", "--profile", "p", "--project-root", ".",
         "--as-near-duplicates", "a-cal", "--as-near-duplicates", "b-cal"]
    )  # fmt: skip
    assert args.as_near_duplicates == ["a-cal", "b-cal"]
    plain = ["install-key", "--built", "b", "--side", "held_out", "--profile", "p", "--project-root", "."]
    assert _parser().parse_args(plain).as_near_duplicates == []  # default: no override
