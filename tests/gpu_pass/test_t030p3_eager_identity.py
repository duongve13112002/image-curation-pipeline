"""T-030 Part 3: an eager run commits what it committed before the schedule key existed.

The fixture (`t030p3_fixture.py`) runs twice per chain, each in its own process: once on this source tree and once on
the source tree of the commit before the change (`4abaf2a`), with the same test helpers and the same tree. Every
committed state is then compared: the stage hash, the rows of every table, the bytes of every file that holds no
attempt id, and the exported manifest. Attempt ids are random per run and are replaced by a placeholder first.

The "before" tree is not in the repository: `T030_BASELINE_SRC` names a directory that holds the `src` of `4abaf2a`
(built with read-only Git by the task's scratch script). Without it the test is skipped with that reason, never passed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

FIXTURE = Path(__file__).with_name("t030p3_fixture.py")
SRC = Path(__file__).resolve().parents[2] / "src"
BASELINE_ENV = "T030_BASELINE_SRC"
# stages whose input digest binds no attempt id of an earlier stage, so it must be equal across two runs
CONTENT_BOUND = ("decode/", "gpu_pass/")


def _run(chain: str, src: Path, root: Path, *, baseline: bool) -> dict[str, Any]:
    out = root.parent / f"{root.name}.json"
    env = {**os.environ, "PYTHONPATH": str(src), "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    cmd = [sys.executable, "-B", "-X", "faulthandler", str(FIXTURE), chain, str(root), str(out)]
    done = subprocess.run(
        cmd + (["--baseline"] if baseline else []), env=env, capture_output=True, text=True, timeout=900
    )
    assert done.returncode == 0, done.stderr[-4000:]
    return dict(json.loads(out.read_text(encoding="ascii")))


def differences(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Every difference between two dumps of one tree, as text; empty when the runs committed the same."""
    out: list[str] = []
    a, b = before["states"], after["states"]
    out += [f"state only before: {k}" for k in sorted(set(a) - set(b))]
    out += [f"state only after: {k}" for k in sorted(set(b) - set(a))]
    for key in sorted(set(a) & set(b)):
        if a[key]["stage_hash"] != b[key]["stage_hash"]:
            out.append(f"{key}: stage hash {a[key]['stage_hash']} -> {b[key]['stage_hash']}")
        if key.startswith(CONTENT_BOUND) and a[key]["input_digest"] != b[key]["input_digest"]:
            out.append(f"{key}: input digest changed")
        fa, fb = a[key]["files"], b[key]["files"]
        if sorted(fa) != sorted(fb):
            out.append(f"{key}: files {sorted(fa)} -> {sorted(fb)}")
        for name in sorted(set(fa) & set(fb)):
            if fa[name]["rows"] != fb[name]["rows"]:
                out.append(f"{key}/{name}: content changed")
            elif (
                fa[name]["attempt_free"]
                and fb[name]["attempt_free"]
                and fa[name]["bytes"] != fb[name]["bytes"]
            ):
                out.append(f"{key}/{name}: equal rows, other bytes")
    ea, eb = before["exports"], after["exports"]
    if sorted(ea) != sorted(eb):
        out.append(f"exports {sorted(ea)} -> {sorted(eb)}")
    for name in sorted(set(ea) & set(eb)):
        if ea[name]["rows"] != eb[name]["rows"]:
            out.append(f"export {name}: rows changed")
    return out


def counts(doc: dict[str, Any]) -> tuple[int, int, int]:
    files = [f for s in doc["states"].values() for f in s["files"].values()]
    return len(doc["states"]), len(files), sum(f["attempt_free"] for f in files)


@pytest.mark.parametrize(
    ("chain", "stages"),
    [("score", {"decode", "gpu_pass", "dedup_clusters", "flags"}), ("full", {"decisions"})],
)
def test_an_eager_run_commits_the_tables_and_the_manifest_of_the_commit_before_the_key(
    tmp_path_factory: pytest.TempPathFactory, chain: str, stages: set[str]
) -> None:
    base = os.environ.get(BASELINE_ENV)
    if not base or not (Path(base) / "curation").is_dir():
        pytest.skip(f"{BASELINE_ENV} does not name the `src` tree of commit 4abaf2a: nothing to compare with")
    work = tmp_path_factory.mktemp("i")  # short: Windows refuses storage keys past 259 characters
    # one root path for both runs (the decode listing names the root): the first tree is moved away after its dump
    before = _run(chain, Path(base), work / "r", baseline=True)
    (work / "r").rename(work / "before")
    after = _run(chain, SRC, work / "r", baseline=False)
    seen = {key.partition("/")[0] for key in after["states"]}
    assert stages <= seen, sorted(seen)  # the chain really reached its last stage on this tree
    assert (chain == "full") == bool(after["exports"])  # only the full chain exports a manifest
    assert counts(before) == counts(after)
    found = differences(before, after)
    assert not found, "\n".join(found)
    report = os.environ.get("T030_IDENTITY_REPORT")
    if report:  # evidence for the task file: what was compared (states, files, files compared byte for byte)
        with open(report, "a", encoding="ascii") as fh:
            fh.write(f"{chain}: states,files,attempt_free={counts(after)} exports={len(after['exports'])}\n")


def test_the_comparison_sees_a_changed_hash_a_changed_table_and_a_missing_state() -> None:
    entry = {"bytes": "b", "rows": "r", "attempt_free": True, "n": 1}
    doc = {
        "states": {
            "gpu_pass/s1": {"stage_hash": "h", "input_digest": "d", "files": {"scores.parquet": entry}}
        },
        "exports": {"manifest.parquet:main": {"bytes": "b", "rows": "r", "n": 1}},
    }
    assert differences(doc, json.loads(json.dumps(doc))) == []
    for path, value, text in [
        (("states", "gpu_pass/s1", "stage_hash"), "other", "stage hash"),
        (("states", "gpu_pass/s1", "input_digest"), "other", "input digest"),
        (("states", "gpu_pass/s1", "files", "scores.parquet", "rows"), "other", "content changed"),
        (("states", "gpu_pass/s1", "files", "scores.parquet", "bytes"), "other", "other bytes"),
        (("exports", "manifest.parquet:main", "rows"), "other", "rows changed"),
    ]:
        changed = json.loads(json.dumps(doc))
        cur = changed
        for part in path[:-1]:
            cur = cur[part]
        cur[path[-1]] = value
        found = differences(doc, changed)
        assert len(found) == 1 and text in found[0], found
    assert differences(doc, {"states": {}, "exports": {}})[0] == "state only before: gpu_pass/s1"
