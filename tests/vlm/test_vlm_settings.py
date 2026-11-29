"""Settings of the VLM client: every operational value comes from the profile; a sentinel, a missing key or an
out-of-range value is refused with its dotted key (Configuration audit rows: override test and refusal test)."""

from __future__ import annotations

import copy
import math
import threading
from pathlib import Path
from typing import Any

import pytest

from curation.profile.sentinels import Sentinel
from curation.profile.waits import sleep_limit_s
from curation.vlm import VlmConfigError, VlmSettings
from curation.vlm.client import check_requests
from curation.vlm.transport import READ_BACKSTOP_FACTOR
from profile_helpers import LINUX_TIMEOUT_MAX, largest_accepted_socket_s, patch_linux_sleep_limits
from vlm_helpers import dict_config, make_settings


def build(cfg: Any, root: Path, roles: tuple[str, ...] = ("scorer",)) -> VlmSettings:
    return VlmSettings.from_config(cfg, root, roles)


def test_vlm_settings_ready_profile_builds(root: Path) -> None:
    s = make_settings(root)
    b = s.backends["main"]
    assert (b.provider, b.dialect, b.budget) == ("openai_compatible", "llama_server", 200)
    assert s.roles["scorer"].mode == "score_first_token"
    assert s.ledger_folder == "vlm-budget"
    assert s.image_max_side == 1024 and s.image_resample == "LANCZOS"


def test_vlm_settings_unused_roles_may_keep_sentinels(root: Path) -> None:
    """Only the roles asked for are validated: the teacher of a profile that is not ready does not block S7."""
    cfg = dict_config(root).set("vlm.roles.teacher.max_tokens", Sentinel("design_required"))
    build(cfg, root, ("scorer",))
    with pytest.raises(VlmConfigError, match=r"vlm\.roles\.teacher\.max_tokens"):
        build(cfg, root, ("scorer", "teacher"))


