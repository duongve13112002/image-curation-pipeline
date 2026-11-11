"""Reading a key file and keeping the key out of every text (dummy key files in the test's own project root)."""

from __future__ import annotations

import copy
import os
import pickle
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation import fspath
from curation.vlm import CredentialError
from curation.vlm.secret import MAX_KEY_FILE_BYTES, REDACTED, Secret, read_key_file, redact_cut, scrub
from storage_helpers import make_dir_link, make_file_link
from vlm_helpers import write_key

KEY = "sk-DUMMY-0123456789abcdef"


def texts(tree: Any) -> list[str]:
    """Every string in a nested structure: map keys and values, list items."""
    if isinstance(tree, str):
        return [tree]
    if isinstance(tree, dict):
        return [t for k, v in tree.items() for t in texts(k) + texts(v)]
    if isinstance(tree, list | tuple):
        return [t for v in tree for t in texts(v)]
    return []


def read(root: Path, rel: str = ".secrets/p.key") -> Secret:
    return read_key_file(root, rel, profile_path="vlm.backends.x.api_key_file")


def test_vlm_secret_reads_and_strips_newline_and_bom(root: Path) -> None:
    (root / ".secrets").mkdir()
    (root / ".secrets" / "p.key").write_bytes(b"\xef\xbb\xbf" + KEY.encode() + b"\r\n")
    assert read(root).reveal() == KEY


@pytest.mark.parametrize(
    "rel",
    ["configs/curation.example.yaml", ".secrets/../configs/curation.example.yaml", "../outside.key", "p.key"],
)
def test_vlm_secret_path_outside_secrets_is_refused(root: Path, rel: str) -> None:
    write_key(root, "p.key", KEY)
    with pytest.raises(CredentialError, match="under .secrets/"):
        read(root, rel)


def test_vlm_secret_missing_empty_multiline_binary_large_are_refused(root: Path) -> None:
    with pytest.raises(CredentialError, match="does not exist"):
        read(root)
    write_key(root, ".secrets/p.key", "   ")
    with pytest.raises(CredentialError, match="empty"):
        read(root)
    (root / ".secrets" / "p.key").write_text(f"{KEY}\nsecond-line\n", encoding="utf-8")
    with pytest.raises(CredentialError, match="more than one line") as err:
        read(root)
    assert KEY not in str(err.value) and "second-line" not in str(err.value)
    (root / ".secrets" / "p.key").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(CredentialError, match="not UTF-8"):
        read(root)
    (root / ".secrets" / "p.key").write_bytes(b"k" * (MAX_KEY_FILE_BYTES + 1))
    with pytest.raises(CredentialError, match="too large"):
        read(root)


def test_vlm_secret_link_leaving_secrets_is_refused(root: Path, tmp_path: Path) -> None:
    """A link inside `.secrets/` that points at a file elsewhere must not be followed (N104)."""
    outside = tmp_path / "elsewhere.key"
    outside.write_text(KEY, encoding="utf-8")
    (root / ".secrets").mkdir()
    if not make_file_link(root / ".secrets" / "p.key", outside):
        pytest.skip("this account cannot create a symbolic link to a file")
    with pytest.raises(CredentialError, match="under .secrets/"):
        read(root)


def test_vlm_secret_directory_link_leaving_secrets_is_refused(root: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "p.key").write_text(KEY, encoding="utf-8")
    (root / ".secrets").mkdir()
    make_dir_link(root / ".secrets" / "d", elsewhere)
    with pytest.raises(CredentialError, match="under .secrets/"):
        read(root, ".secrets/d/p.key")


def test_vlm_secret_object_has_no_readable_form(root: Path) -> None:
    s = Secret(KEY)
    assert KEY not in repr(s) and KEY not in str(s) and KEY not in f"{s}" and KEY not in f"{s!r:>40}"
    assert REDACTED in repr(s)
    with pytest.raises(TypeError):
        pickle.dumps(s)
    with pytest.raises(TypeError):
        copy.deepcopy(s)
    with pytest.raises(TypeError):
        hash(s)
    assert s != Secret(KEY)  # no equality, so a comparison cannot be used to probe it


