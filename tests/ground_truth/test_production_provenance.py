"""Red-first tests for the production-provenance manifest validator (T-022P part V, R-001/R-004/R-007/R-031/R-040)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation import fspath
from curation.ground_truth.errors import GroundTruthError
from curation.ground_truth.production_provenance import (
    Item,
    Labels,
    ProductionManifest,
    ValidatedProductionInputs,
    parse_manifest,
    validate_manifests,
)

_MAX_BYTES = 16 * 1024 * 1024
_MAX_INT64 = 9223372036854775807


def _sha256_prefixed(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _canonical_digest(doc: dict[str, Any]) -> tuple[bytes, str]:
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
        "utf-8"
    )
    return raw, _sha256_prefixed(raw)


def _sample_item(
    rel_path: str = "folder/01.jpg",
    content: bytes = b"synthetic-image-bytes-01",
    *,
    split: str = "dev",
    split_group: str = "grp-a",
    labeller: str = "label-team-1",
    annotator: str = "alice",
    expected_outcome: str | None = "keep",
    forbidden_outcomes: list[str] | None = None,
    expected_tags: list[str] | None = None,
    known_present_tags: list[str] | None = None,
    unknown_tags: list[str] | None = None,
    certainty: str = "gold_exact",
) -> dict[str, Any]:
    return {
        "relative_path": rel_path,
        "content_sha256": _sha256_prefixed(content),
        "labeller": labeller,
        "split": split,
        "split_group": split_group,
        "labels": {
            "task": "concept",
            "expected_outcome": expected_outcome,
            "forbidden_outcomes": ["reject"] if forbidden_outcomes is None else forbidden_outcomes,
            "expected_tags": ["hoa sen", "Lotus"] if expected_tags is None else expected_tags,
            "known_present_tags": ["hoa sen"] if known_present_tags is None else known_present_tags,
            "unknown_tags": ["biển"] if unknown_tags is None else unknown_tags,
            "label_certainty": certainty,
            "annotator": annotator,
        },
    }


def _sample_doc(
    *,
    source_id: str = "prod_crawl",
    snapshot_id: str = "snap-2026-11-29",
    items: list[dict[str, Any]] | None = None,
    population_count: int | None = 100,
) -> dict[str, Any]:
    item_list = [_sample_item()] if items is None else items
    return {
        "schema_version": 1,
        "source_snapshot": {
            "source_id": source_id,
            "snapshot_id": snapshot_id,
        },
        "sampling": {
            "method": "stratified_uniform",
            "population_count": population_count,
            "sample_count": len(item_list),
        },
        "attestation": {
            "who": "operator@example",
            "when": "2026-11-29T12:00:00Z",
            "statement": "Sampled from the configured production crawl snapshot.",
            "confirmed": True,
        },
        "items": item_list,
    }


def _encode(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize("field", ["expected_tags", "known_present_tags"])
def test_no_match_refuses_present_tags(field: str) -> None:
    item = _sample_item(expected_outcome="no_match", expected_tags=[], known_present_tags=[], unknown_tags=[])
    item["labels"][field] = ["dog"]
    with pytest.raises(GroundTruthError, match=rf"items\[0\].*expected_outcome.*{field}"):
        parse_manifest(_encode(_sample_doc(items=[item])))


def test_expected_tags_cannot_also_be_unknown() -> None:
    item = _sample_item(expected_tags=["dog"], known_present_tags=[], unknown_tags=["dog"])
    with pytest.raises(GroundTruthError, match=r"items\[0\].*expected_tags.*unknown_tags"):
        parse_manifest(_encode(_sample_doc(items=[item])))


def _make_symlink(link: Path, target: Path, *, target_is_directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except OSError as exc:
        pytest.skip(f"OS refused symlink creation: {exc}")


# ---- 1. Valid manifest, immutability, canonical bytes and digest -----------------------------------------------


def test_valid_manifest_structures_and_digest_invariance() -> None:
    doc = _sample_doc(
        items=[
            _sample_item("b/02.png", b"bytes-b", split="test", split_group="grp-b"),
            _sample_item("a/01.jpg", b"bytes-a", split="dev", split_group="grp-a"),
        ]
    )
    expected_canonical, expected_digest = _canonical_digest(doc)
    parsed = parse_manifest(_encode(doc))

    assert isinstance(parsed, ProductionManifest)
    assert parsed.schema_version == 1
    assert parsed.source_id == "prod_crawl"
    assert parsed.snapshot_id == "snap-2026-11-29"
    assert parsed.sampling_method == "stratified_uniform"
    assert parsed.population_count == 100
    assert parsed.sample_count == 2
    assert parsed.attestation_who == "operator@example"
    assert parsed.attestation_when == "2026-11-29T12:00:00Z"
    assert parsed.attestation_confirmed is True
    assert isinstance(parsed.items, tuple)
    assert len(parsed.items) == 2
    assert isinstance(parsed.items[0], Item)
    assert isinstance(parsed.items[0].labels, Labels)
    assert isinstance(parsed.items[0].labels.expected_tags, tuple)
    # Order of items inside one parsed manifest matches document order
    assert parsed.items[0].relative_path == "b/02.png"
    assert parsed.items[1].relative_path == "a/01.jpg"
    assert parsed.canonical_bytes == expected_canonical
    assert not parsed.canonical_bytes.startswith(b"\xef\xbb\xbf")
    assert not parsed.canonical_bytes.endswith(b"\n")
    assert parsed.production_provenance_digest == expected_digest

    with pytest.raises(FrozenInstanceError):
        parsed.source_id = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        parsed.items[0].split = "dev"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        parsed.items[0].labels.annotator = "user"  # type: ignore[misc]

    # Alternate whitespace and reversed object key order keep the exact same digest
    reordered = {
        "items": [dict(reversed(list(item.items()))) for item in doc["items"]],
        "attestation": dict(reversed(list(doc["attestation"].items()))),
        "sampling": dict(reversed(list(doc["sampling"].items()))),
        "source_snapshot": dict(reversed(list(doc["source_snapshot"].items()))),
        "schema_version": 1,
    }
    pretty = json.dumps(reordered, indent=4, ensure_ascii=False).encode("utf-8") + b"\n"
    reparsed = parse_manifest(pretty)
    assert reparsed.canonical_bytes == parsed.canonical_bytes
    assert reparsed.production_provenance_digest == parsed.production_provenance_digest

    # Reordering items, reordering tag lists, or changing attestation changes digest
    swapped_items = copy.deepcopy(doc)
    swapped_items["items"] = list(reversed(swapped_items["items"]))
    assert parse_manifest(_encode(swapped_items)).production_provenance_digest != expected_digest

    swapped_tags = copy.deepcopy(doc)
    swapped_tags["items"][0]["labels"]["expected_tags"] = ["Lotus", "hoa sen"]
    assert parse_manifest(_encode(swapped_tags)).production_provenance_digest != expected_digest

    changed_att = copy.deepcopy(doc)
    changed_att["attestation"]["who"] = "other@example"
    assert parse_manifest(_encode(changed_att)).production_provenance_digest != expected_digest


# ---- 2. Missing/extra/duplicate keys, encoding, types, timestamps, hashes -------------------------------------


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.pop("schema_version"),
        lambda d: d["source_snapshot"].pop("snapshot_id"),
        lambda d: d["sampling"].pop("population_count"),
        lambda d: d["attestation"].pop("confirmed"),
        lambda d: d["items"][0].pop("split_group"),
        lambda d: d["items"][0]["labels"].pop("unknown_tags"),
        lambda d: d.__setitem__("extra", 1),
        lambda d: d["source_snapshot"].__setitem__("extra", "x"),
        lambda d: d["sampling"].__setitem__("extra", 0),
        lambda d: d["attestation"].__setitem__("extra", True),
        lambda d: d["items"][0].__setitem__("extra", "x"),
        lambda d: d["items"][0]["labels"].__setitem__("extra", []),
    ],
)
def test_missing_and_extra_keys_at_every_level_refuse(mutator: Any) -> None:
    doc = _sample_doc()
    mutator(doc)
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(doc))


def test_duplicate_keys_at_every_level_refuse() -> None:
    base = _sample_doc()
    valid_text = json.dumps(base, ensure_ascii=False)
    duplicate_snippets = [
        valid_text.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1', 1),
        valid_text.replace(
            '"source_id": "prod_crawl"', '"source_id": "prod_crawl", "source_id": "prod_crawl"', 1
        ),
        valid_text.replace(
            '"method": "stratified_uniform"', '"method": "stratified_uniform", "method": "x"', 1
        ),
        valid_text.replace('"who": "operator@example"', '"who": "operator@example", "who": "other"', 1),
        valid_text.replace('"split": "dev"', '"split": "dev", "split": "dev"', 1),
        valid_text.replace('"task": "concept"', '"task": "concept", "task": "concept"', 1),
    ]
    for text in duplicate_snippets:
        with pytest.raises(GroundTruthError):
            parse_manifest(text.encode("utf-8"))


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff\xfe{}",
        b"\xef\xbb\xbf" + _encode(_sample_doc()),
        b"{",
        b"[]",
        b'"text"',
        b"1",
        _encode(_sample_doc()) + b" {}",
        _encode(_sample_doc()) + b" 1",
    ],
)
def test_malformed_utf8_bom_json_and_trailing_input_refuse(raw: bytes) -> None:
    with pytest.raises(GroundTruthError):
        parse_manifest(raw)


def test_unpaired_surrogates_nul_nonfinite_and_floats_refuse() -> None:
    base = _encode(_sample_doc()).decode("utf-8")
    # Escaped unpaired surrogate and NUL
    with pytest.raises(GroundTruthError):
        parse_manifest(base.replace("operator@example", r"op\ud800er").encode("utf-8"))
    with pytest.raises(GroundTruthError):
        parse_manifest(base.replace("operator@example", r"op\u0000er").encode("utf-8"))
    with pytest.raises(GroundTruthError):
        parse_manifest(base.replace("hoa sen", r"hoa\udfff").encode("utf-8"))

    # Non-finite numbers and floats
    for bad_num in ("NaN", "Infinity", "-Infinity", "1.0", "1e2", "0.5"):
        bad_pop = base.replace('"population_count": 100', f'"population_count": {bad_num}', 1).encode("utf-8")
        with pytest.raises(GroundTruthError):
            parse_manifest(bad_pop)
        bad_sv = base.replace('"schema_version": 1', f'"schema_version": {bad_num}', 1).encode("utf-8")
        with pytest.raises(GroundTruthError):
            parse_manifest(bad_sv)


@pytest.mark.parametrize(
    "bad_when",
    [
        "2026-02-29T00:00:00Z",  # 2026 is not a leap year
        "2026-13-01T00:00:00Z",
        "2026-01-32T00:00:00Z",
        "2026-01-01T24:00:00Z",
        "2026-01-01T00:00:60Z",
        "2026-01-01 00:00:00Z",
        "2026-01-01T00:00:00+00:00",
        "2026-01-01t00:00:00z",
        "2026-1-01T00:00:00Z",
        "0000-01-01T00:00:00Z",
        "٢٠٢٦-01-01T00:00:00Z",
    ],
)
def test_invalid_timestamps_refuse_and_leap_day_passes(bad_when: str) -> None:
    doc = _sample_doc()
    doc["attestation"]["when"] = bad_when
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(doc))

    leap_doc = _sample_doc()
    leap_doc["attestation"]["when"] = "2024-02-29T23:59:59Z"
    assert parse_manifest(_encode(leap_doc)).attestation_when == "2024-02-29T23:59:59Z"


def test_invalid_schema_version_hashes_and_types_refuse() -> None:
    for sv in (0, 2, True, False, "1", None):
        doc = _sample_doc()
        doc["schema_version"] = sv
        with pytest.raises(GroundTruthError):
            parse_manifest(_encode(doc))

    for bad_hash in (
        "a" * 64,
        "sha256:" + "A" * 64,
        "sha256:" + "a" * 63,
        "sha256:" + "a" * 65,
        "sha256:" + "g" * 64,
        "sha512:" + "a" * 64,
    ):
        doc = _sample_doc()
        doc["items"][0]["content_sha256"] = bad_hash
        with pytest.raises(GroundTruthError):
            parse_manifest(_encode(doc))

    for bad_int in (-1, True, False, _MAX_INT64 + 1, "10"):
        doc = _sample_doc()
        doc["sampling"]["population_count"] = bad_int
        with pytest.raises(GroundTruthError):
            parse_manifest(_encode(doc))

    # Max int64 boundary allowed
    max_doc = _sample_doc(population_count=_MAX_INT64)
    assert parse_manifest(_encode(max_doc)).population_count == _MAX_INT64


# ---- 3. 16 MiB and depth 8 boundaries --------------------------------------------------------------------------


def test_size_16mib_and_depth_8_boundaries(tmp_path: Path) -> None:
    base_doc = _sample_doc()
    base_doc["attestation"]["statement"] = "PLACEHOLDER"
    template = _encode(base_doc)
    pad_len = _MAX_BYTES - len(template) + len(b"PLACEHOLDER")
    exact_bytes = template.replace(b"PLACEHOLDER", b"x" * pad_len, 1)
    assert len(exact_bytes) == _MAX_BYTES
    parsed = parse_manifest(exact_bytes)
    assert len(parsed.attestation_statement) == pad_len

    over_bytes = template.replace(b"PLACEHOLDER", b"x" * (pad_len + 1), 1)
    assert len(over_bytes) == _MAX_BYTES + 1
    with pytest.raises(GroundTruthError):
        parse_manifest(over_bytes)

    # Also enforce size bound when reading from disk in validate_manifests
    project = tmp_path / "proj"
    source = project / "crawl"
    source.mkdir(parents=True)
    (source / "folder").mkdir()
    (source / "folder" / "01.jpg").write_bytes(b"synthetic-image-bytes-01")
    over_file = project / "over.json"
    over_file.write_bytes(over_bytes)
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (over_file,),
            project_root=project,
            data_root=project / "data",
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Depth 8 passes the depth check (fails on schema), depth 9+ fails the depth check
    depth_8 = b'{"a":{"b":{"c":{"d":{"e":{"f":{"g":[1]}}}}}}}'
    with pytest.raises(GroundTruthError) as exc_d8:
        parse_manifest(depth_8)
    assert "depth" not in str(exc_d8.value).lower()

    depth_9 = b'{"a":{"b":{"c":{"d":{"e":{"f":{"g":{"h":[1]}}}}}}}}'
    with pytest.raises(GroundTruthError) as exc_d9:
        parse_manifest(depth_9)
    assert "depth" in str(exc_d9.value).lower()

    deep_2000 = (b"[" * 2000) + (b"]" * 2000)
    with pytest.raises(GroundTruthError) as exc_d2000:
        parse_manifest(deep_2000)
    assert "depth" in str(exc_d2000.value).lower()

    # Brackets inside JSON string literals must not count toward nesting depth
    bracket_str_doc = _sample_doc()
    bracket_str_doc["attestation"]["statement"] = "{{{{{{{{{[[[[[]]]]]}}}}}}}}}"
    assert parse_manifest(_encode(bracket_str_doc)).attestation_statement == "{{{{{{{{{[[[[[]]]]]}}}}}}}}}"


# ---- 4. Hypothesis property tests (derandomized ci profile from conftest.py) -----------------------------------


@given(st.binary(max_size=4096))
def test_hypothesis_arbitrary_bytes_parse_or_ground_truth_error(raw: bytes) -> None:
    try:
        manifest = parse_manifest(raw)
    except GroundTruthError:
        return
    assert parse_manifest(manifest.canonical_bytes) == manifest


_json_leaves = (
    st.none()
    | st.booleans()
    | st.integers(min_value=-10, max_value=10**10)
    | st.floats(allow_nan=True, allow_infinity=True)
    | st.text(max_size=24)
)
_nested_json = st.recursive(
    _json_leaves,
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=4)
    ),
    max_leaves=20,
)


@given(_nested_json)
def test_hypothesis_nested_json_parse_or_ground_truth_error(value: Any) -> None:
    raw = json.dumps(value, ensure_ascii=False, allow_nan=True).encode("utf-8", errors="surrogatepass")
    try:
        manifest = parse_manifest(raw)
    except GroundTruthError:
        return
    assert parse_manifest(manifest.canonical_bytes) == manifest


_valid_scalar_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),  # type: ignore[arg-type]
    min_size=1,
    max_size=24,
).filter(lambda s: bool(s.strip()))


@given(
    who=_valid_scalar_text,
    tag=_valid_scalar_text,
    annotator=_valid_scalar_text,
)
def test_hypothesis_valid_unicode_roundtrips_verbatim(who: str, tag: str, annotator: str) -> None:
    doc = _sample_doc(
        items=[
            _sample_item(
                "folder/01.jpg",
                b"x",
                annotator=annotator,
                expected_tags=[tag],
                known_present_tags=[tag],
                unknown_tags=[],
            )
        ]
    )
    doc["attestation"]["who"] = who
    parsed = parse_manifest(_encode(doc))
    assert parsed.attestation_who == who
    assert parsed.items[0].labels.expected_tags == (tag,)
    assert parsed.items[0].labels.annotator == annotator
    assert parse_manifest(parsed.canonical_bytes) == parsed


# ---- 5. Semantic, attestation, count, tag rules and multilingual verbatim --------------------------------------


def test_attestation_counts_tags_and_multilingual_verbatim() -> None:
    # Unconfirmed attestation
    doc = _sample_doc()
    doc["attestation"]["confirmed"] = False
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(doc))

    # Whitespace-only strings
    for setter in (
        lambda d: d["source_snapshot"].__setitem__("source_id", "   "),
        lambda d: d["source_snapshot"].__setitem__("snapshot_id", ""),
        lambda d: d["sampling"].__setitem__("method", "\t\n"),
        lambda d: d["attestation"].__setitem__("who", " "),
        lambda d: d["attestation"].__setitem__("statement", ""),
        lambda d: d["items"][0].__setitem__("labeller", " "),
        lambda d: d["items"][0].__setitem__("split_group", ""),
        lambda d: d["items"][0]["labels"].__setitem__("annotator", "  "),
        lambda d: d["items"][0]["labels"].__setitem__("expected_tags", ["  "]),
    ):
        bad = _sample_doc()
        setter(bad)  # type: ignore[no-untyped-call]
        with pytest.raises(GroundTruthError):
            parse_manifest(_encode(bad))

    # Empty items, count mismatches, population_count < sample_count
    empty_items = _sample_doc(items=[])
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(empty_items))

    mismatch_count = _sample_doc()
    mismatch_count["sampling"]["sample_count"] = 2
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(mismatch_count))

    pop_too_small = _sample_doc(
        items=[_sample_item(), _sample_item("folder/02.jpg", b"b")],
        population_count=1,
    )
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(pop_too_small))

    # Null population_count and null expected_outcome are allowed
    null_pop = _sample_doc(
        items=[_sample_item(expected_outcome=None, forbidden_outcomes=[])],
        population_count=None,
    )
    assert parse_manifest(_encode(null_pop)).population_count is None

    # Unknown enums, duplicates, forbidden expected outcome, known/unknown overlap
    for setter in (
        lambda d: d["items"][0].__setitem__("split", "train"),
        lambda d: d["items"][0]["labels"].__setitem__("task", "defect"),
        lambda d: d["items"][0]["labels"].__setitem__("expected_outcome", "unknown"),
        lambda d: d["items"][0]["labels"].__setitem__("forbidden_outcomes", ["other"]),
        lambda d: d["items"][0]["labels"].__setitem__("forbidden_outcomes", ["reject", "reject"]),
        lambda d: d["items"][0]["labels"].__setitem__("label_certainty", "construction_only"),
        lambda d: d["items"][0]["labels"].__setitem__("expected_tags", ["a", "a"]),
        lambda d: d["items"][0]["labels"].__setitem__("known_present_tags", ["a", "a"]),
        lambda d: d["items"][0]["labels"].__setitem__("unknown_tags", ["a", "a"]),
        lambda d: d["items"][0]["labels"].__setitem__("forbidden_outcomes", ["keep"]),
        lambda d: d["items"][0]["labels"].__setitem__("unknown_tags", ["hoa sen"]),
    ):
        bad = _sample_doc()
        setter(bad)
        with pytest.raises(GroundTruthError):
            parse_manifest(_encode(bad))

    # Multilingual labels & un-normalized NFD/NFC paths round-trip verbatim
    nfd_path = "Chu\u0300a"
    nfd_tag = "Ho\u0061\u0300ng ho\u0302n"
    nfc_tag = "Đà Lạt"
    multi_doc = _sample_doc(
        items=[
            _sample_item(
                f"{nfd_path}/ảnh_01.jpg",
                b"multi",
                expected_tags=[nfd_tag, nfc_tag, "日本語", "العربية"],
                known_present_tags=[nfd_tag],
                unknown_tags=["한국어"],
                certainty="gold_partial",
            )
        ]
    )
    parsed = parse_manifest(_encode(multi_doc))
    assert parsed.items[0].relative_path == f"{nfd_path}/ảnh_01.jpg"
    assert parsed.items[0].labels.expected_tags == (nfd_tag, nfc_tag, "日本語", "العربية")
    assert parsed.items[0].labels.unknown_tags == ("한국어",)
    assert parsed.items[0].labels.label_certainty == "gold_partial"


# ---- 6. Hashes, missing/unreadable/nonregular files, paths and symlinks ----------------------------------------


@pytest.mark.parametrize(
    "bad_rel",
    [
        "",
        "   ",
        "/abs/01.jpg",
        "folder/",
        "a//b.jpg",
        "./01.jpg",
        "a/./01.jpg",
        "../01.jpg",
        "a/../b.jpg",
        "..",
        ".",
        "C:01.jpg",
        "C:/01.jpg",
        "//server/share/01.jpg",
        r"a\b.jpg",
        r"\\server\share\01.jpg",
        "a\x00b.jpg",
    ],
)
def test_unsafe_relative_paths_refuse(bad_rel: str) -> None:
    doc = _sample_doc(items=[_sample_item(bad_rel, b"x")])
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(doc))


def test_file_hash_missing_and_nonregular(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    data_root = project / "data"
    source = project / "crawl"
    (source / "sub").mkdir(parents=True)
    img = source / "sub" / "01.jpg"
    img_bytes = b"real-bytes"
    img.write_bytes(img_bytes)

    # Wrong hash
    bad_hash_manifest = project / "m_bad_hash.json"
    bad_hash_manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/01.jpg", b"other-bytes")])))
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (bad_hash_manifest,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Missing file
    missing_manifest = project / "m_missing.json"
    missing_manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/missing.jpg", img_bytes)])))
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (missing_manifest,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Non-regular file (directory at item path)
    (source / "sub" / "dir_as_file").mkdir()
    dir_manifest = project / "m_dir.json"
    dir_manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/dir_as_file", img_bytes)])))
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (dir_manifest,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )


def test_symlinks_inside_and_escaping_roots(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    data_root = project / "data"
    source = project / "crawl"
    outside = tmp_path / "outside"
    (source / "sub").mkdir(parents=True)
    outside.mkdir()
    img = source / "sub" / "01.jpg"
    img_bytes = b"real-bytes"
    img.write_bytes(img_bytes)

    # Symlink escaping source_root and inside-root symlink
    outside_img = outside / "escape.jpg"
    outside_img.write_bytes(img_bytes)
    escape_link = source / "sub" / "escape.jpg"
    _make_symlink(escape_link, outside_img)
    esc_manifest = project / "m_esc.json"
    esc_manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/escape.jpg", img_bytes)])))
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (esc_manifest,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    inside_link = source / "sub" / "alias.jpg"
    _make_symlink(inside_link, img)
    inside_manifest = project / "m_inside.json"
    inside_manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/alias.jpg", img_bytes)])))
    link_manifest = project / "m_link.json"
    _make_symlink(link_manifest, inside_manifest)
    validated = validate_manifests(
        (link_manifest,),
        project_root=project,
        data_root=data_root,
        source_root=source,
        expected_source_id="prod_crawl",
        expected_snapshot_id="snap-2026-11-29",
    )
    assert validated.items[0].relative_path == "sub/alias.jpg"

    # Escaping manifest symlink refused
    outside_manifest = outside / "out.json"
    outside_manifest.write_bytes(inside_manifest.read_bytes())
    bad_m_link = project / "m_bad_link.json"
    _make_symlink(bad_m_link, outside_manifest)
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (bad_m_link,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )


def test_unreadable_image_refuses_posix(tmp_path: Path) -> None:
    geteuid = getattr(os, "geteuid", None)
    if os.name == "nt" or (geteuid is not None and geteuid() == 0):
        pytest.skip("chmod 0o000 does not revoke read permission on Windows or as root")
    project = tmp_path / "proj"
    source = project / "crawl"
    source.mkdir(parents=True)
    img = source / "secret.jpg"
    img.write_bytes(b"locked")
    manifest = project / "m.json"
    manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("secret.jpg", b"locked")])))
    os.chmod(img, 0o000)
    try:
        with pytest.raises(GroundTruthError):
            validate_manifests(
                (manifest,),
                project_root=project,
                data_root=project / "data",
                source_root=source,
                expected_source_id="prod_crawl",
                expected_snapshot_id="snap-2026-11-29",
            )
    finally:
        os.chmod(img, 0o600)


# ---- 7. Duplicate manifests/digests/occurrences, case collisions, batch validation ----------------------------


def test_duplicates_case_collisions_and_multi_manifest_batch(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    data_root = project / "data"
    source = project / "crawl"
    (source / "a").mkdir(parents=True)
    (source / "b").mkdir(parents=True)
    (source / "a" / "01.jpg").write_bytes(b"img1")
    (source / "b" / "02.jpg").write_bytes(b"img2")

    m1_doc = _sample_doc(items=[_sample_item("b/02.jpg", b"img2", split="test", split_group="g2")])
    m2_doc = _sample_doc(items=[_sample_item("a/01.jpg", b"img1", split="dev", split_group="g1")])
    m1 = project / "m1.json"
    m2 = project / "m2.json"
    m1_copy = project / "m1_copy.json"
    m1.write_bytes(_encode(m1_doc))
    m2.write_bytes(_encode(m2_doc))
    m1_copy.write_bytes(json.dumps(m1_doc, indent=2).encode("utf-8"))

    # Empty manifest_paths
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Duplicate manifest path
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (m1, Path("m1.json")),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Duplicate canonical digest across distinct files
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (m1, m1_copy),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Case collision inside one manifest and across manifests
    collision_doc = _sample_doc(
        items=[
            _sample_item("a/01.jpg", b"img1", split="dev", split_group="g1"),
            _sample_item("A/01.jpg", b"img1", split="dev", split_group="g1"),
        ]
    )
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(collision_doc))

    m2_case = project / "m2_case.json"
    m2_case.write_bytes(
        _encode(_sample_doc(items=[_sample_item("B/02.jpg", b"img2", split="test", split_group="g2")]))
    )
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (m1, m2_case),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Valid two-manifest batch: manifests sorted by digest, items sorted by relative_path
    validated = validate_manifests(
        (m1, m2),
        project_root=project,
        data_root=data_root,
        source_root=source,
        expected_source_id="prod_crawl",
        expected_snapshot_id="snap-2026-11-29",
    )
    assert isinstance(validated, ValidatedProductionInputs)
    assert [it.relative_path for it in validated.items] == ["a/01.jpg", "b/02.jpg"]
    digests = [m.production_provenance_digest for m in validated.manifests]
    assert digests == sorted(digests)
    assert validated.provenance_digests == tuple(digests)


# ---- 8. Split leakage across bytes and split_group, same-side duplicates allowed -------------------------------


def test_cross_split_bytes_or_group_refuse_and_same_side_dups_allowed(tmp_path: Path) -> None:
    # Within one manifest: same bytes across dev/test
    with pytest.raises(GroundTruthError):
        parse_manifest(
            _encode(
                _sample_doc(
                    items=[
                        _sample_item("a/1.jpg", b"same", split="dev", split_group="g1"),
                        _sample_item("b/2.jpg", b"same", split="test", split_group="g2"),
                    ]
                )
            )
        )

    # Within one manifest: same split_group across dev/test
    with pytest.raises(GroundTruthError):
        parse_manifest(
            _encode(
                _sample_doc(
                    items=[
                        _sample_item("a/1.jpg", b"one", split="dev", split_group="shared"),
                        _sample_item("b/2.jpg", b"two", split="test", split_group="shared"),
                    ]
                )
            )
        )

    # Across manifests in validate_manifests
    project = tmp_path / "proj"
    source = project / "crawl"
    (source / "a").mkdir(parents=True)
    (source / "b").mkdir(parents=True)
    (source / "c").mkdir(parents=True)
    (source / "a" / "1.jpg").write_bytes(b"same-bytes")
    (source / "b" / "2.jpg").write_bytes(b"same-bytes")
    (source / "c" / "3.jpg").write_bytes(b"other-bytes")

    m_dev = project / "dev.json"
    m_dev.write_bytes(
        _encode(_sample_doc(items=[_sample_item("a/1.jpg", b"same-bytes", split="dev", split_group="g1")]))
    )
    m_test_bytes = project / "test_bytes.json"
    m_test_bytes.write_bytes(
        _encode(_sample_doc(items=[_sample_item("b/2.jpg", b"same-bytes", split="test", split_group="g2")]))
    )
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (m_dev, m_test_bytes),
            project_root=project,
            data_root=project / "data",
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    m_test_grp = project / "test_grp.json"
    m_test_grp.write_bytes(
        _encode(_sample_doc(items=[_sample_item("c/3.jpg", b"other-bytes", split="test", split_group="g1")]))
    )
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (m_dev, m_test_grp),
            project_root=project,
            data_root=project / "data",
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )

    # Same bytes on the SAME split side across different occurrences remain valid
    m_dev_dup = project / "dev_dup.json"
    m_dev_dup.write_bytes(
        _encode(_sample_doc(items=[_sample_item("b/2.jpg", b"same-bytes", split="dev", split_group="g2")]))
    )
    validated = validate_manifests(
        (m_dev, m_dev_dup),
        project_root=project,
        data_root=project / "data",
        source_root=source,
        expected_source_id="prod_crawl",
        expected_snapshot_id="snap-2026-11-29",
    )
    assert len(validated.items) == 2


# ---- 9. Source id/snapshot mismatches, root containment, URIs, non-default roots ------------------------------


def test_source_snapshot_containment_uris_and_non_default_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "proj"
    ext_data = tmp_path / "external_data"
    outside = tmp_path / "outside"
    project.mkdir()
    ext_data.mkdir()
    outside.mkdir()

    # Source root == data_root (external local data_root allowed)
    (ext_data / "sub").mkdir()
    (ext_data / "sub" / "01.jpg").write_bytes(b"ext-img")
    manifest_in_data = ext_data / "manifest.json"
    manifest_in_data.write_bytes(
        _encode(
            _sample_doc(
                source_id="custom_src",
                snapshot_id="snap-custom-99",
                items=[_sample_item("sub/01.jpg", b"ext-img")],
            )
        )
    )

    # Run from an unrelated cwd to confirm relative paths resolve against project_root, not cwd
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    validated = validate_manifests(
        (manifest_in_data,),
        project_root=project,
        data_root=ext_data,
        source_root=ext_data,
        expected_source_id="custom_src",
        expected_snapshot_id="snap-custom-99",
    )
    assert validated.source_id == "custom_src"
    assert validated.snapshot_id == "snap-custom-99"
    assert validated.source_root == fspath.resolve(ext_data)

    # Relative paths resolve against project_root even when cwd differs
    rel_src = project / "rel_crawl"
    (rel_src / "sub").mkdir(parents=True)
    (rel_src / "sub" / "01.jpg").write_bytes(b"rel-img")
    rel_manifest = project / "rel_m.json"
    rel_manifest.write_bytes(
        _encode(
            _sample_doc(
                source_id="rel_src",
                snapshot_id="snap-rel-1",
                items=[_sample_item("sub/01.jpg", b"rel-img")],
            )
        )
    )
    rel_validated = validate_manifests(
        (Path("rel_m.json"),),
        project_root=project,
        data_root=Path("rel_data"),
        source_root=Path("rel_crawl"),
        expected_source_id="rel_src",
        expected_snapshot_id="snap-rel-1",
    )
    assert rel_validated.source_root == fspath.resolve(rel_src)

    # Mismatched source_id / snapshot_id
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (manifest_in_data,),
            project_root=project,
            data_root=ext_data,
            source_root=ext_data,
            expected_source_id="wrong_src",
            expected_snapshot_id="snap-custom-99",
        )
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (manifest_in_data,),
            project_root=project,
            data_root=ext_data,
            source_root=ext_data,
            expected_source_id="custom_src",
            expected_snapshot_id="wrong-snap",
        )

    # Manifest and source outside approved roots
    out_manifest = outside / "m.json"
    out_manifest.write_bytes(manifest_in_data.read_bytes())
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (out_manifest,),
            project_root=project,
            data_root=project / "data",
            source_root=ext_data,
            expected_source_id="custom_src",
            expected_snapshot_id="snap-custom-99",
        )

    out_source = outside / "crawl"
    (out_source / "sub").mkdir(parents=True)
    (out_source / "sub" / "01.jpg").write_bytes(b"ext-img")
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (manifest_in_data,),
            project_root=project,
            data_root=ext_data,
            source_root=out_source,
            expected_source_id="custom_src",
            expected_snapshot_id="snap-custom-99",
        )

    # Relative data_root escaping project_root
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (manifest_in_data,),
            project_root=project,
            data_root=Path("../external_data"),
            source_root=ext_data,
            expected_source_id="custom_src",
            expected_snapshot_id="snap-custom-99",
        )

    # Object URIs refused
    for uri_path in (Path("s3://bucket/manifest.json"), Path("gs://bucket/prefix"), Path("https://x/m.json")):
        with pytest.raises(GroundTruthError):
            validate_manifests(
                (uri_path,),
                project_root=project,
                data_root=ext_data,
                source_root=ext_data,
                expected_source_id="custom_src",
                expected_snapshot_id="snap-custom-99",
            )
        with pytest.raises(GroundTruthError):
            validate_manifests(
                (manifest_in_data,),
                project_root=project,
                data_root=ext_data,
                source_root=uri_path,
                expected_source_id="custom_src",
                expected_snapshot_id="snap-custom-99",
            )
        with pytest.raises(GroundTruthError):
            validate_manifests(
                (manifest_in_data,),
                project_root=project,
                data_root=uri_path,
                source_root=ext_data,
                expected_source_id="custom_src",
                expected_snapshot_id="snap-custom-99",
            )


# ---- 10. Pure parse_manifest, no writes, revalidation detects source mutation ----------------------------------


def test_parse_is_pure_validate_never_writes_and_detects_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # parse_manifest performs no file I/O
    def _forbid_open(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("parse_manifest must not open files")

    monkeypatch.setattr("builtins.open", _forbid_open)
    sample_bytes = _encode(_sample_doc(items=[_sample_item("nonexistent/img.jpg", b"missing")]))
    parsed = parse_manifest(sample_bytes)
    assert isinstance(parsed, ProductionManifest)
    monkeypatch.undo()

    project = tmp_path / "proj"
    data_root = project / "data"
    source = project / "crawl"
    (source / "sub").mkdir(parents=True)
    img = source / "sub" / "01.jpg"
    img.write_bytes(b"original-1")
    manifest = project / "m.json"
    manifest.write_bytes(_encode(_sample_doc(items=[_sample_item("sub/01.jpg", b"original-1")])))

    before_proj = sorted(p.relative_to(project) for p in project.rglob("*"))
    validate_manifests(
        (manifest,),
        project_root=project,
        data_root=data_root,
        source_root=source,
        expected_source_id="prod_crawl",
        expected_snapshot_id="snap-2026-11-29",
    )
    after_proj = sorted(p.relative_to(project) for p in project.rglob("*"))
    assert after_proj == before_proj
    assert not data_root.exists()

    # Mutate source bytes (same length) -> revalidation fails
    img.write_bytes(b"original-2")
    with pytest.raises(GroundTruthError):
        validate_manifests(
            (manifest,),
            project_root=project,
            data_root=data_root,
            source_root=source,
            expected_source_id="prod_crawl",
            expected_snapshot_id="snap-2026-11-29",
        )


# ---- 11. Validator-enforceable boundary: annotator preserved, review/construction shapes refused --------------


def test_annotator_preserved_and_non_production_shapes_refused() -> None:
    # Note: gold-only, dev-plus-production, unverified user attestation and uncertified label-set
    # integration refusals are owned by the ingestion caller; here we test what the validator checks.
    doc = _sample_doc(
        items=[
            _sample_item(
                "sub/01.jpg",
                b"x",
                labeller="external-silver-pipeline",
                annotator="gemini-judge",
            )
        ]
    )
    parsed = parse_manifest(_encode(doc))
    assert parsed.items[0].labeller == "external-silver-pipeline"
    assert parsed.items[0].labels.annotator == "gemini-judge"

    # Construction-only certainty and defect/review-truth-shaped payloads are refused
    construction_doc = _sample_doc(items=[_sample_item(certainty="construction_only")])
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(construction_doc))

    review_truth_shaped = {
        "batch_id": "b1",
        "verdict": "keep",
        "source": "agent",
        "tags": ["hoa sen"],
    }
    with pytest.raises(GroundTruthError):
        parse_manifest(_encode(review_truth_shaped))