REFUSALS: list[tuple[str, Any]] = [
    ("vlm.backends.main.timeout_s", Sentinel("design_required")),
    ("vlm.backends.main.timeout_s", 0),
    ("vlm.backends.main.timeout_s", float("nan")),
    ("vlm.backends.main.timeout_s", True),
    ("vlm.backends.main.max_concurrency", Sentinel("fit_from_bench")),
    ("vlm.backends.main.max_concurrency", 0),
    ("vlm.backends.main.retries.max", -1),
    ("vlm.backends.main.retries.max", Sentinel("design_required")),
    ("vlm.backends.main.retries.backoff_s", -0.5),
    ("vlm.backends.main.retries.retry_429_without_retry_after", "yes"),
    ("vlm.backends.main.retries.retry_429_without_retry_after", Sentinel("design_required")),
    ("vlm.backends.main.retries.max_retry_after_s", -1),
    ("vlm.backends.main.retries.max_retry_after_s", float("nan")),
    ("vlm.backends.main.retries.max_retry_after_s", Sentinel("design_required")),
    ("vlm.backends.main.retries.jitter", 1.5),
    ("vlm.backends.main.retries.jitter", -0.1),
    ("vlm.backends.main.retries.jitter", Sentinel("design_required")),
    ("vlm.backends.main.retries.backoff_shape", "quadratic"),
    ("vlm.backends.main.retries.backoff_shape", "Linear"),
    ("vlm.backends.main.retries.backoff_shape", None),
    ("vlm.backends.main.retries.backoff_shape", 2),
    ("vlm.backends.main.retries.backoff_shape", Sentinel("design_required")),
    ("vlm.backends.main.admission.max_tries", 0),
    ("vlm.backends.main.admission.max_tries", -1),
    ("vlm.backends.main.admission.max_tries", 1.5),
    ("vlm.backends.main.admission.max_tries", True),
    ("vlm.backends.main.admission.max_tries", Sentinel("design_required")),
    ("vlm.backends.main.admission.pause_s", 0),
    ("vlm.backends.main.admission.pause_s", -0.1),
    ("vlm.backends.main.admission.pause_s", float("nan")),
    ("vlm.backends.main.admission.pause_s", float("inf")),
    ("vlm.backends.main.admission.pause_s", True),
    ("vlm.backends.main.admission.block_calls", 0),  # T-RESOPT-VLM refusal cases
    ("vlm.backends.main.admission.block_calls", 1.5),
    ("vlm.backends.main.admission.block_calls", True),
    ("vlm.backends.main.admission.block_calls", Sentinel("design_required")),
    ("vlm.image_memo_bytes", -1),
    ("vlm.image_memo_bytes", True),
    ("vlm.backends.main.admission.pause_s", "fast"),
    ("vlm.backends.main.admission.pause_s", Sentinel("design_required")),
    (
        "vlm.backends.main.thinking_off_wire",
        {"type": "disabled"},
    ),  # the llama_server dialect switches thinking off by template kwarg, never by a fragment (R2-4)
    ("vlm.backends.main.thinking_off_wire", Sentinel("deploy_required")),
    ("vlm.backends.main.structured_max_tokens", Sentinel("design_required")),
    ("vlm.backends.main.structured_max_tokens", 0),
    ("vlm.backends.main.dialect", None),
    ("vlm.backends.main.dialect", "other_engine"),
    ("vlm.backends.main.dialect", Sentinel("deploy_required")),
    ("vlm.backends.main.model.id", Sentinel("deploy_required")),
    ("vlm.backends.main.model.revision", Sentinel("pin_required")),
    ("vlm.backends.main.base_urls", [Sentinel("deploy_required")]),
    ("vlm.backends.main.base_urls", []),
    (
        "vlm.backends.main.base_urls",
        ["http://models.example.invalid/v1"],
    ),  # a non-loopback endpoint needs https
    (
        "vlm.backends.main.base_urls",
        ["https://user:pw@models.example.invalid/v1"],
    ),  # credentials inside a URL
    ("vlm.backends.main.base_urls", ["https://models.example.invalid/v1?key=1"]),
    ("vlm.backends.main.extra_headers", {"Authorization": "Bearer x"}),
    ("vlm.backends.main.extra_headers", {"x-api-key": "x"}),
    ("vlm.backends.main.scoring_fallback", "plain_text"),
    ("vlm.backends.main.unsupported_param_policy", "drop_silently"),
    ("vlm.backends.main.capability_probe", "yes"),
    ("vlm.backends.main.accepted_image_formats", Sentinel("deploy_required")),
    ("vlm.backends.main.accepted_image_formats", []),
    ("vlm.backends.main.accepted_image_formats", None),
    ("vlm.backends.main.accepted_image_formats", "jpeg"),
    ("vlm.backends.main.accepted_image_formats", ["jpeg", "jpeg"]),
    ("vlm.backends.main.accepted_image_formats", ["jpeg", "bmp"]),
    ("vlm.backends.main.accepted_image_formats", ["JPEG"]),
    ("vlm.backends.main.accepted_image_formats", ["jpeg", Sentinel("deploy_required")]),
    (
        "vlm.backends.main.accepted_image_formats",
        ["png", "webp"],
    ),  # the scorer role encodes its copies as jpeg
    ("vlm.backends.main.sampling_fields", Sentinel("deploy_required")),
    ("vlm.backends.main.sampling_fields", None),
    ("vlm.backends.main.sampling_fields", "temperature"),
    ("vlm.backends.main.sampling_fields", ["temperature", "temperature"]),
    ("vlm.backends.main.sampling_fields", ["temp"]),
    ("vlm.backends.main.sampling_fields", ["Temperature"]),
    ("vlm.backends.main.sampling_fields", ["stop", Sentinel("deploy_required")]),
    (
        "vlm.backends.main.sampling_fields",
        ["stop"],
    ),  # the scorer role sets temperature, which this backend would not take
    ("vlm.backends.main.provider", "other"),
    ("vlm.image_max_side", 0),
    ("vlm.image_max_side", "big"),
    ("vlm.image_max_side", True),
    ("integrity.max_image_pixels", 0),
    ("integrity.max_image_pixels", "many"),
    ("integrity.max_image_pixels", True),
    ("integrity.max_image_pixels", 1.5),
    ("vlm.image_resample", "nearest_neighbour_deluxe"),
    ("vlm.image_resample", Sentinel("design_required")),
    ("vlm.budget_calls.main", -1),
    ("vlm.budget_ledger", ""),
    ("vlm.roles.scorer.mode", "guess"),
    ("vlm.roles.scorer.max_tokens", 0),
    ("vlm.roles.scorer.image.transport", "carrier_pigeon"),
    ("vlm.roles.scorer.sampling.top_k", Sentinel("design_required")),
]


