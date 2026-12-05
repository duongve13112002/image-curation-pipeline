"""Model files and the per-process model host: containment, size and SHA-256 verification before any adapter sees a file,
cache pinning, load-once and unload behaviour, refusals.

Platform note (Linux and Python 3.11): paths are built with `pathlib`; the symlink test skips where the OS or the
account refuses to create one (Windows without the privilege), and runs on Linux, where the link target check is the one
that matters; a backslash in a registry path is refused on both systems because it would name two places."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest

from curation.gpu_pass import ArtifactError, GpuPassError, ModelLoadError
from curation.gpu_pass.artifacts import VerifyCache, inspect_file, resolve_files, verify_files
from curation.gpu_pass.environment import assert_inside, cache_environment, pin_caches
from curation.gpu_pass.host import ModelHost, pack_groups
from curation.gpu_pass.modelstore import ensure_models
from curation.gpu_pass.settings import ArtifactFile, ModelSpec
from gp_doubles import FaultPlan, factory_for, read_events
from gp_helpers import MODELS_DIR, ThreadLauncher, build_decoded, run_pass, settings_of


def _file(root: Path, spec: ModelSpec) -> Path:
    """The default place of a model's first file: `models/<model id>/<registry path>`."""
    return root / MODELS_DIR / spec.model_id / spec.files[0].path


def test_a_verified_file_passes_and_returns_its_absolute_path(root: Path) -> None:
    s = settings_of(root)
    spec = s.models()[0]
    files = resolve_files(root, s.models_dir, spec)
    assert files[spec.files[0].path] == _file(root, spec).resolve()
    verify_files(spec, files)
    assert ensure_models(root, s, s.models()).complete == [m.model_id for m in s.models()]


@pytest.mark.parametrize("mutation", ["flip", "truncate", "extend", "delete", "directory"])
def test_a_changed_missing_or_wrong_file_is_refused_before_any_load(root: Path, mutation: str) -> None:
    s = settings_of(root)
    spec = s.models()[0]
    path = _file(root, spec)
    data = path.read_bytes()
    if mutation == "flip":
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    elif mutation == "truncate":
        path.write_bytes(data[:-1])
    elif mutation == "extend":
        path.write_bytes(data + b"x")
    elif mutation == "delete":
        path.unlink()
    else:
        path.unlink()
        path.mkdir()
    files = resolve_files(root, s.models_dir, spec)
    with pytest.raises(ArtifactError):
        verify_files(spec, files)


def test_a_same_size_corruption_is_found_by_the_hash_not_the_size(root: Path) -> None:
    s = settings_of(root)
    spec = s.models()[0]
    path = _file(root, spec)
    path.write_bytes(bytes([path.read_bytes()[0] ^ 1]) + path.read_bytes()[1:])
    ensure_models(root, s, s.models())  # the parent's cheap check passes: the size is right
    with pytest.raises(ArtifactError, match="SHA-256"):
        verify_files(spec, resolve_files(root, s.models_dir, spec))


@pytest.mark.parametrize("path", ["../outside.bin", "a/../../b.bin", "a\\b.bin", "/etc/passwd", "C:/x.bin"])
def test_a_registry_path_outside_the_models_directory_is_refused(root: Path, path: str) -> None:
    s = settings_of(root, **{"models.siglip2-so400m.files[0].path": path})
    with pytest.raises(ArtifactError, match="path"):
        resolve_files(root, s.models_dir, s.models()[0])


def test_a_link_that_leaves_the_models_directory_is_refused(root: Path) -> None:
    outside = root / "elsewhere.bin"
    outside.write_bytes(b"x")
    link = root / MODELS_DIR / "siglip2-so400m" / "linked.bin"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot create symbolic links")
    s = settings_of(root, **{"models.siglip2-so400m.files[0].path": "linked.bin"})
    with pytest.raises(ArtifactError, match="outside the model folder"):
        resolve_files(root, s.models_dir, s.models()[0])


def test_a_models_directory_outside_the_project_is_refused(root: Path, tmp_path: Path) -> None:
    s = settings_of(root, **{"paths.models_dir": "../elsewhere"})
    with pytest.raises(ArtifactError, match="paths.models_dir"):
        resolve_files(root, s.models_dir, s.models()[0])


def test_the_parents_check_names_a_missing_file_when_downloading_is_off(root: Path) -> None:
    s = settings_of(root, **{"model_store.download.enabled": False})
    spec = s.models()[1]
    _file(root, spec).unlink()
    with pytest.raises(ArtifactError, match="downloading is off") as caught:
        ensure_models(root, s, s.models())
    assert spec.files[0].sha256 in str(caught.value)  # the record to upload


