"""The fixtures' project roots stay short enough for the Windows 259-character key limit on any runner (CI run 44593822473).

TEST-ONLY: the corpus is the tiny synthetic one; the Windows limit is checked with the storage layer's own
`check_windows_length` on text, so the proof does not depend on the host operating system.
"""

from __future__ import annotations

from pathlib import PureWindowsPath

import pytest

from curation.storage.errors import StorageKeyError
from curation.storage.keys import WINDOWS_MAX_PATH_CHARS, check_windows_length
from curation.storage.posix import TEMP_SUFFIX_CHARS
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.spec import spec_from_mapping
from experiments.e2elarge.tiny_corpus import (
    REPO,
    SHORT_BASE,
    SHORT_ROOTS,
    make_project,
    remove_short_roots,
    short_project_root,
    tiny_values,
)

# Checkout and old pytest base of the CI Windows runner. The checkout is the default workspace of GitHub Actions on
# windows-latest (assumption); it gives 267 characters (94 root, separator, 134 key path, 38 temporary suffix) against the 266 of the log, and the base is
# `--basetemp .tmp/ci/<tree>` of ci.yml with an xdist worker folder and a `mktemp` name.
CI_CHECKOUT = r"D:\a\image-curation-pipeline\image-curation-pipeline"
CI_OLD_ROOT = CI_CHECKOUT + r"\.tmp\ci\experiments-e2elarge\popen-gw0\p0"
MARGIN_CHARS = 10  # test-only: room kept below the limit for a longer runner path


def test_the_short_root_is_a_project_local_folder_independent_of_the_pytest_base() -> None:
    root = short_project_root()
    assert root.parent == SHORT_BASE
    assert SHORT_BASE == REPO / ".tmp" / "e2e"
    assert root.is_dir()
    assert len(root.name) <= 8


def test_the_cleanup_removes_the_roots_it_is_given_and_nothing_else() -> None:
    mine = short_project_root()
    (mine / "f.txt").write_text("x", encoding="utf-8")
    other = short_project_root()  # a root another fixture still uses: not named, so it stays
    remove_short_roots([mine])
    assert not mine.exists()
    assert other.is_dir()
    assert mine not in SHORT_ROOTS
    assert other in SHORT_ROOTS
    assert SHORT_BASE.is_dir()  # not empty, so the base stays


def test_the_longest_key_path_of_a_built_fixture_fits_the_ci_runner_with_a_margin() -> None:
    root = short_project_root()
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    build_corpus(spec, log=lambda s: None)
    longest = max((p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()), key=len)
    ci_root = PureWindowsPath(CI_CHECKOUT) / SHORT_BASE.relative_to(REPO).as_posix() / ("x" * len(root.name))
    # the same root on the runner, then the longest file of the fixture and the temporary-name reserve
    path_text = str(ci_root / PureWindowsPath(longest))
    check_windows_length(path_text, TEMP_SUFFIX_CHARS + MARGIN_CHARS, longest)
    assert len(path_text) + TEMP_SUFFIX_CHARS + MARGIN_CHARS <= WINDOWS_MAX_PATH_CHARS


def test_the_old_pytest_base_of_the_ci_runner_overflowed_the_same_key_path() -> None:
    """The regression itself: the longest file name a fixture makes, under the runner's old base, is refused."""
    longest = (
        "o/key/calibration/shards/"
        + "a" * 32
        + "/ground_truth/"
        + "b" * 32
        + "/ground_truth_scenarios.parquet"
    )
    with pytest.raises(StorageKeyError, match="over the Windows limit"):
        check_windows_length(
            str(PureWindowsPath(CI_OLD_ROOT) / PureWindowsPath(longest)), TEMP_SUFFIX_CHARS, longest
        )
