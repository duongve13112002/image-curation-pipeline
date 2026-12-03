"""The pass as a whole: listing and exclusion, shard partition, one read and one decode, resume, killed shard, two
writers of one shard, thumbnail read-back, determinism, unreadable files."""

from __future__ import annotations

import hashlib
import io
import itertools
import os
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import stage_helpers as h
from curation.decode import STAGE, analyse, features, read_thumbnail, run_decode_pass, thumbs
from curation.decode import listing as listing_mod
from curation.decode.listing import Entry, list_source, plan_shards
from curation.decode.reading import read_and_hash
from curation.storage import ObjectInfo, Page, Storage, StorageError, StorageKeyError, StorageSettings
from curation.storage import posix as posix_mod
from curation.storage.keys import validate_input_key_posix

HERE = Path(__file__).resolve().parent


def make_ten(inp: Path) -> dict[str, bytes]:
    files = {f"f{i:02d}.png": h.png(i, size=(40 + i, 30)) for i in range(10)}
    h.write_tree(inp, files)
    return files


# ---- listing, exclusion, partition ------------------------------------------------------------------------------------
def list_paths(store: Storage, settings: Any, spec_index: int = 0) -> list[str]:
    spec = settings.sources[spec_index]
    return [e.relative_path for e in list_source(store.input_view(spec.root), spec, settings)]


def test_concept_files_are_never_listed(root: Path, inp: Path, store: Storage) -> None:
    h.write_tree(
        inp,
        {
            "a/info.txt": b"x",
            "a/1.png": h.png(1),
            "info.txt": b"x",
            "mapping.csv": b"a,b",
            "b/mapping.csv": b"y",
            "b/2.png": h.png(2),
        },
    )
    settings = h.settings_of(h.profile_values(root, inp))
    # info.txt by name in every folder; the auto-named CSV only at the source root (b/mapping.csv is an ordinary file)
    assert list_paths(store, settings) == ["a/1.png", "b/2.png", "b/mapping.csv"]
    off = h.settings_of(h.override(h.profile_values(root, inp), "input.listing.exclude_concept_files", False))
    assert "info.txt" in list_paths(store, off) and "mapping.csv" in list_paths(store, off)
    free = h.settings_of(h.profile_values(root, inp, concept_csv=None))
    assert "mapping.csv" in list_paths(store, free) and "info.txt" not in list_paths(store, free)
    explicit = h.settings_of(h.profile_values(root, inp, concept_csv="b/mapping.csv"))
    assert "b/mapping.csv" not in list_paths(store, explicit) and "mapping.csv" in list_paths(store, explicit)


def test_unicode_and_odd_names_are_kept_verbatim(root: Path, inp: Path, store: Storage) -> None:
    names = ["Áo bà ba/ảnh đẹp.png", "日本語/写真 1.png", "a b/c#d.png", "dots.in.name.v2.png"]
    h.write_tree(inp, {n: h.png(i) for i, n in enumerate(names)})
    report = h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    frows, _ = h.read_all(store, report)
    assert sorted(r["relative_path"] for r in frows) == sorted(names)
    assert {r["relative_path"]: r["folder"] for r in frows}["Áo bà ba/ảnh đẹp.png"] == "Áo bà ba"


@given(
    st.lists(st.text(alphabet="abAB/ .", min_size=1, max_size=6), min_size=0, max_size=40, unique=True),
    st.integers(min_value=1, max_value=9),
)
def test_every_entry_lands_in_exactly_one_stable_shard(paths: list[str], size: int) -> None:
    entries = [Entry(p, i, float(i)) for i, p in enumerate(paths)]
    first = list(plan_shards("s", entries, size))
    again = list(plan_shards("s", iter(entries), size))
    assert [p.shard_id for p in first] == [p.shard_id for p in again] and [p.digest for p in first] == [
        p.digest for p in again
    ]
    flat = [e for p in first for e in p.entries]
    assert flat == entries  # every entry once, in listing order
    assert all(len(p.entries) == size for p in first[:-1]) and all(1 <= len(p.entries) <= size for p in first)
    assert len({p.shard_id for p in first}) == len(first)
    assert {p.shard_id for p in plan_shards("other", entries, size)}.isdisjoint(
        {p.shard_id for p in first}
    ) or not entries


