"""Model location and download (decision 122): a given folder is used as is, the default folder is looked at next, and only
missing files there are downloaded, from the pinned source, verified before they get their final name. Every test talks
to the loopback double of the hub (`fake_hub.py`), never to the real network.

Platform note (Linux and Python 3.11): sockets are `127.0.0.1` with an OS-chosen port; file modification times are set
with `os.utime` (works on both); the multi-process test uses the `spawn` start method like the pass itself; no test
needs a symbolic link or a signal."""

from __future__ import annotations

import dataclasses
import hashlib
import multiprocessing
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from curation.gpu_pass import ArtifactError, GpuPassSettings
from curation.gpu_pass import fetch as fetch_module
from curation.gpu_pass.artifacts import FileProblem, inspect_file, model_folder
from curation.gpu_pass.fetch import CLAIM_SUFFIX, PART_INFIX, fetch_file, read_token, source_url
from curation.gpu_pass.modelstore import ensure_models
from fake_hub import FakeHub, Plan
from gp_doubles import FaultPlan
from gp_helpers import (
    IDLE_GPU,
    MODELS_DIR,
    FixedProbe,
    ThreadLauncher,
    build_decoded,
    ensure_child,
    fetch_child,
    run_pass,
    settings_of,
    write_model_files,
)

REV = "a" * 40  # a full commit hash: the only kind of revision that is downloaded
TOKEN = "dummy-token-1234"  # test-only; never a real credential


def _hub_urls(model_id: str) -> str:
    return f"/acme/{model_id}/resolve/{REV}/weights.bin"


class Setup:
    """The five tiny models of `gp_helpers` as the hub's files, with their folders removed from the project."""

    def __init__(self, root: Path, **plan: Any) -> None:
        self.root = root
        registry = write_model_files(root)
        self.data = {mid: (root / MODELS_DIR / mid / "weights.bin").read_bytes() for mid in registry}
        shutil.rmtree(root / MODELS_DIR)
        for mid, entry in registry.items():
            entry["repository"], entry["revision"] = f"acme/{mid}", REV
        self.registry = registry
        self.hub = FakeHub(Plan(files={_hub_urls(mid): data for mid, data in self.data.items()}, **plan))

    def settings(self, **overrides: Any) -> GpuPassSettings:
        base: dict[str, Any] = {"model_store.download.hub_endpoint": self.hub.endpoint}
        base.update(overrides)
        return settings_of(self.root, models=self.registry, **base)

    def path(self, model_id: str) -> Path:
        return self.root / MODELS_DIR / model_id / "weights.bin"


@pytest.fixture
def setup(root: Path) -> Any:
    made: list[Setup] = []

    def build(**plan: Any) -> Setup:
        made.append(Setup(root, **plan))
        return made[-1]

    yield build
    for s in made:
        s.hub.close()


def _ensure(s: Setup, **overrides: Any) -> Any:
    settings = s.settings(**overrides)
    return ensure_models(s.root, settings, settings.models())


# ---- the order of places ---------------------------------------------------------------------------------------------


def test_missing_files_of_the_default_folder_are_downloaded_verified_and_left_clean(setup: Any) -> None:
    s = setup()
    report = _ensure(s)
    assert len(report.fetched) == 5 and report.downloaded_bytes == sum(map(len, s.data.values()))
    for mid, data in s.data.items():
        assert s.path(mid).read_bytes() == data
        assert sorted(p.name for p in s.path(mid).parent.iterdir()) == [
            "weights.bin"
        ]  # no part, no claim left
    asked = sorted(r.path for r in s.hub.requests("hub"))
    assert asked == sorted(
        _hub_urls(mid) for mid in s.data
    )  # exactly the pinned repository, revision and file


def test_a_complete_default_folder_downloads_nothing(setup: Any) -> None:
    s = setup()
    _ensure(s)
    before = s.hub.count()
    report = _ensure(s)
    assert s.hub.count() == before and report.fetched == [] and len(report.complete) == 5


def test_a_given_folder_is_used_as_is_and_never_downloaded_into(setup: Any) -> None:
    s = setup()
    mid = "siglip2-so400m"
    given = s.root / "mine"
    given.mkdir()
    (given / "weights.bin").write_bytes(s.data[mid])
    registry = {k: dict(v) for k, v in s.registry.items()}
    registry[mid]["path"] = "mine"
    settings = settings_of(s.root, models=registry, **{"model_store.download.hub_endpoint": s.hub.endpoint})
    spec = next(m for m in settings.models() if m.model_id == mid)
    assert model_folder(s.root, settings.models_dir, spec) == given.resolve()
    (given / "weights.bin").unlink()  # now the given folder lacks the file
    with pytest.raises(ArtifactError, match=r"models\.siglip2-so400m\.path is given") as caught:
        ensure_models(s.root, settings, settings.models())
    assert "weights.bin" in str(caught.value) and not (s.root / MODELS_DIR / mid).exists()
    assert s.hub.count() == 0  # nothing was asked of the hub, for any model


def test_a_wrong_file_in_the_default_folder_is_refused_and_never_overwritten(setup: Any) -> None:
    s = setup()
    _ensure(s)
    victim = s.path("topiq-nr")
    victim.write_bytes(victim.read_bytes() + b"x")  # a wrong size
    before = s.hub.count()
    with pytest.raises(ArtifactError, match="never overwritten"):
        _ensure(s)
    assert victim.read_bytes().endswith(b"x") and s.hub.count() == before


