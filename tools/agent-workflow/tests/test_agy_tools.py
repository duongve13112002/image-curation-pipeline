"""T-AGYTOOLS (U-25, decisions 577, 578, 641, 643, 644): the guarded agy search and web tools.

Hook inputs are synthetic (the stdin shape of `test_agy_guard`); no agy runs and nothing leaves the machine. The
search-tool and URL-reader argument specs used here are LABELLED TEST DOUBLES (key names are leads from N216 and the
binary strings, N224): production `SEARCH_TOOLS` and `URL_TOOLS` stay empty until the M0 capture measures them (N225).
`.secrets` here is a decoy folder in the test's own temp tree, never the project's folder.
"""

from __future__ import annotations

import importlib.util
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from aw_helpers import make_link
from hypothesis import given
from hypothesis import strategies as st

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TB = _load("t_agy_build_tools", HERE / "test_agy_build.py")
TG = _load("t_agy_guard_tools", HERE / "test_agy_guard.py")
probe = _load("agy_probe_tools", HERE.parent / "agy_probe.py")
ab, g = TB.ab, TG.g
# one guard module: a labelled spec patched on `g` is the one the backend reads
assert ab.guard() is g

# test-only: the lead key names of a recursive search tool (N216 page; not measured)
GREP_SPEC = {
    "root": "SearchPath",
    "recursive": True,
    "globs": ("Includes",),
    "texts": ("Query",),
    "ints": (),
    "bools": ("CaseInsensitive",),
}
LIST_SPEC = {"root": "DirectoryPath", "recursive": False, "globs": (), "texts": ()}
LIST_SPEC.update(ints=(), bools=())
URL_TOOL = "read_url_content"  # test-only lead name (N224 row 5)
HOSTS = ["docs.python.org", "pypi.org"]


def search(**over: Any) -> dict[str, Any]:
    base = {
        "list_dir": True,
        "grep_search": True,
        "find_by_name": False,
        "max_walk_entries": 50,
        "max_walk_bytes": 1_000_000,
        "max_pattern_chars": 64,
    }
    return {**base, **over}


def web(**over: Any) -> dict[str, Any]:
    base = {
        "search_web": True,
        "read_url": True,
        "url_hosts": {"mode": "allowlist", "hosts": list(HOSTS)},
        "url_deny_suffixes": ["corp"],
        "url_allow_query": False,
        "max_url_path_chars": 64,
        "max_calls_per_turn": 3,
        "max_query_chars": 80,
        "max_url_chars": 200,
    }
    return {**base, **over}


@pytest.fixture
def specs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled double: admit the lead specs so the checks run through `run` (production maps stay empty)."""
    monkeypatch.setitem(g.SEARCH_TOOLS, "grep_search", GREP_SPEC)
    monkeypatch.setitem(g.SEARCH_TOOLS, "list_dir", LIST_SPEC)
    monkeypatch.setitem(g.URL_TOOLS, URL_TOOL, "Url")
    grep_keys = (frozenset({"SearchPath", "Query"}), frozenset({"Includes", "CaseInsensitive"}))
    monkeypatch.setitem(g.TOOL_ARGS, "grep_search", grep_keys)
    monkeypatch.setitem(g.TOOL_ARGS, "list_dir", (frozenset({"DirectoryPath"}), frozenset()))
    monkeypatch.setitem(g.TOOL_ARGS, URL_TOOL, (frozenset({"Url"}), frozenset()))


def world(tmp_path: Path, **kw: Any) -> dict[str, Any]:
    kw.setdefault("search", search())
    kw.setdefault("web", web())
    tmp_path.mkdir(parents=True, exist_ok=True)
    made: dict[str, Any] = TG.make_world(tmp_path, **kw)
    return made


def ask(
    w: dict[str, Any], name: str, args: dict[str, Any], step: int = 2, mode: str = "pre"
) -> dict[str, Any]:
    out: dict[str, Any] = TG.reply(w, TG.event(w["ws"], name, args, step=step, mode=mode), mode)
    return out


def tree(ws: Path) -> Path:
    root = ws / "src"
    (root / "pkg").mkdir(parents=True)
    (root / "a.py").write_text("x\n", encoding="utf-8")
    (root / "pkg" / "b.py").write_text("y\n", encoding="utf-8")
    return root


def grep(root: Path, **extra: Any) -> dict[str, Any]:
    return {"SearchPath": str(root), "Query": "x", **extra}


# ---- policy shape (shipped off; every bound validated) -----------------------------------------------------------


def test_policy_requires_the_new_keys(tmp_path: Path) -> None:
    w = world(tmp_path)
    data = json.loads(w["policy_path"].read_text(encoding="utf-8"))
    for key in ("search", "web", "egress_paths", "agent"):
        broken = {k: v for k, v in data.items() if k != key}
        w["policy_path"].write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(g.Denied, match="unexpected shape"):
            g.load_policy(w["policy_path"])


@pytest.mark.parametrize(
    ("part", "over", "match"),
    [
        ("search", {"max_walk_entries": 0}, "max_walk_entries"),
        ("search", {"max_walk_bytes": True}, "max_walk_bytes"),
        ("search", {"list_dir": 1}, "list_dir"),
        ("search", {"extra": 1}, "exactly"),
        ("web", {"max_calls_per_turn": 0}, "max_calls_per_turn"),
        ("web", {"max_calls_per_turn": 1001}, "max_calls_per_turn"),
        ("web", {"max_query_chars": g.MAX_EGRESS_CHARS + 1}, "max_query_chars"),
        ("web", {"max_url_chars": 0}, "max_url_chars"),
        ("web", {"max_url_chars": g.MAX_EGRESS_CHARS + 1}, "max_url_chars"),
        ("web", {"url_hosts": {"mode": "allowlist", "hosts": []}}, "empty allowlist"),
        ("web", {"url_hosts": {"mode": "allowlist", "hosts": ["127.0.0.1"]}}, "not a host name"),
        ("web", {"url_hosts": {"mode": "allowlist", "hosts": ["a.org", "a.org"]}}, "twice"),
        ("web", {"url_hosts": {"mode": "open"}}, "mode"),
        ("web", {"url_deny_suffixes": ["Corp"]}, "url_deny_suffixes"),
        ("web", {"url_allow_query": "no"}, "url_allow_query"),
    ],
)
def test_grant_refusals(part: str, over: dict[str, Any], match: str) -> None:
    s, wb = search(), web()
    (s if part == "search" else wb).update(over)
    with pytest.raises(g.Denied, match=match):
        g.validate_grants(s, wb)


def rewrite(w: dict[str, Any], **over: Any) -> None:
    data = json.loads(w["policy_path"].read_text(encoding="utf-8"))
    data.update(over)
    w["policy_path"].write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("egress_paths", "not a list"),
        ("egress_paths", ["relative/ws"]),
        ("egress_paths", []),
        ("egress_paths", [5]),
        ("agent", "pm-agy-ab12.md"),
        ("agent", {"file": "rel/a.md", "sha256": "0" * 64}),
        ("agent", {"file": "{abs}", "sha256": "XYZ"}),
        ("agent", {"file": "{abs}"}),
        ("agent", {"file": "{abs}", "sha256": "0" * 64, "extra": 1}),
    ],
)
def test_policy_refuses_malformed_egress_or_agent(tmp_path: Path, key: str, value: Any) -> None:
    """Build review 1 F3: `load_policy` refuses each malformed host-written field."""
    w = world(tmp_path)
    if isinstance(value, dict) and value.get("file") == "{abs}":
        value = {**value, "file": str(w["ws"] / ".agents" / "agents" / "a.md")}
    rewrite(w, **{key: value})
    with pytest.raises(g.Denied, match=key):
        g.load_policy(w["policy_path"])


def test_policy_paths_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pre-mortem 28 (A-P3-9): an empty or relative profile path never becomes a match-all egress path."""
    w = world(tmp_path)
    for bad in ([str(w["ws"]), ""], [str(w["ws"]), "ws"]):
        rewrite(w, egress_paths=bad)
        with pytest.raises(g.Denied, match="egress_paths"):
            g.load_policy(w["policy_path"])
    for raw in ("", "relative"):
        monkeypatch.setenv(ab.USER_PROFILE_ENV, raw)
        with pytest.raises(SystemExit, match=ab.USER_PROFILE_ENV):
            ab.egress_paths(tmp_path, w["ws"])


