"""Decision 352: a fitted head scores another dataset only through its tower binding (pre-mortem P1-P12).

Doubles: the tables, the head records and the embedding shard states below are tiny synthetic files written by the
test (labelled); the fit is the real `fit_profile_head` on CPU and the scoring is the real `score_profile`.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

pytest.importorskip("torch")  # the fit and the score stage need torch, absent from the CPU CI profile

from experiments.aesthetic import head_binding_fixture as fx
from experiments.aesthetic.embed_cli import embedding_stage_config
from experiments.aesthetic.evaluate_cli import evaluate_profile
from experiments.aesthetic.fit_cli import fit_profile_head
from experiments.aesthetic.head_binding import (
    CLAIMS_COLUMN,
    EVIDENCE_KEYS,
    binding_digest,
    canonical,
    claims_digest,
    first_difference,
    shard_mismatch,
    tower_binding,
)
from experiments.aesthetic.locking import file_digest
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.score_table import RUN_KEYS, read_score_table
from experiments.aesthetic.storage import cast_embedding_table

# Digest of the normalised snapshot of a same-dataset rescore (`fx.snapshot`), captured ONCE from the code of
# commit 55f8ed0, before decision 352 changed it (the capture script ran against an unmodified copy of that tree).
GOLDEN_SAME_DATASET = "5983c4deb35c9586adc9a16f777964d19540d223db0b0ad0129367916cafb0e0"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _head_record(path: Path) -> dict[str, Any]:
    """The single record of a head file, read through a handle this function closes. `pq.read_table(path)` opens the
    file itself and releases it on its own schedule, so a following `unlink` could fail on Windows (WinError 32,
    T-TESTHYG H1)."""
    with path.open("rb") as stream:
        record: dict[str, Any] = pq.read_table(stream).to_pylist()[0]
    return record


def write_shards(profile: dict[str, Any], *, size: int = 4, dataset_sha256: str | None = None) -> None:
    """Labelled double of the embed stage: current-format shard states cut from the profile's embedding table."""
    paths = profile["paths"]
    root: Path = paths["embedding_shards"]
    root.mkdir(parents=True, exist_ok=True)
    for old in root.iterdir():
        old.unlink()
    table = pq.read_table(paths["embedding_table"])
    config = embedding_stage_config(profile)
    entries = [e for e in profile["artifacts"] if e["id"] in profile["embedding"]["artifact_ids"]]
    for shard, start in enumerate(range(0, table.num_rows, size)):
        part = root / f"{shard:08d}.parquet"
        pq.write_table(table.slice(start, size), part)
        state = {
            "stage": "embed",
            "shard": shard,
            "config": config,
            "dataset_sha256": dataset_sha256 or _sha(paths["dataset_table"]),
            "artifacts": [{"id": e["id"], "revision": e["revision"], "sha256": e["sha256"]} for e in entries],
            "image_sha256": [],
            "storage_dtype": config["storage_dtype"],
            "output_sha256": _sha(part),
        }
        (root / f"{shard:08d}.json").write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


Scenario = tuple[dict[str, Any], Path, dict[str, Any], Path]


def scenario(tmp_path: Path, *, width: int = fx.WIDTH) -> Scenario:
    """A head fitted on dataset `a` (declared fit side) and dataset `b` whose embeddings its shards prove."""
    fit, fit_path = fx.build(tmp_path, name="a")
    fit_profile_head(fit, fit_path)
    scored, scored_path = fx.build(tmp_path, name="b", width=width)
    scored["paths"]["head_artifact"] = fit["paths"]["head_artifact"]
    write_shards(scored)
    return fit, fit_path, scored, scored_path


def run_score(scored: dict[str, Any], scored_path: Path, tmp_path: Path) -> Path:
    return score_profile(scored, scored_path, tmp_path)


def use_table(scored: dict[str, Any], table: Path) -> None:
    scored["paths"]["embedding_table"] = table
    scored["scoring"]["embedding_table_sha256"] = _sha(table)


# ---- P1-P4: the tower and its settings ------------------------------------------------------------------------