@pytest.mark.parametrize(("path", "bad"), REFUSALS, ids=[f"{p}={b!r}"[:70] for p, b in REFUSALS])
def test_vlm_settings_refusal_names_the_key(root: Path, path: str, bad: Any) -> None:
    cfg = dict_config(root).set(path, bad)
    with pytest.raises(VlmConfigError) as err:
        build(cfg, root)
    text = str(err.value)
    assert path.split(".")[-1] in text or path in text  # the dotted key (or its leaf) leads the message


def test_vlm_settings_missing_keys_are_refused_not_defaulted(root: Path) -> None:
    for path in (
        "vlm.backends.main.timeout_s",
        "vlm.backends.main.retries",
        "vlm.backends.main.retries.retry_429_without_retry_after",
        "vlm.backends.main.retries.max_retry_after_s",
        "vlm.backends.main.retries.jitter",
        "vlm.backends.main.retries.backoff_shape",
        "vlm.backends.main.admission",
        "vlm.backends.main.admission.max_tries",
        "vlm.backends.main.admission.pause_s",
        "vlm.backends.main.thinking_off_wire",
        "vlm.backends.main.structured_max_tokens",
        "vlm.backends.main.accepted_image_formats",
        "vlm.backends.main.sampling_fields",
        "vlm.backends.main.dialect",
        "vlm.budget_ledger",
        "vlm.budget_calls",
        "vlm.image_resample",
        "integrity.max_image_pixels",
    ):
        cfg = dict_config(root).delete(path)
        with pytest.raises(VlmConfigError, match="missing from the profile"):
            build(cfg, root)


def test_vlm_settings_budget_sentinel_is_kept_not_refused(root: Path) -> None:
    """A budget sentinel is a state, not a settings error: the ledger refuses every request (`BudgetNotSet`)."""
    cfg = dict_config(root).set("vlm.budget_calls.main", Sentinel("fit_from_pilot"))
    b = build(cfg, root).backends["main"]
    assert b.budget is None and b.budget_sentinel == "fit_from_pilot"


def test_vlm_settings_non_default_values_reach_the_settings(root: Path) -> None:
    """Override test of every client value: a non-default profile value is what the settings hold."""
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.timeout_s", 7.5)
    cfg.set("vlm.backends.main.max_concurrency", 3)
    cfg.set(
        "vlm.backends.main.retries",
        {
            "max": 4,
            "backoff_s": 0.25,
            "retry_429_without_retry_after": False,
            "max_retry_after_s": 12.5,
            "jitter": 0.4,
            "backoff_shape": "exponential",
        },
    )
    cfg.set("vlm.backends.main.admission", {"max_tries": 7, "pause_s": 0.125, "block_calls": 3})
    cfg.set("vlm.backends.main.structured_max_tokens", 77)
    cfg.set("vlm.backends.main.dialect", "vllm")
    cfg.set("vlm.backends.main.capability_probe", False)
    cfg.set(
        "vlm.backends.main.logprobs", "supported"
    )  # probe is refused without capability_probe (T-LOGPROBFB)
    cfg.set("vlm.backends.main.accepted_image_formats", ["webp", "png", "jpeg"])
    cfg.set("vlm.backends.main.sampling_fields", ["temperature", "stop"])
    for key in (
        "top_p",
        "top_k",
        "min_p",
        "presence_penalty",
        "frequency_penalty",
        "repetition_penalty",
        "seed",
    ):
        cfg.set(f"vlm.roles.scorer.sampling.{key}", None)  # the role sets only what the backend takes
    cfg.set("vlm.backends.main.base_urls", ["http://127.0.0.1:9/v1", "https://models.example.invalid/v1"])
    cfg.set("vlm.backends.main.extra_headers", {"x-team": "a"})
    cfg.set("vlm.backends.main.extra_body", {"k": [1, 2]})
    cfg.set("vlm.budget_calls.main", 3)
    cfg.set("vlm.budget_ledger", "ledger-x")
    cfg.set("vlm.image_max_side", 333)
    cfg.set("vlm.image_resample", "bicubic")
    cfg.set("integrity.max_image_pixels", 333000)
    s = build(cfg, root)
    b = s.backends["main"]
    assert (b.timeout_s, b.max_concurrency, b.retries_max, b.backoff_s) == (7.5, 3, 4, 0.25)
    assert (b.retry_429_without_retry_after, b.max_retry_after_s, b.jitter) == (False, 12.5, 0.4)
    assert (b.backoff_shape, b.admission_max_tries, b.admission_pause_s) == ("exponential", 7, 0.125)
    assert (b.structured_max_tokens, b.dialect, b.capability_probe, b.budget) == (77, "vllm", False, 3)
    assert b.logprobs == "supported"
    assert b.base_urls == ("http://127.0.0.1:9/v1", "https://models.example.invalid/v1")
    assert b.accepted_image_formats == ("jpeg", "png", "webp")  # a sorted set: the order is not content
    assert b.sampling_fields == ("temperature", "stop")
    assert dict(b.extra_headers) == {"x-team": "a"} and dict(b.extra_body) == {"k": [1, 2]}
    assert (s.ledger_folder, s.image_max_side, s.image_resample) == ("ledger-x", 333, "BICUBIC")
    assert s.max_image_pixels == 333000  # `integrity.max_image_pixels`, the one pixel rule of decode and VLM


