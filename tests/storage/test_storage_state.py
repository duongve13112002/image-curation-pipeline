"""The stage state file: canonical form, strict parser, Hypothesis round trip and no-crash property."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import StateFileError, parse_state
from curation.storage.state import MAX_STATE_BYTES, FileEntry, ShardState, dumps, state_key

ATTEMPT = "0123456789abcdef0123456789abcdef"
SHA = "a" * 64


def good_doc() -> dict[str, Any]:
    return {
        "schema": "storage_state.v1",
        "stage": "s1",
        "shard": "shard-1",
        "stage_hash": "h",
        "input_digest": "d",
        "attempt_id": ATTEMPT,
        "status": "complete",
        "created_at": "2026-11-11T00:00:00+00:00",
        "files": [
            {
                "key": f"shards/shard-1/s1/{ATTEMPT}/a.bin",
                "size": 3,
                "checksum": {"algo": "sha256", "hex": SHA},
            }
        ],
    }


def raw(doc: dict[str, Any]) -> bytes:
    return json.dumps(doc).encode()


def good_doc_text() -> str:
    return json.dumps(good_doc())


def test_the_good_document_parses_and_round_trips() -> None:
    state = parse_state(raw(good_doc()))
    assert state.files == (FileEntry(f"shards/shard-1/s1/{ATTEMPT}/a.bin", 3, SHA),)
    assert parse_state(dumps(state)) == state
    assert dumps(state) == dumps(parse_state(dumps(state)))  # canonical: stable bytes


def mutate(path: str, value: Any) -> bytes:
    doc = good_doc()
    cur: Any = doc
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    last = parts[-1]
    if value is KeyError:
        del cur[int(last) if isinstance(cur, list) else last]
    else:
        cur[int(last) if isinstance(cur, list) else last] = value
    return raw(doc)


@pytest.mark.parametrize(
    ("label", "data"),
    [
        ("missing field", mutate("stage_hash", KeyError)),
        ("unexpected field", mutate("extra", 1)),
        ("unknown schema", mutate("schema", "storage_state.v2")),
        ("pending status", mutate("status", "pending")),
        ("empty stage", mutate("stage", "")),
        ("non-portable stage", mutate("stage", "CON")),
        ("shard with a slash", mutate("shard", "a/b")),
        ("short attempt id", mutate("attempt_id", "abc")),
        ("uppercase attempt id", mutate("attempt_id", ATTEMPT.upper())),
        ("bad time", mutate("created_at", "yesterday")),
        ("files not a list", mutate("files", {})),
        ("negative size", mutate("files.0.size", -1)),
        ("boolean size", mutate("files.0.size", True)),
        ("float size", mutate("files.0.size", 1.5)),
        ("string size", mutate("files.0.size", "3")),
        ("md5 algorithm", mutate("files.0.checksum.algo", "md5")),
        ("uppercase digest", mutate("files.0.checksum.hex", SHA.upper())),
        ("short digest", mutate("files.0.checksum.hex", "ab")),
        ("checksum as string", mutate("files.0.checksum", SHA)),
        ("key outside the attempt directory", mutate("files.0.key", "shards/shard-1/s1/other/a.bin")),
        ("key under registry", mutate("files.0.key", f"registry/{ATTEMPT}/a.bin")),
        ("key with a dot segment", mutate("files.0.key", f"shards/../{ATTEMPT}/a.bin")),
        ("attempt id as the file name only", mutate("files.0.key", f"shards/shard-1/s1/{ATTEMPT}")),
        ("file entry with an extra field", mutate("files.0.mtime", 1)),
        ("not an object", b"[]"),
        ("not JSON", b"{"),
        ("not UTF-8", b"\xff\xfe"),
        ("empty", b""),
        ("NaN", good_doc_text().replace('"size": 3', '"size": NaN').encode()),
        ("duplicate key", good_doc_text().replace('"stage": "s1"', '"stage": "s1", "stage": "s2"').encode()),
        ("too large", b" " * (MAX_STATE_BYTES + 1)),
        ("deeply nested", b"[" * 100000),
    ],
)
def test_the_parser_refuses(label: str, data: bytes) -> None:
    with pytest.raises(StateFileError):
        parse_state(data)


def test_a_key_listed_twice_or_differing_only_by_case_is_refused() -> None:
    doc = good_doc()
    doc["files"].append(dict(doc["files"][0]))
    with pytest.raises(StateFileError, match="twice"):
        parse_state(raw(doc))
    doc = good_doc()
    other = dict(doc["files"][0])
    other["key"] = other["key"].replace("a.bin", "A.bin")
    doc["files"].append(other)
    with pytest.raises(StateFileError, match="differ only by case"):
        parse_state(raw(doc))


def test_state_key_layout() -> None:
    assert state_key("s1", "abc") == "registry/state/s1/abc.json"


_comp = st.text(
    alphabet=st.characters(min_codepoint=48, max_codepoint=122, blacklist_characters="\\:<>|?*[]^_`@;=/"),
    min_size=1,
    max_size=8,
).filter(lambda s: s.split(".")[0].upper() not in {"CON", "PRN", "AUX", "NUL"} and not s.endswith("."))


@st.composite
def states(draw: st.DrawFn) -> ShardState:
    attempt = draw(st.text(alphabet="0123456789abcdef", min_size=32, max_size=32))
    names = draw(st.lists(_comp, max_size=5, unique_by=str.casefold))
    files = tuple(
        FileEntry(
            f"shards/x/y/{attempt}/{n}",
            draw(st.integers(0, 2**40)),
            draw(st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)),
        )
        for n in names
    )
    return ShardState(
        stage=draw(_comp),
        shard=draw(_comp),
        stage_hash=draw(st.text(min_size=1, max_size=20)),
        input_digest=draw(st.text(min_size=1, max_size=20)),
        attempt_id=attempt,
        created_at="2026-11-11T00:00:00+00:00",
        files=tuple(sorted(files, key=lambda f: f.key)),
    )


@given(states())
def test_property_a_state_survives_serialisation(state: ShardState) -> None:
    assert parse_state(dumps(state)) == state


@given(st.binary(max_size=400))
def test_property_arbitrary_bytes_parse_or_raise_state_file_error_only(data: bytes) -> None:
    try:
        parse_state(data)
    except StateFileError:
        return


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
        lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=8), c, max_size=4),
        max_leaves=12,
    )
)
def test_property_arbitrary_json_values_parse_or_raise_state_file_error_only(value: Any) -> None:
    try:
        parse_state(json.dumps(value).encode())
    except StateFileError:
        return
