"""Model location and download (decision 122): a given folder is used as is, the default folder is looked at next, and only
missing files there are downloaded, from the pinned source, verified before they get their final name. Every test talks
to the loopback double of the hub (`fake_hub.py`), never to the real network.

Platform note (Linux and Python 3.11): sockets are `127.0.0.1` with an OS-chosen port; file modification times are set
with `os.utime` (works on both); the multi-process test uses the `spawn` start method like the pass itself; no test
needs a symbolic link or a signal."""

from __future__ import annotations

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
from curation.gpu_pass.artifacts import model_folder
from curation.gpu_pass.fetch import CLAIM_SUFFIX, PART_INFIX, fetch_file, read_token, source_url
from curation.gpu_pass.modelstore import ensure_models
from doubles import FaultPlan
from fake_hub import FakeHub, Plan
from gp_helpers import (
    IDLE_GPU,
    FixedProbe,
    ThreadLauncher,
    build_decoded,
    ensure_child,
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
        self.data = {mid: (root / "models" / mid / "weights.bin").read_bytes() for mid in registry}
        shutil.rmtree(root / "models")
        for mid, entry in registry.items():
            entry["repository"], entry["revision"] = f"acme/{mid}", REV
        self.registry = registry
        self.hub = FakeHub(Plan(files={_hub_urls(mid): data for mid, data in self.data.items()}, **plan))

    def settings(self, **overrides: Any) -> GpuPassSettings:
        base: dict[str, Any] = {"model_store.download.hub_endpoint": self.hub.endpoint}
        base.update(overrides)
        return settings_of(self.root, models=self.registry, **base)

    def path(self, model_id: str) -> Path:
        return self.root / "models" / model_id / "weights.bin"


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
    assert "weights.bin" in str(caught.value) and not (s.root / "models" / mid).exists()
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


def _one(s: Setup, model_id: str = "siglip2-so400m") -> tuple[Any, Any, Path, Any]:
    settings = s.settings()
    spec = next(m for m in settings.models() if m.model_id == model_id)
    dest = s.path(model_id)
    return spec, spec.files[0], dest, settings.download


def test_a_dead_owners_partial_file_is_adopted_and_resumed(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    dead = dest.with_name(dest.name + PART_INFIX + "deadbeef")
    dead.write_bytes(s.data[spec.model_id][:9])
    os.utime(dead, (1, 1))  # untouched for decades: its owner is gone
    result = fetch_file(spec, entry, dest, cfg, None)
    assert result.outcome == "downloaded" and result.resumed_from == 9
    assert dest.read_bytes() == s.data[spec.model_id] and not dead.exists()
    assert [r.range for r in s.hub.requests("hub")] == ["bytes=9-"]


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


def test_a_waiter_gives_up_after_the_wait_timeout(setup: Any) -> None:
    s = setup()
    spec, entry, dest, cfg = _one(s)
    dest.parent.mkdir(parents=True)
    dest.with_name(dest.name + CLAIM_SUFFIX).write_text("other-owner", encoding="ascii")
    ticks = iter(range(10_000))
    with pytest.raises(ArtifactError, match="another process has been downloading"):
        fetch_file(spec, entry, dest, cfg, None, sleep=lambda _: None, clock=lambda: float(next(ticks)))
    assert s.hub.count() == 0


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

    def work() -> None:
        outcomes.append(fetch_file(spec, entry, dest, cfg, None).outcome)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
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
    shutil.rmtree(wide.root / "models")
    one = setup(delay_s=0.05)
    started = time.monotonic()
    _ensure(one, **{"model_store.download.parallel_files": 1})
    assert one.hub.max_active == 1 and time.monotonic() - started > 0.2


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