def test_vlm_settings_the_backoff_shape_gives_linear_and_exponential_waits(root: Path) -> None:
    """Item 5: `linear` is `backoff_s * n`, `exponential` is `backoff_s * 2 ** (n - 1)`; the profile chooses."""
    cfg = dict_config(root).set("vlm.backends.main.retries.backoff_s", 0.5)
    linear = build(cfg, root).backends["main"]
    assert linear.backoff_shape == "linear"  # the example profiles' value
    assert [linear.retry_backoff(n) for n in (1, 2, 3, 4)] == [0.5, 1.0, 1.5, 2.0]
    exp = build(cfg.set("vlm.backends.main.retries.backoff_shape", "exponential"), root).backends["main"]
    assert [exp.retry_backoff(n) for n in (1, 2, 3, 4)] == [0.5, 1.0, 2.0, 4.0]


@pytest.mark.parametrize(
    ("shape", "backoff_s", "retries_max", "ok"),
    [
        ("exponential", 1.0, 10, True),
        ("exponential", 1.0, 2000, False),  # 2 ** 1999 seconds: no sleep can take it, refused at load
        ("exponential", 0.0, 2000, True),  # a zero base never overflows
        ("exponential", 1e300, 5, False),
        ("linear", 1e308, 5, False),  # 5e308 is not finite
        ("linear", 1.0, 2000, True),
    ],
)
def test_vlm_settings_a_wait_no_sleep_can_take_is_refused_at_load(
    root: Path, shape: str, backoff_s: float, retries_max: int, ok: bool
) -> None:
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.retries.backoff_shape", shape)
    cfg.set("vlm.backends.main.retries.backoff_s", backoff_s)
    cfg.set("vlm.backends.main.retries.max", retries_max)
    if ok:
        build(cfg, root)
    else:
        with pytest.raises(VlmConfigError, match=r"retries: backoff_s .* no sleep can take"):
            build(cfg, root)


# Rows hold a fixed factor of the sleep limit, never the limit itself: the limit falls with the machine's clock, so a
# value read at collection would put a different number in every parameter id per process (xdist needs identical ids).
@pytest.mark.parametrize(
    ("limit_factor", "max_retry_after_s", "ok"),
    [
        (None, 1e6, True),  # 2e6 s: inside the sleep bound of both platforms
        (0.45, None, True),  # the jitter can double the floor: 90 % of the bound loads
        (0.55, None, False),  # the doubled floor passes the bound on THIS platform
        (None, 1e12, False),  # refused on Windows (about 4.29e6) and Linux (about 4.6e9) alike
        (None, 1e300, False),
    ],
)
def test_vlm_settings_a_retry_after_floor_no_sleep_can_take_is_refused_at_load(
    root: Path, limit_factor: float | None, max_retry_after_s: float | None, ok: bool
) -> None:
    """F4: the `Retry-After` floor (`retries.max_retry_after_s`) is part of the longest wait, not only the backoff.
    The sleep limit differs by platform and falls with the machine's clock (`waits.sleep_limit_s`, N139), so the
    boundary rows are written in terms of it, with 10 % either side; the same profile can load on one platform and be
    refused on another (`_check_longest_wait`)."""
    if limit_factor is not None:
        max_retry_after_s = sleep_limit_s() * limit_factor  # read here, in the test body
    assert max_retry_after_s is not None
    cfg = dict_config(root).set("vlm.backends.main.retries.max_retry_after_s", max_retry_after_s)
    if ok:
        assert build(cfg, root).backends["main"].max_retry_after_s == max_retry_after_s
    else:
        with pytest.raises(
            VlmConfigError, match=r"retries: backoff_s .*max_retry_after_s .*no sleep can take"
        ):
            build(cfg, root)