def test_the_cache_variables_point_inside_the_project_and_the_libraries_go_offline(root: Path) -> None:
    env: dict[str, str] = {}
    set_ = pin_caches(root, ".cache", env)
    assert set_ == env == cache_environment(root, ".cache")
    assert_inside(root, env, cache_dir=".cache")
    for name in ("HF_HOME", "HF_HUB_CACHE", "TORCH_HOME", "XDG_CACHE_HOME"):
        assert Path(env[name]).is_dir() and (root / ".cache" / "gpu_pass") in Path(env[name]).parents
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"
    env["HF_HOME"] = str(root.parent / "global-cache")
    with pytest.raises(RuntimeError, match="HF_HOME"):
        assert_inside(root, env, cache_dir=".cache")
    env.pop("HF_HOME")
    with pytest.raises(RuntimeError, match="HF_HOME"):
        assert_inside(root, env, cache_dir=".cache")
    pin_caches(root, ".cache", env)
    env["HF_HUB_OFFLINE"] = "0"
    with pytest.raises(RuntimeError, match="HF_HUB_OFFLINE"):
        assert_inside(root, env, cache_dir=".cache")


def test_another_cache_directory_moves_every_library_cache_and_an_outside_one_is_refused(root: Path) -> None:
    env: dict[str, str] = {}
    pin_caches(root, "cache/alt", env)
    assert_inside(root, env, cache_dir="cache/alt")
    for name in ("HF_HOME", "HF_HUB_CACHE", "TORCH_HOME", "XDG_CACHE_HOME"):
        assert (root / "cache" / "alt" / "gpu_pass") in Path(env[name]).parents
    assert not (
        root / ".cache"
    ).exists()  # the default location is not touched when another one is configured
    outside = root.parent / "global-cache"
    with pytest.raises(GpuPassError, match="outside the project root"):
        pin_caches(root, str(outside), {})
    with pytest.raises(GpuPassError, match="outside the project root"):
        pin_caches(root, "../global-cache", {})
    assert not outside.exists()  # refused before any folder was created