def test_all_problems_of_all_models_are_listed_in_one_refusal(setup: Any) -> None:
    s = setup()
    _ensure(s)
    s.path("topiq-nr").write_bytes(b"short")
    s.path("sscd-disc-mixup").write_bytes(b"also short")
    with pytest.raises(ArtifactError) as caught:
        _ensure(s)
    assert "topiq-nr" in str(caught.value) and "sscd-disc-mixup" in str(caught.value)


def test_downloading_off_refuses_with_the_records_to_upload_and_asks_nothing(setup: Any) -> None:
    s = setup()
    with pytest.raises(ArtifactError, match="downloading is off") as caught:
        _ensure(s, **{"model_store.download.enabled": False})
    text = str(caught.value)
    for mid, data in s.data.items():
        assert hashlib.sha256(data).hexdigest() in text and f"acme/{mid}/resolve/{REV}/weights.bin" in text
    assert s.hub.count() == 0


def test_the_cap_refuses_before_the_first_byte(setup: Any) -> None:
    s = setup()
    total = sum(map(len, s.data.values()))
    with pytest.raises(ArtifactError, match="max_total_gb"):
        _ensure(s, **{"model_store.download.max_total_gb": (total - 1) / 1024**3})
    assert s.hub.count() == 0
    _ensure(s, **{"model_store.download.max_total_gb": total / 1024**3})  # exactly the cap is allowed
    assert s.hub.count() == 5


def test_an_unpinned_revision_or_a_bad_repository_is_never_downloaded(setup: Any) -> None:
    s = setup()
    for key, value, match in (
        ("revision", "main", "full commit hash"),
        ("repository", "no-slash", "owner/name"),
    ):
        registry = {k: dict(v) for k, v in s.registry.items()}
        registry["siglip2-so400m"][key] = value
        settings = settings_of(
            s.root, models=registry, **{"model_store.download.hub_endpoint": s.hub.endpoint}
        )
        with pytest.raises(ArtifactError, match=match):
            ensure_models(s.root, settings, settings.models())
    assert s.hub.count() == 0


# ---- the token, redirects, a pinned file URL ---------------------------------------------------------------------------


def _token_file(root: Path, text: str = TOKEN + "\n") -> str:
    path = root / ".secrets" / "hub.key"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return ".secrets/hub.key"


def test_the_token_reaches_the_hub_and_is_dropped_on_the_redirect_to_the_cdn(setup: Any) -> None:
    s = setup(token=TOKEN, redirect=True)
    _ensure(s, **{"model_store.download.token_key_file": _token_file(s.root)})
    hub, cdn = s.hub.requests("hub"), s.hub.requests("cdn")
    assert len(hub) == 5 and len(cdn) == 5
    assert all(r.authorization == f"Bearer {TOKEN}" for r in hub)
    assert all(r.authorization is None for r in cdn)  # the signed link must not carry the hub's token


def test_a_gated_model_without_a_token_is_refused_saying_so_and_with_a_token_that_fails_without_leaking_it(
    setup: Any,
) -> None:
    s = setup(token=TOKEN)
    with pytest.raises(ArtifactError, match="needs a token"):
        _ensure(s)
    other = _token_file(s.root, "other-token-0000")
    with pytest.raises(ArtifactError, match="lacks access") as caught:
        _ensure(s, **{"model_store.download.token_key_file": other})
    assert "other-token-0000" not in str(caught.value) and TOKEN not in str(caught.value)


def test_the_token_is_never_sent_to_a_pinned_file_url(setup: Any) -> None:
    s = setup(token=None)
    registry = {k: dict(v) for k, v in s.registry.items()}
    entry = registry["sscd-disc-mixup"]
    entry["source"], entry["repository"] = "url", f"{s.hub.endpoint}{_hub_urls('sscd-disc-mixup')}"
    entry["revision"] = f"sha256:{entry['files'][0]['sha256']}"
    settings = settings_of(
        s.root,
        models={"sscd-disc-mixup": entry, **{k: v for k, v in registry.items() if k != "sscd-disc-mixup"}},
        **{
            "model_store.download.hub_endpoint": s.hub.endpoint,
            "model_store.download.token_key_file": _token_file(s.root),
        },
    )
    ensure_models(s.root, settings, settings.models())
    by_path = {r.path: r.authorization for r in s.hub.requests("hub")}
    assert by_path[_hub_urls("sscd-disc-mixup")] is None
    assert by_path[_hub_urls("siglip2-so400m")] == f"Bearer {TOKEN}"  # the hub models still get it


@pytest.mark.parametrize(
    ("text", "match"), [("", "does not hold a token"), ("two words\n", "does not hold a token")]
)
def test_a_key_file_without_a_token_is_refused(root: Path, text: str, match: str) -> None:
    with pytest.raises(ArtifactError, match=match):
        read_token(root, _token_file(root, text))


def test_a_key_file_outside_the_secrets_folder_or_missing_is_refused_without_reading_it(root: Path) -> None:
    (root / "plain.key").write_text(TOKEN, encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"under \.secrets/"):
        read_token(root, "plain.key")
    with pytest.raises(ArtifactError, match="cannot be read"):
        read_token(root, ".secrets/absent.key")
    assert read_token(root, None) is None