@pytest.mark.parametrize(
    ("pause_s", "max_tries", "ok"),
    [
        (0.05, 4, True),  # the example profile
        (1000.0, 1000, True),  # about 1e6 s: inside the sleep bound of both platforms
        (1e300, 4, False),
        (1e12, 4, False),  # refused on Windows and Linux alike
        (1.0, 10**400, False),  # an integer too large for a float: refused, not an OverflowError
        # the `+ 1` of `pause_s * (max_tries + 1)` (T-012c item 5): five factors, not four, so 4.5 and 5.5 fall
        # on either side of the bound only when the settle wait counts the extra pause
        # a string row is a divisor of the sleep limit, resolved in the test body (see the note above the earlier list)
        ("5.5", 4, True),
        ("4.5", 4, False),
    ],
)
def test_vlm_settings_a_settle_wait_no_sleep_can_take_is_refused_at_load(
    root: Path, pause_s: float | str, max_tries: int, ok: bool
) -> None:
    """The settle wait `pause_s * (max_tries + 1)` is a wait like the retry waits and is checked the same way."""
    if isinstance(pause_s, str):
        pause_s = sleep_limit_s() / float(pause_s)
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.admission.pause_s", pause_s)
    cfg.set("vlm.backends.main.admission.max_tries", max_tries)
    if ok:
        assert build(cfg, root).backends["main"].admission_max_tries == max_tries
    else:
        with pytest.raises(VlmConfigError, match=r"admission: pause_s .*settle wait no sleep can take"):
            build(cfg, root)