def test_a_pass_with_a_cache_directory_outside_the_project_stops_before_models_or_workers(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    log = root / "events"
    log.mkdir()
    launcher = ThreadLauncher()
    with pytest.raises(GpuPassError, match="outside the project root"):
        run_pass(
            store,
            settings_of(root, **{"paths.cache_dir": "../global-cache"}),
            FaultPlan(str(log)),
            launcher=launcher,
        )
    assert launcher.started == [] and read_events(log) == []


def test_a_group_is_loaded_once_and_reused_until_another_group_is_asked_for(root: Path) -> None:
    log = root / "ev"
    log.mkdir()
    s = settings_of(root, **{"runtime.vram_budget_gb": 2})
    groups = pack_groups(s.models(), s.vram_budget_gb)
    host = ModelHost(factory_for(FaultPlan(str(log))), root, s.models_dir, "cuda:0")
    for _ in range(3):  # three shards of the same group: no reload
        assert set(host.use(groups[0])) == {m.model_id for m in groups[0]}
    assert host.loads == 2
    host.use(groups[1])  # another group frees the first
    assert host.loaded_ids == tuple(m.model_id for m in groups[1])
    host.close()
    events = read_events(log)
    assert sum(e.startswith("load siglip2-so400m") for e in events) == 1
    assert {e for e in events if e.startswith("unload")} == {f"unload {m.model_id}" for m in s.models()[:4]}
    assert host.loaded_ids == ()


def test_a_failing_load_unloads_what_was_loaded_and_raises_a_load_error(root: Path) -> None:
    log = root / "ev"
    log.mkdir()
    s = settings_of(root)
    host = ModelHost(
        factory_for(FaultPlan(str(log), fail_load=("sscd-disc-mixup",))), root, s.models_dir, "cuda:0"
    )
    with pytest.raises(ModelLoadError, match="injected load failure"):
        host.use(s.models())
    assert host.loaded_ids == ()
    events = read_events(log)
    assert "unload siglip2-so400m" in events  # the model loaded before the failing one was released


def test_an_unverifiable_file_stops_the_load_before_the_adapter_is_created(root: Path) -> None:
    log = root / "ev"
    log.mkdir()
    s = settings_of(root)
    victim = _file(root, s.models()[0])
    victim.write_bytes(victim.read_bytes()[::-1])
    host = ModelHost(factory_for(FaultPlan(str(log))), root, s.models_dir, "cuda:0")
    with pytest.raises(ArtifactError):
        host.use(s.models())
    assert read_events(log) == []  # no adapter loaded anything


def test_close_unloads_every_adapter_even_when_one_unload_fails(root: Path) -> None:
    log = root / "ev"
    log.mkdir()
    s = settings_of(root)
    host = ModelHost(factory_for(FaultPlan(str(log), fail_unload=True)), root, s.models_dir, "cuda:0")
    host.use(s.models())
    with pytest.raises(RuntimeError, match="injected unload failure"):
        host.close()
    assert host.loaded_ids == ()
    assert len([e for e in read_events(log) if e.startswith("unload")]) == 5


def test_pack_groups_refuses_a_model_larger_than_the_budget(root: Path) -> None:
    s = settings_of(root)
    with pytest.raises(Exception, match="exceeds the budget"):
        pack_groups(s.models(), 0.5)


def test_an_adapter_whose_load_raised_halfway_is_unloaded_too(root: Path) -> None:
    # review "noticed": the failing adapter may already hold weights or a device, so the host unloads it as well
    log = root / "ev"
    log.mkdir()
    s = settings_of(root)
    failing = s.models()[1]  # sscd-disc-mixup
    host = ModelHost(
        factory_for(FaultPlan(str(log), fail_load=(failing.model_id,))), root, s.models_dir, "cuda:0"
    )
    with pytest.raises(ModelLoadError, match="injected load failure"):
        host.use(s.models())
    events = read_events(log)
    assert events.count(f"unload {failing.model_id}") == 1  # the one that raised
    assert "unload siglip2-so400m" in events and host.loaded_ids == ()


def test_a_failing_unload_of_the_half_loaded_adapter_does_not_hide_the_load_error(root: Path) -> None:
    log = root / "ev"
    log.mkdir()
    s = settings_of(root)
    failing = s.models()[1]
    host = ModelHost(
        factory_for(FaultPlan(str(log), fail_load=(failing.model_id,), fail_unload=True)),
        root,
        s.models_dir,
        "cuda:0",
    )
    with pytest.raises(ModelLoadError, match="injected load failure"):  # not "injected unload failure"
        host.use([failing])


def test_the_hash_of_an_unchanged_file_is_computed_once_per_process_and_a_changed_file_is_hashed_again(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # review F8: a worker that reloads a group per shard must not re-read every file each time
    log = root / "ev"
    log.mkdir()
    s = settings_of(root, **{"runtime.vram_budget_gb": 2})
    first, second = pack_groups(s.models(), s.vram_budget_gb)[:2]
    host = ModelHost(factory_for(FaultPlan(str(log))), root, s.models_dir, "cuda:0")
    started: list[str] = []
    real = hashlib.sha256

    def counting() -> Any:  # the module under test calls `hashlib.sha256()` with no data
        started.append("hash")
        return real()

    monkeypatch.setattr(hashlib, "sha256", counting)
    host.use(first)
    host.use(second)
    needed = len(started)
    assert needed == len(first) + len(second)  # one hash per file (one file per model in the tests)
    host.use(first)
    host.use(second)
    assert len(started) == needed  # nothing was hashed again
    victim = _file(root, first[0])
    info = victim.stat()
    victim.write_bytes(victim.read_bytes()[::-1])  # same size, other bytes
    os.utime(victim, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))  # a later modification time
    host.use(second)
    with pytest.raises(ArtifactError, match="SHA-256"):
        host.use(first)
    assert len(started) > needed  # the changed file was hashed again and refused
    host.close()


def test_the_verification_cache_sees_a_replaced_file_of_the_same_size_and_modification_time(
    root: Path,
) -> None:
    # Retest N5 (mutant MD: the signature without inode and device). A file replaced by another one of the same size,
    # with the old modification time copied onto it, is a NEW file: the cache must not vouch for it.
    folder = root / "signature"
    folder.mkdir()
    path = folder / "weights.bin"
    good = b"a" * 64
    path.write_bytes(good)
    entry = ArtifactFile("weights.bin", len(good), hashlib.sha256(good).hexdigest())
    cache: VerifyCache = {}
    assert inspect_file("m", entry, path, deep=True, cache=cache) is None and cache
    before = path.stat()
    other = folder / "weights.new"
    other.write_bytes(b"b" * 64)
    os.utime(other, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(other, path)
    after = path.stat()
    if after.st_mtime_ns != before.st_mtime_ns or after.st_ino == before.st_ino:
        pytest.skip("this file system rounds modification times or reuses inode numbers: no premise to test")
    problem = inspect_file("m", entry, path, deep=True, cache=cache)
    assert problem is not None and problem.kind == "sha256" and not cache