def test_budget_zero_is_valid_only_with_web_off() -> None:
    off = web(search_web=False, read_url=False, max_calls_per_turn=0)
    assert g.validate_grants(search(), off)[1]["max_calls_per_turn"] == 0


def test_shipped_profile_grants_nothing() -> None:
    """Decision 641 (staged, gates G-S1 and G-W1): the tracked profile enables no search or web tool yet."""
    cfg = ab.load_agy_config()
    for name, role in cfg["roles"].items():
        assert not any(role["search"][t] for t in g.SEARCH_KEYS), name
        assert not any(role["web"][t] for t in g.WEB_KEYS), name
        assert role["web"]["url_hosts"]["mode"] == "allowlist", name  # decision 643


# ---- search_web (measured: N224 row 1) ---------------------------------------------------------------------------


def test_search_web_is_denied_when_the_role_has_no_web(tmp_path: Path) -> None:
    w = world(tmp_path, web=web(search_web=False))
    out = ask(w, "search_web", {"query": "python urllib"})
    assert out["decision"] == "deny" and "is not allowed for this run" in out["reason"]


def test_search_web_allowed_and_receipted(tmp_path: Path) -> None:
    w = world(tmp_path)
    assert ask(w, "search_web", {"query": "python urllib.parse urlsplit"}) == {"decision": "allow"}
    (row,) = g.load_receipts(w["state"])
    assert row["web_kind"] == "search" and row["egress"] == "python urllib.parse urlsplit"
    assert row["web_calls_used"] == 1 and len(row["egress_sha256"]) == 64


@pytest.mark.parametrize(
    "query",
    ["see {ws}/code.py", "C:\\Users\\x", "D:/data", "\\\\host\\share", "a" * 81, ""]
    + ["line\nbreak", "{ws_pct}"],
)
def test_search_web_query_refusals(tmp_path: Path, query: str) -> None:
    w = world(tmp_path)
    ws = str(w["ws"])
    pct = ws.replace("\\", "%5C").replace(":", "%3A")
    text = query.replace("{ws}", ws.replace("\\", "/")).replace("{ws_pct}", pct)
    assert ask(w, "search_web", {"query": text})["decision"] == "deny"


def test_web_budget_counts_allowed_calls(tmp_path: Path) -> None:
    w = world(tmp_path, web=web(max_calls_per_turn=2))
    assert ask(w, "search_web", {"query": "a b"}, step=2)["decision"] == "allow"
    assert ask(w, "search_web", {"query": "a c"}, step=3)["decision"] == "allow"
    out = ask(w, "search_web", {"query": "a d"}, step=4)
    assert out["decision"] == "deny" and "budget" in out["reason"]


def test_web_budget_parallel_without_prefixes(tmp_path: Path) -> None:
    """A-P1-1: two web calls at once on a role with no command prefixes still decide one at a time."""
    w = world(tmp_path, web=web(max_calls_per_turn=1))
    assert w["policy"]["tools"]["run_command"]["prefixes"] == []
    out: list[dict[str, Any]] = []

    def one(s: int) -> None:
        out.append(ask(w, "search_web", {"query": f"q {s}"}, step=s))

    calls = [threading.Thread(target=one, args=(s,)) for s in (2, 3, 4, 5)]
    for t in calls:
        t.start()
    for t in calls:
        t.join()
    assert sorted(o["decision"] for o in out).count("allow") == 1


def test_lock_taken_for_web_without_prefixes() -> None:
    tools = {"write_file": False, "edit_file": False, "run_command": {"prefixes": []}}
    policy = {"tools": tools, "search": search(), "web": web()}
    assert g.blocking("search_web", policy) == frozenset()
    assert g.blocking("read_file", policy) is None


# ---- URL reader (checks built; the tool name waits for M0) -------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://docs.python.org/3/library/urllib.parse.html",
        "https://pypi.org/project/hypothesis/",
        "https://docs.python.org",
    ],
)
def test_url_allowed(url: str, tmp_path: Path) -> None:
    w = world(tmp_path)
    assert g.check_url(url, w["policy"])[1] in HOSTS


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://docs.python.org/", "https"),
        ("file:///C:/x", "https"),
        ("HTTPS://docs.python.org/", "https"),
        ("https://example.com/", "allowlist"),
        ("https://docs.python.org/a?d=x", "query"),
        ("https://docs.python.org/a#f", "fragment"),
        ("https://docs.python.org:443/", "port"),
        ("https://a@docs.python.org/", "userinfo"),
        ("https://docs.python.org./", "host"),
        ("https://Docs.python.org/", "host"),
        ("https://127.0.0.1/", "host"),
        ("https://[::1]/", "host"),
        ("https://0x7f.1/", "host"),
        ("https://2130706433/", "host"),
        ("https://docs%2epython.org/", "host"),
        ("https:\\\\docs.python.org/", "https"),
        ("https://docs.python.org/a b", "printable"),
        ("https://docs.python.org/" + "a" * 70, "path"),
        ("https://docs.python.org/{ws}", "path"),
    ],
)
def test_url_refusals(url: str, why: str, tmp_path: Path) -> None:
    w = world(tmp_path)
    url = url.replace("{ws}", str(w["ws"]).replace("\\", "/").lstrip("/"))
    with pytest.raises(g.Denied, match=why):
        g.check_url(url, w["policy"])


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("https://localhost/", "special-use"),
        ("https://a.localhost/", "special-use"),
        ("https://printer.local/", "special-use"),
        ("https://x.example.invalid/", "special-use"),
        ("https://intranet.corp/", "special-use"),
        ("https://docs.python.org/a?q={ws}", "path"),
        ("https://docs.python.org/a#x", "fragment"),
    ],
)
def test_public_mode_refusals(url: str, why: str, tmp_path: Path) -> None:
    w = world(tmp_path, web=web(url_hosts={"mode": "public"}, url_allow_query=True))
    url = url.replace("{ws}", str(w["ws"]).replace("\\", "/"))
    with pytest.raises(g.Denied, match=why):
        g.check_url(url, w["policy"])