def _artifact_revision(p: dict[str, Any]) -> None:
    p["artifacts"][0]["revision"] = "c" * 40


def _artifact_sha(p: dict[str, Any]) -> None:
    p["artifacts"][1]["sha256"] = "d" * 64


def _artifact_set(p: dict[str, Any]) -> None:
    p["embedding"]["artifact_ids"] = ["tower-config"]


def _other_candidate_tower(p: dict[str, Any]) -> None:
    for entry in p["artifacts"]:
        entry["id"] = entry["id"].replace("tower", "otherkind")
    p["embedding"]["artifact_ids"] = [x["id"] for x in p["artifacts"]]


@pytest.mark.parametrize("change", [_artifact_revision, _artifact_sha, _artifact_set, _other_candidate_tower])
def test_cross_refuses_tower_artifact_change(tmp_path: Path, change: Any) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    change(scored)
    write_shards(scored)  # the shards agree with the changed profile, so only the binding can refuse
    with pytest.raises(ValueError, match="tower artifacts differ"):
        run_score(scored, scored_path, tmp_path)


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("runtime", "max_image_pixels", 2000),
        ("runtime", "precision", "float16"),
        ("embedding", "tower_kind", "clip"),
    ],
)
def test_cross_refuses_setting_change(tmp_path: Path, section: str, key: str, value: Any) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    scored[section][key] = value
    write_shards(scored)
    with pytest.raises(ValueError, match=f"embedding setting {key} differs"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_stored_type_mismatch(tmp_path: Path) -> None:
    """The ACTUAL Arrow type decides: the profile still says float16 while the scored table holds float32."""
    _, _, scored, scored_path = scenario(tmp_path)
    wide = tmp_path / "wide.parquet"
    cast_embedding_table(scored["paths"]["embedding_table"], wide, "float32", chunk_bytes=64)
    use_table(scored, wide)
    assert scored["embedding"]["storage_dtype"] == "float16"
    write_shards(scored)
    with pytest.raises(ValueError, match="embedding setting storage_dtype differs"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_width_mismatch(tmp_path: Path) -> None:
    _, _, scored, scored_path = scenario(tmp_path, width=6)
    with pytest.raises(ValueError, match="width"):
        run_score(scored, scored_path, tmp_path)


# ---- P5, P6, P9: the head record and the profile --------------------------------------------------------------


def _rewrite_head(path: Path, **changes: Any) -> None:
    record = _head_record(path)
    record.update(changes)
    path.unlink()
    pq.write_table(pa.Table.from_pylist([record]), path)


def test_cross_refuses_edited_binding(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    head = fit["paths"]["head_artifact"]
    record = _head_record(head)
    forged = json.loads(record["tower_binding"])
    forged["artifacts"][0]["revision"] = "e" * 40
    _rewrite_head(head, tower_binding=json.dumps(forged, sort_keys=True, separators=(",", ":")))
    with pytest.raises(ValueError, match="does not match its digest"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_binding_text_that_is_not_canonical(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    head = fit["paths"]["head_artifact"]
    text = json.dumps(json.loads(_head_record(head)["tower_binding"]), indent=2)
    _rewrite_head(head, tower_binding=text, binding_sha256=hashlib.sha256(text.encode()).hexdigest())
    with pytest.raises(ValueError, match="does not match its digest"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_unknown_binding_source(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    _rewrite_head(fit["paths"]["head_artifact"], fit_binding_source="trusted")
    with pytest.raises(ValueError, match="binding source"):
        run_score(scored, scored_path, tmp_path)


@pytest.mark.parametrize(
    ("key", "value"), [("seed", 6), ("epochs", 4), ("learning_rate", 0.5), ("batch_size", 3)]
)
def test_cross_refuses_head_settings_mismatch(tmp_path: Path, key: str, value: Any) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    scored["head"][key] = value
    with pytest.raises(ValueError, match="head settings differ"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_profile_vs_shard_mismatch(tmp_path: Path) -> None:
    """The profile says what made the table; the table's own shard states must say the same."""
    _, _, scored, scored_path = scenario(tmp_path)
    states = sorted(scored["paths"]["embedding_shards"].glob("*.json"))
    state = json.loads(states[0].read_text(encoding="utf-8"))
    state["config"]["precision"] = "float16"
    states[0].write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    with pytest.raises(ValueError, match="not proven by its shards: embedding shard settings"):
        run_score(scored, scored_path, tmp_path)


def test_old_head_record_cross_refused(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    legacy = tmp_path / "legacy-head.parquet"
    record = _head_record(fit["paths"]["head_artifact"])
    for column in ("tower_binding", "binding_sha256", "fit_dataset_sha256", "fit_binding_source"):
        del record[column]
    pq.write_table(pa.Table.from_pylist([record]), legacy)
    scored["paths"]["head_artifact"] = legacy
    with pytest.raises(ValueError, match="head predates tower binding"):
        run_score(scored, scored_path, tmp_path)


# ---- P11: the scored table must be proven by its shards -------------------------------------------------------


def test_cross_refuses_unproven_scored_table(tmp_path: Path) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    for leftover in scored["paths"]["embedding_shards"].iterdir():
        leftover.unlink()
    with pytest.raises(ValueError, match="not proven by its shards: no embedding shard state"):
        run_score(scored, scored_path, tmp_path)
    scored["paths"]["embedding_shards"].rmdir()
    with pytest.raises(ValueError, match="shard directory is missing"):
        run_score(scored, scored_path, tmp_path)


def test_cross_accepts_a_rewritten_copy_that_equals_the_shards(tmp_path: Path) -> None:
    """The proof is the content: a rewritten copy (other file bytes, same values and type) still equals the shards."""
    _, _, scored, scored_path = scenario(tmp_path)
    copied = tmp_path / "copy.parquet"
    cast_embedding_table(scored["paths"]["embedding_table"], copied, "float16", chunk_bytes=64)
    use_table(scored, copied)
    assert pq.read_table(run_score(scored, scored_path, tmp_path)).num_rows == 6


def _tamper_table(shard: Path) -> None:
    table = pq.read_table(shard)
    pq.write_table(table.slice(0, table.num_rows - 1), shard)


def _tamper_dataset(shard: Path) -> None:
    state = json.loads(shard.with_suffix(".json").read_text(encoding="utf-8"))
    state["dataset_sha256"] = "f" * 64
    shard.with_suffix(".json").write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def _legacy_state(shard: Path) -> None:
    state = json.loads(shard.with_suffix(".json").read_text(encoding="utf-8"))
    del state["config"]
    shard.with_suffix(".json").write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def _drop_first_shard(shard: Path) -> None:
    shard.with_suffix(".json").unlink()


@pytest.mark.parametrize(
    ("tamper", "reason"),
    [
        (_tamper_table, "does not match its recorded digest"),
        (_tamper_dataset, "dataset digest differs"),
        (_legacy_state, "predates recorded settings"),
        (_drop_first_shard, "not numbered from 0"),
    ],
)
def test_cross_refuses_tampered_shards(tmp_path: Path, tamper: Any, reason: str) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    tamper(scored["paths"]["embedding_shards"] / "00000000.parquet")
    with pytest.raises(ValueError, match=reason):
        run_score(scored, scored_path, tmp_path)


def _edit_state(part: Path, **changes: Any) -> None:
    path = part.with_suffix(".json")
    state = json.loads(path.read_text(encoding="utf-8"))
    state.update(changes)
    path.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def _other_stage(shard: Path) -> None:
    _edit_state(shard, stage="score")


def _other_shard_index(shard: Path) -> None:
    _edit_state(shard, shard=7)


def _other_stored_type(shard: Path) -> None:
    # Config and top-level stored type agree with each other but not with the tower binding's stored type.
    state = json.loads(shard.with_suffix(".json").read_text(encoding="utf-8"))
    other = "float16" if state["storage_dtype"] != "float16" else "float32"
    state["config"]["storage_dtype"] = other
    _edit_state(shard, config=state["config"], storage_dtype=other)


@pytest.mark.parametrize(
    ("tamper", "reason"),
    [
        (_other_stage, "not the embed stage's shard"),
        (_other_shard_index, "not the embed stage's shard"),
        (_other_stored_type, "stored type differs"),
    ],
)
def test_cross_refuses_shard_identity_and_stored_type(tmp_path: Path, tamper: Any, reason: str) -> None:
    """Each shard-proof check refuses on its own: the stage, the shard index and the stored type."""
    _, _, scored, scored_path = scenario(tmp_path)
    tamper(scored["paths"]["embedding_shards"] / "00000000.parquet")
    with pytest.raises(ValueError, match=reason):
        run_score(scored, scored_path, tmp_path)


def _drop_column(path: Path, column: str) -> None:
    record = _head_record(path)
    del record[column]
    path.unlink()
    pq.write_table(pa.Table.from_pylist([record]), path)


def test_the_head_helpers_leave_no_handle_across_the_rewrite(tmp_path: Path) -> None:
    """H1: the read-then-`unlink`-then-write cycle of the helpers never meets a handle of its own reading. A path-based
    `pq.read_table` failed about 4 of 600 such cycles on Windows (pyarrow 26.0.1); this one runs 300 and must not."""
    path = tmp_path / "head.parquet"
    pq.write_table(pa.Table.from_pylist([{"a": 0, "b": "x", "c": 1}]), path)
    for cycle in range(1, 301):
        _rewrite_head(path, a=cycle)
        _drop_column(path, "c")
        assert _head_record(path) == {"a": cycle, "b": "x"}
        pq.write_table(pa.Table.from_pylist([{"a": cycle, "b": "x", "c": 1}]), path)


def test_scoring_does_not_prove_fit_time_claims(tmp_path: Path) -> None:
    """Pins today's behaviour (F-1) for a head without the optional claims digest (an older head): `fit_binding_source` and
    `fit_dataset_sha256` are fit-time claims, carried as is."""
    fit, _, scored, scored_path = scenario(tmp_path)
    head = fit["paths"]["head_artifact"]
    _drop_column(head, CLAIMS_COLUMN)
    _rewrite_head(head, fit_binding_source="shards", fit_dataset_sha256="a" * 64)
    table = run_score(scored, scored_path, tmp_path)
    block = json.loads(pq.read_table(table).schema.metadata[b"aesthetic_run"])["head_binding"]
    assert block["fit_binding_source"] == "shards"
    assert block["fit_dataset_sha256"] == "a" * 64


def test_a_new_head_carries_the_claims_digest_and_scores(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    record = _head_record(fit["paths"]["head_artifact"])
    assert record[CLAIMS_COLUMN] == claims_digest(
        record["binding_sha256"], record["fit_dataset_sha256"], record["fit_binding_source"]
    )
    run_score(scored, scored_path, tmp_path)


@pytest.mark.parametrize(
    "changes",
    [{"fit_binding_source": "declared"}, {"fit_binding_source": "shards"}, {"fit_dataset_sha256": "b" * 64}],
    ids=["source-declared", "source-shards", "dataset"],
)
def test_an_edited_fit_time_claim_with_the_digest_present_is_refused(
    tmp_path: Path, changes: dict[str, str]
) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    head = fit["paths"]["head_artifact"]
    record = _head_record(head)
    if all(record[key] == value for key, value in changes.items()):
        pytest.skip("the claim already holds this value")
    _rewrite_head(head, **changes)
    with pytest.raises(ValueError, match="fit-time claims do not match their digest"):
        run_score(scored, scored_path, tmp_path)


def test_a_wrong_claims_digest_is_refused(tmp_path: Path) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    _rewrite_head(fit["paths"]["head_artifact"], **{CLAIMS_COLUMN: "0" * 64})
    with pytest.raises(ValueError, match="fit-time claims do not match their digest"):
        run_score(scored, scored_path, tmp_path)


def test_missing_embedding_shards_path_is_a_named_refusal(tmp_path: Path) -> None:
    fit, fit_path, scored, scored_path = scenario(tmp_path)
    del scored["paths"]["embedding_shards"]
    with pytest.raises(ValueError, match=r"paths\.embedding_shards is missing"):
        run_score(scored, scored_path, tmp_path)
    del fit["paths"]["embedding_shards"]
    with pytest.raises(ValueError, match=r"paths\.embedding_shards is missing"):
        fit_profile_head(fit, fit_path)


@pytest.mark.parametrize(
    "key", ["weights", "bias", "embedding_sha256", "profile_sha256", "seed", "batch_size"]
)
def test_cross_refuses_a_head_record_lacking_a_field(tmp_path: Path, key: str) -> None:
    fit, _, scored, scored_path = scenario(tmp_path)
    head = fit["paths"]["head_artifact"]
    record = _head_record(head)
    del record[key]
    head.unlink()
    pq.write_table(pa.Table.from_pylist([record]), head)
    with pytest.raises(ValueError, match=f"lacks {key}"):
        run_score(scored, scored_path, tmp_path)


def test_cross_refuses_a_table_that_the_shards_do_not_concatenate_to(tmp_path: Path) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    table = pq.read_table(scored["paths"]["embedding_table"])
    values = table.column("embedding").to_pylist()
    values[0][0] += 0.125
    other = table.set_column(
        table.schema.get_field_index("embedding"),
        table.schema.field("embedding"),
        pa.array(values, type=table.schema.field("embedding").type),
    )
    forged = tmp_path / "forged.parquet"
    pq.write_table(other, forged)
    use_table(scored, forged)
    with pytest.raises(ValueError, match="do not concatenate"):
        run_score(scored, scored_path, tmp_path)


# ---- P7, P8: evidence and resume ------------------------------------------------------------------------------


def test_cross_score_names_both_sides_in_evidence(tmp_path: Path) -> None:
    fit, fit_path, scored, scored_path = scenario(tmp_path)
    table = run_score(scored, scored_path, tmp_path)
    report = json.loads(evaluate_profile(scored, tmp_path, scored_path).read_text(encoding="utf-8"))
    binding = tower_binding(scored, pq.read_table(scored["paths"]["embedding_table"]))
    assert set(report["head_binding"]) == set(EVIDENCE_KEYS)
    assert report["head_binding"] == {
        "head_sha256": _sha(scored["paths"]["head_artifact"]),
        "fit_embedding_sha256": _sha(fit["paths"]["embedding_table"]),
        "fit_dataset_sha256": _sha(fit["paths"]["dataset_table"]),
        "fit_profile_sha256": _sha(fit_path),
        "scored_embedding_sha256": _sha(scored["paths"]["embedding_table"]),
        "scored_dataset_sha256": _sha(scored["paths"]["dataset_table"]),
        "binding_sha256": binding_digest(binding),
        "fit_binding_source": "declared",
    }
    assert (
        json.loads(pq.read_table(table).schema.metadata[b"aesthetic_run"])["head_binding"]
        == report["head_binding"]
    )
    assert report["score_table_sha256"] == _sha(table)


def test_cross_resume_refuses_a_changed_head(tmp_path: Path) -> None:
    fit, fit_path, scored, scored_path = scenario(tmp_path)
    run_score(scored, scored_path, tmp_path)
    state = json.loads((scored["paths"]["score_shards"] / "00000000.json").read_text(encoding="utf-8"))
    head = pq.read_table(fit["paths"]["head_artifact"]).to_pylist()[0]
    assert state["input"]["head_binding"] == head["binding_sha256"]
    assert state["input"]["head_fit_embedding"] == head["embedding_sha256"]
    # Another head of the same tower: a different seed (profile head settings follow it) and a new file.
    refit = copy.deepcopy(fit)
    refit["head"]["seed"] = 9
    refit["paths"]["head_artifact"] = tmp_path / "head-9.parquet"
    fit_profile_head(refit, fit_path)
    scored["head"]["seed"] = 9
    scored["paths"]["head_artifact"] = refit["paths"]["head_artifact"]
    with pytest.raises(ValueError, match="score shard state does not match"):
        run_score(scored, scored_path, tmp_path)


def test_same_dataset_with_a_new_head_keeps_todays_identity(tmp_path: Path) -> None:
    fit, fit_path = fx.build(tmp_path, name="a")
    fit_profile_head(fit, fit_path)
    fit["paths"]["score_table"] = tmp_path / "same.parquet"
    fit["paths"]["score_shards"] = tmp_path / "same-shards"
    table = score_profile(fit, fit_path, tmp_path)
    state = json.loads((fit["paths"]["score_shards"] / "00000000.json").read_text(encoding="utf-8"))
    assert set(state["input"]) == {"dataset", "embedding", "head"}
    assert "head_binding" not in json.loads(pq.read_table(table).schema.metadata[b"aesthetic_run"])


# ---- P10: same-dataset bytes ----------------------------------------------------------------------------------


def test_same_dataset_golden_bytes(tmp_path: Path) -> None:
    profile, profile_path = fx.build(tmp_path)
    fx.write_legacy_head(profile, profile_path)  # a head record of the old shape still scores its own table
    (tmp_path / "pipeline.yaml").write_text("pipeline: one\n", encoding="utf-8")
    score_profile(profile, profile_path, tmp_path)
    report = evaluate_profile(profile, tmp_path, profile_path)
    shot = fx.snapshot(profile, profile_path, report)
    assert set(shot["run"]) == RUN_KEYS
    assert fx.golden_digest(shot) == GOLDEN_SAME_DATASET


# ---- P12: run metadata ----------------------------------------------------------------------------------------


def test_read_score_table_accepts_old_and_new_run_keys(tmp_path: Path) -> None:
    _, _, scored, scored_path = scenario(tmp_path)
    table = run_score(scored, scored_path, tmp_path)
    loaded = read_score_table(scored, scored_path, table)
    assert set(loaded.run) == RUN_KEYS | {"head_binding"}
    old = dict(loaded.run)
    del old["head_binding"]

    def rewrite(run: dict[str, Any], name: str) -> Path:
        target = tmp_path / name
        pq.write_table(
            pq.read_table(table).replace_schema_metadata({b"aesthetic_run": json.dumps(run).encode()}), target
        )
        return target

    assert set(read_score_table(scored, scored_path, rewrite(old, "old.parquet")).run) == RUN_KEYS
    for name, run in (
        ("extra.parquet", {**loaded.run, "other": 1}),
        (
            "bad-block.parquet",
            {**loaded.run, "head_binding": {**loaded.run["head_binding"], "binding_sha256": "x"}},
        ),
        (
            "bad-source.parquet",
            {**loaded.run, "head_binding": {**loaded.run["head_binding"], "fit_binding_source": "?"}},
        ),
        ("short-block.parquet", {**loaded.run, "head_binding": {"head_sha256": "0" * 64}}),
    ):
        with pytest.raises(ValueError, match="provenance is invalid"):
            read_score_table(scored, scored_path, rewrite(run, name))


# ---- the fit side ---------------------------------------------------------------------------------------------


def test_fit_records_declared_binding_for_an_unproven_table(tmp_path: Path) -> None:
    fit, fit_path = fx.build(tmp_path, name="a")
    fit_profile_head(fit, fit_path)
    record = pq.read_table(fit["paths"]["head_artifact"]).to_pylist()[0]
    binding = tower_binding(fit, pq.read_table(fit["paths"]["embedding_table"]))
    assert record["tower_binding"] == canonical(binding).decode()
    assert record["binding_sha256"] == binding_digest(binding)
    assert record["fit_dataset_sha256"] == _sha(fit["paths"]["dataset_table"])
    assert record["fit_binding_source"] == "declared"
    assert record["embedding_sha256"] == _sha(fit["paths"]["embedding_table"])  # kept unchanged


def test_fit_records_shards_when_the_fit_table_is_proven(tmp_path: Path) -> None:
    fit, fit_path = fx.build(tmp_path, name="a")
    write_shards(fit)
    fit_profile_head(fit, fit_path)
    assert pq.read_table(fit["paths"]["head_artifact"]).to_pylist()[0]["fit_binding_source"] == "shards"


def test_fit_refuses_a_missing_dataset_table(tmp_path: Path) -> None:
    fit, fit_path = fx.build(tmp_path, name="a")
    fit["paths"]["dataset_table"].unlink()
    with pytest.raises(ValueError, match="dataset table is missing"):
        fit_profile_head(fit, fit_path)


def test_stored_type_is_read_from_the_table_not_the_profile(tmp_path: Path) -> None:
    fit, _ = fx.build(tmp_path, name="a")
    base = pq.read_table(fit["paths"]["embedding_table"])
    assert tower_binding(fit, base)["config"]["storage_dtype"] == "float16"
    wide = tmp_path / "w.parquet"
    cast_embedding_table(fit["paths"]["embedding_table"], wide, "float32", chunk_bytes=64)
    assert tower_binding(fit, pq.read_table(wide))["config"]["storage_dtype"] == "float32"
    assert fit["embedding"]["storage_dtype"] == "float16"


def test_real_embed_shards_prove_their_table(tmp_path: Path) -> None:
    """The shard states of the real embed stage (tiny random tower) satisfy `shard_mismatch`."""
    pytest.importorskip("transformers")
    from experiments.aesthetic.embed_cli import embed_profile
    from experiments.aesthetic.stage_harness import build_tower, make_world

    world = make_world(tmp_path / "w", build_tower(tmp_path / "tower"))
    table_path = embed_profile(world.p, world.profile_path)
    table = pq.read_table(table_path)
    binding = tower_binding(world.p, table)
    dataset = file_digest(world.p["paths"]["dataset_table"], 128)
    assert shard_mismatch(world.p["paths"]["embedding_shards"], table, binding, dataset, 128) is None
    assert shard_mismatch(world.p["paths"]["embedding_shards"], table, binding, "0" * 64, 128) is not None


# ---- the canonical form (Hypothesis, derandomized like the project's `ci` profile) ------------------------------

_text = st.text(alphabet="abcdef0123456789-", min_size=1, max_size=10)
_artifact = st.fixed_dictionaries({"id": _text, "revision": _text, "sha256": _text})
_config = st.fixed_dictionaries(
    {
        "tower_kind": st.sampled_from(["siglip", "clip"]),
        "precision": st.sampled_from(["float32", "float16"]),
        "max_image_pixels": st.integers(1, 10**7),
        "storage_dtype": st.sampled_from(["float16", "float32", "float64"]),
    }
)
_binding = st.fixed_dictionaries(
    {"artifacts": st.lists(_artifact, min_size=1, max_size=4), "config": _config}
)
_CI = settings(derandomize=True, deadline=None, max_examples=60)


@_CI
@given(_binding)
def test_canonical_ignores_key_order_and_whitespace(binding: dict[str, Any]) -> None:
    reordered = {
        "config": dict(reversed(list(binding["config"].items()))),
        "artifacts": [dict(reversed(list(item.items()))) for item in binding["artifacts"]],
    }
    spaced = json.loads(json.dumps(binding, indent=4))
    assert canonical(binding) == canonical(reordered) == canonical(spaced)
    assert first_difference(binding, reordered) is None


@_CI
@given(
    _binding,
    st.sampled_from(["revision", "sha256", "id"]),
    st.sampled_from(["tower_kind", "max_image_pixels"]),
)
def test_any_field_change_changes_the_digest_and_is_named(
    binding: dict[str, Any], field: str, setting: str
) -> None:
    changed = copy.deepcopy(binding)
    changed["artifacts"][0][field] += "x"
    assert binding_digest(changed) != binding_digest(binding)
    assert first_difference(binding, changed) == "tower artifacts differ (id, revision or file hash)"
    other = copy.deepcopy(binding)
    other["config"][setting] = "other" if setting == "tower_kind" else other["config"][setting] + 1
    assert binding_digest(other) != binding_digest(binding)
    assert first_difference(binding, other) == f"embedding setting {setting} differs"


@_CI
@given(_binding)
def test_artifact_order_is_part_of_the_binding(binding: dict[str, Any]) -> None:
    assume(len(binding["artifacts"]) > 1 and binding["artifacts"][0] != binding["artifacts"][1])
    swapped = copy.deepcopy(binding)
    swapped["artifacts"][0], swapped["artifacts"][1] = swapped["artifacts"][1], swapped["artifacts"][0]
    assert binding_digest(swapped) != binding_digest(binding)
