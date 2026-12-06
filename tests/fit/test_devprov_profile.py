"""T-DEVPROV (decision 355): dev-tested fitted values in a production profile, with recorded provenance. The accept case is the
real `configs/curation.server.fitted.yaml`; each refusal changes one thing of a copy of it. Pre-mortem rows P1-P7 and P12."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation import fspath
from curation.fit.overlay import MARKER
from curation.profile import ProfileError, load_profile, thaw
from curation.profile import rules as profile_rules

SERVER = "curation.server.fitted.yaml"
DEV = "curation.dev.fitted.yaml"
REC = "evidence/fit"
OUTSIDE = "resolves (links included) to a location outside the project root"


def refusal(project: Path, path: str) -> str:
    with pytest.raises(ProfileError) as info:
        load_profile(path, project_root=project)
    return str(info.value)


def problems(project: Path, path: str) -> list[str]:
    """Every refusal as `message [code]`, so a test can name the check (the code) that produced a text, not only the text."""
    with pytest.raises(ProfileError) as info:
        load_profile(path, project_root=project)
    return [p.format() for p in info.value.problems]


def is_rule_containment(line: str) -> bool:
    """The `_source_values` containment problem itself: code `cross`, and not the `does not load` wrapper, whose text quotes the
    loader's own (also containment) refusal of the outside file and so passes even with the rule's check removed."""
    return OUTSIDE in line and line.endswith("[cross]") and "does not load" not in line


def variant(configs: Path, name: str, *edits: tuple[str, str], source: str = SERVER) -> str:
    text = (configs / source).read_text(encoding="utf-8")
    for old, new in edits:
        assert text.count(old) >= 1, f"fixture drift: {old!r} is not in {source}"
        text = text.replace(old, new)
    (configs / name).write_text(text, encoding="utf-8")
    return f"configs/{name}"


def real(project: Path) -> dict[str, Any]:
    values: dict[str, Any] = thaw(load_profile(f"configs/{SERVER}", project_root=project).values)
    return values


# TEST DOUBLE: a fixed mirror of the dev-fitted overlay as it stood when T-DEVPROV was built, so the refusal tests do not read
# the live generated region (tests/fit/test_fit_region_ownership.py: a running fit rewrites it). The evidence it cites is
# committed and immutable. `test_the_real_server_fitted_profile_*` below reads the real files and is the test that fails,
# by design, when the overlay is refit and `curation.server.fitted.yaml` is not updated.
MIRROR = f"""schema_version: 1
extends: curation.dev.siglip.example.yaml
status: ready
purpose: smoke

{MARKER}
dedup:
  max_cluster_size: 11
  medoid_cosine_min: 0.783653199672699
  near_dup:
    phash_hamming_max: 6
    sscd_cosine_min: 0.9932936429977417
filters:
  aspect:
    flag_above: 3.0
  file_bytes:
    flag_below: 5120
  min_side:
    flag_below: 256
  nsfw:
    level_map:
      high: review
      low: review
      medium: review
      neutral: none
fitted:
  evidence:
  - evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md
  - evidence/fit/routerv1-fit-4/fit_evidence.md
  - evidence/fit/t022b-A-fit-1/fit_evidence.md
  - evidence/fit/t022b-clrun-fit-1/fit_evidence.md
  keys:
  - dedup.max_cluster_size
  - dedup.medoid_cosine_min
  - dedup.near_dup.phash_hamming_max
  - dedup.near_dup.sscd_cosine_min
  - filters.aspect.flag_above
  - filters.file_bytes.flag_below
  - filters.min_side.flag_below
  - filters.nsfw.level_map
  - router.calibrator.artifact
  - router.calibrator.kind
  - router.candidate_p_min
  origin: dev
  records:
  - evidence: evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md
    keys:
    - filters.aspect.flag_above
    - filters.file_bytes.flag_below
    - filters.min_side.flag_below
  - evidence: evidence/fit/routerv1-fit-4/fit_evidence.md
    keys:
    - router.calibrator.artifact
    - router.calibrator.kind
    - router.candidate_p_min
  - evidence: evidence/fit/t022b-A-fit-1/fit_evidence.md
    keys:
    - filters.nsfw.level_map
  - evidence: evidence/fit/t022b-clrun-fit-1/fit_evidence.md
    keys:
    - dedup.max_cluster_size
    - dedup.medoid_cosine_min
    - dedup.near_dup.phash_hamming_max
    - dedup.near_dup.sscd_cosine_min
