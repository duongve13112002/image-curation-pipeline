"""The synthetic fixture of T-030 Part 3 (test support, not a test): one tree run through the real stages on real
storage, and a dump of everything the run committed, so two runs can be compared table by table.

Two chains, both with LABELLED doubles only where the tests of each stage already use them:

* `score`: real S0/S1, S2 with the model doubles of `gp_doubles` (thread workers), the real S4, S5. The tree holds
  distinct images, the same bytes in two folders (an exact duplicate across shards) and re-encoded copies (near-duplicate
  candidates across shards).
* `full`: the storage-backed chain of `tests/concepts/test_rootfree_chain.py` (S3, a labelled S4 double, S5, S6, the
  S7 queue, S8, S9), which ends in a manifest.

Run as a script it builds one chain under a root and writes the dump as JSON: the eager before-versus-after test runs
it once per source tree (`PYTHONPATH`), so the "before" side is the code of another commit with the same helpers.
`--baseline` drops the profile key that commit does not know (`gpu_pass.schedule`)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_TESTS = Path(__file__).resolve().parents[1]
for _sub in ("", "stages", "gpu_pass", "flags", "dedup", "concepts", "router", "decision", "export"):
    _dir = str(_TESTS / _sub) if _sub else str(_TESTS)
    if _dir not in sys.path:
        sys.path.insert(0, _dir)

# stages whose files hold wall-clock evidence (T-030 Part 1): never compared
VOLATILE_STAGES = ("timing", "timings", "utilization")
# test-only: the action that replaces `watermark_obvious: reject`, so `watermark_p` is late
LATE_OVERRIDE = "review"


def tree() -> dict[str, bytes]:
    from stage_helpers import jpeg

    files = {f"c1/img{i}.jpg": jpeg(seed=i + 1) for i in range(7)}
    # the same bytes: one content, two occurrences, two shards
    files["c2/copy_of_img0.jpg"] = files["c1/img0.jpg"]
    files["c2/near_img1.jpg"] = jpeg(seed=2, quality=70)  # re-encoded copies: near-duplicate candidates
    files["c2/near_img2.jpg"] = jpeg(seed=3, quality=60)
    files["c3/alone.jpg"] = jpeg(seed=40, size=(128, 96))
    return files


def values(root: Path, mode: str = "eager", *, schedule_key: bool = True, **overrides: Any) -> dict[str, Any]:
    """One profile mapping for S2, S4 and S5 (test values). `lazy` also gives the blocks the partition reads and makes
    the watermark filter non-rejecting, so one head is late."""
    from dd_helpers import dd_values
    from gp_helpers import set_in
    from s5_helpers import s5_values

    v = dd_values(root)
    s5 = s5_values(root)
    v["filters"] = s5["filters"]
    v["dedup"]["representative_order"] = s5["dedup"]["representative_order"]
    v["features"] = s5["features"]
    # test-only cuts: the doubles' re-encoded copies are near-duplicates under these (not fitted values)
    # (the crop band of `dd_values`, 0.85, must stay below the near-duplicate cosine and inside the start envelope)
    v["dedup"]["near_dup"] = {
        "phash_hamming_max": 8,
        "sscd_cosine_min": 0.9,
        "start": {"phash_hamming_max": 8, "sscd_cosine_min": 0.8},
    }
    v["filters"]["min_side"]["flag_below"] = 80  # the 96 x 64 images are below it
    v["filters"]["blur"]["threshold"] = 0.5
    if mode == "lazy":
        v["gpu_pass"]["schedule"] = {"mode": "lazy"}
        v["filters"]["watermark"]["actions"]["watermark_obvious"] = LATE_OVERRIDE
        v["export"] = {"remove": {"flags": []}}
    if not schedule_key:
        del v["gpu_pass"]["schedule"]
    for dotted, value in overrides.items():
        set_in(v, dotted, value)
    return v


def early_pass(store: Any, settings: Any, plan: Any, *, launcher: Any = None) -> Any:
    """The early pass of a lazy profile (or the one pass of an eager one) with thread workers and the model doubles."""
    from gp_helpers import run_pass

    return run_pass(store, settings, plan, launcher=launcher)


def late_pass(store: Any, settings: Any, wanted: Any, plan: Any, *, launcher: Any = None) -> Any:
    """The late pass of a lazy profile over the contents in `wanted`, with thread workers and the model doubles."""
    from curation.gpu_pass.run import run_late_pass
    from gp_doubles import factory_for
    from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher

    return run_late_pass(
        store,
        settings,
        wanted,
        run_id="run-g",
        adapter_factory=factory_for(plan),
        launcher=launcher if launcher is not None else ThreadLauncher(),
        probe=FixedProbe(IDLE_GPU),
        sleep=lambda s: None,
    )


def decode_and_early(root: Path, vals: dict[str, Any]) -> Any:
    """S0/S1 and the (early) GPU pass on a fresh root; returns the store."""
    from curation.decode import DecodeSettings
    from curation.gpu_pass import GpuPassSettings
    from gp_doubles import FaultPlan
    from s5_helpers import s5_store
    from stage_helpers import profile_values, run_inline, write_tree

    write_tree(root / "in", tree())
    store = s5_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    log = root / "ev"
    log.mkdir(exist_ok=True)
    early_pass(store, GpuPassSettings.from_values(vals), FaultPlan(str(log)))
    return store


class Lazy:
    """One root under a lazy profile, driven step by step through the real stages (model doubles, thread workers):
    `decode_early`, `dedup`, `election`, `late`, `flags`; `run_all` does them in order. `eager_twin(root)` builds the
    same tree under the eager profile with the same filter values, for comparison."""

    def __init__(self, root: Path, **overrides: Any) -> None:
        from curation.dedup import DedupSettings
        from curation.flags import FlagsSettings
        from curation.gpu_pass import GpuPassSettings
        from gp_doubles import FaultPlan

        self.root = root
        self.vals = values(root, "lazy", **overrides)
        self.gpu = GpuPassSettings.from_values(self.vals)
        self.dedup_settings = DedupSettings.from_values(self.vals)
        self.flags_settings = FlagsSettings.from_values(self.vals)
        (root / "ev").mkdir(parents=True, exist_ok=True)
        self.plan = FaultPlan(str(root / "ev"))
        self.store: Any = None

    def s4(self) -> Any:
        from curation.dedup import current_clusters

        return current_clusters(self.store, self.dedup_settings)

    def decode_early(self) -> Any:
        self.store = decode_and_early(self.root, self.vals)
        return self.store

    def dedup(self) -> Any:
        from curation.dedup import run_dedup

        return run_dedup(self.store, self.dedup_settings)

    def election(self) -> Any:
        from curation.flags import run_lazy_election

        return run_lazy_election(self.store, self.flags_settings, self.s4)

    def late(self, *, launcher: Any = None, plan: Any = None) -> Any:
        from curation.flags.chain import late_wanted

        wanted = late_wanted(self.store, self.flags_settings, self.s4)
        return late_pass(self.store, self.gpu, wanted, plan or self.plan, launcher=launcher)

    def flags(self) -> Any:
        from curation.flags import run_lazy_flags

        return run_lazy_flags(self.store, self.flags_settings, self.s4)

    def run_all(self) -> Lazy:
        self.decode_early()
        self.dedup()
        self.election()
        self.late()
        self.flags()
        return self

    def table(self, stage: str, shard: str, name: str) -> list[dict[str, Any]]:
        state = self.store.read_state(stage, shard)
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
        return list(self.store.read_table(state, key).to_pylist())


def eager_twin(root: Path, **overrides: Any) -> Any:
    """The eager `score` chain on the same tree with the lazy fixture's filter values; returns (store, values)."""
    from curation.dedup import DedupSettings, current_clusters, run_dedup
    from curation.flags import FlagsSettings, run_s5

    both = {"filters.watermark.actions.watermark_obvious": LATE_OVERRIDE, **overrides}
    vals = values(root, **both)
    store = decode_and_early(root, vals)
    dedup = DedupSettings.from_values(vals)
    run_dedup(store, dedup)
    run_s5(store, FlagsSettings.from_values(vals), s4=lambda: current_clusters(store, dedup))
    return store, vals


