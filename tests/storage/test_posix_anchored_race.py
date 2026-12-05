"""Deterministic parent-swap races against every writing primitive of the posix backend (T-ANCHORWRITE).

Check-then-act: a hook runs right after the backend's path check (`local_path`) and swaps the key's parent for a
link to an `outside` directory (a junction on Windows, a symlink on Linux). The old path-based backend then
changes `outside`; the anchored backend must refuse (`AnchorRefused`) and leave `outside` byte-identical.

Act-after-pin: a hook runs right after the anchored pin and tries the same swap. Windows refuses the rename of a
pinned directory; on Linux the rename succeeds and the operation acts in the moved directory, inside the root.

Test-only switch: `CURATION_RACE_OLD_POSIX=<path of an old posix.py>` loads that file instead of the current
backend, to show the check-then-act cases fail on the old bytes (the act-after-pin cases are skipped then).
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest

from curation.storage import anchored
from curation.storage import posix as current_posix
from curation.storage.errors import StorageError
from curation.storage.pool import Counters
from curation.storage.settings import PosixSettings
from storage_helpers import EXAMPLE_FILESYSTEMS

WINDOWS = sys.platform == "win32"


def make_dir_link(link: Path, target: Path) -> None:
    """A junction on Windows (no privilege needed), a symlink on Linux."""
    if WINDOWS:
        import _winapi

        cast(Any, _winapi).CreateJunction(str(target), str(link))  # Windows-only API
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_dir_link(link: Path) -> None:
    """Remove the link itself, never its target."""
    if WINDOWS:
        os.rmdir(link)
    else:
        os.unlink(link)


def snapshot(top: Path) -> dict[str, bytes | str]:
    """Every entry below `top`, no link followed: file bytes, or '<dir>'."""
    found: dict[str, bytes | str] = {}
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for d in dirnames:
            found[os.path.relpath(os.path.join(dirpath, d), top)] = "<dir>"
        for f in filenames:
            found[os.path.relpath(os.path.join(dirpath, f), top)] = Path(dirpath, f).read_bytes()
    return found


OLD_POSIX = os.environ.get("CURATION_RACE_OLD_POSIX")


def _backend_module() -> ModuleType:
    if not OLD_POSIX:
        return current_posix
    spec = importlib.util.spec_from_file_location("curation.storage._race_old_posix", OLD_POSIX)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


posix = _backend_module()

# (operation id, setup inside root/parent and outside, the call) for every primitive that changes the root.
Setup = Callable[[Path, Path], None]
Call = Callable[[Any], object]


def _write(backend: Any, key: str) -> None:
    with backend.open_writer(key) as writer:
        writer.write(b"changed")
        writer.commit()


def _files(*names: str) -> Setup:
    def setup(parent: Path, outside: Path) -> None:
        for name in names:
            (parent / name).write_bytes(b"inside")
            (outside / name).write_bytes(b"outside")

    return setup


def _dirs(*names: str) -> Setup:
    def setup(parent: Path, outside: Path) -> None:
        for name in names:
            (parent / name).mkdir()
            (outside / name).mkdir()

    return setup


CASES: list[tuple[str, Setup, Call]] = [
    ("open_writer_replace", _files("sentinel"), lambda b: _write(b, "parent/sentinel")),
    ("open_writer_mkdir", _files(), lambda b: _write(b, "parent/sub/new")),
    ("create_exclusive", _files(), lambda b: b.create_exclusive("parent/new", b"changed")),
    ("create_if_absent", _files(), lambda b: b.create_if_absent("parent/new", b"changed")),
    ("copy_destination", _files("sentinel", "source"), lambda b: b.copy("source", "parent/sentinel")),
    ("delete", _files("sentinel"), lambda b: b.delete("parent/sentinel")),
    ("retire_record", _files("sentinel"), lambda b: b.retire_record("parent/sentinel")),
    ("remove_empty_dir", _dirs("empty"), lambda b: b.remove_empty_dir("parent/empty")),
]


@pytest.fixture
def race_tree(tmp_path: Path) -> Iterator[tuple[Path, Path, Path, list[Path]]]:
    root, outside = tmp_path / "root", tmp_path / "outside"
    parent = root / "parent"
    parent.mkdir(parents=True)
    outside.mkdir()
    (root / "source").write_bytes(b"changed")
    links: list[Path] = []
    yield root, outside, parent, links
    for link in links:
        if os.path.lexists(link):
            remove_dir_link(link)


def _swap(root: Path, outside: Path, links: list[Path]) -> bool:
    """Rename root/parent away and put a link to `outside` in its place; False when the rename is refused."""
    try:
        (root / "parent").rename(root / "parked")
    except PermissionError:
        return False
    make_dir_link(root / "parent", outside)
    links.append(root / "parent")
    return True


def _new_backend(root: Path) -> Any:
    return posix.PosixBackend(root, PosixSettings(0, 0.0, frozenset(EXAMPLE_FILESYSTEMS)), Counters())


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_swap_after_path_check_never_reaches_outside(
    case: tuple[str, Setup, Call],
    race_tree: tuple[Path, Path, Path, list[Path]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, setup, call = case
    root, outside, parent, links = race_tree
    setup(parent, outside)
    before = snapshot(outside)
    checked = posix.local_path
    swapped: list[bool] = []

    def check_then_swap(*args: Any, **kwargs: Any) -> Path:
        path = checked(*args, **kwargs)
        if not swapped and str(args[1]).startswith("parent/"):
            swapped.append(_swap(root, outside, links))
        return cast(Path, path)

    monkeypatch.setattr(posix, "local_path", check_then_swap)
    refused: BaseException | None = None
    try:
        call(_new_backend(root))
    except StorageError as error:
        refused = error
    assert swapped == [True]
    assert snapshot(outside) == before, "the operation changed a directory outside the storage root"
    assert isinstance(refused, anchored.AnchorRefused), f"expected a refusal, got {refused!r}"


@pytest.mark.skipif(bool(OLD_POSIX), reason="the old path-based backend has no pin to race against")
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_swap_after_pin_never_reaches_outside(
    case: tuple[str, Setup, Call],
    race_tree: tuple[Path, Path, Path, list[Path]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name, setup, call = case
    root, outside, parent, links = race_tree
    setup(parent, outside)
    before = snapshot(outside)
    inside_before = snapshot(parent)
    pinned = anchored.pin
    swapped: list[bool] = []

    def pin_then_swap(
        base: Path, parts: Any = (), *, create: bool = False, filesystems: Any
    ) -> anchored.AnchoredDir:
        directory = pinned(base, parts, create=create, filesystems=filesystems)
        if not swapped and list(parts)[:1] == ["parent"]:
            swapped.append(_swap(root, outside, links))
        return directory

    monkeypatch.setattr(anchored, "pin", pin_then_swap)
    call(_new_backend(root))
    assert swapped == [not WINDOWS], "Windows must refuse to rename a pinned directory"
    assert snapshot(outside) == before, "the operation changed a directory outside the storage root"
    acted_in = root / ("parked" if swapped[0] else "parent")
    assert snapshot(acted_in) != inside_before, f"{name}: the operation did not act inside the root"