def test_a_changed_file_changes_only_its_shard_digest() -> None:
    entries = [Entry(f"{i}.png", 10, 1.0) for i in range(8)]
    base = list(plan_shards("s", entries, 4))
    changed = list(plan_shards("s", [*entries[:5], Entry("5.png", 11, 1.0), *entries[6:]], 4))
    assert base[0].digest == changed[0].digest and base[1].digest != changed[1].digest
    assert [p.shard_id for p in base] == [p.shard_id for p in changed]


def test_listing_is_streamed_not_collected(root: Path, inp: Path) -> None:
    produced: Counter[str] = Counter()

    class Lazy:
        def list_pages(self, prefix: str) -> Iterator[Page]:
            for page in range(
                1000
            ):  # a million-file root would look like this: pages of 1000, never all held
                produced["pages"] += 1
                yield Page(tuple(ObjectInfo(f"{page:04d}/{i}.png", 1, 1.0) for i in range(5)), "more")

    settings = h.settings_of(h.profile_values(root, inp))
    stream = list_source(Lazy(), settings.sources[0], settings)  # type: ignore[arg-type]
    shards = list(itertools.islice(plan_shards("s", stream, 4), 3))
    assert len(shards) == 3 and produced["pages"] <= 4  # only what three shards needed was pulled