def score_chain(root: Path, *, schedule_key: bool = True) -> Any:
    """The eager `score` chain: S0/S1, S2, S4, S5."""
    from curation.dedup import DedupSettings, run_dedup
    from curation.flags import FlagsSettings, run_s5

    vals = values(root, schedule_key=schedule_key)
    store = decode_and_early(root, vals)
    dedup = DedupSettings.from_values(vals)
    run_dedup(store, dedup)
    flags = FlagsSettings.from_values(vals)
    if schedule_key:
        from curation.dedup import current_clusters

        run_s5(store, flags, s4=lambda: current_clusters(store, dedup))
    else:
        run_s5(store, flags)  # the pre-schedule baseline has no S4 reader or s4 keyword
    return store


def full_chain(root: Path, *, schedule_key: bool = True) -> Any:
    """S0/S1 to S9 with the chain helper of the T-ROOTFREE tests; the manifest lies under `data/exports`."""
    import gp_helpers

    if not schedule_key:
        original = gp_helpers.gp_values

        def without_key(root: Path, **overrides: Any) -> dict[str, Any]:
            vals = original(root, **overrides)
            vals["gpu_pass"].pop("schedule", None)
            return vals

        gp_helpers.gp_values = without_key  # before the helper modules bind the name
    from test_rootfree_chain import _chain, _nested

    from c_helpers import build_project

    project = build_project(root, _nested())
    _chain(project, baseline=not schedule_key)
    return project.store


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump(root: Path, store: Any) -> dict[str, Any]:
    """Every committed state under `root`: its stage hash, its input digest and, per listed file, a hash of the bytes
    and (Parquet) of the rows. Attempt ids are random per run, so every occurrence is replaced by a placeholder first;
    what then differs between two runs of one tree is a difference of the code."""
    import pyarrow.parquet as pq

    states = []
    for path in sorted(root.rglob("registry/state/*/*.json")):
        stage, shard = path.parent.name, path.name[: -len(".json")]
        if stage.startswith(VOLATILE_STAGES):
            continue
        state = store.read_state(stage, shard)
        if state is not None:
            states.append((stage, shard, state))
    # an input digest of a later stage binds the attempt ids before it (S9 writes its own into `report.json`), so it
    # is as random as they are; the digests themselves are compared as state fields where they are content-bound
    random_ids = {st.attempt_id for _, _, st in states} | {st.input_digest for _, _, st in states}
    attempts = sorted(random_ids, key=len, reverse=True)

    def plain(text: str) -> str:
        for a in attempts:
            text = text.replace(a, "<attempt>")
        return text

    out: dict[str, Any] = {}
    for stage, shard, state in states:
        files: dict[str, Any] = {}
        for f in state.files:
            name = f.key.rpartition("/")[2]
            raw = store.read_listed(state, f.key)
            entry: dict[str, Any] = {"bytes": _sha(raw)}
            if name.endswith(".parquet"):
                rows = store.read_table(state, f.key).to_pylist()
                text = json.dumps(rows, sort_keys=True, default=repr)
                entry["n"] = len(rows)
            else:
                text = raw.decode("latin-1")
            entry["rows"] = _sha(plain(text).encode("latin-1", errors="backslashreplace"))
            entry["attempt_free"] = plain(text) == text  # then the bytes themselves must be equal across runs
            files[name] = entry
        out[f"{stage}/{shard}"] = {
            "stage_hash": state.stage_hash,
            "input_digest": state.input_digest,
            "files": files,
        }
    exports: dict[str, Any] = {}
    for path in sorted(root.rglob("exports/**/*.parquet")):
        rows = pq.read_table(path).to_pylist()
        exports[path.name + ":" + path.parent.name] = {
            "bytes": _sha(path.read_bytes()),
            "rows": _sha(plain(json.dumps(rows, sort_keys=True, default=repr)).encode()),
            "n": len(rows),
        }
    return {"states": out, "exports": exports}


FIXED_MTIME_NS = 1_700_000_000_000_000_000  # test-only: the one mtime of every input file of a script run


def pin_tree_times() -> None:
    """The decode listing binds each file's mtime, so two runs of one tree differ in every decode digest unless the
    files carry the same time: every tree the helpers write gets one fixed mtime. Called before a helper module binds
    `write_tree` (script runs only)."""
    import os

    import stage_helpers

    original = stage_helpers.write_tree

    def write_tree(base: Path, files: dict[str, bytes]) -> None:
        original(base, files)
        for name in files:
            os.utime(base / name, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))

    stage_helpers.write_tree = write_tree


def main(argv: list[str]) -> int:
    chain, root, out = argv[0], Path(argv[1]), Path(argv[2])
    schedule_key = "--baseline" not in argv
    root.mkdir(parents=True, exist_ok=True)
    pin_tree_times()
    build = {"score": score_chain, "full": full_chain}[chain]
    store = build(root, schedule_key=schedule_key)
    out.write_text(json.dumps(dump(root, store), sort_keys=True, indent=1), encoding="ascii")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