def test_the_hub_url_is_the_template_of_the_installed_hub_client(setup: Any) -> None:
    s = setup()
    spec = next(m for m in s.settings().models() if m.model_id == "siglip2-so400m")
    url, hub = source_url(spec, spec.files[0], "https://hub.example")
    assert (url, hub) == (f"https://hub.example/acme/siglip2-so400m/resolve/{REV}/weights.bin", True)


# ---- failures and resumption ---------------------------------------------------------------------------------------------


def test_transient_errors_are_retried_and_a_persistent_one_is_refused(setup: Any) -> None:
    s = setup(fail_status=503, fail_first=2)
    _ensure(s)  # retries: 2, so the third attempt of every file succeeds
    s2_total = s.hub.count()
    assert s2_total == 5 * 3
    other = setup(fail_status=503, fail_first=5)
    with pytest.raises(ArtifactError, match="after 3 attempts"):
        _ensure(other, **{"model_store.download.parallel_files": 1})


def test_a_cut_connection_is_resumed_with_a_range_request_and_the_file_is_still_verified(setup: Any) -> None:
    s = setup(cut_first=7)
    _ensure(s)
    for mid, data in s.data.items():
        assert s.path(mid).read_bytes() == data
    ranges = [r.range for r in s.hub.requests("hub")]
    assert ranges.count("bytes=7-") == 5 and ranges.count(None) == 5


def test_a_server_that_ignores_the_range_restarts_from_zero(setup: Any) -> None:
    s = setup(cut_first=7, ignore_range=True)
    _ensure(s)
    assert all(s.path(mid).read_bytes() == data for mid, data in s.data.items())


def test_altered_bytes_are_discarded_and_never_installed(setup: Any) -> None:
    s = setup()
    data = bytearray(s.data["topiq-nr"])
    data[0] ^= 1
    s.hub.plan.altered[_hub_urls("topiq-nr")] = bytes(data)
    with pytest.raises(ArtifactError, match="SHA-256"):
        _ensure(s, **{"model_store.download.parallel_files": 1})
    folder = s.path("topiq-nr").parent
    assert not (folder / "weights.bin").exists() and not list(folder.glob("*" + PART_INFIX + "*"))


def test_more_bytes_than_registered_or_a_wrong_announced_length_are_refused(setup: Any) -> None:
    s = setup(announce=3)
    with pytest.raises(ArtifactError, match="announces 3 bytes"):
        _ensure(s, **{"model_store.download.parallel_files": 1})
    longer = setup()
    longer.hub.plan.altered[_hub_urls("siglip2-so400m")] = longer.data["siglip2-so400m"] + b"extra"
    with pytest.raises(ArtifactError, match="announces|more bytes"):
        _ensure(longer, **{"model_store.download.parallel_files": 1})


def test_a_redirect_loop_is_cut_off(setup: Any) -> None:
    s = setup(loop=True)
    with pytest.raises(ArtifactError, match="redirects"):
        _ensure(s, **{"model_store.download.parallel_files": 1})


def test_a_missing_file_at_the_pinned_source_is_refused_naming_the_status(setup: Any) -> None:
    s = setup()
    s.hub.plan.files.pop(_hub_urls("freepik-nsfw"))
    with pytest.raises(ArtifactError, match="HTTP 404"):
        _ensure(s, **{"model_store.download.parallel_files": 1})


# ---- several processes ---------------------------------------------------------------------------------------------------


def _one(s: Setup, model_id: str = "siglip2-so400m", /, **overrides: Any) -> tuple[Any, Any, Path, Any]:
    settings = s.settings(**overrides)
    spec = next(m for m in settings.models() if m.model_id == model_id)
    dest = s.path(model_id)
    return spec, spec.files[0], dest, settings.download


SLOW = {"model_store.download.timeouts.read_s": 60}  # a held transfer must not hit the client's read timeout
OWNER = "0123456789abcdef"  # the shape of an owner token (16 hex characters)


def _big(s: Setup, size: int = 40 * 1024, model_id: str = "siglip2-so400m") -> bytes:
    """Give one model a payload of several blocks, in the registry and on the hub (the default files are tiny)."""
    data = bytes((i * 7 + 1) % 256 for i in range(size))
    entry = s.registry[model_id]["files"][0]
    entry["size_bytes"], entry["sha256"] = len(data), hashlib.sha256(data).hexdigest()
    s.data[model_id] = data
    s.hub.plan.files[_hub_urls(model_id)] = data
    return data


def _parts(dest: Path) -> list[Path]:
    return sorted(dest.parent.glob(f"{dest.name}{PART_INFIX}*"))