# ---- one read, one decode ----------------------------------------------------------------------------------------------
class CountingView:
    """TEST DOUBLE: wraps a ReadOnlyView and counts storage reads per key (reads are ranged and bounded)."""

    def __init__(self, inner: Any, reads: Counter[str]) -> None:
        self._inner, self._reads = inner, reads

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        if offset == 0:  # one pass over a file starts at offset 0 exactly once
            self._reads[key] += 1
        data: bytes = self._inner.read_range(key, offset, length)
        return data

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def test_each_file_is_read_once_and_decoded_at_most_once(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    jpg = h.jpeg(1)
    h.write_tree(
        inp, {"a.jpg": jpg, "b.jpg": jpg, "c.png": h.png(2), "d.txt": b"not an image" * 10, "e.png": h.png(3)}
    )
    reads: Counter[str] = Counter()
    real_view = store.input_view
    monkeypatch.setattr(
        store, "input_view", lambda loc, **kw: CountingView(real_view(loc, **kw), reads)
    )  # TEST DOUBLE around the read
    decodes: Counter[int] = Counter()
    lock = threading.Lock()
    real_decode = analyse.decode_pixels

    def counting(im: Image.Image) -> Image.Image:  # TEST DOUBLE around the decoder entry
        with lock:
            decodes[0] += 1
        return real_decode(im)

    monkeypatch.setattr(analyse, "decode_pixels", counting)
    report = h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    assert dict(reads) == {"a.jpg": 1, "b.jpg": 1, "c.png": 1, "d.txt": 1, "e.png": 1}
    assert decodes[0] == 3  # a.jpg and b.jpg share one decode; the text file never reaches a pixel decode
    frows, grows = h.read_all(store, report)
    assert len(frows) == 5 and len(grows) == 3
    rows = h.by_path(frows)
    assert (
        rows["a.jpg"]["content_id"] == rows["b.jpg"]["content_id"]
        and rows["a.jpg"]["status"] == rows["b.jpg"]["status"] == "ok"
    )


# ---- resume, determinism -----------------------------------------------------------------------------------------------
def test_rerun_skips_finished_shards_and_tables_are_byte_identical(
    root: Path, inp: Path, store: Storage
) -> None:
    make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    first = h.run_inline(store, settings)
    assert len(first.shards) == 3 and first.skipped == 0
    bytes_first = h.committed_bytes(store, first)
    attempts = {s.shard_id: store.read_state(STAGE, s.shard_id).attempt_id for s in first.shards}  # type: ignore[union-attr]
    second = h.run_inline(store, settings)
    assert second.skipped == 3 and {s.resume_reason for s in second.shards} == {"done"}
    assert {s.shard_id: store.read_state(STAGE, s.shard_id).attempt_id for s in second.shards} == attempts  # type: ignore[union-attr]
    # same profile and input in a second data root: byte-identical tables, thumbnails and metadata
    root2 = root.parent / "p2"
    root2.mkdir()
    block = h.storage_block(root2)
    store2 = Storage.open(
        StorageSettings.from_values(block, teardown_timeout_s=5, resume=True),
        root2,
        "run-2",
        sleep=lambda s: None,
    )
    try:
        third = h.run_inline(store2, settings)
        assert h.committed_bytes(store2, third) == bytes_first
    finally:
        store2.close()


def test_resume_false_redoes_everything_with_the_same_bytes(root: Path, inp: Path) -> None:
    make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    store = h.open_store(root, resume=False)
    try:
        first = h.run_inline(store, settings)
        again = h.run_inline(store, settings)
        assert again.skipped == 0 and {s.resume_reason for s in again.shards} == {"resume_disabled"}
        assert h.committed_bytes(store, again) == h.committed_bytes(store, first)
    finally:
        store.close()


def test_a_changed_input_file_redoes_only_its_shard(root: Path, inp: Path, store: Storage) -> None:
    files = make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    h.run_inline(store, settings)
    (inp / "f09.png").write_bytes(files["f09.png"] + b"\x00")  # last shard (f08, f09)
    again = h.run_inline(store, settings)
    assert sorted(s.skipped for s in again.shards) == [False, True, True]
    redone = next(s for s in again.shards if not s.skipped)
    assert redone.resume_reason == "input_digest_mismatch"


def test_a_changed_setting_redoes_every_shard(root: Path, inp: Path, store: Storage) -> None:
    make_ten(inp)
    values = h.profile_values(root, inp)
    h.run_inline(store, h.settings_of(values))
    again = h.run_inline(store, h.settings_of(h.override(values, "paths.thumb_jpeg_quality", 60)))
    assert again.skipped == 0 and {s.resume_reason for s in again.shards} == {"stage_hash_mismatch"}


def test_prefetch_and_read_pool_sizes_do_not_change_the_result(root: Path, inp: Path, store: Storage) -> None:
    make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    reference = h.committed_bytes(store, h.run_inline(store, settings))
    for prefetch, reads in ((1, 1), (3, 2)):
        root2 = root.parent / f"p{prefetch}"
        root2.mkdir()
        block = h.storage_block(root2)
        block["read"].update({"prefetch_shards": prefetch, "parallel_reads": reads})
        other = Storage.open(
            StorageSettings.from_values(block, teardown_timeout_s=5, resume=True),
            root2,
            "run-x",
            sleep=lambda s: None,
        )
        try:
            assert h.committed_bytes(other, h.run_inline(other, settings)) == reference
        finally:
            other.close()


def test_killed_shard_leaves_nothing_finished_and_a_rerun_completes(root: Path, inp: Path) -> None:
    make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", str(HERE / "crash_child.py"), str(root), str(inp), "f05.png"],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "PYTHONPATH": str(HERE.parents[1] / "src")},
    )
    assert done.returncode == 9, done.stderr[-500:]
    store = h.open_store(root)
    try:
        plans = list(
            plan_shards(
                "main",
                list_source(store.input_view(str(inp)), settings.sources[0], settings),
                settings.shard_size,
                root_identity=str(inp.resolve()),
            )
        )
        from curation.decode import stage_hash_of

        verdicts = [store.resume_check(STAGE, p.shard_id, stage_hash_of(settings), p.digest) for p in plans]
        assert [v.done for v in verdicts] == [
            True,
            False,
            False,
        ]  # shard 1 finished before the death; the killed one did not
        assert verdicts[1].reason == "no_state_file" and store.read_state(STAGE, plans[1].shard_id) is None
        report = h.run_inline(store, settings)
        assert [s.skipped for s in sorted(report.shards, key=lambda s: s.shard_id)].count(True) == 1
        root2 = root.parent / "ref"
        root2.mkdir()
        ref_store = Storage.open(
            StorageSettings.from_values(h.storage_block(root2), teardown_timeout_s=5, resume=True),
            root2,
            "ref",
            sleep=lambda s: None,
        )
        try:
            assert h.committed_bytes(store, report) == h.committed_bytes(
                ref_store, h.run_inline(ref_store, settings)
            )
        finally:
            ref_store.close()
    finally:
        store.close()


