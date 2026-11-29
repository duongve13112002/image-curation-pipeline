"""Profile side of the fit mode: the `fit` block, the `possible_dup_band` object, the `fitted` provenance block, and the
refusal of dev-fitted values in a production profile. Each key has a non-default override test and a refusal test."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from curation.fit.overlay import MARKER
from curation.profile import ProfileError, load_profile, thaw

EVIDENCE = "evidence/fit/r1/fit_evidence.md"


def put(configs: Path, name: str, text: str) -> str:
    if re.search(r"(?m)^fitted\s*:", text):
        region = (configs / "curation.dev.fitted.yaml").read_text(encoding="utf-8").split(MARKER, 1)[1]
        assert not region.strip(), (
            "a test that declares a `fitted` block must use the `unfitted` fixture, not `configs`"
        )
    (configs / name).write_text(text, encoding="utf-8")
    return f"configs/{name}"


def local(
    configs: Path, body: str, *, parent: str = "curation.dev.fitted.yaml", name: str = "local.yaml"
) -> str:
    # A child that writes its own `fitted` block merges with the block it inherits (maps merge by key, lists are replaced):
    # on a live file after real fits it would inherit `records` that its own `evidence` and `keys` no longer match. A test
    # that declares a block therefore owns the whole region: it takes the `unfitted` fixture (T-FITREC-TESTS).
    return put(configs, name, f"schema_version: 1\nextends: {parent}\n{body}")


def load(project: Path, path: str) -> dict:  # type: ignore[type-arg]
    return thaw(load_profile(path, project_root=project).values)  # type: ignore[no-any-return]


def refusal(project: Path, path: str) -> str:
    with pytest.raises(ProfileError) as info:
        load_profile(path, project_root=project)
    return str(info.value)


def with_evidence(
    project: Path, values: dict[str, object] | None = None, origin: str = "dev", record: bool = True
) -> None:
    """The evidence report and the fit record the fit mode writes beside it (origin and adopted values)."""
    f = project / EVIDENCE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# evidence\n", encoding="utf-8")
    if record:
        body = {
            "origin": origin,
            "values": {"filters.min_side.flag_below": 200} if values is None else values,
        }
        (f.parent / "fit_result.json").write_text(json.dumps(body), encoding="utf-8")


# ---- the two example profiles and the dev-fitted file --------------------------------------------------------------------
def test_the_main_example_keeps_the_design_sentinels_and_the_dev_fitted_file_sets_numbers(
    project: Path, configs: Path
) -> None:
    main_cfg = load_profile("configs/curation.example.yaml", project_root=project)
    sentinels = {s.path for s in main_cfg.sentinels}
    assert {"fit.min_folders_per_class", "ground_truth.min_items_per_class"} <= sentinels
    assert (
        main_cfg.get("fit.dup_merge_precision_min") == 0.99
        and main_cfg.get("fit.confirm") == "point_estimate"
    )
    fitted = load(project, "configs/curation.dev.fitted.yaml")  # `configs`: header only, no generated region
    assert fitted["ground_truth"]["min_items_per_class"] == 30 and fitted["fit"]["min_folders_per_class"] == 8
    assert fitted["purpose"] == "smoke" and fitted["status"] == "ready"
    text = (configs / "curation.dev.fitted.yaml").read_text(encoding="utf-8")
    # decision 166: production precision targets in the main example, 0.99 for all seven in the dev smoke overlay
    production = {
        "blur": 0.95,
        "compression": 0.95,
        "watermark_slight": 0.95,
        "watermark_medium": 0.95,
        "watermark_obvious": 0.99,
        "nsfw_suggestive": 0.95,
        "nsfw_explicit": 0.99,
    }
    assert {k: main_cfg.get(f"fit.precision_min.{k}") for k in production} == production
    assert fitted["fit"]["precision_min"] == dict.fromkeys(production, 0.99)
    assert "fitted:" not in text.split(MARKER, 1)[0]  # the hand-written header never claims provenance
    dev = load(project, "configs/curation.dev.example.yaml")
    assert (
        dev["fit"]["report_root"] == "runs/fit" and dev["fit"]["evidence_root"] == "evidence/fit"
    )  # inherited


def test_the_committed_dev_fitted_file_loads_and_cites_evidence_that_exists(
    project: Path, live_configs: Path
) -> None:
    """The one test that reads the live generated region (T-FLAKE-FIT): the file as it stands in the working tree loads, and
    once a fit ran its evidence is committed (R-004). It fails, rightly, while a fit is rewriting this tree."""
    fitted = load(project, "configs/curation.dev.fitted.yaml")
    for rel in fitted.get("fitted", {}).get("evidence", []):
        assert (project / rel).is_file(), f"{rel} is cited by the overlay but is not in the repository"


# ---- fit.* keys: override and refusal ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("line", "path", "expected"),
    [
        ("dup_merge_precision_min: 0.95", ("fit", "dup_merge_precision_min"), 0.95),
        ("min_folders_per_class: 4", ("fit", "min_folders_per_class"), 4),
        ("confirm: ci_lower", ("fit", "confirm"), "ci_lower"),
        ("report_root: runs/other", ("fit", "report_root"), "runs/other"),
        ("evidence_root: ev/other", ("fit", "evidence_root"), "ev/other"),
    ],
)
def test_a_fit_key_override_reaches_the_config(
    project: Path, configs: Path, line: str, path: tuple[str, str], expected: object
) -> None:
    values = load(project, local(configs, f"fit:\n  {line}\n"))
    assert values[path[0]][path[1]] == expected


@pytest.mark.parametrize(
    ("line", "needle"),
    [
        ("dup_merge_precision_min: 0", "dup_merge_precision_min"),
        ("dup_merge_precision_min: 1.5", "dup_merge_precision_min"),
        ("min_folders_per_class: 0", "min_folders_per_class"),
        ("confirm: always", "confirm"),
        ("report_root: /abs/place", "report_root"),
        ("report_root: ../outside", "report_root"),
        ("evidence_root: /abs/ev", "evidence_root"),
        ("evidence_root: ../outside", "evidence_root"),
        ("unknown_key: 1", "unknown key"),
    ],
)
def test_a_bad_fit_key_is_refused(project: Path, configs: Path, line: str, needle: str) -> None:
    assert needle in refusal(project, local(configs, f"fit:\n  {line}\n"))


@pytest.mark.parametrize(
    "key", ["dup_merge_precision_min", "min_folders_per_class", "confirm", "report_root", "evidence_root"]
)
def test_a_missing_fit_key_is_refused(project: Path, configs: Path, key: str) -> None:
    text = (configs / "curation.example.yaml").read_text(encoding="utf-8")
    kept = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(f"{key}:"))
    put(configs, "no_key.yaml", kept + "\n")
    assert f"missing key '{key}'" in refusal(project, "configs/no_key.yaml")


def test_the_fit_mode_refuses_the_design_sentinels_it_reads(project: Path, configs: Path) -> None:
    path = local(
        configs,
        "status: ready\nfit:\n  min_folders_per_class: design_required\nground_truth:\n  min_items_per_class: design_required\n",
    )
    with pytest.raises(ProfileError) as info:
        load_profile(path, project_root=project, mode="fit")
    text = str(info.value)
    assert "fit.min_folders_per_class" in text and "ground_truth.min_items_per_class" in text


# ---- dedup.possible_dup_band: object, envelope, order ----------------------------------------------------------------------
def band(configs: Path, h: object, c: object, near: str = "") -> str:
    return local(
        configs, f"dedup:\n{near}  possible_dup_band: {{phash_hamming_max: {h}, sscd_cosine_min: {c}}}\n"
    )


def test_the_band_is_an_object_with_two_bounds(project: Path, configs: Path) -> None:
    values = load(project, band(configs, 12, 0.88))
    assert values["dedup"]["possible_dup_band"] == {"phash_hamming_max": 12, "sscd_cosine_min": 0.88}
    sentinel = load_profile("configs/curation.example.yaml", project_root=project)
    assert any(s.path == "dedup.possible_dup_band" and s.name == "fit_from_audit" for s in sentinel.sentinels)


@pytest.mark.parametrize(
    ("h", "c", "needle"),
    [
        (17, 0.9, "above the search envelope (16)"),
        (12, 0.8, "below the search envelope (0.86)"),
        (-1, 0.9, "phash_hamming_max"),
        (12, 1.5, "sscd_cosine_min"),
    ],
)
def test_a_band_outside_the_envelope_or_range_is_refused(
    project: Path, configs: Path, h: int, c: float, needle: str
) -> None:
    assert needle in refusal(project, band(configs, h, c))


def test_a_band_tighter_than_near_dup_is_refused(project: Path, unfitted: Path) -> None:
    # `unfitted`: the test sets its own near_dup; on the live file a real fit binds near_dup to its evidence, and overriding
    # a fitted value is refused by the evidence cross-check (a different rule from the one tested here)
    configs = unfitted
    near = "  near_dup: {phash_hamming_max: 8, sscd_cosine_min: 0.9}\n"
    assert load(project, band(configs, 8, 0.9, near))  # equal bounds: an empty band is allowed
    assert "tighter than dedup.near_dup (8)" in refusal(project, band(configs, 6, 0.9, near))
    assert "tighter than dedup.near_dup (0.9)" in refusal(project, band(configs, 8, 0.95, near))


@pytest.mark.parametrize(
    "raw",
    [
        "[0.8, 0.9]",
        "{phash_hamming_max: 12}",
        "{a: 1}",
        "{phash_hamming_max: fit_from_audit, sscd_cosine_min: 0.9}",
    ],
)
def test_the_old_list_shape_and_partial_bands_are_refused(project: Path, configs: Path, raw: str) -> None:
    path = local(configs, f"dedup:\n  possible_dup_band: {raw}\n")
    assert refusal(project, path)


# ---- fitted block: provenance and the production refusal ----------------------------------------------------------------------
def fitted_profile(
    configs: Path,
    *,
    origin: str = "dev",
    keys: str = "[filters.min_side.flag_below]",
    evidence: str = f"[{EVIDENCE}]",
    purpose: str = "",
) -> str:
    body = f"{purpose}filters:\n  min_side: {{flag_below: 200}}\nfitted: {{origin: {origin}, evidence: {evidence}, keys: {keys}}}\n"
    return local(configs, body, name="fitted.yaml")


def test_a_fitted_block_with_existing_evidence_and_real_keys_loads(project: Path, unfitted: Path) -> None:
    with_evidence(project)
    values = load(project, fitted_profile(unfitted))
    assert values["fitted"] == {
        "origin": "dev",
        "evidence": [EVIDENCE],
        "keys": ["filters.min_side.flag_below"],
    }
    assert values["filters"]["min_side"]["flag_below"] == 200


def test_a_production_profile_that_inherits_dev_fitted_values_is_refused(
    project: Path, unfitted: Path
) -> None:
    with_evidence(project)
    fitted_profile(unfitted)
    ok = local(unfitted, "status: ready\n", parent="fitted.yaml", name="inherits.yaml")
    assert (
        load(project, ok)["fitted"]["origin"] == "dev"
    )  # control: inheriting is fine while purpose stays smoke
    prod = local(unfitted, "purpose: production\n", parent="fitted.yaml", name="prod.yaml")
    text = refusal(project, prod)
    assert (
        "fitted.origin" in text
        and "need purpose 'smoke'" in text
        and "production run never reads values fitted on the dev machine" in text
    )
    direct = fitted_profile(unfitted, purpose="purpose: production\n")
    assert "fitted.origin" in refusal(project, direct)
    for mode in ("score", "fit", "decide"):
        with pytest.raises(ProfileError, match="fitted.origin"):
            load_profile(prod, project_root=project, mode=mode)  # every mode, not only inspect


def test_a_production_profile_that_copies_a_fitted_value_by_hand_is_refused(
    project: Path, configs: Path
) -> None:
    """T-RESID (closes the limit this test documented before): a value typed over a root's `fit_from_gt` sentinel needs
    `fitted.keys` or an operating point in a production profile."""
    with_evidence(project)
    copied = local(
        configs,
        "purpose: production\nfilters:\n  min_side: {flag_below: 200}\n",
        parent="curation.dev.example.yaml",
        name="copied.yaml",
    )
    text = refusal(project, copied)
    assert (
        "filters.min_side.flag_below" in text
        and "types 200 for a key the root profile leaves to the fit" in text
    )


def test_origin_production_requires_bound_production_evidence(project: Path, unfitted: Path) -> None:
    with_evidence(project, origin="production")
    assert "need purpose 'production'" in refusal(project, fitted_profile(unfitted, origin="production"))
    direct = fitted_profile(unfitted, origin="production", purpose="purpose: production\n")
    assert "production fitted values require per-record evidence bindings" in refusal(project, direct)


def test_relabelling_the_origin_of_inherited_dev_values_is_refused(project: Path, unfitted: Path) -> None:
    with_evidence(project)
    fitted_profile(unfitted)
    flip = local(
        unfitted,
        "purpose: production\nfitted: {origin: production}\n",
        parent="fitted.yaml",
        name="flip.yaml",
    )
    text = refusal(project, flip)
    assert (
        "production fitted values require per-record evidence bindings" in text
        and "fit record says 'dev'" in text
    )


def test_a_hand_edited_fitted_value_is_refused_against_the_fit_record(project: Path, unfitted: Path) -> None:
    with_evidence(project)
    fitted_profile(unfitted)
    edited = local(
        unfitted, "filters:\n  min_side: {flag_below: 999}\n", parent="fitted.yaml", name="edited.yaml"
    )
    text = refusal(project, edited)
    assert "'filters.min_side.flag_below' is 999 in this profile but the fit record adopted 200" in text


def test_a_fitted_value_dropped_from_the_key_list_is_refused(project: Path, unfitted: Path) -> None:
    with_evidence(project, values={"filters.min_side.flag_below": 200, "filters.aspect.flag_above": 2.0})
    body = (
        "filters:\n  min_side: {flag_below: 200}\n  aspect: {flag_above: 2.0}\n"
        f"fitted: {{origin: dev, evidence: [{EVIDENCE}], keys: [filters.min_side.flag_below]}}\n"
    )
    text = refusal(project, local(unfitted, body, name="dropped.yaml"))
    assert "'filters.aspect.flag_above' was fitted but is not listed in fitted.keys" in text
    listed = body.replace(
        "keys: [filters.min_side.flag_below]",
        "keys: [filters.min_side.flag_below, filters.aspect.flag_above]",
    )
    assert load(project, local(unfitted, listed, name="listed.yaml"))["fitted"][
        "keys"
    ]  # control: all listed loads


def test_a_listed_key_the_record_never_adopted_is_refused(project: Path, unfitted: Path) -> None:
    with_evidence(project)  # the record adopted only filters.min_side.flag_below
    text = refusal(
        project, fitted_profile(unfitted, keys="[filters.min_side.flag_below, filters.min_side.start]")
    )
    assert "'filters.min_side.start' is not a value the fit record adopted" in text


def test_a_missing_or_foreign_origin_record_is_refused(project: Path, unfitted: Path) -> None:
    with_evidence(project, record=False)
    assert "fit record 'fit_result.json' beside the evidence report does not exist" in refusal(
        project, fitted_profile(unfitted)
    )
    with_evidence(project, origin="production")
    assert "fitted.origin is 'dev' but the fit record says 'production'" in refusal(
        project, fitted_profile(unfitted)
    )
    (project / EVIDENCE).with_name("fit_result.json").write_text("{not json", encoding="utf-8")
    assert "cannot be read" in refusal(project, fitted_profile(unfitted))


@pytest.mark.parametrize(
    ("kwargs", "needle"),
    [
        (
            {"keys": "[filters.watermark.slight_min]"},
            "is still the sentinel 'fit_from_gt'",
        ),  # decision 148 key
        ({"keys": "[filters.no_such.key]"}, "names no key of this profile"),
        ({"evidence": "[runs/fit/none/fit_evidence.md]"}, "does not exist"),
        ({"evidence": "[/abs/evidence.md]"}, "relative"),
        ({"origin": "lab"}, "origin"),
        ({"keys": "[]"}, "keys"),
        ({"evidence": "[]"}, "evidence"),
    ],
)
def test_a_bad_fitted_block_is_refused(
    project: Path, unfitted: Path, kwargs: dict[str, str], needle: str
) -> None:
    with_evidence(project)
    assert needle in refusal(project, fitted_profile(unfitted, **kwargs))


def test_a_fitted_block_needs_every_field(project: Path, unfitted: Path) -> None:
    # `unfitted`: the parent carries no block, so the child's `fitted` is the whole block; on the live file (after a real fit)
    # the child would inherit `evidence` and the record cross-check would answer instead of the schema
    path = local(unfitted, "fitted: {origin: dev, keys: [filters.min_side.start]}\n", name="partial.yaml")
    assert "missing key 'evidence'" in refusal(project, path)