def test_vlm_secret_scrub_text_keys_values_and_nesting() -> None:
    s = Secret(KEY)
    doc: dict[str, Any] = {KEY: [KEY, {"a": f"Bearer {KEY}!"}], "n": 3, "t": (KEY,)}
    out = scrub(doc, s)
    assert KEY not in repr(out)
    assert out[REDACTED][1]["a"] == f"Bearer {REDACTED}!"
    assert scrub("plain", s) == "plain" and scrub("x", None) == "x"


@given(
    key=st.text(
        alphabet=st.characters(blacklist_characters="*", blacklist_categories=("Cc", "Cs", "Zs", "Zl", "Zp")),
        min_size=1,
        max_size=40,
    ),
    pieces=st.lists(st.text(max_size=20), max_size=6),
)
def test_vlm_secret_scrub_leaves_no_key_property(key: str, pieces: list[str]) -> None:
    """Whatever text and nesting surround it, the key does not survive a scrub (a key made of the redaction
    character itself is excluded: no real key is `***`)."""
    s = Secret(key)
    doc: Any = {"k": [key.join(pieces), key, {key: pieces}], "e": key + key}
    assert all(key not in text.replace(REDACTED, "") for text in texts(scrub(doc, s)))


def test_vlm_secret_reader_never_changes_the_key_file(root: Path) -> None:
    """The reader never writes, creates or changes the key file."""
    path = write_key(root, ".secrets/p.key", KEY)
    before = (path.stat().st_mtime_ns, path.read_bytes())
    read(root)
    assert (path.stat().st_mtime_ns, path.read_bytes()) == before
    assert os.listdir(path.parent) == ["p.key"]


@given(
    key=st.text(alphabet="KLMN0123456789-", min_size=4, max_size=30),
    before=st.text(alphabet="abc xyz.", max_size=300),
    after=st.text(alphabet="abc xyz.", max_size=300),
    limit=st.integers(min_value=1, max_value=250),
    echoed=st.integers(min_value=0, max_value=30),
)
def test_vlm_secret_redact_cut_never_leaves_the_key_or_the_start_of_it_property(
    key: str, before: str, after: str, limit: int, echoed: int
) -> None:
    """P1-1: whatever the offset of the key (or of the start of it) in a provider text, the cut text holds neither.

    The key alphabet and the text alphabet are disjoint, so every key character in the result is the key's own."""
    secret = Secret(key)
    text = before + key[: max(1, echoed)] + after if echoed else before + key + after
    out = redact_cut(text, secret, limit)
    assert len(out) <= limit and key not in out
    assert not any(out.endswith(key[:size]) for size in range(1, len(key)))
    assert redact_cut(text, None, limit) == text[:limit]


def test_vlm_secret_a_link_swapped_after_the_check_is_refused(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P4 TOCTOU: the path resolved again after the open must be the same file, still under `.secrets/`."""
    write_key(root, ".secrets/p.key", KEY)
    elsewhere = tmp_path / "other.key"
    elsewhere.write_text(KEY, encoding="utf-8")
    real = fspath.resolve
    calls = {"n": 0}

    def swapped(path: Path) -> Path:
        done: Path = real(path)
        if done.name == "p.key":
            calls["n"] += 1
            if calls["n"] > 1:  # the first resolve is the check; later ones see the swapped link
                return real(elsewhere)
        return done

    monkeypatch.setattr(fspath, "resolve", swapped)
    with pytest.raises(CredentialError, match="under .secrets/") as err:
        read(root)
    assert KEY not in str(err.value) and calls["n"] == 2


def test_vlm_secret_a_different_file_behind_the_same_name_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opened handle must be the file the path names now (replaced between the check and the open)."""
    write_key(root, ".secrets/p.key", KEY)
    monkeypatch.setattr(os.path, "samestat", lambda a, b: False)
    with pytest.raises(CredentialError, match="under .secrets/"):
        read(root)