router:
  calibrator:
    artifact: router_calibrator.json
    kind: logistic
  candidate_p_min: 0.008943302036629075
"""


@pytest.fixture
def devconfigs(configs: Path) -> Path:
    (configs / DEV).write_text(MIRROR, encoding="utf-8", newline="\n")
    return configs


def test_the_real_server_fitted_profile_loads_and_matches_the_real_dev_overlay() -> None:
    """Reads the repository's own files: the 11 dev-tested values equal the dev-fitted overlay's, nothing is labelled production."""
    repo = Path(__file__).resolve().parents[2]
    values: dict[str, Any] = thaw(load_profile(f"configs/{SERVER}", project_root=repo).values)
    deploy = thaw(load_profile("configs/curation.server.deploy.example.yaml", project_root=repo).values)
    dev = thaw(load_profile(f"configs/{DEV}", project_root=repo).values)
    block = values["fitted"]
    assert block["origin"] == "dev" and values["purpose"] == "production" and deploy["fitted"] == block
    assert block["production_use"] == {"source_overlay": f"configs/{DEV}"} and len(block["keys"]) == 11
    for key in block["keys"]:
        here, there = values, dev
        for part in key.split("."):
            here, there = here[part], there[part]
        assert here == there
    with pytest.raises(ProfileError) as info:
        load_profile(f"configs/{SERVER}", project_root=repo, mode="route")
    assert {p.code for p in info.value.problems} <= {"status", "sentinel"}  # template and sentinels only


def test_the_mirror_server_profile_loads_and_keeps_the_dev_origin(project: Path, devconfigs: Path) -> None:
    values = real(project)
    block = values["fitted"]
    assert (
        block["origin"] == "dev" and values["purpose"] == "production"
    )  # nothing is labelled production (P1)
    assert block["production_use"] == {"source_overlay": f"configs/{DEV}"}
    assert len(block["keys"]) == 11
    dev = thaw(load_profile(f"configs/{DEV}", project_root=project).values)
    for key in block["keys"]:  # every dev-tested value equals the dev-fitted overlay's
        here, there = values, dev
        for part in key.split("."):
            here, there = here[part], there[part]
        assert here == there
    # the deploy example (its child) loads at inspect level too; `route` still refuses it, by template and sentinels only
    assert real_deploy(project)["fitted"] == block
    with pytest.raises(ProfileError) as info:
        load_profile(f"configs/{SERVER}", project_root=project, mode="route")
    assert {p.code for p in info.value.problems} <= {"status", "sentinel"}


def test_decision_355_server_accepts_bound_dev_provenance(project: Path, devconfigs: Path) -> None:
    config = load_profile(f"configs/{SERVER}", project_root=project)
    block = thaw(config.values)["fitted"]
    assert block["production_use"]["source_overlay"] == f"configs/{DEV}"
    assert block["origin"] == "dev" and config.get("purpose") == "production"
    assert config.config_hash().startswith("sha256:")
    shutil.copy(devconfigs / DEV, devconfigs / "decision355-alt.yaml")
    alternate = variant(
        devconfigs, "decision355-server.yaml", (f"configs/{DEV}", "configs/decision355-alt.yaml")
    )
    assert load_profile(alternate, project_root=project).config_hash() != config.config_hash()


@pytest.mark.parametrize(
    "corruption", ["missing_provenance", "foreign_profile_hash", "extra_report_provenance"]
)
def test_decision_355_server_refuses_unbound_dev_evidence(
    project: Path, devconfigs: Path, corruption: str
) -> None:
    record_path = project / REC / "t022b-A-fit-1" / "fit_result.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if corruption == "missing_provenance":
        record["info"]["gold_fingerprints"] = []
    elif corruption == "foreign_profile_hash":
        record["config_hash"] = "sha256:" + "f" * 64
    else:
        report = record_path.with_name("fit_evidence.md")
        text = report.read_text(encoding="utf-8")
        text = text.replace("- Gold fingerprint(s): ", "- Gold fingerprint(s): `sha256:" + "e" * 64 + "`, ")
        report.write_text(text, encoding="utf-8")
    record_path.write_text(json.dumps(record), encoding="utf-8")
    text = refusal(project, f"configs/{SERVER}")
    assert "dev evidence report does not match the fit record" in text


def real_deploy(project: Path) -> dict[str, Any]:
    values: dict[str, Any] = thaw(
        load_profile("configs/curation.server.deploy.example.yaml", project_root=project).values
    )
    return values


def test_a_source_overlay_at_another_path_is_read_instead(project: Path, devconfigs: Path) -> None:
    shutil.copy(devconfigs / DEV, devconfigs / "alt.dev.fitted.yaml")  # same text, another configured path
    ok = variant(devconfigs, "alt.yaml", (f"configs/{DEV}", "configs/alt.dev.fitted.yaml"))
    assert thaw(load_profile(ok, project_root=project).values)["fitted"]["production_use"] == {
        "source_overlay": "configs/alt.dev.fitted.yaml"
    }


def test_a_missing_source_overlay_a_non_overlay_and_a_source_with_production_use_are_refused(
    project: Path, devconfigs: Path
) -> None:
    missing = variant(devconfigs, "m.yaml", (f"configs/{DEV}", "configs/nope.yaml"))
    assert "does not exist" in refusal(project, missing)
    plain = variant(devconfigs, "p.yaml", (f"configs/{DEV}", "configs/curation.server.proposal.yaml"))
    assert "is not a dev-fitted overlay" in refusal(project, plain)
    loop = variant(devconfigs, "l.yaml", (f"configs/{DEV}", f"configs/{SERVER}"))  # no recursion, one refusal
    assert "never declares `production_use` itself" in refusal(project, loop)
    outside = variant(devconfigs, "o.yaml", (f"configs/{DEV}", "../elsewhere.yaml"))
    # the schema's path check refuses it (a rule's problem would not name the segment)
    assert "must not contain a '..' segment" in refusal(project, outside)


def test_origin_production_and_a_smoke_purpose_are_refused_with_production_use(
    project: Path, devconfigs: Path
) -> None:  # N1, P1
    relabel = variant(devconfigs, "r.yaml", ("  origin: dev\n", "  origin: production\n"))
    assert "origin 'production' is refused" in refusal(project, relabel)
    smoke = variant(devconfigs, "s.yaml", ("purpose: production\n", "purpose: smoke\n"))
    assert "need purpose 'production'" in refusal(project, smoke)


def test_a_child_of_the_dev_fitted_overlay_cannot_declare_production_use(
    project: Path, devconfigs: Path
) -> None:  # N2, P3
    block = (devconfigs / SERVER).read_text(encoding="utf-8").split("\nfitted:", 1)[1]
    (devconfigs / "child.yaml").write_text(
        f"schema_version: 1\nextends: {DEV}\nstatus: template\npurpose: production\nfitted:{block}",
        encoding="utf-8",
    )
    text = refusal(project, "configs/child.yaml")
    assert "has purpose 'smoke'" in text and "exactly one file of the chain sets `fitted`" in text


def test_the_fitted_block_is_set_in_one_file_that_declares_production_use(
    project: Path, devconfigs: Path
) -> None:  # N3, P4
    child = devconfigs / "again.yaml"
    child.write_text(f"schema_version: 1\nextends: {SERVER}\nfitted: {{origin: dev}}\n", encoding="utf-8")
    assert "exactly one file of the chain sets `fitted`, found 2" in refusal(project, "configs/again.yaml")
    base = variant(
        devconfigs,
        "base.yaml",
        ("  production_use: {source_overlay: configs/curation.dev.fitted.yaml}", "  #"),
    )
    (devconfigs / "decl.yaml").write_text(
        f"schema_version: 1\nextends: base.yaml\nfitted: {{production_use: {{source_overlay: configs/{DEV}}}}}\n",
        encoding="utf-8",
    )
    assert base and "found 2" in refusal(project, "configs/decl.yaml")


def test_records_are_required(project: Path, devconfigs: Path) -> None:
    text = (devconfigs / SERVER).read_text(encoding="utf-8")
    cut = text.index("  records:")
    (devconfigs / "norec.yaml").write_text(text[:cut], encoding="utf-8")
    assert "needs `fitted.records`" in refusal(project, "configs/norec.yaml")


def test_a_model_of_another_revision_than_the_source_registry_is_refused(
    project: Path, devconfigs: Path
) -> None:  # N4, P5: the SSCD model is bound this way, the dedup records name none
    other = "f" * 40
    ok = variant(
        devconfigs,
        "model.yaml",
        ("schema_version: 1\n", f"schema_version: 1\nmodels: {{sscd-disc-mixup: {{revision: {other}}}}}\n"),
    )
    assert "models.sscd-disc-mixup.revision" in refusal(project, ok)
    # F3: the repository alone differs (same revision): identity is the pair, so this is refused too
    repo_only = variant(
        devconfigs,
        "repo.yaml",
        (
            "schema_version: 1\n",
            "schema_version: 1\nmodels: {sscd-disc-mixup: {repository: example/other-repository}}\n",
        ),
    )
    text = refusal(project, repo_only)
    assert "models.sscd-disc-mixup.repository" in text and "models.sscd-disc-mixup.revision" not in text


# ---- F1: the source overlay is the file the fit mode wrote, not any profile that carries a record-checked block ----------------
# TEST DOUBLE: a hand-made smoke overlay bound to the superseded record `t022b-A-fit-1` (the near_dup cut it adopted, which a
# later fit released), the reviewer's reproduction of F1.
STALE_BLOCK = """fitted:
  origin: dev
  evidence: [evidence/fit/t022b-A-fit-1/fit_evidence.md]
  keys: [dedup.near_dup.phash_hamming_max, dedup.near_dup.sscd_cosine_min]
  records:
    - evidence: evidence/fit/t022b-A-fit-1/fit_evidence.md
      keys: [dedup.near_dup.phash_hamming_max, dedup.near_dup.sscd_cosine_min]