def _wait_for_part(dest: Path, at_least: int) -> Path:
    """The owner's part file once it holds `at_least` bytes on disk (bounded poll: the order of events, not a speed)."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        parts = _parts(dest)
        if parts and parts[0].stat().st_size >= at_least:
            return parts[0]
        time.sleep(0.01)
    raise AssertionError(f"no part of {dest.name} reached {at_least} bytes")


def test_a_dead_owners_partial_file_named_by_its_claim_is_adopted_and_resumed(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    claim.write_text(OWNER, encoding="ascii")
    os.utime(claim, (1, 1))  # the claim is stale: nobody refreshed it
    dead = dest.with_name(dest.name + PART_INFIX + OWNER)
    dead.write_bytes(s.data[spec.model_id][:9])  # the part is YOUNGER than the claim, as after a real kill
    result = fetch_file(spec, entry, dest, cfg, None)
    assert result.outcome == "downloaded" and result.resumed_from == 9
    assert dest.read_bytes() == s.data[spec.model_id] and not dead.exists()
    assert [r.range for r in s.hub.requests("hub")] == ["bytes=9-"]
    assert sorted(p.name for p in dest.parent.iterdir()) == [dest.name]  # no claim, no part, nothing seized


def test_a_part_that_no_taken_over_claim_names_is_never_adopted_and_an_old_one_is_swept(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    old = dest.with_name(dest.name + PART_INFIX + "deadbeef")
    old.write_bytes(s.data[spec.model_id][:9])
    os.utime(old, (1, 1))
    fresh = dest.with_name(dest.name + PART_INFIX + "cafe")
    fresh.write_bytes(b"in progress")
    result = fetch_file(spec, entry, dest, cfg, None)
    assert result.resumed_from == 0 and [r.range for r in s.hub.requests("hub")] == [None]
    assert not old.exists()  # untouched for longer than claim.stale_s: removed after the install
    assert fresh.read_bytes() == b"in progress"  # a live owner's part is left alone


def test_a_wrong_file_that_appears_under_the_final_name_is_never_overwritten(setup: Any) -> None:
    # `ensure_models` refuses it first; this is the guard inside `fetch_file` for a file that goes wrong in between
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"not the pinned bytes")
    with pytest.raises(ArtifactError, match="never overwritten"):
        fetch_file(spec, entry, dest, cfg, None)
    assert dest.read_bytes() == b"not the pinned bytes" and s.hub.count() == 0


class _Reply:
    """TEST DOUBLE of the part of `http.client.HTTPResponse` that `_open` reads: a redirect."""

    status = 302

    def __init__(self, location: str) -> None:
        self._location = location

    def getheader(self, name: str) -> str | None:
        return self._location if name == "Location" else None

    def read(self) -> bytes:
        return b""


class _Conn:
    """TEST DOUBLE of `http.client.HTTPConnection`: nothing is opened, the requests it was given are recorded."""

    def __init__(self, location: str, sent: list[dict[str, str]]) -> None:
        self._location, self._sent = location, sent

    def request(self, method: str, target: str, headers: dict[str, str]) -> None:
        self._sent.append(headers)

    def getresponse(self) -> _Reply:
        return _Reply(self._location)

    def close(self) -> None:
        return


def test_a_redirect_from_https_to_plain_http_is_refused_before_a_second_request(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, str]] = []
    monkeypatch.setattr(
        fetch_module, "_connect", lambda url, cfg: (_Conn("http://cdn.example/blob", sent), "/x")
    )
    cfg = _one(setup())[3]  # the double ignores it; `_open` only passes it on
    with pytest.raises(ArtifactError, match="https to http is refused"):
        fetch_module._open("https://hub.example/acme/m/resolve/" + REV + "/weights.bin", TOKEN, 0, cfg)
    assert len(sent) == 1 and sent[0]["Authorization"] == f"Bearer {TOKEN}"  # the hub saw it; the CDN did not


def test_the_token_is_refused_for_a_plain_http_remote_endpoint_before_any_request(setup: Any) -> None:
    # Review F4, run-time guard behind the settings check (settings built any other way still never leak the token)
    s = setup()
    spec, entry, dest, cfg = _one(s)
    remote = dataclasses.replace(cfg, hub_endpoint="http://hub.example")
    with pytest.raises(ArtifactError, match="never sent over plain http"):
        fetch_file(spec, entry, dest, remote, TOKEN)
    assert s.hub.count() == 0 and not dest.exists()


def test_open_withholds_the_token_from_a_plain_http_remote_origin(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, str]] = []
    monkeypatch.setattr(
        fetch_module, "_connect", lambda url, cfg: (_Conn("http://cdn.example/blob", sent), "/x")
    )
    cfg = _one(setup())[3]
    with pytest.raises(ArtifactError, match="redirects"):  # the double redirects for ever
        fetch_module._open("http://hub.example/acme/m/resolve/" + REV + "/weights.bin", TOKEN, 0, cfg)
    assert sent and all("Authorization" not in headers for headers in sent)


def test_a_live_partial_file_is_left_alone(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    live = dest.with_name(dest.name + PART_INFIX + "cafe")
    live.write_bytes(b"in progress")  # modified just now: someone is writing it
    fetch_file(spec, entry, dest, cfg, None)
    assert live.read_bytes() == b"in progress"
    assert [r.range for r in s.hub.requests("hub")] == [None]  # started from zero, not from the live file


def test_a_live_claim_makes_a_waiter_look_again_until_the_file_appears(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    claim.write_text("other-owner", encoding="ascii")
    looks: list[float] = []

    def sleeping(seconds: float) -> None:
        looks.append(seconds)
        if len(looks) == 3:  # the other owner finishes: the verified file appears, its claim goes
            dest.write_bytes(s.data[spec.model_id])
            claim.unlink()

    result = fetch_file(spec, entry, dest, cfg, None, sleep=sleeping)
    assert result.outcome == "present" and looks == [cfg.claim_poll_s] * 3
    assert s.hub.count() == 0  # it never asked the hub


def _unreadable_once(entry: Any, model_id: str, real: Any, *, times: int) -> Any:
    """TEST DOUBLE of the moment a reader meets the owner's `os.replace` on Windows: the first `times` looks at the
    destination report `PermissionError` (kind `unreadable`); later looks are the real check."""
    looks = {"n": 0}

    def look(mid: str, ent: Any, path: Path, *, deep: bool, cache: Any = None) -> Any:
        looks["n"] += 1
        if looks["n"] <= times:
            return FileProblem(model_id, entry, "unreadable", "the file cannot be read (PermissionError)")
        return real(mid, ent, path, deep=deep, cache=cache)

    return look


def test_a_file_that_is_unreadable_for_a_moment_while_another_owner_installs_it_is_waited_for(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The flaky same-file test (T-FUP-C): a waiter that looked at the destination during the owner's `os.replace` raised
    # "never overwritten" and its thread died. It must treat the moment like a missing file: the claim is held, so it
    # waits and looks again.
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    claim.write_text("other-owner", encoding="ascii")
    monkeypatch.setattr(
        fetch_module, "inspect_file", _unreadable_once(entry, spec.model_id, inspect_file, times=1)
    )

    def sleeping(seconds: float) -> None:  # the other owner finishes
        dest.write_bytes(s.data[spec.model_id])
        claim.unlink(missing_ok=True)

    result = fetch_file(spec, entry, dest, cfg, None, sleep=sleeping)
    assert result.outcome == "present" and s.hub.count() == 0


def test_a_file_that_stays_unreadable_with_no_other_owner_is_refused_and_leaves_no_claim(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    monkeypatch.setattr(
        fetch_module, "inspect_file", _unreadable_once(entry, spec.model_id, inspect_file, times=10)
    )
    with pytest.raises(
        ArtifactError, match=r"cannot be read \(PermissionError\); the file is never overwritten"
    ):
        fetch_file(spec, entry, dest, cfg, None, sleep=lambda _: None)
    assert s.hub.count() == 0 and not dest.with_name(dest.name + CLAIM_SUFFIX).exists()


def test_a_waiter_gives_up_after_the_wait_timeout(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    dest.with_name(dest.name + CLAIM_SUFFIX).write_text("other-owner", encoding="ascii")
    ticks = iter(range(10_000))
    with pytest.raises(ArtifactError, match="another process has been downloading"):
        fetch_file(spec, entry, dest, cfg, None, sleep=lambda _: None, clock=lambda: float(next(ticks)))
    assert s.hub.count() == 0


def test_a_slow_live_transfer_keeps_its_claim_so_a_second_owner_waits_and_asks_nothing(setup: Any) -> None:
    # Review F1 (mutant M1: no heartbeat while a transfer is running). The server stalls mid-body on a gate; real time
    # passes for twice claim.stale_s; the owner must stay alive and the second owner must send no request.
    # Margin (fix round 2): stale_s 3.0 means a beat every 0.75 s, so the check fails only if the heartbeat thread gets
    # no CPU for 3 s while two other threads poll; the window of twice stale_s still outlasts the stale age by 3 s, so
    # a missing heartbeat (mutant M1) is taken over long before the window ends. The assertions are unchanged.
    s = setup(hold_after=12 * 1024)
    data = _big(s)
    spec, entry, dest, cfg = _one(s, **SLOW, **{"model_store.download.claim.stale_s": 3.0})
    outcomes: dict[str, str] = {}

    def run(name: str) -> None:
        outcomes[name] = fetch_file(spec, entry, dest, cfg, None).outcome

    try:
        first = threading.Thread(target=run, args=("first",), daemon=True)
        first.start()
        assert s.hub.plan.held.wait(30)
        # `held` says the server sent the bytes, not that the owner wrote them: wait for the part on disk (CI window 18).
        part = _wait_for_part(dest, 1)
        part_seen = part.stat().st_mtime_ns
        second = threading.Thread(target=run, args=("second",), daemon=True)
        second.start()
        began = time.time()
        while (
            time.time() - began < 2 * cfg.claim_stale_s
        ):  # staleness is a statement about the clock: let it pass
            assert s.hub.count() == 1, "the second owner took the claim of a live transfer"
            time.sleep(0.05)
        assert dest.with_name(dest.name + CLAIM_SUFFIX).exists()
        assert part.stat().st_mtime_ns > part_seen, "the part of a live transfer was not refreshed"
        s.hub.plan.gate.set()
        first.join(60)
        second.join(60)
        assert outcomes == {"first": "downloaded", "second": "present"} and s.hub.count() == 1
        assert dest.read_bytes() == data
    finally:
        s.hub.plan.gate.set()  # a failing assertion must not leave the server thread blocked


def test_a_slow_owners_release_never_removes_a_newer_owners_claim(setup: Any) -> None:
    # Review F3 (mutant M2: release unlinks whatever claim is there). While the first owner is stalled, its claim is
    # replaced by a newer owner's; when it finishes, that claim must still be there, untouched.
    s = setup(hold_after=12 * 1024)
    data = _big(s)
    spec, entry, dest, cfg = _one(s, **SLOW)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    outcome: list[str] = []
    try:
        worker = threading.Thread(
            target=lambda: outcome.append(fetch_file(spec, entry, dest, cfg, None).outcome),
            daemon=True,
        )
        worker.start()
        assert s.hub.plan.held.wait(30)
        claim.unlink()
        claim.write_text(OWNER, encoding="ascii")  # as if the first claim had been taken over
        s.hub.plan.gate.set()
        worker.join(60)
        assert outcome == ["downloaded"] and dest.read_bytes() == data
        assert claim.read_text(encoding="ascii") == OWNER
        assert not list(dest.parent.glob("*" + fetch_module.SEIZED_INFIX + "*"))
    finally:
        s.hub.plan.gate.set()


def test_taking_over_judges_the_seized_file_and_puts_a_fresh_claim_back(setup: Any) -> None:
    # Review F3: a waiter that looked at an old claim must not remove the fresh claim that replaced it.
    s = setup()
    cfg = _one(s)[3]
    folder = s.root / "claims"
    folder.mkdir()
    claim = folder / "weights.bin.claim"
    claim.write_text(OWNER, encoding="ascii")
    assert fetch_module._take_over_if_stale(claim, cfg, time.time) == (False, None)  # fresh: nothing taken
    assert claim.read_text(encoding="ascii") == OWNER
    os.utime(claim, (1, 1))
    assert fetch_module._take_over_if_stale(claim, cfg, time.time) == (
        True,
        OWNER,
    )  # stale: taken, token returned
    assert not claim.exists() and sorted(p.name for p in folder.iterdir()) == []
    claim.write_text("not a token", encoding="ascii")
    os.utime(claim, (1, 1))
    assert fetch_module._take_over_if_stale(claim, cfg, time.time) == (
        True,
        None,
    )  # no path is built from garbage


def test_a_stale_claim_that_cannot_be_seized_still_ends_at_the_wait_timeout(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Retest N1: the take-over branch used to `continue` with neither a sleep nor the deadline check, so a stale claim
    # that cannot be renamed (Windows: held open; POSIX: a read-only or sticky mount) made the waiter spin forever.
    # Here the rename is refused with PermissionError (the same on both systems); the clock and the sleep are
    # injected, and a guard turns a regression into a failure instead of an endless loop.
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    claim.write_text(OWNER, encoding="ascii")
    os.utime(claim, (1, 1))  # stale
    real_rename = os.rename
    attempts: list[int] = []

    def refuse(src: Any, dst: Any) -> None:
        if Path(src) != claim:
            real_rename(src, dst)
            return
        attempts.append(1)
        if len(attempts) > cfg.claim_wait_timeout_s + 100:
            raise AssertionError("the waiter keeps trying to seize without ever reaching its deadline")
        raise PermissionError("held open by another process")

    monkeypatch.setattr(os, "rename", refuse)
    ticks = iter(range(1_000_000))
    sleeps: list[float] = []
    with pytest.raises(ArtifactError, match="wait_timeout_s"):
        fetch_file(spec, entry, dest, cfg, None, sleep=sleeps.append, clock=lambda: float(next(ticks)))
    assert attempts and set(sleeps) == {cfg.claim_poll_s} and len(sleeps) >= len(attempts) - 1
    assert s.hub.count() == 0 and claim.exists()


def test_a_claim_that_keeps_vanishing_between_the_two_looks_still_ends_at_the_wait_timeout(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same class as N1: the claim cannot be created and cannot be found (a rival cycles it); every turn of the
    # waiter must still reach the deadline and sleep.
    s = setup()
    spec, entry, dest, cfg = _one(s)
    tries: list[int] = []

    def never_ours(path: Path) -> str | None:
        tries.append(1)
        if len(tries) > cfg.claim_wait_timeout_s + 100:
            raise AssertionError("the waiter keeps looking without ever reaching its deadline")
        return None

    monkeypatch.setattr(fetch_module, "_try_claim", never_ours)
    ticks = iter(range(1_000_000))
    sleeps: list[float] = []
    with pytest.raises(ArtifactError, match="wait_timeout_s"):
        fetch_file(spec, entry, dest, cfg, None, sleep=sleeps.append, clock=lambda: float(next(ticks)))
    assert set(sleeps) == {cfg.claim_poll_s} and s.hub.count() == 0


def test_an_owner_whose_part_went_wrong_returns_present_when_a_verified_file_was_installed_meanwhile(
    setup: Any,
) -> None:
    # Retest N6: a frozen owner's part was changed or swept under it while another owner installed the verified file.
    s = setup(hold_after=12 * 1024)
    data = _big(s)
    spec, entry, dest, cfg = _one(s, **SLOW)
    results: list[Any] = []
    errors: list[str] = []

    def run() -> None:
        try:
            results.append(fetch_file(spec, entry, dest, cfg, None))
        except ArtifactError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=run, daemon=True)
    try:
        worker.start()
        assert s.hub.plan.held.wait(30)
        part = _wait_for_part(dest, 8192)
        with open(part, "r+b") as handle:  # the part goes wrong ...
            handle.write(b"\xff")
        dest.write_bytes(data)  # ... and TEST DOUBLE of the other owner: the verified file is installed
        s.hub.plan.gate.set()
        worker.join(60)
        assert not errors and [r.outcome for r in results] == ["present"]
        assert dest.read_bytes() == data
        assert sorted(p.name for p in dest.parent.iterdir()) == [dest.name]  # no part, no claim
    finally:
        s.hub.plan.gate.set()


def test_a_release_that_loses_the_seize_to_a_taker_tries_once_more_after_one_poll(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Retest N3: the first seize fails while the claim is still there (a taker holds it for a moment and then puts it
    # back); the owner waits one poll and removes its claim, instead of leaving an orphan beside the installed file.
    folder = root / "release"
    folder.mkdir()
    claim = folder / "weights.bin.claim"
    claim.write_text(OWNER, encoding="ascii")
    real_seize = fetch_module._seize
    calls: list[Path] = []

    def lose_the_first(path: Path) -> Path | None:
        calls.append(path)
        return None if len(calls) == 1 else real_seize(path)

    monkeypatch.setattr(fetch_module, "_seize", lose_the_first)
    sleeps: list[float] = []
    fetch_module._release_claim(claim, OWNER, 0.5, sleeps.append)
    assert sleeps == [0.5] and len(calls) == 2
    assert sorted(p.name for p in folder.iterdir()) == []
    calls.clear()
    sleeps.clear()
    fetch_module._release_claim(claim, OWNER, 0.5, sleeps.append)  # no claim at all: nothing to wait for
    assert sleeps == [] and len(calls) == 1


def test_a_seizer_that_lost_the_file_to_another_seizer_backs_off_without_a_warning(
    root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Retest N4: on Windows two renames of one claim can both report success; the second moves the already moved file.
    # The loser must see that its target is not there, take nothing and not warn that a claim "could not be put back".
    folder = root / "seize"
    folder.mkdir()
    claim = folder / "weights.bin.claim"
    real_rename = os.rename

    def moved_on_by_a_rival(src: Any, dst: Any) -> None:
        real_rename(src, dst)
        real_rename(dst, str(dst) + "-rival")  # TEST DOUBLE of the other seizer's rename by handle

    monkeypatch.setattr(os, "rename", moved_on_by_a_rival)
    claim.write_text(OWNER, encoding="ascii")
    with caplog.at_level("WARNING"):
        assert fetch_module._seize(claim) is None
    assert not [r for r in caplog.records if "put back" in r.getMessage()]


def test_a_taker_whose_seized_file_is_gone_takes_nothing_and_a_missing_file_is_not_put_back(
    root: Path, setup: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _one(setup())[3]
    folder = root / "gone"
    folder.mkdir()
    claim = folder / "weights.bin.claim"
    monkeypatch.setattr(
        fetch_module, "_seize", lambda path: folder / "weights.bin.claim.seized-0"
    )  # not there
    with caplog.at_level("WARNING"):
        assert fetch_module._take_over_if_stale(claim, cfg, time.time) == (False, None)
        fetch_module._put_back(folder / "weights.bin.claim.seized-0", claim)
    assert not caplog.records and not claim.exists()


def test_the_heartbeat_refreshes_only_a_claim_that_still_holds_its_own_token(root: Path) -> None:
    # Retest N5 (mutant MC: refresh whatever claim is there). The part is refreshed in the same turn that decides about
    # the claim, so once the part is fresh the foreign claim has been looked at.
    folder = root / "beat"
    folder.mkdir()
    claim = folder / "weights.bin.claim"
    part = folder / f"weights.bin.part-{OWNER}"

    def beat_until_the_part_is_fresh(watch: Path) -> None:
        deadline = time.monotonic() + 60
        with fetch_module._Heartbeat(claim, part, OWNER, 0.02):
            while watch.stat().st_mtime < 1000 and time.monotonic() < deadline:
                time.sleep(0.01)
        assert watch.stat().st_mtime >= 1000, "the heartbeat never beat"

    part.write_bytes(b"x")
    os.utime(part, (1, 1))
    claim.write_text("fedcba9876543210", encoding="ascii")  # a newer owner's claim
    os.utime(claim, (1, 1))
    beat_until_the_part_is_fresh(part)
    assert claim.stat().st_mtime == 1  # not ours: never refreshed
    claim.write_text(OWNER, encoding="ascii")  # our own claim
    os.utime(claim, (1, 1))
    os.utime(part, (1, 1))
    beat_until_the_part_is_fresh(claim)
    assert claim.stat().st_mtime >= 1000


def test_a_really_killed_owner_is_resumed_from_its_part_and_no_part_is_left(setup: Any) -> None:
    # Review F2: a spawned process is killed mid-download; the next owner waits until its claim is stale (a real 1 s),
    # adopts the part that the claim names, resumes it with a Range request and leaves nothing behind.
    s = setup(hold_after=16 * 1024)
    data = _big(s, 64 * 1024)
    overrides = {**SLOW, "model_store.download.claim.stale_s": 1.0}
    spec, entry, dest, cfg = _one(s, **overrides)
    ctx = multiprocessing.get_context("spawn")
    out = ctx.Queue()
    proc = ctx.Process(target=fetch_child, args=(str(s.root), s.settings(**overrides), spec.model_id, out))
    proc.start()
    try:
        assert s.hub.plan.held.wait(120)
        _wait_for_part(dest, 8192)
    finally:
        proc.kill()  # by handle, the only process this test started
        proc.join(30)
        s.hub.plan.gate.set()  # also on a failure: the server thread must not stay blocked
    left = _parts(dest)[0].stat().st_size  # what the dead owner left on disk
    result = fetch_file(spec, entry, dest, cfg, None)
    assert 8192 <= left <= 16 * 1024 and result.resumed_from == left
    assert [r.range for r in s.hub.requests("hub")] == [None, f"bytes={left}-"]
    assert dest.read_bytes() == data
    assert sorted(p.name for p in dest.parent.iterdir()) == [dest.name]  # no part, no claim, nothing seized


def test_a_part_that_changes_on_disk_behind_its_owner_is_never_installed(setup: Any) -> None:
    # Review F1 (second probe): the stream hashed by the owner is right, the file on disk is not. Only bytes that read
    # back from disk with the registry's size and SHA-256 may get the final name.
    s = setup(hold_after=12 * 1024)
    _big(s)
    spec, entry, dest, cfg = _one(s, **SLOW)
    errors: list[str] = []

    def run() -> None:
        try:
            fetch_file(spec, entry, dest, cfg, None)
        except ArtifactError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=run, daemon=True)
    try:
        worker.start()
        assert s.hub.plan.held.wait(30)
        part = _wait_for_part(dest, 8192)
        with open(part, "r+b") as handle:  # a second writer: one byte of the first block, same size
            first = handle.read(1)[0]
            handle.seek(0)
            handle.write(bytes([first ^ 0xFF]))
        s.hub.plan.gate.set()
        worker.join(60)
        assert errors and "SHA-256" in errors[0] and "never installed" in errors[0]
        assert not dest.exists() and not _parts(dest)
    finally:
        s.hub.plan.gate.set()  # a failing assertion must not leave the server thread blocked


def test_a_file_that_changes_right_after_publication_is_preserved_and_refused(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    real_publish = os.rename if os.name == "nt" else os.link

    def publish_then_corrupt(src: Any, dst: Any) -> None:
        real_publish(src, dst)
        with open(dst, "r+b") as handle:  # TEST DOUBLE of a late writer holding the same file
            handle.write(b"\xff")

    monkeypatch.setattr(os, "rename" if os.name == "nt" else "link", publish_then_corrupt)
    with pytest.raises(ArtifactError, match="destination changed after publication"):
        fetch_file(spec, entry, dest, cfg, None)
    assert dest.exists()


def test_a_stale_claim_is_taken_over_and_the_download_goes_on(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    claim.write_text("dead-owner", encoding="ascii")
    os.utime(claim, (1, 1))
    result = fetch_file(spec, entry, dest, cfg, None)
    assert (
        result.outcome == "downloaded" and dest.read_bytes() == s.data[spec.model_id] and not claim.exists()
    )


def test_threads_that_want_the_same_file_ask_the_hub_once(setup: Any) -> None:
    s = setup(delay_s=0.3)
    spec, entry, dest, cfg = _one(s)
    outcomes: list[str] = []
    errors: list[BaseException] = []  # a thread that dies must name its cause, not just leave a short list

    def work() -> None:
        try:
            outcomes.append(fetch_file(spec, entry, dest, cfg, None).outcome)
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    assert sorted(outcomes) == ["downloaded", "present", "present", "present"]
    assert s.hub.count() == 1 and dest.read_bytes() == s.data[spec.model_id]


def test_processes_that_want_the_same_models_ask_the_hub_once_per_file(setup: Any) -> None:
    s = setup(delay_s=0.4)
    settings = s.settings()
    ctx = multiprocessing.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=ensure_child, args=(str(s.root), settings, out)) for _ in range(2)]
    for p in procs:
        p.start()
    try:
        results = [out.get(timeout=120) for _ in procs]
    finally:
        for p in procs:
            p.join(timeout=30)
            if p.is_alive():
                p.terminate()
    assert results == ["ok", "ok"], results
    assert s.hub.count() == 5  # one GET per file in total, although two processes asked for all of them
    assert all(s.path(mid).read_bytes() == data for mid, data in s.data.items())


def test_files_of_one_run_are_fetched_concurrently_up_to_the_profile_value(setup: Any) -> None:
    wide = setup(delay_s=0.25)
    _ensure(wide, **{"model_store.download.parallel_files": 5})
    assert wide.hub.max_active > 1
    shutil.rmtree(wide.root / MODELS_DIR)
    one = setup(delay_s=0.05)
    _ensure(one, **{"model_store.download.parallel_files": 1})
    assert (
        one.hub.max_active == 1
    )  # (no assertion on elapsed time: the server's sleeps already bound it below)


# ---- the pass asks for the models first ------------------------------------------------------------------------------


def test_the_pass_downloads_missing_models_before_it_starts_a_worker(setup: Any, root: Path) -> None:
    s = setup()
    store, _, _ = build_decoded(root, 6)
    log = root / "events"
    log.mkdir()
    launcher = ThreadLauncher()
    report = run_pass(store, s.settings(), FaultPlan(str(log)), launcher=launcher)
    assert not report.failed and len(report.shards) == 2
    assert s.hub.count() == 5 and all(s.path(mid).read_bytes() == d for mid, d in s.data.items())
    assert launcher.started  # the workers ran on the downloaded files (they verify size and SHA-256 at load)


def test_with_downloading_off_the_pass_stops_before_any_worker_or_gpu_read(setup: Any, root: Path) -> None:
    s = setup()
    store, _, _ = build_decoded(root, 6)
    log = root / "events"
    log.mkdir()
    launcher, probe = ThreadLauncher(), FixedProbe(IDLE_GPU)
    with pytest.raises(ArtifactError, match="downloading is off") as caught:
        run_pass(
            store,
            s.settings(**{"model_store.download.enabled": False}),
            FaultPlan(str(log)),
            launcher=launcher,
            probe=probe,
        )
    assert "weights.bin" in str(caught.value) and "sha256" in str(caught.value)  # the list to upload
    assert launcher.started == [] and probe.calls == 0 and s.hub.count() == 0