def flaky(real: Any, failures: int, calls: list[int]) -> Any:
    """Wrap a storage call so its first `failures` calls raise the Windows `PermissionError` of a state file that another
    writer is replacing (labelled fault injection)."""

    def call(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) <= failures:
            raise PermissionError(13, "state file busy")
        return real(*args, **kwargs)

    return call


def sharing_violations(per_read: int) -> Any:
    """A replacement for `open` inside the posix backend (labelled fault injection BELOW the layer): every thread's read of
    a state file (`*.json`) fails `per_read` times with the Windows `PermissionError` of a file that another writer is
    replacing, then succeeds. Every other file opens normally."""
    state = threading.local()

    def fake_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path).endswith(".json"):
            done = getattr(state, "failed", 0)
            if done < per_read:
                state.failed = done + 1
                raise PermissionError(13, "state file busy")
            state.failed = 0
        return open(path, *args, **kwargs)

    return fake_open


def test_the_layers_read_retry_absorbs_a_state_file_refused_during_a_replace(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 8 (T-007a): the pass has no retry of its own for state-file reads; the layer's `PosixBackend.read` retries
    (docs/note/N126). The backend's retry is forced on, so the line taken is the same on Windows and Linux (on Linux
    it is off by default: no sharing violation exists there)."""
    make_ten(inp)
    settings = h.settings_of(h.profile_values(root, inp))
    store = h.open_store(root)
    try:
        first = h.run_inline(
            store, settings
        )  # first run: commits, then the sweep reads each fresh state file
        assert isinstance(store.backend, posix_mod.PosixBackend)
        store.backend._retry_permission = True  # TEST: force the layer's retry on every platform
        monkeypatch.setattr(posix_mod, "open", sharing_violations(2), raising=False)
        again = h.run_inline(store, settings)  # second run: resume_check and the index check read state files
        monkeypatch.undo()
        assert again.skipped == len(again.shards) == len(first.shards) and again.statuses == Counter()
        assert store.counters.snapshot()["posix.read.retries"] >= 2 * len(again.shards)
        assert store.counters.snapshot().get("posix.read.retries_exhausted", 0) == 0
    finally:
        monkeypatch.undo()
        store.close()


def test_a_sweep_that_keeps_failing_is_reported_and_never_fails_a_committed_shard(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_ten(inp)
    settings = h.settings_of(h.override(h.profile_values(root, inp), "runtime.retry_limit", 1))
    calls: list[int] = []
    monkeypatch.setattr(store, "sweep_orphans", flaky(store.sweep_orphans, 10**6, calls))
    report = h.run_inline(store, settings)
    assert report.statuses == Counter(ok=10)
    # one try per shard and one per index shard (image and reference index, T-REFINFO B1): no retry of ours
    assert len(calls) == len(report.shards) + 2
    assert all(s.sweep_note.startswith("sweep failed") for s in report.shards)
    assert report.index_notes["main"].startswith("sweep failed")  # reported, the finished pass is not failed
    assert report.reference_index_notes["main"].startswith("sweep failed")
    monkeypatch.undo()
    assert h.run_inline(store, settings).skipped == len(
        report.shards
    )  # every shard was committed: a rerun skips all


def test_a_permission_error_that_reaches_the_pass_is_not_retried_by_the_pass(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What reaches the stage after the layer's retries are used up is a real refusal: it is raised at once, with
    `runtime.retry_limit` (read retries of the INPUT files) left out of it."""
    make_ten(inp)
    settings = h.settings_of(h.override(h.profile_values(root, inp), "runtime.retry_limit", 5))
    calls: list[int] = []
    monkeypatch.setattr(store, "resume_check", flaky(store.resume_check, 10**6, calls))
    with pytest.raises(PermissionError):
        h.run_inline(store, settings)
    assert 1 <= len(calls) <= store.settings.read.prefetch_shards  # one call per consumer thread, never six