"""
STALE_VALUES = "dedup:\n  near_dup: {phash_hamming_max: 4, sscd_cosine_min: 0.9980688095092773}\n"
STALE_HEAD = "schema_version: 1\nextends: curation.dev.example.yaml\nstatus: ready\npurpose: smoke\n"


def stale_server(configs: Path, overlay: str) -> str:
    """A production profile binding the stale near_dup cut through `configs/<overlay>`; returns its path."""
    block = STALE_BLOCK.replace(
        "fitted:\n  origin: dev\n",
        f"fitted:\n  origin: dev\n  production_use: {{source_overlay: configs/{overlay}}}\n",
    )
    (configs / "stale.server.yaml").write_text(
        f"schema_version: 1\nextends: curation.server.proposal.yaml\nstatus: template\npurpose: production\n{STALE_VALUES}{block}",
        encoding="utf-8",
    )
    return "configs/stale.server.yaml"


def test_a_hand_made_overlay_bound_to_a_superseded_record_is_refused(project: Path, configs: Path) -> None:
    (configs / "stale.dev.yaml").write_text(STALE_HEAD + STALE_VALUES + STALE_BLOCK, encoding="utf-8")
    text = refusal(project, stale_server(configs, "stale.dev.yaml"))
    assert "fitted.production_use.source_overlay" in text and "has no fit overlay marker" in text
    # control: the same bytes below the marker load (a forged generated region stays in the hand-copy class, N151), so
    # the marker is what the refusal above rests on
    (configs / "forged.dev.yaml").write_text(
        STALE_HEAD + f"\n{MARKER}\n" + STALE_VALUES + STALE_BLOCK, encoding="utf-8"
    )
    assert load_profile(stale_server(configs, "forged.dev.yaml"), project_root=project)


def test_a_fitted_block_above_the_marker_or_from_a_parent_file_is_not_fit_written(
    project: Path, configs: Path
) -> None:
    (configs / "above.dev.yaml").write_text(
        STALE_HEAD + STALE_VALUES + STALE_BLOCK + f"\n{MARKER}\n", encoding="utf-8"
    )
    assert "above the fit overlay marker" in refusal(project, stale_server(configs, "above.dev.yaml"))
    (configs / "parent.dev.yaml").write_text(STALE_HEAD + STALE_VALUES + STALE_BLOCK, encoding="utf-8")
    (configs / "child.dev.yaml").write_text(
        f"schema_version: 1\nextends: parent.dev.yaml\n\n{MARKER}\n", encoding="utf-8"
    )
    assert "generated region below the fit overlay marker" in refusal(
        project, stale_server(configs, "child.dev.yaml")
    )


def test_the_marker_is_one_definition_shared_by_the_fit_writer_and_the_loader() -> None:
    assert MARKER is profile_rules.FIT_OVERLAY_MARKER


# ---- F3: the containment of the source overlay (resolved links included) ------------------------------------------------------
def test_a_source_overlay_linked_outside_the_project_root_is_refused(project: Path, devconfigs: Path) -> None:
    outside = project.parent / "outside.dev.yaml"
    outside.write_text(MIRROR, encoding="utf-8", newline="\n")
    try:
        (devconfigs / "linked.dev.yaml").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable here; the patched-resolver test covers the same branch")
    linked = variant(devconfigs, "link.yaml", (f"configs/{DEV}", "configs/linked.dev.yaml"))
    assert any(is_rule_containment(line) for line in problems(project, linked))


def test_a_source_overlay_that_resolves_outside_the_root_is_refused_without_links(
    project: Path, devconfigs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = project.parent / "outside2.dev.yaml"
    outside.write_text(MIRROR, encoding="utf-8", newline="\n")
    real_resolve = fspath.resolve

    def resolve(path: Path) -> Path:  # TEST DOUBLE: the overlay's path resolves to a file outside the root
        done = real_resolve(path)
        return outside if done.name == DEV else done

    monkeypatch.setattr(fspath, "resolve", resolve)  # the one module object `rules.py` calls
    # the rule's own problem (code `cross`): the schema path check carries the same text under another code, so text alone
    # would still pass with the rule's containment check in `_source_values` removed
    assert any(is_rule_containment(line) for line in problems(project, f"configs/{SERVER}"))


def test_a_refit_overlay_makes_the_server_profile_fail_until_updated(
    project: Path, devconfigs: Path
) -> None:  # N5, P6
    shutil.copytree(project / REC / "t022b-clrun-fit-1", project / REC / "t022b-clrun-fit-2")
    shutil.copy(devconfigs / DEV, devconfigs / "refit.dev.fitted.yaml")
    refit = (
        (devconfigs / "refit.dev.fitted.yaml")
        .read_text(encoding="utf-8")
        .replace("t022b-clrun-fit-1", "t022b-clrun-fit-2")
    )
    (devconfigs / "refit.dev.fitted.yaml").write_text(refit, encoding="utf-8")
    pointing = variant(devconfigs, "stale.yaml", (f"configs/{DEV}", "configs/refit.dev.fitted.yaml"))
    text = refusal(project, pointing)
    assert "the overlay was refitted, update this profile" in text and "t022b-clrun-fit-2" in text


def test_a_result_that_is_not_fitted_or_start_retained_is_never_used(
    project: Path, devconfigs: Path
) -> None:  # N6, P7, P12
    src = project / REC / "routerv1-fit-4"
    twin = project / REC / "routerv1-fit-x"
    shutil.copytree(src, twin)
    record = json.loads((twin / "fit_result.json").read_text(encoding="utf-8"))
    for result in record["results"]:
        if "router.candidate_p_min" in result["values"]:
            result["status"] = "unconfirmed"
    (twin / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    for name in (
        DEV,
        SERVER,
    ):  # the overlay and the server profile both cite the doctored record, so only the status can refuse
        text = (devconfigs / name).read_text(encoding="utf-8").replace("routerv1-fit-4", "routerv1-fit-x")
        (devconfigs / ("x." + name)).write_text(text, encoding="utf-8")
    dev_ok = load_profile(
        f"configs/x.{DEV}", project_root=project
    )  # the dev overlay has no status rule: it still loads
    assert dev_ok.values["fitted"]["origin"] == "dev"
    pointing = (
        (devconfigs / f"x.{SERVER}").read_text(encoding="utf-8").replace(f"configs/{DEV}", f"configs/x.{DEV}")
    )
    (devconfigs / f"x.{SERVER}").write_text(pointing, encoding="utf-8")
    text = refusal(project, f"configs/x.{SERVER}")
    assert "'router.candidate_p_min' has status ['unconfirmed']" in text and "decision 356" in text


# ---- property: any subset of the bindings is accepted, one perturbed binding is refused --------------------------------------
def _nested(values: dict[str, Any], key: str, value: Any) -> None:
    node = values
    parts = key.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _profile(
    project: Path, name: str, records: list[dict[str, Any]], got: dict[str, Any], evidence: dict[int, str]
) -> str:
    body: dict[str, Any] = {
        "schema_version": 1,
        "extends": "curation.server.proposal.yaml",
        "status": "template",
        "purpose": "production",
        "embedding": {"main_model": {"chosen": "siglip2-so400m"}},
        "concepts": {"text_model": "siglip2-so400m-text"},
    }
    keys: list[str] = []
    for i, entry in enumerate(records):
        for key in entry["keys"]:
            value = got[key]
            if (i, key) == PERTURBED.get("at"):
                value = value + 1 if isinstance(value, int) else value * 1.5
            _nested(body, key, value)
        keys += entry["keys"]
    body["fitted"] = {
        "origin": "dev",
        "production_use": {"source_overlay": f"configs/{DEV}"},
        "evidence": [evidence.get(i, e["evidence"]) for i, e in enumerate(records)],
        "keys": keys,
        "records": [
            {"evidence": evidence.get(i, e["evidence"]), "keys": e["keys"]} for i, e in enumerate(records)
        ],
    }
    path = project / "configs" / name
    path.write_text(json.dumps(body), encoding="utf-8")  # JSON is YAML
    return f"configs/{name}"


PERTURBED: dict[str, Any] = {}


@given(data=st.data())
def test_any_subset_of_the_bindings_loads_and_one_perturbed_binding_is_refused(
    data: st.DataObject, project: Path, devconfigs: Path
) -> None:
    values = real(project)
    records = values["fitted"]["records"]
    got: dict[str, Any] = {}
    for entry in records:
        for key in entry["keys"]:
            node: Any = values
            for part in key.split("."):
                node = node[part]
            got[key] = node
    chosen = data.draw(st.lists(st.sampled_from(range(len(records))), min_size=1, unique=True))
    subset = [records[i] for i in sorted(chosen)]
    PERTURBED.clear()
    assert load_profile(_profile(project, "sub.yaml", subset, got, {}), project_root=project)
    which = data.draw(st.sampled_from(range(len(subset))))
    mode = data.draw(st.sampled_from(["evidence", "value"]))
    others = [r["evidence"] for r in records if r["evidence"] != subset[which]["evidence"]]
    if mode == "evidence":
        PERTURBED.clear()
        text = refusal(project, _profile(project, "bad.yaml", subset, got, {which: others[0]}))
    else:
        numeric = [
            k
            for k in subset[which]["keys"]
            if isinstance(got[k], int | float) and not isinstance(got[k], bool)
        ]
        if not numeric:
            return
        PERTURBED["at"] = (which, numeric[0])
        text = refusal(project, _profile(project, "bad.yaml", subset, got, {}))
    PERTURBED.clear()
    assert "fitted." in text or "adopted" in text or "overlay" in text