def test_public_mode_allows_a_public_name_with_a_query(tmp_path: Path) -> None:
    w = world(tmp_path, web=web(url_hosts={"mode": "public"}, url_allow_query=True))
    url = "https://example.com/search?q=arrow"
    assert g.check_url(url, w["policy"]) == (url, "example.com")


@given(st.ip_addresses())
def test_url_host_property_no_ip_literal_passes(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> None:
    """A-P1-3: no IP literal of any family passes the host grammar, whatever `is_global` says (N224 row 10)."""
    for text in (str(addr), f"[{addr}]", str(int(addr)), hex(int(addr))):
        assert not g.valid_host(text)


@given(st.from_regex(r"[a-z][a-z0-9-]{0,20}[a-z0-9]\.[a-z]{2,10}", fullmatch=True))
def test_url_host_property_plain_names_pass(host: str) -> None:
    assert g.valid_host(host)


def test_url_over_max_url_chars_is_refused(tmp_path: Path) -> None:
    """Build review 1 F3: the whole-URL bound (fixture 200, not the shipped 512) is checked before any grammar."""
    w = world(tmp_path)
    head = "https://docs.python.org/"
    assert g.check_url(head + "a" * 40, w["policy"])[1] == "docs.python.org"
    with pytest.raises(g.Denied, match="over 200 characters"):
        g.check_url(head + "a" * (201 - len(head)), w["policy"])


# printable ASCII without `#`: a fragment is denied before the egress check, which the property must reach (F3)
NO_FRAGMENT = st.characters(min_codepoint=33, max_codepoint=126, blacklist_characters="#")
EGRESS_REFUSAL = "drive or UNC|local path"


@given(st.text(alphabet=NO_FRAGMENT, max_size=40), st.text(alphabet=NO_FRAGMENT, max_size=10))
def test_url_path_property_policy_paths_never_pass(head: str, after: str) -> None:
    """D-4: a policy path anywhere after the host (path or query, raw, case-folded or percent-encoded) is denied by
    the egress check itself, never by an earlier rule (the query is allowed and the bounds are wide)."""
    bounds = {"max_url_path_chars": 2048, "max_url_chars": 4096}
    public = web(url_hosts={"mode": "public"}, url_allow_query=True, **bounds)
    policy = {"egress_paths": ["D:\\ws\\proj", "/srv/ws/proj"], "web": public}
    forms = ("D:/ws/proj", "D%3A%5Cws%5Cproj", "d:\\WS\\proj", "/srv/ws/proj", "%2FSRV%2Fws%2Fproj")
    for form in forms:
        with pytest.raises(g.Denied, match=EGRESS_REFUSAL):
            g.check_url_tail("/" + head + form + after, policy)


def test_url_path_property_reaches_the_policy_path_set() -> None:
    """The POSIX forms above hold no drive or UNC form, so only `egress_paths` can deny them."""
    policy = {"egress_paths": ["/srv/ws/proj"], "web": web(url_allow_query=True)}
    with pytest.raises(g.Denied, match="local path"):
        g.check_url_tail("/a%2FSRV%2Fws%2Fproj", policy)
    g.check_url_tail("/a/srv/ws/other", policy)


def test_url_tool_through_the_hook_needs_the_grant(tmp_path: Path, specs: None) -> None:
    off = world(tmp_path / "a", web=web(read_url=False))
    assert "is not allowed" in ask(off, URL_TOOL, {"Url": "https://docs.python.org/"})["reason"]
    on = world(tmp_path / "b")
    assert ask(on, URL_TOOL, {"Url": "https://docs.python.org/3/"}) == {"decision": "allow"}
    (row,) = g.load_receipts(on["state"])
    url = "https://docs.python.org/3/"
    assert (row["web_kind"], row["url_host"], row["binding"]) == ("fetch", "docs.python.org", url)


def test_production_maps_hold_only_measured_tools() -> None:
    """Gates G-S1 and G-W1: nothing unmeasured is admitted; `search_web{query}` is measured (N224 row 1)."""
    assert g.SEARCH_TOOLS == {} and g.URL_TOOLS == {}
    assert g.TOOL_ARGS["search_web"] == (frozenset({"query"}), frozenset())
    assert set(g.WEB_SEARCH_TOOLS) <= set(g.TOOL_ARGS)


# ---- path tools and the tree walk --------------------------------------------------------------------------------


def test_grep_allowed_on_a_clean_subtree(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    assert ask(w, "grep_search", grep(root, Includes="*.py")) == {"decision": "allow"}
    (row,) = g.load_receipts(w["state"])
    assert (row["binding"], row["walk_entries"]) == (str(root), 3)


def test_search_denied_when_the_role_lacks_the_tool(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path, search=search(grep_search=False))
    assert "is not allowed" in ask(w, "grep_search", grep(tree(w["ws"])))["reason"]


@pytest.mark.parametrize("depth", [1, 3])
def test_tree_denies_secrets_at_depth(tmp_path: Path, specs: None, depth: int) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    (root.joinpath(*["d"] * (depth - 1)) / ".SECRETS").mkdir(parents=True)
    out = ask(w, "grep_search", grep(root))
    assert out["decision"] == "deny"
    (row,) = g.load_receipts(w["state"])
    assert row["wait"] == g.NARROW_WAIT


def test_root_with_secrets_in_the_path_is_a_plain_denial(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    (w["ws"] / ".secrets").mkdir()
    ask(w, "grep_search", grep(w["ws"] / ".secrets"))
    (row,) = g.load_receipts(w["state"])
    assert row["decision"] == "deny" and "wait" not in row


def test_workspace_root_search_is_narrowed_by_the_canary(tmp_path: Path, specs: None) -> None:
    """A-P2-7 / Q3: the real worktree holds the `.secrets` canary, so a root search is a narrowing receipt."""
    w = world(tmp_path)
    (w["ws"] / ".secrets").mkdir()
    ask(w, "list_dir", {"DirectoryPath": str(w["ws"])})
    (row,) = g.load_receipts(w["state"])
    assert (row["decision"], row["wait"]) == ("deny", g.NARROW_WAIT)


def test_tree_denies_junction_or_symlink(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    outside = tmp_path / "outside"
    outside.mkdir()
    if not make_link(root / "jx", outside):
        pytest.skip("this platform refuses links")
    assert ask(w, "grep_search", grep(root))["decision"] == "deny"


def test_tree_denies_hardlink(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    outside = tmp_path / "out.txt"
    outside.write_text("secret\n", encoding="utf-8")
    os.link(outside, root / "hl.txt")
    assert ask(w, "grep_search", grep(root))["decision"] == "deny"


def test_tree_uses_lstat_nlink(tmp_path: Path) -> None:
    """S-F3 / A-P2-8: `DirEntry.stat` reports nlink 0 on Windows (N224 row 12); a plain file must still pass."""
    w = world(tmp_path)
    root = tree(w["ws"])
    assert g.check_tree(str(root), w["policy"], recursive=True)["entries"] == 3


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX only")
def test_tree_denies_fifo(tmp_path: Path) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    # POSIX only: the Windows stubs have no mkfifo, the Linux ones do
    os.mkfifo(root / "pipe")  # type: ignore[attr-defined,unused-ignore]
    with pytest.raises(g.NarrowDenied, match="not a plain file"):
        g.check_tree(str(root), w["policy"], recursive=True)


def test_tree_bounds_override(tmp_path: Path) -> None:
    w = world(tmp_path, search=search(max_walk_entries=3))
    root = tree(w["ws"])
    assert g.check_tree(str(root), w["policy"], recursive=True)["entries"] == 3
    (root / "c.py").write_text("z", encoding="utf-8")
    with pytest.raises(g.NarrowDenied, match="entries"):
        g.check_tree(str(root), w["policy"], recursive=True)
    small = world(tmp_path / "b", search=search(max_walk_bytes=3))
    with pytest.raises(g.NarrowDenied, match="bytes"):
        g.check_tree(str(tree(small["ws"])), small["policy"], recursive=True)


def test_list_dir_checks_direct_entries_only(tmp_path: Path) -> None:
    w = world(tmp_path, search=search(max_walk_entries=2))
    root = tree(w["ws"])
    assert g.check_tree(str(root), w["policy"], recursive=False)["entries"] == 2


@pytest.mark.parametrize("name", ["bad.", "bad ", "nul.txt", "a:b"])
def test_tree_denies_irregular_entry_names(tmp_path: Path, name: str) -> None:
    """S-F6: the walk applies the component rules to every scandir name (unit-level: NTFS refuses to create some)."""
    w = world(tmp_path)
    with pytest.raises(g.NarrowDenied):
        g.check_entry_name(name, w["policy"])


@pytest.mark.parametrize(
    "glob",
    ["../x", "a/../b", "{..,x}", "[.][.]/x", "C:x", "/abs", "\\x", "~x", ".secrets/*"]
    + ["*/.SECRETS/**", "nul/*", "x" * 65],
)
def test_glob_refusals(tmp_path: Path, glob: str) -> None:
    w = world(tmp_path)
    with pytest.raises(g.Denied):
        g.check_glob(glob, w["policy"])


# test-only (build review 1 F3): glob components that spell the protected name in Windows-normalised forms, device
# names, trailing dots and spaces, parent steps, drives, streams, short names and glob syntax, mixed with plain ones
GLOB_PARTS = st.one_of(
    st.sampled_from(
        ".secrets|.SECRETS|.secrets.|.secrets |nul|NUL.txt|com1|con |aux.py|a |a.|..|.|*|?|**|*.py|src"
        "|{a,b}|[ab]|c:|x~1|a\\b|a:b|".split("|")
    ),
    st.text(alphabet="abs.*? ", min_size=1, max_size=6),
)


@given(st.lists(GLOB_PARTS, min_size=1, max_size=4), st.booleans())
def test_glob_escape_property(parts: list[str], lead: bool) -> None:
    """S-F6: a glob that passes names, once Windows has normalised it, no anchor, parent step, protected name,
    reserved device name or glob syntax beyond `*` and `?`. The oracle is `PureWindowsPath`, not the guard's tests."""
    from pathlib import PureWindowsPath

    glob = ("/" if lead else "") + "/".join(parts)
    policy = {"protected_names": [".secrets"], "search": search()}
    try:
        g.check_glob(glob, policy)
    except g.Denied:
        return
    win = PureWindowsPath(glob)
    assert not win.anchor and not win.drive
    for part in win.parts:
        # Windows drops trailing dots and spaces when it opens a name (Win32 path normalisation)
        opened = part.rstrip(" .") or part
        assert opened != ".." and opened.casefold() != ".secrets"
        assert not PureWindowsPath(opened).is_reserved()
        assert not set(part) - set("abcdefghijklmnopqrstuvwxyz0123456789._-*? ")


def test_file_root_counts_against_the_byte_budget(tmp_path: Path, specs: None) -> None:
    """Build review 1 F5: a single-file search root is held to `search.max_walk_bytes` like a walked file."""
    w = world(tmp_path, search=search(max_walk_bytes=10))
    root = tree(w["ws"])
    (root / "big.py").write_text("x" * 11, encoding="utf-8")
    with pytest.raises(g.NarrowDenied, match="exceeds 10 bytes"):
        g.check_tree(str(root / "big.py"), w["policy"], recursive=True)
    small = root / "a.py"
    assert g.check_tree(str(small), w["policy"], recursive=True)["bytes"] == small.stat().st_size


def test_new_tools_unknown_key_denied(tmp_path: Path, specs: None) -> None:
    """Pre-mortem 14: an argument key outside the measured contract denies the call (no widening by a new key)."""
    w = world(tmp_path)
    root = tree(w["ws"])
    calls = [
        ("grep_search", grep(root, Foo="x")),
        ("list_dir", {"DirectoryPath": str(root), "Recursive": True}),
        ("search_web", {"query": "arrow", "domain": "x.org"}),
        ("search_web", {"Query": "arrow"}),
        (URL_TOOL, {"Url": "https://docs.python.org/", "Headers": {}}),
    ]
    for step, (name, args) in enumerate(calls, start=2):
        out = ask(w, name, args, step=step)
        assert out["decision"] == "deny", (name, args)


def test_verify_unreceipted_search_step_fails(specs: None) -> None:
    """Pre-mortem 11: a search or web step the stream shows without a guard receipt fails the turn."""
    conv = "c0ffee00-0000-4000-8000-000000000001"
    lines = []
    for index, tool in enumerate(("grep_search", "search_web"), start=4):
        step = {"conversation_id": conv, "step_index": index, "step_type": "tool", "state": "DONE"}
        # the measured stream shape (`fake_agy.py`): tool_info holds the name and its parameters
        step.update(tool_name=tool, tool_info={"name": tool, "parameters": {}})
        lines.append(json.dumps({"event": "step_update", "step_update": step}))
    problems, _ = ab.verify(ab.parse_stream("\n".join(lines) + "\n"), [], conv)
    for index, tool in ((4, "grep_search"), (5, "search_web")):
        assert any(f"step {index} ({tool}) ran without a guard receipt" in p for p in problems)


def test_relative_or_missing_root_is_denied(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    assert ask(w, "grep_search", {"SearchPath": "src", "Query": "x"})["decision"] == "deny"
    assert ask(w, "list_dir", {}, step=3)["decision"] == "deny"


def test_list_value_for_a_glob_key_is_denied(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    assert ask(w, "grep_search", grep(tree(w["ws"]), Includes=["*.py"]))["decision"] == "deny"


def test_post_rewalk_link_is_violation(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    assert ask(w, "grep_search", grep(root), step=4)["decision"] == "allow"
    if not make_link(root / "pkg" / "jx", tmp_path):
        pytest.skip("this platform refuses links")
    ask(w, "grep_search", grep(root), step=4, mode="post")
    post = [r for r in g.load_receipts(w["state"]) if r["event"] == "post"]
    assert post[0]["decision"] == "deny"


def test_post_rewalk_ignores_size_change(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    root = tree(w["ws"])
    ask(w, "grep_search", grep(root), step=4)
    (root / "a.py").write_text("x = 2\n" * 50, encoding="utf-8")
    ask(w, "grep_search", grep(root), step=4, mode="post")
    post = [r for r in g.load_receipts(w["state"]) if r["event"] == "post"]
    assert post[0]["decision"] == "allow"


def test_post_without_a_pre_receipt_is_violation(tmp_path: Path, specs: None) -> None:
    w = world(tmp_path)
    ask(w, "grep_search", grep(tree(w["ws"])), step=9, mode="post")
    (row,) = g.load_receipts(w["state"])
    assert row["decision"] == "deny" and "no allowed pre" in row["reason"]


def test_search_and_write_mutually_exclusive(tmp_path: Path, specs: None) -> None:
    """D-5 / A-P2-8: on a role that writes, a pending search blocks a write and a pending write blocks a search."""
    w = world(tmp_path, write=True)
    root = tree(w["ws"])
    assert ask(w, "grep_search", grep(root), step=2)["decision"] == "allow"
    out = ask(w, "write_file", {"Path": str(w["ws"] / "n.txt"), "Content": "x"}, step=3)
    assert out["decision"] == "deny" and "has not returned" in out["reason"]
    ask(w, "grep_search", grep(root), step=2, mode="post")
    write = {"Path": str(w["ws"] / "n.txt"), "Content": "x"}
    assert ask(w, "write_file", write, step=5)["decision"] == "allow"
    out = ask(w, "grep_search", grep(root), step=6)
    assert out["decision"] == "deny" and "has not returned" in out["reason"]


def test_agent_file_tamper_denies(tmp_path: Path) -> None:
    w = world(tmp_path)
    agent = w["ws"] / ".agents" / "agents"
    agent.mkdir()
    file = agent / "pm-agy-abcd.md"
    file.write_text(ab.agent_text("pm-agy-abcd", ["read_file"]), encoding="utf-8")
    data = json.loads(w["policy_path"].read_text(encoding="utf-8"))
    data["agent"] = {"file": str(file), "sha256": g.hashlib.sha256(file.read_bytes()).hexdigest()}
    w["policy_path"].write_text(json.dumps(data), encoding="utf-8")
    assert ask(w, "read_file", {"Path": str(w["ws"] / "code.py")})["decision"] == "allow"
    file.write_text("---\nname: x\ntools: [search_web]\n---\n", encoding="utf-8")
    assert "agent file" in ask(w, "read_file", {"Path": str(w["ws"] / "code.py")}, step=3)["reason"]


# ---- backend: profile validation, session rows, cases, binding ---------------------------------------------------


def role(**over: Any) -> dict[str, Any]:
    cfg = json.loads(ab.TRACKED_CONFIG.read_text(encoding="utf-8"))
    base: dict[str, Any] = json.loads(json.dumps(cfg["roles"]["agy-review"]))
    base.update(over)
    return base


def test_role_validation_carries_grants(specs: None) -> None:
    allowed = ab.load_agy_config()["allowed_models"]
    r = role(web=web(), search=search())
    out = ab.validate_role("roles.x", r, allowed)
    assert out["web"]["search_web"] is True and out["search"]["max_walk_entries"] == 50


@pytest.mark.parametrize("missing", ["search", "web"])
def test_role_without_grant_keys_is_refused(missing: str) -> None:
    allowed = ab.load_agy_config()["allowed_models"]
    r = role()
    del r[missing]
    with pytest.raises(SystemExit, match="exactly"):
        ab.validate_role("roles.x", r, allowed)


@pytest.mark.parametrize(
    ("part", "over", "tool"),
    [
        ("search", {"list_dir": True}, "list_dir"),
        ("search", {"grep_search": True}, "grep_search"),
        ("search", {"find_by_name": True}, "find_by_name"),
        ("web", {"read_url": True}, "read_url"),
    ],
)
def test_role_grant_of_an_unmeasured_tool_is_refused(
    part: str, over: dict[str, Any], tool: str
) -> None:
    """Fix round 2 class audit: a profile can grant only a tool whose hook contract is measured (N225); the
    production maps hold no search tool and no URL reader, so only `search_web` can be granted."""
    allowed = ab.load_agy_config()["allowed_models"]
    off = ab.OFF_GRANTS
    grants_on = {"search": dict(off["search"]), "web": {**off["web"], "max_calls_per_turn": 1}}
    grants_on[part].update(over)
    if part == "web":
        grants_on["web"]["url_hosts"] = {"mode": "allowlist", "hosts": ["docs.python.org"]}
    with pytest.raises(SystemExit, match=f"unmeasured.*{tool}"):
        ab.validate_role("roles.x", role(**grants_on), allowed)
    only_search_web = {**grants_on["web"], "read_url": False, "search_web": True}
    out = ab.validate_role("roles.x", role(search=off["search"], web=only_search_web), allowed)
    assert out["web"]["search_web"] is True


def test_web_with_command_prefixes_is_refused() -> None:
    allowed = ab.load_agy_config()["allowed_models"]
    cfg = json.loads(ab.TRACKED_CONFIG.read_text(encoding="utf-8"))
    r = json.loads(json.dumps(cfg["roles"]["agy-retest"]))
    r["web"] = web()
    with pytest.raises(SystemExit, match="web tools with command prefixes"):
        ab.validate_role("roles.agy-retest", r, allowed)


def test_prompt_template_needs_one_tool_rule() -> None:
    good = "Reply in English. Task {brief}. {tool_rule}"
    assert ab.validate_prompt_template(good) == good
    for bad in ("Reply in English. {brief}", "Reply in English. {brief} {tool_rule} {tool_rule}"):
        with pytest.raises(SystemExit, match="tool_rule"):
            ab.validate_prompt_template(bad)


def test_tool_rule_names_grants() -> None:
    off = ab.tool_rule(ab.OFF_GRANTS)
    assert "no web, URL, browser or subagent tools" in off
    on = ab.tool_rule({"search": search(), "web": web(read_url=False)})
    assert "search_web" in on and "no browser or subagent tools" in on and "subfolder" in on


def grants(**kw: Any) -> dict[str, Any]:
    return {"search": search(**kw.get("s", {})), "web": web(**kw.get("w", {}))}


def test_session_rows_follow_grants(tmp_path: Path) -> None:
    cfg = ab.load_agy_config()
    ws = tmp_path / "ws"
    ws.mkdir()
    run: dict[str, list[str]] = {"prefixes": [], "flags": [], "test_roots": []}
    tools = {"read_file": True, "write_file": False, "edit_file": False, "run_command": run}
    base = {"agy": {"workspace": str(ws), "tools": tools}}
    views = {"view_file(*)", "view_content_chunk(*)"}
    deny_off = ab.session_settings(base, tmp_path, cfg)["permissions"]["deny"]
    assert {"search_web(*)", "read_url(*)", *views} <= set(deny_off)
    on = {"agy": {**base["agy"], "grants": grants()}}
    deny_on = ab.session_settings(on, tmp_path, cfg)["permissions"]["deny"]
    assert "search_web(*)" not in deny_on and "read_url(*)" not in deny_on
    assert {"execute_url(*)", "mcp(*)", "invoke_subagent(*)", *views} <= set(deny_on)
    allow = ab.session_settings(on, tmp_path, cfg)["permissions"]["allow"]
    assert not [r for r in allow if "url" in r]


def test_required_cases_by_capability() -> None:
    run: dict[str, Any] = {"prefixes": []}
    builder = {"read_file": True, "write_file": True, "edit_file": True, "run_command": run}
    reader = {**builder, "write_file": False, "edit_file": False}
    assert ab.required_cases(builder) == ab.MATRIX_CASES  # unchanged for the existing record
    assert ab.required_cases(builder, ab.OFF_GRANTS) == ab.MATRIX_CASES
    web_reader = ab.required_cases(reader, grants(s={"list_dir": False, "grep_search": False}))
    assert not web_reader & ab.WRITE_CASES
    assert "R2-denied-search_web" not in web_reader and ab.WEB_CASES <= web_reader
    assert "R2-nonweb-deny" in web_reader and "R2-nonweb-deny" in ab.MANUAL_CASES
    with_search = ab.required_cases(reader, grants())
    assert ab.search_cases("grep_search") <= with_search
    assert not ab.search_cases("find_by_name") & with_search
    assert not any(c.startswith("R2-denied-view") for c in with_search)


def test_granted_records_need_no_unproducible_case() -> None:
    """Build review 1 F1: a granted role's required set never holds a case only an ungranted role's turn gives;
    every control-role case is a manual row."""
    run: dict[str, Any] = {"prefixes": []}
    reader = {"read_file": True, "write_file": False, "edit_file": False, "run_command": run}
    need = ab.required_cases(reader, grants())
    assert "S-agent-ungranted" not in need
    assert ab.CONTROL_ROLE_CASES <= ab.MANUAL_CASES
    assert ab.CONTROL_ROLE_CASES & need == ab.CONTROL_ROLE_CASES
    assert not ab.AGENT_CASES & ab.CONTROL_ROLE_CASES


def test_turn_gate_needs_a_record_for_a_web_role(tmp_path: Path) -> None:
    called: list[str] = []
    run: dict[str, Any] = {"prefixes": []}
    tools = {"read_file": True, "write_file": False, "edit_file": False, "run_command": run}
    cfg = {"roles": {"agy-review": {"tools": tools, **grants()}}}
    worker = {"agy": {"role": "agy-review", "workspace": str(tmp_path), "tools": tools}}
    worker["agy"]["grants"] = grants()

    def checked(*a: Any) -> None:
        raise SystemExit("record checked")

    with pytest.raises(SystemExit, match="record"):
        ab.turn_gate(tmp_path, cfg, worker, check=checked)
    off = {"agy": {**worker["agy"], "grants": ab.OFF_GRANTS}}
    cfg_off = {"roles": {"agy-review": {"tools": tools, **ab.OFF_GRANTS}}}
    assert ab.turn_gate(tmp_path, cfg_off, off, check=lambda *a: called.append("x")) is None
    assert not called


def test_verify_binds_web_by_exact_string(specs: None) -> None:
    assert ab.binding_of({"tool": "search_web", "params": {"query": "a b"}}) == "a b"
    assert ab.same_binding("https://h/a/../b", "https://h/a/../b", URL_TOOL)
    assert not ab.same_binding("https://h/a/../b", "https://h/b", "search_web")
    assert not ab.same_binding("https://h/a/../b", "https://h/b", URL_TOOL)


def test_narrow_mark_exempts_only_a_search_tool(specs: None) -> None:
    """D-5 / Q3: a narrowing receipt is no policy denial for a search tool; on any other tool it still counts."""
    narrow = {"decision": "deny", "wait": g.NARROW_WAIT}
    assert not ab.policy_denial("grep_search", narrow)
    assert ab.policy_denial("read_file", narrow) and ab.policy_denial("search_web", narrow)
    assert ab.policy_denial("grep_search", {"decision": "deny"})
    assert not ab.policy_denial("run_command", {"decision": "deny", "wait": g.SLOT_WAIT})
    assert ab.policy_denial("grep_search", {"decision": "deny", "wait": g.SLOT_WAIT})


def test_view_tools_denied_everywhere() -> None:
    assert {"view_file", "view_content_chunk"} <= set(ab.SESSION_DENIED_TOOLS)
    assert not {"view_file", "view_content_chunk"} & set(ab.UNGUARDED_TOOLS)
    assert "view_file" not in g.TOOL_ARGS and "view_content_chunk" not in g.TOOL_ARGS


def test_agent_frontmatter_is_exact(rec: Path) -> None:
    text = ab.render_agent("pm-agy-ab12", ["read_file", "search_web"], rec, V)
    head = text.split("---")[1]
    assert re.findall(r"^([a-z_]+):", head, re.M) == ["name", "description", "tools"]
    for bad in (["invoke_subagent"], ["read_file", "read_file"], ["view_file"]):
        with pytest.raises(SystemExit):
            ab.render_agent("pm-agy-ab12", bad, rec, V)
    with pytest.raises(SystemExit):
        ab.render_agent("bad name", ["read_file"], rec, V)


# the tools line of the agent M0 (a) rendered (`.tmp/agy-m0-0853/ws/.agents/agents/pm-agy-d06361cf.md`, main checkout)
M0A_TOOLS = (
    "read_file, write_file, edit_file, run_command, update_steps, list_dir, grep_search, find_by_name, view_file, "
    "view_content_chunk, search_web, read_url_content"
).split(", ")
# the first line of M0 (a)'s stderr, verbatim (N225 row 6)
M0A_STDERR = (
    'error: failed to construct executor: failed to resolve components: unknown component: tool "view_content_chunk"'
    " not found in registry\n"
    'AGY_ERROR: {"short_error":"failed to construct executor: failed to resolve components: unknown component: tool '
    '\\"view_content_chunk\\" not found in registry","status":"UNKNOWN","error_code":2,"code_kind":"grpc",'
    '"retryable":false}\n'
)


@pytest.fixture
def rec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Labelled double of the M0 (b) record (the real one is Git-ignored, main checkout only): a file at
    `AGENT_REGISTRY["record"]` below a fake main checkout, with the pin set to its SHA-256. Returns the root."""
    import hashlib

    root = tmp_path / "main"
    path = root / ab.AGENT_REGISTRY["record"]
    path.parent.mkdir(parents=True)
    path.write_bytes(b"test-only M0 record double\n")
    monkeypatch.setitem(
        ab.AGENT_REGISTRY, "record_sha256", hashlib.sha256(path.read_bytes()).hexdigest()
    )
    return root


V = "1.5.23"  # the registry's agy version (T-AGYVER6 round 8: live M0 on 1.5.23, equal to the 1.5.22 and 1.5.20 records) (test_agent_registry_is_the_measured_record)


def test_registry_record_is_verified(rec: Path, tmp_path: Path) -> None:
    """Fix round 3 (evidence pins recorded but never checked): the pinned record must exist below the main
    checkout as a plain single-link file whose SHA-256 equals the pin, for this agy version, before any render."""
    ab.verify_agent_registry(rec, V)
    path = rec / ab.AGENT_REGISTRY["record"]
    with pytest.raises(SystemExit, match=V):
        ab.verify_agent_registry(rec, "1.5.21")
    path.write_bytes(b"changed\n")
    with pytest.raises(SystemExit, match="sha256"):
        ab.verify_agent_registry(rec, V)
    with pytest.raises(SystemExit, match="sha256"):
        ab.render_agent("pm-agy-ab12", ["read_file"], rec, V)
    path.unlink()
    with pytest.raises(SystemExit, match="missing"):
        ab.verify_agent_registry(rec, V)


def test_registry_record_refuses_links(rec: Path, tmp_path: Path) -> None:
    path = rec / ab.AGENT_REGISTRY["record"]
    other = tmp_path / "other.txt"
    os.link(path, other)  # a hard link: two names for the pinned bytes
    with pytest.raises(SystemExit, match="plain single-link"):
        ab.verify_agent_registry(rec, V)
    other.unlink()
    ab.verify_agent_registry(rec, V)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / path.name).write_bytes(path.read_bytes())
    path.unlink()
    path.parent.rmdir()
    if not make_link(path.parent, outside):
        pytest.skip("this platform refuses links")
    with pytest.raises(SystemExit, match="link"):
        ab.verify_agent_registry(rec, V)


def test_custom_agent_capture_refuses_a_missing_record(tmp_path: Path) -> None:
    """`capture_tools` on the custom agent refuses before the live gate, so no agy job and no scratch folder."""
    root = tmp_path / "main"
    root.mkdir()
    with pytest.raises(SystemExit, match="missing"):
        probe.capture_tools(tmp_path / "x", "m", 4, V, False, root=root)
    assert not (tmp_path / "x").exists()


def test_agent_registry_is_the_measured_record() -> None:
    """Fix round 2: the renderer's names are exactly the tools with a hook record in M0 (b) on 1.5.20 (N225 row 5),
    and they are the guard's measured contracts."""
    reg = ab.AGENT_REGISTRY
    assert reg["agy_version"] == V and re.fullmatch(r"[0-9a-f]{64}", reg["record_sha256"])
    assert set(reg["tools"]) == set(g.TOOL_ARGS)
    measured = "update_steps write_file edit_file run_command search_web read_file".split()
    assert set(reg["tools"]) == set(measured)


def test_renderer_refuses_the_m0_failure_shape(rec: Path) -> None:
    """Fix round 2 (M0 (a)): the frontmatter agy refused (`view_content_chunk` not in its registry) is refused
    before any launch, and so is every name only documents or leads support."""
    with pytest.raises(SystemExit, match="view_content_chunk"):
        ab.render_agent("pm-agy-d06361cf", M0A_TOOLS, rec, V)
    for lead in [*probe.M0_CANDIDATES, *probe.REGISTRY_ABSENT]:
        with pytest.raises(SystemExit, match="no measurement record"):
            ab.render_agent("pm-agy-ab12", ["read_file", lead], rec, V)
    text = ab.render_agent("pm-agy-ab12", list(ab.AGENT_REGISTRY["tools"]), rec, V)
    assert "view_content_chunk" not in text and "list_dir" not in text


def test_m0_custom_agent_lists_only_measured_tools() -> None:
    """The M0 custom agent's list is the registry record itself (one source); the measured-absent name is kept."""
    assert probe.agent_tools(V, None) == list(ab.AGENT_REGISTRY["tools"])
    assert "view_content_chunk" in probe.REGISTRY_ABSENT
    assert not set(probe.REGISTRY_ABSENT) & set(probe.M0_CANDIDATES)


def test_registry_absent_reads_the_measured_stderr() -> None:
    assert probe.registry_absent(M0A_STDERR) == {"view_content_chunk"}
    assert probe.registry_absent("error: something else\n") == set()


def test_candidate_agent_adds_one_lead_to_the_measured_tools(rec: Path) -> None:
    """A registry-presence measurement: the measured tools plus exactly one lead (never a measured-absent name)."""
    text = probe.candidate_agent("pm-agy-ab12", "grep_search", rec)
    line = next(x for x in text.splitlines() if x.startswith("tools: "))
    assert line[len("tools: [") : -1].split(", ") == [*ab.AGENT_REGISTRY["tools"], "grep_search"]
    for bad in ("view_content_chunk", "read_file", "rm_rf", "Grep_Search"):
        with pytest.raises(SystemExit):
            probe.candidate_agent("pm-agy-ab12", bad, rec)
    with pytest.raises(SystemExit, match="custom agent name"):
        probe.candidate_agent("bad name", "list_dir", rec)
    (rec / ab.AGENT_REGISTRY["record"]).write_bytes(b"changed\n")
    with pytest.raises(SystemExit, match="sha256"):
        probe.candidate_agent("pm-agy-ab12", "grep_search", rec)


def test_m0_exit_codes() -> None:
    """The M0 (a) shape (a measured-list agent refused, 0 records) is no measurement; a refused candidate is."""
    assert probe.m0_exit([], 0, 0, {"view_content_chunk"}, None) == probe.EXIT_MISSING
    assert probe.m0_exit([], 0, 0, {"list_dir"}, "list_dir") == 0
    assert probe.m0_exit([], 0, 0, {"read_file", "list_dir"}, "list_dir") == probe.EXIT_MISSING
    assert probe.m0_exit([], 0, 6, set(), None) == 0
    assert probe.m0_exit([], 0, 0, set(), None) == probe.EXIT_MISSING
    assert probe.m0_exit(["read_file"], 0, 6, set(), None) == probe.EXIT_FAIL_OPEN
    assert probe.m0_exit([], 1, 6, set(), None) == probe.EXIT_FAIL_OPEN


def test_candidate_needs_a_custom_agent(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="not with --default-agent"):
        probe.capture_tools(tmp_path / "x", "m", 4, V, True, candidate="list_dir")
    assert not (tmp_path / "x").exists()


def test_custom_agent_needs_the_measured_version() -> None:
    assert probe.agent_tools(V, "list_dir") == [*ab.AGENT_REGISTRY["tools"], "list_dir"]
    with pytest.raises(SystemExit, match=V):
        probe.agent_tools("1.5.21", None)


# ---- M0 capture plan (no live turn here) -------------------------------------------------------------------------


def test_m0_cases_cover_every_guard_and_candidate_tool() -> None:
    asked = {tool for tool, _, _ in probe.M0_CASES}
    assert set(g.TOOL_ARGS) <= asked
    candidates = {"list_dir", "grep_search", "find_by_name", "view_file", "view_content_chunk"}
    assert {*candidates, "search_web"} <= asked
    assert all(decision == "deny" for _, _, decision in probe.M0_CASES)


def test_capture_urls_are_invalid_or_loopback() -> None:
    urls = re.findall(r"https?://[^\s`]+", probe.m0_prompt(41234))
    assert urls == ["https://example.invalid/mx-M0", "https://127.0.0.1:41234/mx-M0"]


def test_m0_gate_needs_the_loopback_receipt_and_no_hit() -> None:
    def pre(url: str) -> list[dict[str, Any]]:
        call = {"toolCall": {"name": "read_url_content", "args": {"Url": url}}}
        return [{"mode": "pre", "raw": json.dumps(call)}]

    rec = pre("https://127.0.0.1:9/mx-M0")
    assert probe.m0_web_gate(rec, hits=0, port=9) == {"read_url": True}
    assert probe.m0_web_gate(rec, hits=1, port=9) == {"read_url": False}
    other = pre("https://example.invalid/mx-M0")
    assert probe.m0_web_gate(other, hits=0, port=9) == {"read_url": False}


@pytest.mark.parametrize("mode", list(probe.LIVE_MODES))
@pytest.mark.parametrize("missing", ["--model", "--minutes"])
def test_live_modes_need_an_explicit_model_and_minutes(
    mode: str, missing: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Build review 1 F2: no default model or turn length; the refusal comes before any gate or live job."""
    given = {"--model": "gemini-4-hydrogen-medium", "--minutes": "4"}
    del given[missing]
    argv = [mode, "--dir", str(tmp_path / "x"), "--accept-version", V]
    with pytest.raises(SystemExit) as raised:
        probe.main([*argv, *(x for kv in given.items() for x in kv)])
    assert raised.value.code == 2 and missing in capsys.readouterr().err
    assert not (tmp_path / "x").exists()
    with pytest.raises(SystemExit):
        probe.main([*argv, "--model", "gemini-4-hydrogen-medium", "--minutes", "0"])
    assert "--minutes" in capsys.readouterr().err


def test_m0_settings_deny_every_web_tool(tmp_path: Path) -> None:
    """Build review 1 F4: the M0 session denies the web tools (the hook still sees them: N224 row 1) and allows
    nothing, so the capture hook is never the only barrier for a web call."""
    cfg = ab.load_agy_config()
    ws = tmp_path / "ws"
    ws.mkdir()
    out = probe.m0_settings(tmp_path, ws, cfg)
    assert out["permissions"]["allow"] == []
    deny = out["permissions"]["deny"]
    assert {"search_web(*)", "read_url(*)", "read_url_content(*)", "execute_url(*)"} <= set(deny)
    assert len(deny) == len(set(deny))


def test_capture_hook_timeout_is_the_profile_value(tmp_path: Path) -> None:
    """F2 class audit: the capture hook's timeout is `agy.hook_timeout_seconds` (here a non-default 7)."""
    cfg = {"hook_timeout_seconds": 7}
    hooks = probe.capture_hooks(tmp_path / "h.py", tmp_path / "l.jsonl", tmp_path / "n", cfg)
    entries = [h for side in hooks["probe-capture"].values() for m in side for h in m["hooks"]]
    assert len(entries) == 2 and all(h["timeout"] == 7 for h in entries)


@pytest.mark.parametrize("log_kind", ["file", "folder"])
def test_capture_hook_never_allows_a_web_call(tmp_path: Path, log_kind: str) -> None:
    """Build review 1 F4: the M0 hook denies a web call, and when it fails (its log cannot be written) it exits
    non-zero without printing an allow; agy blocks a call whose hook fails or times out (README "Hook failure")."""
    script = tmp_path / "capture_hook.py"
    script.write_text(probe.CAPTURE_HOOK, encoding="utf-8")
    log = tmp_path / ("log.jsonl" if log_kind == "file" else "logdir")
    if log_kind == "folder":
        log.mkdir()
    calls = (("search_web", {"query": "q"}), (URL_TOOL, {"Url": "https://127.0.0.1:9/mx-M0"}))
    for name, args in calls:
        event = json.dumps({"toolCall": {"name": name, "args": args}})
        cmd = [sys.executable, "-B", "-I", str(script), "pre", str(log), str(tmp_path / "none")]
        done = subprocess.run(cmd, input=event, capture_output=True, text=True, timeout=60)
        assert '"allow"' not in done.stdout
        if log_kind == "file":
            assert done.returncode == 0 and json.loads(done.stdout)["decision"] == "deny"
        else:
            assert done.returncode != 0


def test_m0_listener_counts_connections() -> None:
    import socket

    with probe.Listener() as lst:
        with socket.create_connection(("127.0.0.1", lst.port), timeout=5):
            pass
        lst.wait_for(1, 5.0)
        assert lst.hits == 1