def test_two_writers_of_one_shard_end_with_one_committed_result(root: Path, inp: Path) -> None:
    make_ten(inp)
    settings = h.settings_of(h.override(h.profile_values(root, inp), "runtime.retry_limit", 20))
    block = h.storage_block(root)
    block["posix"]["replace_retries"] = {
        "max": 40,
        "backoff_s": 0.01,
    }  # Windows refuses a replace while another handle is open
    stores = [
        Storage.open(
            StorageSettings.from_values(block, teardown_timeout_s=5, resume=False), root, f"writer-{n}"
        )
        for n in (1, 2)
    ]
    gate = threading.Barrier(2)
    reports: list[Any] = [None, None]
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            gate.wait(timeout=30)
            reports[n] = h.run_inline(stores[n], settings)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in (0, 1)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=120)
        assert not errors and all(r is not None for r in reports)
        final = stores[0]
        for s in reports[0].shards:
            state = final.read_state(STAGE, s.shard_id)
            assert state is not None and final.verify_shard(state).ok
            # exactly one writer's complete list: the state names one attempt and the layer holds no lock of ours
            assert len({f.key.split("/")[-2] for f in state.files}) == 1
        root2 = root.parent / "ref"
        root2.mkdir()
        ref = Storage.open(
            StorageSettings.from_values(h.storage_block(root2), teardown_timeout_s=5, resume=True),
            root2,
            "ref",
            sleep=lambda s: None,
        )
        try:
            assert h.committed_bytes(final, reports[0]) == h.committed_bytes(ref, h.run_inline(ref, settings))
        finally:
            ref.close()
    finally:
        for s in stores:
            s.close()


# ---- thumbnails -------------------------------------------------------------------------------------------------------
def test_storage_write_shard_target_cuts_the_thumbnail_archives(root: Path, inp: Path) -> None:
    """`storage.write.shard_target_mb` (1, the smallest) rolls the tar of one shard into several files, and every
    thumbnail still reads back through its `thumb_shard` and `thumb_offset`."""
    h.write_tree(inp, {f"n{i}.png": h.encode(h.noise(800, 800, seed=i), "PNG") for i in range(6)})
    values = h.override(h.profile_values(root, inp), "paths.thumb_long_side", 640)
    values = h.override(values, "runtime.shard_size", 100)
    values = h.override(values, "integrity.max_image_pixels", 10_000_000)  # 800 x 800 stays decodable
    block = h.storage_block(root)
    block["write"]["shard_target_mb"] = 1
    store = Storage.open(
        StorageSettings.from_values(block, teardown_timeout_s=5, resume=True),
        root,
        "run-t",
        sleep=lambda s: None,
    )
    try:
        # a real pool: the limit differs from the one the OpenCV guard holds in this process, and a spawned worker reads
        # its own (platform independent: spawn is used on Linux too)
        report = run_decode_pass(store, h.settings_of(values))
        _, grows = h.read_all(store, report)
        tars = {g["thumb_shard"] for g in grows}
        assert len(report.shards) == 1 and len(tars) >= 2
        assert all(len(read_thumbnail(store, g["thumb_shard"], g["thumb_offset"])[1]) > 0 for g in grows)
    finally:
        store.close()