def test_vlm_settings_a_sleep_between_the_linux_sleep_limit_and_the_thread_limit_is_refused_at_load(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CI window 20: on Linux `time.sleep` stops at about half of `TIMEOUT_MAX` (the deadline `monotonic + timeout` leaves
    the int64 of nanoseconds, N139), so the settle wait and the retry waits are held to that, not to `TIMEOUT_MAX`. A
    labelled double of the Linux limits (thread limit and clock) makes the Windows run exercise it too."""
    patch_linux_sleep_limits(monkeypatch)
    big = 0.75 * LINUX_TIMEOUT_MAX  # above half the room, below the thread limit
    settle = dict_config(root).set(
        "vlm.backends.main.admission", {"max_tries": 4, "pause_s": big / 5, "block_calls": 1}
    )
    with pytest.raises(VlmConfigError, match=r"admission: pause_s .*settle wait no sleep can take"):
        build(settle, root)
    floor = dict_config(root).set("vlm.backends.main.retries.max_retry_after_s", big / 2)
    with pytest.raises(VlmConfigError, match=r"retries: backoff_s .*max_retry_after_s .*no sleep can take"):
        build(floor, root)
    fine = sleep_limit_s() * 0.9
    ok = dict_config(root).set(
        "vlm.backends.main.admission", {"max_tries": 4, "pause_s": fine / 5, "block_calls": 1}
    )
    assert build(ok, root).backends["main"].admission_pause_s == fine / 5


def test_vlm_settings_the_jitter_is_a_closed_fraction_both_ends_load_and_the_next_float_is_refused(
    root: Path,
) -> None:
    """Class sweep of T-012c (every load-time check against a row that pins its boundary): `jitter` had refusals at 1.5
    and -0.1 only, so `value > 1` could have become `>= 1` unnoticed."""
    cfg = dict_config(root)
    for ok in (0.0, 1.0):
        assert (
            build(copy.deepcopy(cfg).set("vlm.backends.main.retries.jitter", ok), root)
            .backends["main"]
            .jitter
            == ok
        )
    for bad in (math.nextafter(1.0, 2.0), -math.ulp(0.0)):
        with pytest.raises(VlmConfigError, match=r"retries\.jitter"):
            build(copy.deepcopy(cfg).set("vlm.backends.main.retries.jitter", bad), root)


def test_vlm_settings_a_request_timeout_the_platform_cannot_take_is_refused_at_load(root: Path) -> None:
    """T-012c item 1: `timeout_s` reaches `threading.Timer(timeout_s)` and urllib3's connect and read timeouts
    (`READ_BACKSTOP_FACTOR * timeout_s`), the last two through `socket.settimeout`. The boundary is what the platform
    takes (the tighter of the timer bound and half the socket limit; on Windows the socket limit, N137), found with
    the platform's own calls and the protocol limit the source applies first (`largest_accepted_socket_s`: on Linux
    the bisection alone answers 1e12, CPython clamps silently), so the rows hold on every platform. Both sides of it,
    and the extremes."""
    limit = min(threading.TIMEOUT_MAX, largest_accepted_socket_s() / READ_BACKSTOP_FACTOR)
    cfg = dict_config(root)
    assert build(cfg.set("vlm.backends.main.timeout_s", limit), root).backends["main"].timeout_s == limit
    for value in (math.nextafter(limit, math.inf), threading.TIMEOUT_MAX * 1.01, 1e12, 1e300):
        with pytest.raises(VlmConfigError, match=r"vlm\.backends\.main\.timeout_s: .*can take"):
            build(copy.deepcopy(cfg).set("vlm.backends.main.timeout_s", value), root)


def test_vlm_settings_cloud_backend_rules(root: Path) -> None:
    cfg = dict_config(root, scorer="cloud_claude")
    b = build(cfg, root).backends["cloud_claude"]
    assert (b.provider, b.dialect, b.api_key_file, b.model_id) == (
        "anthropic",
        None,
        ".secrets/claude.api-key",
        "claude-haiku-5-5",
    )
    with pytest.raises(VlmConfigError, match="dialect"):
        build(copy.deepcopy(cfg).set("vlm.backends.cloud_claude.dialect", "vllm"), root)
    with pytest.raises(VlmConfigError, match="api_key_file"):
        build(copy.deepcopy(cfg).set("vlm.backends.cloud_claude.api_key_file", None), root)


NO_SAMPLING = ("temperature", "top_p", "top_k", "min_p", "presence_penalty", "frequency_penalty")


def test_vlm_settings_a_backend_that_takes_no_sampling_refuses_a_role_value(root: Path) -> None:
    """T-ANTHFIX: the Claude API 2026-10-21 takes no temperature/top_p/top_k, so a role value for such a backend is
    refused at load (not learned from a 400 at run time), and null leaves the key out."""
    cfg = dict_config(root, scorer="cloud_claude").set("vlm.backends.cloud_claude.sampling_fields", ["stop"])
    with pytest.raises(VlmConfigError, match=r"vlm\.roles\.scorer\.sampling\.temperature.*sampling_fields"):
        build(cfg, root)
    for key in (*NO_SAMPLING, "repetition_penalty", "seed"):
        cfg.set(f"vlm.roles.scorer.sampling.{key}", None)
    cfg.set("vlm.roles.scorer.sampling.stop", [])
    assert build(cfg, root).backends["cloud_claude"].sampling_fields == ("stop",)
    cfg.set("vlm.roles.scorer.sampling.stop", ["END"])  # stop is listed, so it may be set
    build(cfg, root)
    cfg.set("vlm.backends.cloud_claude.sampling_fields", [])  # an API that takes none at all
    with pytest.raises(VlmConfigError, match=r"sampling\.stop"):
        build(cfg, root)


def test_vlm_settings_the_shipped_example_lists_what_each_api_takes(root: Path) -> None:
    from profile_helpers import EXAMPLE, read_yaml

    backends = read_yaml(root, EXAMPLE)["vlm"]["backends"]
    assert backends["cloud_claude"]["sampling_fields"] == ["stop"]
    assert "temperature" in backends["cloud_gemini"]["sampling_fields"]
    assert "min_p" not in backends["cloud_gemini"]["sampling_fields"]
    assert len(backends["main"]["sampling_fields"]) == 9


BAD_FRAGMENTS: list[Any] = [
    None,
    {},
    {"thinking": {}},  # an empty level
    {"thinking": {"type": None}},  # a null leaf
    {"thinking": {"type": ["a"]}},  # a list leaf
    {"thinking": {"": "x"}},  # an empty key
    {"thinking": {"type": ""}},  # an empty text leaf
    {"thinking": {"budget": float("nan")}},
    {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}},  # deeper than the parser limit
    "disabled",
    Sentinel("deploy_required"),
]


def test_vlm_settings_thinking_off_wire_is_a_profile_value_where_the_switch_depends_on_the_model(
    root: Path,
) -> None:
    """Choice B, generalised (N-3): a body fragment for anthropic, gemini and the openai_generic dialect."""
    claude = dict_config(root, scorer="cloud_claude")
    assert build(claude, root).backends["cloud_claude"].thinking_off_wire == {
        "thinking": {"type": "disabled"}
    }
    other = copy.deepcopy(claude).set(
        "vlm.backends.cloud_claude.thinking_off_wire", {"thinking": {"type": "between_tools"}}
    )
    assert build(other, root).backends["cloud_claude"].thinking_off_wire == {
        "thinking": {"type": "between_tools"}
    }
    for bad in BAD_FRAGMENTS:
        with pytest.raises(VlmConfigError, match="thinking_off_wire"):
            build(copy.deepcopy(claude).set("vlm.backends.cloud_claude.thinking_off_wire", bad), root)
    gemini = dict_config(root, scorer="cloud_gemini")
    assert build(gemini, root).backends["cloud_gemini"].thinking_off_wire == {
        "generationConfig": {"thinkingConfig": {"thinkingBudget": 0}}
    }
    level = {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}}
    assert (
        build(copy.deepcopy(gemini).set("vlm.backends.cloud_gemini.thinking_off_wire", level), root)
        .backends["cloud_gemini"]
        .thinking_off_wire
        == level
    )
    for bad in BAD_FRAGMENTS:
        with pytest.raises(VlmConfigError, match="thinking_off_wire"):
            build(copy.deepcopy(gemini).set("vlm.backends.cloud_gemini.thinking_off_wire", bad), root)


def test_vlm_settings_thinking_off_wire_follows_the_dialect_of_an_openai_compatible_backend(
    root: Path,
) -> None:
    """`openai_generic` needs the fragment; `llama_server` and `vllm` switch through the template key and refuse it."""
    wire = {"reasoning_effort": "none"}
    for dialect in ("llama_server", "vllm"):
        cfg = dict_config(root).set("vlm.backends.main.dialect", dialect)
        assert build(cfg, root).backends["main"].thinking_off_wire is None
        with pytest.raises(VlmConfigError, match="thinking_off_wire"):
            build(copy.deepcopy(cfg).set("vlm.backends.main.thinking_off_wire", wire), root)
    generic = dict_config(root).set("vlm.backends.main.dialect", "openai_generic")
    with pytest.raises(VlmConfigError, match="thinking_off_wire"):
        build(copy.deepcopy(generic), root)  # the ready profile holds null: not enough for this dialect
    with_wire = copy.deepcopy(generic).set("vlm.backends.main.thinking_off_wire", wire)
    assert build(with_wire, root).backends["main"].thinking_off_wire == wire


def test_vlm_settings_engine_native_output_is_refused(root: Path) -> None:
    cfg = dict_config(root)
    cfg.set("vlm.roles.scorer.mode", "structured_answer")
    cfg.set("vlm.roles.scorer.output.format", "json_schema")
    cfg.set("vlm.roles.scorer.output.transport", "engine_native")
    with pytest.raises(VlmConfigError, match="engine_native"):
        build(cfg, root)


def test_vlm_settings_same_model_two_budgets_is_refused(root: Path) -> None:
    """Decision 88 is a total per model: two backends on one provider and model share a ledger, so one number."""
    cfg = dict_config(root)
    cfg.values["vlm"]["backends"]["second"] = copy.deepcopy(cfg.values["vlm"]["backends"]["main"])
    cfg.set("vlm.budget_calls.second", 1)
    cfg.set("vlm.roles.teacher.backend", "second")
    with pytest.raises(VlmConfigError, match="share one ledger"):
        build(cfg, root, ("scorer", "teacher"))
    cfg.set("vlm.budget_calls.second", 200)
    build(cfg, root, ("scorer", "teacher"))


def test_vlm_settings_no_role_is_refused(root: Path) -> None:
    with pytest.raises(VlmConfigError, match="at least one role"):
        build(dict_config(root), root, ())


IMAGE_ONLY_KEYS = (
    "vlm.image_max_side",
    "vlm.image_resample",
    "vlm.image_memo_bytes",
    "integrity.max_image_pixels",
    "vlm.backends.main.accepted_image_formats",
    "vlm.backends.main.max_request_image_bytes",
)


def test_vlm_settings_text_only_role_does_not_require_or_read_image_keys(root: Path) -> None:
    """Decision 606: a text-only role (`image: null`, such as the concept tree's `relation_labeler`) neither
    requires nor reads any image-only key, while image-sending roles still refuse every one when absent or sentinel."""
    absent = dict_config(root)
    for path in IMAGE_ONLY_KEYS:
        absent.delete(path)
    text_only = build(absent, root, ("relation_labeler",))
    assert (
        text_only.image_max_side,
        text_only.image_resample,
        text_only.max_image_pixels,
        text_only.image_memo_bytes,
    ) == (None, None, None, None)
    assert text_only.backends["main"].accepted_image_formats is None
    assert text_only.backends["main"].max_request_image_bytes is None
    check_requests(text_only)

    sentinels = (
        dict_config(root)
        .set("vlm.image_resample", Sentinel("design_required"))
        .set("vlm.backends.main.accepted_image_formats", Sentinel("deploy_required"))
        .set("vlm.backends.main.max_request_image_bytes", Sentinel("deploy_required"))
    )
    check_requests(build(sentinels, root, ("relation_labeler",)))
    # stage-only resampling validation does not run when no requested role sends images
    bad_resample = dict_config(root).set("vlm.image_resample", "not_a_pillow_filter")
    check_requests(build(bad_resample, root, ("relation_labeler",)))

    # an adapter with fixed `media_types` (anthropic) also passes `check_requests` for a text-only role
    claude_text = (
        dict_config(root)
        .set("vlm.roles.relation_labeler.backend", "cloud_claude")
        .delete("vlm.backends.cloud_claude.accepted_image_formats")
        .delete("vlm.backends.cloud_claude.max_request_image_bytes")
    )
    check_requests(build(claude_text, root, ("relation_labeler",)))

    # image-sending roles (`scorer`, or mixed with `relation_labeler`) still refuse every image-only key
    for path in IMAGE_ONLY_KEYS:
        with pytest.raises(VlmConfigError, match="missing from the profile"):
            build(dict_config(root).delete(path), root, ("scorer",))
        with pytest.raises(VlmConfigError, match="missing from the profile"):
            build(dict_config(root).delete(path), root, ("scorer", "relation_labeler"))

    # mixed roles on different backends: only the text-only backend omits backend image keys
    split = (
        dict_config(root)
        .set("vlm.roles.relation_labeler.backend", "cloud_gemini")
        .delete("vlm.backends.cloud_gemini.accepted_image_formats")
        .delete("vlm.backends.cloud_gemini.max_request_image_bytes")
    )
    mixed = build(split, root, ("scorer", "relation_labeler"))
    assert mixed.backends["main"].accepted_image_formats is not None
    assert mixed.backends["cloud_gemini"].accepted_image_formats is None
    assert mixed.backends["cloud_gemini"].max_request_image_bytes is None
    check_requests(mixed)


def test_mixed_backends_preserve_or_omit_formats_in_stage_identity(root: Path) -> None:
    from curation.vlm.stage import backend_identity, request_identity

    cfg = dict_config(root).set("vlm.roles.keyword_scorer.backend", "cloud_gemini")
    cfg.set("vlm.roles.keyword_scorer.image", None)
    mixed = build(cfg, root, ("scorer", "keyword_scorer"))
    formats = mixed.backends["cloud_gemini"].accepted_image_formats
    assert formats is not None
    assert backend_identity(mixed.backends["cloud_gemini"])["accepted_image_formats"] == sorted(formats)
    before = request_identity(mixed)
    cfg.delete("vlm.backends.cloud_gemini.accepted_image_formats")
    omitted = build(cfg, root, ("scorer", "keyword_scorer"))
    assert backend_identity(omitted.backends["cloud_gemini"])["accepted_image_formats"] is None
    assert request_identity(omitted) != before