def test_storage_read_chunk_size_does_not_change_the_hash_of_an_over_cap_file(
    root: Path, inp: Path, store: Storage
) -> None:
    """A file above `integrity.max_file_bytes` is hashed in `storage.read.range_read_mb` chunks (1 MB here): a 2.5 MB
    file crosses two chunk boundaries and its `content_id` is still the SHA-256 of its bytes."""
    data = bytes(range(256)) * (2_500_000 // 256)
    h.write_tree(inp, {"big.bin": data})
    values = h.override(h.profile_values(root, inp), "integrity.max_file_bytes", 1000)
    report = h.run_inline(store, h.settings_of(values))
    frows, grows = h.read_all(store, report)
    assert frows[0]["problem"] == "over_byte_cap" and grows == []
    assert frows[0]["content_id"] == "sha256:" + hashlib.sha256(data).hexdigest()


def test_thumbnail_reads_back_by_shard_and_offset(root: Path, inp: Path, store: Storage) -> None:
    h.write_tree(
        inp,
        {
            "big.png": h.png(1, size=(300, 200)),
            "small.png": h.png(2, size=(30, 20)),
            "tall.png": h.png(3, size=(100, 400)),
        },
    )
    report = h.run_inline(store, h.settings_of(h.profile_values(root, inp)))  # thumb_long_side 64, quality 90
    frows, grows = h.read_all(store, report)
    by_cid = {r["content_id"]: r for r in frows}
    seen = {}
    for feat in grows:
        cid = feat["content_id"]
        name, data = read_thumbnail(store, feat["thumb_shard"], feat["thumb_offset"])
        assert name == cid.split(":", 1)[1] + ".jpg"
        im = Image.open(io.BytesIO(data))
        seen[by_cid[cid]["relative_path"]] = im.size
        assert features.jpeg_quality_estimate(h.quantization(im)) == pytest.approx(90, abs=1.0)
    assert seen == {"big.png": (64, 43), "small.png": (30, 20), "tall.png": (16, 64)}


def test_thumbnail_encoder_choices_reach_the_stored_thumbnails(root: Path, inp: Path, store: Storage) -> None:
    """`paths.thumb_resample` and `paths.thumb_jpeg_subsampling` change the bytes of the thumbnail the pass stores."""
    from PIL import JpegImagePlugin

    h.write_tree(inp, {"a.png": h.png(1, size=(300, 200))})
    stored: dict[str, bytes] = {}
    for label, key, value in (
        ("default", "paths.thumb_resample", "BILINEAR"),
        ("lanczos", "paths.thumb_resample", "LANCZOS"),
        ("full_chroma", "paths.thumb_jpeg_subsampling", "4:4:4"),
    ):
        settings = h.settings_of(h.override(h.profile_values(root, inp), key, value))
        _, grows = h.read_all(store, h.run_inline(store, settings))
        stored[label] = read_thumbnail(store, grows[0]["thumb_shard"], grows[0]["thumb_offset"])[1]
    assert len(set(stored.values())) == 3
    sampling = {k: JpegImagePlugin.get_sampling(Image.open(io.BytesIO(v))) for k, v in stored.items()}
    assert sampling == {"default": 2, "lanczos": 2, "full_chroma": 0}


def test_the_thumb_resample_key_also_drives_the_working_size_features_and_the_stage_hash(
    root: Path, inp: Path, store: Storage
) -> None:
    """D-N6 (T-007a): one key, documented as such. The sharpness and tone features are measured on the working-size image,
    which is resized with `paths.thumb_resample`: a different filter gives other values and another stage hash."""
    h.write_tree(
        inp, {"a.png": h.png(1, size=(300, 200))}
    )  # 300 px long side, working size 48: a real downscale
    seen: dict[str, tuple[float, float, str]] = {}
    for name in ("BILINEAR", "LANCZOS"):
        settings = h.settings_of(h.override(h.profile_values(root, inp), "paths.thumb_resample", name))
        report = h.run_inline(store, settings)
        _, grows = h.read_all(store, report)
        seen[name] = (grows[0]["blur_lap"], grows[0]["entropy"], report.stage_hash)
    assert seen["BILINEAR"][:2] != seen["LANCZOS"][:2]
    assert seen["BILINEAR"][2] != seen["LANCZOS"][2]


def test_a_member_is_read_with_two_ranged_reads_not_a_scan() -> None:
    payload = {f"{i}.jpg": bytes([i]) * (900 + i) for i in range(5)}
    blob = io.BytesIO()

    class Sink:
        def write(self, data: bytes, /) -> int:
            return blob.write(data)

    from contextlib import contextmanager

    @contextmanager
    def opener(name: str) -> Iterator[Sink]:
        yield Sink()

    offsets = {}
    with thumbs.TarShardWriter(opener, "t", 10_000_000) as tar:
        for name, data in payload.items():
            offsets[name] = tar.add(name, data)[1]
    raw: bytes = blob.getvalue()
    calls: list[tuple[int, int]] = []

    def read_range(offset: int, length: int) -> bytes:
        calls.append((offset, length))
        return raw[offset : offset + length]

    name, data = thumbs.read_member(read_range, offsets["3.jpg"])
    assert (name, data) == ("3.jpg", payload["3.jpg"]) and calls == [
        (offsets["3.jpg"], 512),
        (offsets["3.jpg"] + 512, 903),
    ]


def test_tar_rolls_over_at_the_target_and_every_archive_is_valid(tmp_path: Path) -> None:
    import tarfile
    from contextlib import contextmanager

    files: dict[str, Any] = {}

    @contextmanager
    def opener(name: str) -> Iterator[Any]:
        handle = open(tmp_path / name, "wb")
        files[name] = handle
        try:
            yield handle
        finally:
            handle.close()

    with thumbs.TarShardWriter(opener, "thumbs", 6000) as tar:
        placed = [tar.add(f"{i}.jpg", bytes([i]) * 1000) for i in range(8)]
        big = tar.add("big.jpg", b"x" * 20000)  # larger than the target: a file of its own
    names = sorted({p[0] for p in placed} | {big[0]})
    assert len(names) >= 3 and names == sorted(files)
    total = 0
    for name in names:
        with tarfile.open(tmp_path / name) as tf:
            total += len(tf.getmembers())
            assert (tmp_path / name).stat().st_size < 6000 + 2 * 512 + 20000
    assert total == 9


# ---- files the pass cannot read -------------------------------------------------------------------------------------------
class FailingView:
    """TEST DOUBLE: a view whose reads fail the way the test says."""

    def __init__(self, error: Exception, fail_times: int) -> None:
        self.error, self.left, self.calls = error, fail_times, 0

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        self.calls += 1
        if self.left > 0:
            self.left -= 1
            raise self.error
        return h.png(1)[offset : offset + length]


def test_key_the_layer_refuses_is_recorded_not_dropped(root: Path, inp: Path) -> None:
    settings = h.settings_of(h.profile_values(root, inp))
    view = FailingView(StorageKeyError("component has a forbidden character"), 10)
    got = read_and_hash(view, Entry("a?b.png", 3, 1.0), settings, 1024)  # type: ignore[arg-type]
    assert (got.problem, got.content_id, got.data) == (
        "key_refused",
        None,
        None,
    ) and view.calls == 1  # no retry


def test_read_error_is_retried_up_to_retry_limit_then_recorded(root: Path, inp: Path) -> None:
    settings = h.settings_of(h.profile_values(root, inp))  # retry_limit 1: two attempts
    view = FailingView(StorageError("boom"), 10)
    got = read_and_hash(view, Entry("a.png", 3, 1.0), settings, 1024)  # type: ignore[arg-type]
    assert (got.problem, view.calls) == ("read_failed", 2)
    healed = FailingView(OSError("blip"), 1)
    assert read_and_hash(healed, Entry("a.png", 3, 1.0), settings, 1024).problem is None  # type: ignore[arg-type]


def test_unreadable_files_become_unprocessed_rows(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.write_tree(inp, {"a.png": h.png(1), "b.png": h.png(2), "c.png": h.png(3)})
    real = store.input_view

    class Flaky:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def read_range(self, key: str, offset: int, length: int) -> bytes:
            if key == "b.png":
                raise StorageError("gone")
            data: bytes = self._inner.read_range(key, offset, length)
            return data

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    monkeypatch.setattr(store, "input_view", lambda loc, **kw: Flaky(real(loc, **kw)))  # TEST DOUBLE
    frows, grows = h.read_all(store, h.run_inline(store, h.settings_of(h.profile_values(root, inp))))
    rows = h.by_path(frows)
    assert (rows["b.png"]["status"], rows["b.png"]["problem"], rows["b.png"]["content_id"]) == (
        "unprocessed",
        "read_failed",
        None,
    )
    assert rows["a.png"]["status"] == rows["c.png"]["status"] == "ok" and len(grows) == 2


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot create a file name with these characters")
def test_a_linux_file_name_with_unusual_characters_is_listed_decoded_and_ok(
    root: Path, inp: Path, store: Storage
) -> None:
    """Decision 108: a Linux input root accepts every name the file system holds (`keys.validate_input_key_posix`
    applies the Windows portability rules on Windows only), so these files are listed, read and decoded like `ok.png`.
    Runs on Linux only: the next CI run proves it (it ran red in CI window 10 while it still asserted the old refusal)."""
    h.write_tree(inp, {"what?.png": h.png(1), "a:b.png": h.png(3), "ok.png": h.png(2)})
    frows, _ = h.read_all(store, h.run_inline(store, h.settings_of(h.profile_values(root, inp))))
    rows = h.by_path(frows)
    assert sorted(rows) == ["a:b.png", "ok.png", "what?.png"]
    for name in rows:
        assert (rows[name]["status"], rows[name]["problem"]) == ("ok", None), name
        assert rows[name]["content_id"] is not None, name


def test_a_key_the_windows_input_view_refuses_becomes_a_key_refused_row(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Windows counterpart, on every platform (Windows cannot create `what?.png`, Linux accepts it): a TEST
    DOUBLE view lists the real files plus one entry `what?.png` and reads through the real input rule with the
    Windows portability rules forced on (`windows_rules=True`), so the refusal is what a Windows input root gives.
    The row is `unprocessed` / `key_refused`, never dropped, and its neighbour is `ok`."""
    h.write_tree(inp, {"ok.png": h.png(2)})
    real = store.input_view

    class WindowsRules:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def list_pages(self, prefix: str = "", *, shallow: bool = False) -> Iterator[Page]:
            pages = list(self._inner.list_pages(prefix, shallow=shallow))
            yield from pages[:-1]
            last = pages[-1]  # `what?.png` sorts after `ok.png`: appending keeps the key order
            yield Page((*last.items, ObjectInfo("what?.png", 100, 1.0)), last.token, last.prefixes)

        def read_range(self, key: str, offset: int, length: int) -> bytes:
            validate_input_key_posix(key, windows_rules=True)
            if (
                key == "what?.png"
            ):  # no such file here; serve valid image bytes so that only the refusal decides
                return h.png(1)[offset : offset + length]
            data: bytes = self._inner.read_range(key, offset, length)
            return data

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    monkeypatch.setattr(store, "input_view", lambda loc, **kw: WindowsRules(real(loc, **kw)))  # TEST DOUBLE
    frows, _ = h.read_all(store, h.run_inline(store, h.settings_of(h.profile_values(root, inp))))
    rows = h.by_path(frows)
    assert (rows["what?.png"]["status"], rows["what?.png"]["problem"], rows["what?.png"]["content_id"]) == (
        "unprocessed",
        "key_refused",
        None,
    )
    assert (rows["ok.png"]["status"], rows["ok.png"]["problem"]) == ("ok", None)


def test_two_sources_are_listed_and_decoded_together(root: Path, store: Storage) -> None:
    a, b = root / "A", root / "B"
    h.write_tree(a, {"1.png": h.png(1), "2.png": h.png(2)})
    h.write_tree(b, {"1.png": h.png(1), "x/3.png": h.png(3)})
    values = h.profile_values(root, a)
    values["input"]["sources"].append(
        {"id": "second", "root": str(b), "mode": "free_style", "concept_csv": None, "info_root": None}
    )
    report = h.run_inline(store, h.settings_of(values))
    frows, grows = h.read_all(store, report)
    assert sorted((r["source_id"], r["relative_path"]) for r in frows) == [
        ("main", "1.png"),
        ("main", "2.png"),
        ("second", "1.png"),
        ("second", "x/3.png"),
    ]
    assert (
        len(report.shards) == 2 and len(grows) == 4 and len({r["content_id"] for r in grows}) == 3
    )  # the shared image: one content_id, a row in each shard


def test_relative_source_root_resolves_against_the_project_root(root: Path, store: Storage) -> None:
    h.write_tree(root / "rel_in", {"1.png": h.png(1)})
    values = h.profile_values(root, root / "rel_in")
    values["input"]["sources"][0]["root"] = "rel_in"
    frows, _ = h.read_all(store, h.run_inline(store, h.settings_of(values)))
    assert [r["relative_path"] for r in frows] == ["1.png"]


def test_nothing_is_written_under_the_input_root(root: Path, inp: Path, store: Storage) -> None:
    make_ten(inp)
    before = sorted((p.relative_to(inp), p.stat().st_size, p.stat().st_mtime_ns) for p in inp.rglob("*"))
    h.run_inline(store, h.settings_of(h.profile_values(root, inp)))
    assert (
        sorted((p.relative_to(inp), p.stat().st_size, p.stat().st_mtime_ns) for p in inp.rglob("*")) == before
    )


def test_listing_module_exports_are_the_documented_ones() -> None:
    assert hasattr(listing_mod, "plan_shards") and callable(run_decode_pass)
