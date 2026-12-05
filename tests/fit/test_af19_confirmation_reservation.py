"""Decision 675: requests are reserved once across request kinds."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from curation.fit.vlm_confirm import (
    ConfirmRefused,
    Freeze,
    _reservation_root_identity,
    confirmation_request_ids,
    reserve_cohort,
)
from curation.storage.object_store import ObjectBackend
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from curation.storage.settings import PosixSettings

# the example profiles' accepted filesystems (decision 713)
ACCEPTED_FS = frozenset({"ntfs", "ext4", "tmpfs", "xfs", "btrfs"})


def child_env():
    return {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}


def freeze(root):
    return Freeze(
        root / "artifact",
        "sha256:" + "a" * 64,
        "keyword",
        0.9,
        0.99,
        "point_estimate",
        1,
        root / "markers",
        (),
        "wilson",
        0.95,
        "sha256:" + "b" * 64,
        root / "labels",
        "sha256:" + "c" * 64,
        root,
        (),
        (root / "exclusions", (), ""),
        (),
        root / "calx",
        1,
        "sha256:" + "d" * 64,
        "sha256:" + "e" * 64,
    )


def test_request_reservation_has_one_winner_across_kinds(tmp_path):
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    barrier = Barrier(2)
    first = freeze(tmp_path)

    def reserve(kind):
        f = replace(first, request_kind=kind, marker_dir=tmp_path / kind)
        barrier.wait()
        try:
            reserve_cohort(f, kind, ["item"], backend, ["same-request"])
            return True
        except ConfirmRefused:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, ["own", "keyword"])) == [False, True]


def test_local_refusal_does_not_reserve_request(tmp_path):
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    f = freeze(tmp_path)
    f.marker_dir.mkdir()
    (f.marker_dir / "cohort-reservation.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfirmRefused):
        reserve_cohort(f, "run", ["item"], backend, ["same-request"])
    assert not (tmp_path / "data" / "registry").exists()


def test_conflicting_request_rolls_back_only_new_unread_claims(tmp_path):
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    reserve_cohort(first, "first", ["item"], backend, ["z"])
    contender = replace(first, marker_dir=tmp_path / "contender")
    with pytest.raises(ConfirmRefused, match="request was read already"):
        reserve_cohort(contender, "contender", ["item"], backend, ["a", "z"])
    assert not (contender.marker_dir / "cohort-reservation.json").exists()
    reserve_cohort(replace(first, marker_dir=tmp_path / "fresh"), "fresh", ["item"], backend, ["a"])
    with pytest.raises(ConfirmRefused, match="request was read already"):
        reserve_cohort(replace(first, marker_dir=tmp_path / "last"), "last", ["item"], backend, ["z"])


def test_answer_read_claim_is_not_recovered_after_owner_releases_lock(tmp_path):
    from curation.fit.vlm_confirm import _mark_answer_read

    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    marker = reserve_cohort(first, "first", ["item"], backend, ["request"])
    claim = next((tmp_path / "data" / "registry" / "confirm-reservations").iterdir())
    record = json.loads(claim.read_text(encoding="utf-8"))
    assert record["phase"] == "reserved"
    assert record["owner"]
    _mark_answer_read(marker)
    assert (Path(record["owner"]) / "answer-read").is_file()
    with pytest.raises(ConfirmRefused, match="read already"):
        reserve_cohort(replace(first, marker_dir=tmp_path / "other"), "other", ["item"], backend, ["request"])


@pytest.mark.parametrize("point,code", [("before", 71), ("after", 72)])
def test_dead_pre_read_owner_recovers_once(tmp_path, point, code):
    child = """
import os, runpy, sys
from pathlib import Path
ns = runpy.run_path(sys.argv[1])
class Crash(ns['PosixBackend']):
    def create_if_absent(self, key, data):
        if sys.argv[3] == 'before':
            os._exit(71)
        super().create_if_absent(key, data)
        os._exit(72)
root = Path(sys.argv[2])
backend = Crash(root / 'data', ns['PosixSettings'](0, 0.0, ns['ACCEPTED_FS']), ns['Counters']())
ns['reserve_cohort'](ns['freeze'](root), 'crashed', ['item'], backend, ['request'])
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", child, __file__, str(tmp_path), point],
        capture_output=True,
        env=child_env(),
        timeout=25,
        check=False,
    )
    assert proc.returncode == code, proc.stderr.decode(errors="replace")
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    reserve_cohort(first, "recovered", ["item"], backend, ["request"])
    with pytest.raises(ConfirmRefused, match="read already"):
        reserve_cohort(replace(first, marker_dir=tmp_path / "other"), "other", ["item"], backend, ["request"])


def test_dead_answer_read_owner_is_never_recovered(tmp_path):
    child = """
import os, runpy, sys
from pathlib import Path
ns = runpy.run_path(sys.argv[1])
from curation.fit.vlm_confirm import _mark_answer_read
root = Path(sys.argv[2])
backend = ns['PosixBackend'](root / 'data', ns['PosixSettings'](0, 0.0, ns['ACCEPTED_FS']), ns['Counters']())
marker = ns['reserve_cohort'](ns['freeze'](root), 'read', ['item'], backend, ['request'])
_mark_answer_read(marker)
os._exit(74)
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", child, __file__, str(tmp_path)],
        capture_output=True,
        env=child_env(),
        timeout=25,
        check=False,
    )
    assert proc.returncode == 74, proc.stderr.decode(errors="replace")
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    for candidate in (first, replace(first, marker_dir=tmp_path / "other")):
        with pytest.raises(ConfirmRefused, match="read already"):
            reserve_cohort(candidate, "second", ["item"], backend, ["request"])


@pytest.mark.parametrize("outcome", ["refused", "crashed"])
def test_guarded_loader_failure_before_read_releases_claim(tmp_path, monkeypatch, outcome):
    from curation.fit import vlm_confirm

    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    if outcome == "crashed":
        child = """
import os, runpy, sys
from pathlib import Path
from types import SimpleNamespace
ns = runpy.run_path(sys.argv[1])
from curation.fit import vlm_confirm as c
root = Path(sys.argv[2])
backend = ns['PosixBackend'](root / 'data', ns['PosixSettings'](0, 0.0, ns['ACCEPTED_FS']), ns['Counters']())
c.verify_provenance = lambda *a: (set(), ['item'])
c.frozen_entries = lambda f: {f.calibration_key: SimpleNamespace(method='identity')}
def ids(*args, **kwargs):
    kwargs['request_sources'].append((backend, 'request'))
    return ['request']
c.confirmation_request_ids = ids
cal = SimpleNamespace(user_verdicts_file=None, vlm_label_exclusions_file=None)
c.confirm_once(lambda: os._exit(73), ns['freeze'](root), 'wilson', .95, 'crashed',
               store=SimpleNamespace(backend=backend), cal=cal, _guarded_answer_loader=True)
"""
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "faulthandler", "-c", child, __file__, str(tmp_path)],
            capture_output=True,
            env=child_env(),
            timeout=25,
            check=False,
        )
        assert proc.returncode == 73, proc.stderr.decode(errors="replace")
    else:
        monkeypatch.setattr(vlm_confirm, "verify_provenance", lambda *args: (set(), ["item"]))
        monkeypatch.setattr(
            vlm_confirm, "frozen_entries", lambda f: {f.calibration_key: SimpleNamespace(method="identity")}
        )

        def ids(*args, **kwargs):
            kwargs["request_sources"].append((backend, "request"))
            return ["request"]

        def refuse():
            raise ConfirmRefused("before answers")

        monkeypatch.setattr(vlm_confirm, "confirmation_request_ids", ids)
        cal = SimpleNamespace(user_verdicts_file=None, vlm_label_exclusions_file=None)
        with pytest.raises(ConfirmRefused, match="before answers"):
            vlm_confirm.confirm_once(
                refuse,
                first,
                "wilson",
                0.95,
                "refused",
                store=SimpleNamespace(backend=backend),
                cal=cal,
                _guarded_answer_loader=True,
            )
    reserve_cohort(first, "recovered", ["item"], backend, ["request"])
    with pytest.raises(ConfirmRefused, match="read already"):
        reserve_cohort(replace(first, marker_dir=tmp_path / "other"), "other", ["item"], backend, ["request"])


def test_distinct_requests_from_different_kinds_do_not_collide(tmp_path):
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    reserve_cohort(first, "first", ["item"], backend, ["request-a"])
    second = replace(first, request_kind="own", marker_dir=tmp_path / "other")
    reserve_cohort(second, "second", ["item"], backend, ["request-b"])


def test_request_reservations_are_scoped_to_resolved_data_root(tmp_path):
    first = PosixBackend(tmp_path / "one", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    alias = PosixBackend(tmp_path / "one" / ".." / "one", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    second = PosixBackend(tmp_path / "two", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    assert _reservation_root_identity(first) == _reservation_root_identity(alias)
    assert _reservation_root_identity(first) != _reservation_root_identity(second)
    f = freeze(tmp_path)
    reserve_cohort(f, "first", ["item"], first, ["same-request"])
    reserve_cohort(replace(f, marker_dir=tmp_path / "other"), "second", ["item"], second, ["same-request"])


def test_object_reservation_identity_includes_endpoint_bucket_and_prefix():
    backend = object.__new__(ObjectBackend)
    backend.settings = SimpleNamespace(endpoint_url="https://store.example")
    backend.bucket = "bucket"
    backend.prefix = "prefix"
    baseline = _reservation_root_identity(backend)
    backend.settings = SimpleNamespace(endpoint_url="https://other.example")
    assert _reservation_root_identity(backend) != baseline
    backend.settings = SimpleNamespace(endpoint_url="https://store.example")
    backend.bucket = "other"
    assert _reservation_root_identity(backend) != baseline
    backend.bucket = "bucket"
    backend.prefix = "other"
    assert _reservation_root_identity(backend) != baseline
    with pytest.raises(ConfirmRefused, match="unsupported"):
        _reservation_root_identity(object())


def test_request_identity_reads_only_projected_columns(monkeypatch, tmp_path):
    from curation.concepts import inputs
    from curation.fit import cal_inputs

    state = object()
    monkeypatch.setattr(
        cal_inputs,
        "_run_chunks",
        lambda store, chunk_set: SimpleNamespace(extent=object(), reached=True, states=[state]),
    )

    def read_table(store, supplied_state, name, columns):
        assert supplied_state is state
        assert columns == ["ask_key", "request_kind"]
        return SimpleNamespace(
            to_pylist=lambda: [
                {"ask_key": "a", "request_kind": "keyword"},
                {"ask_key": "a", "request_kind": "keyword"},
                {"ask_key": "b", "request_kind": "keyword"},
                {"ask_key": "other", "request_kind": "own"},
            ]
        )

    monkeypatch.setattr(inputs, "read_listed_table", read_table)
    cal = SimpleNamespace(vlm_runs=[("run", None, None)])
    assert confirmation_request_ids(object(), cal, None, "run", tmp_path, "keyword") == ["a", "b"]


def test_confirmation_claim_uses_collection_root(monkeypatch, tmp_path):
    import pyarrow as pa

    from curation.concepts import inputs
    from curation.fit import cal_inputs, vlm_confirm

    def store(name):
        return SimpleNamespace(
            backend=PosixBackend(tmp_path / name, PosixSettings(0, 0.0, ACCEPTED_FS), Counters()),
            close=lambda: None,
        )

    collection, first, second = store("collection"), store("first"), store("second")
    cal = SimpleNamespace(
        user_verdicts_file=None, vlm_label_exclusions_file=None, vlm_runs=[("run", "collection", None)]
    )
    f = replace(freeze(tmp_path), question_count=1, question_sha256=vlm_confirm.question_coverage(["ask"])[1])
    monkeypatch.setattr(cal_inputs, "_open_run_store", lambda *args: collection)
    monkeypatch.setattr(
        cal_inputs, "_run_chunks", lambda *args: SimpleNamespace(extent=True, reached=True, states=[1])
    )
    monkeypatch.setattr(
        inputs, "read_listed_table", lambda *args: pa.table({"ask_key": ["ask"], "request_kind": ["keyword"]})
    )
    monkeypatch.setattr(vlm_confirm, "verify_provenance", lambda *args: ({("source", "item")}, ["item"]))
    monkeypatch.setattr(
        vlm_confirm, "frozen_entries", lambda f: {f.calibration_key: SimpleNamespace(method="identity")}
    )
    monkeypatch.setattr(vlm_confirm, "prepare", lambda *args, **kwargs: None)
    monkeypatch.setattr(vlm_confirm, "_score", lambda *args, **kwargs: {})
    reads = []

    def answers():
        reads.append(True)
        return [SimpleNamespace(ask_key="ask", kind="keyword", source_id="source", content_id="item")]

    vlm_confirm.confirm_once(answers, f, "wilson", 0.95, "one", store=first, cal=cal, config=object())
    with pytest.raises(ConfirmRefused, match="request was read already"):
        vlm_confirm.confirm_once(
            answers,
            replace(f, marker_dir=tmp_path / "other"),
            "wilson",
            0.95,
            "two",
            store=second,
            cal=cal,
            config=object(),
        )
    assert reads == [True]
    assert len(list((tmp_path / "collection" / "registry" / "confirm-reservations").iterdir())) == 1
    assert not (tmp_path / "first" / "registry").exists()
    assert not (tmp_path / "second" / "registry").exists()


def test_changed_s7_file_is_refused_before_answer_decode(monkeypatch, tmp_path):
    from curation.fit import cal_inputs, vlm_confirm
    from curation.storage import StorageError, tables

    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    state = SimpleNamespace(stage_hash="stage", files=[SimpleNamespace(key="vlm_calls.parquet")])
    run = SimpleNamespace(extent=True, reached=True, states=[state])

    def refuse_changed(*args):
        raise StorageError("checksum mismatch")

    store = SimpleNamespace(backend=backend, read_listed=refuse_changed)
    monkeypatch.setattr(cal_inputs, "_run_chunks", lambda *args: run)
    monkeypatch.setattr(tables, "read_table", lambda *args, **kwargs: pytest.fail("answer columns decoded"))
    key = (vlm_confirm._reservation_root_identity(backend), None)
    token = vlm_confirm._ACTIVE_SELECTION.set({key: run})
    sources_token = vlm_confirm._ACTIVE_SELECTION_SOURCES.set({key: store})
    tables_token = vlm_confirm._ACTIVE_VERIFIED_TABLES.set({})
    try:
        with pytest.raises(StorageError, match="checksum"):
            cal_inputs._vlm_calls(store)
    finally:
        vlm_confirm._ACTIVE_SELECTION.reset(token)
        vlm_confirm._ACTIVE_SELECTION_SOURCES.reset(sources_token)
        vlm_confirm._ACTIVE_VERIFIED_TABLES.reset(tables_token)


@pytest.mark.parametrize("forgery", ["phase", "owner"])
def test_dead_claim_with_forged_owner_or_phase_is_preserved(tmp_path, forgery):
    child = """
import os, runpy, sys
from dataclasses import replace
from pathlib import Path
from curation.fit.vlm_confirm import _mark_answer_read
ns = runpy.run_path(sys.argv[1]); root = Path(sys.argv[2])
backend = ns['PosixBackend'](root / 'data', ns['PosixSettings'](0, 0.0, ns['ACCEPTED_FS']), ns['Counters']())
first = ns['freeze'](root)
marker = ns['reserve_cohort'](first, 'first', ['item'], backend, ['target'])
if sys.argv[3] == 'owner':
    _mark_answer_read(marker)
    ns['reserve_cohort'](replace(first, marker_dir=root/'decoy'), 'decoy', ['item'], backend, ['decoy'])
os._exit(72)
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "faulthandler", "-c", child, __file__, str(tmp_path), forgery],
        capture_output=True,
        env=child_env(),
        timeout=25,
        check=False,
    )
    assert proc.returncode == 72, proc.stderr.decode(errors="replace")
    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    claims = list((backend.root / "registry" / "confirm-reservations").iterdir())
    claim = next(path for path in claims if json.loads(path.read_bytes())["run_id"] == "first")
    data = json.loads(claim.read_bytes())
    if forgery == "phase":
        data["phase"] = "forged"
    else:
        data["owner"] = json.loads((tmp_path / "decoy" / "cohort-reservation.json").read_bytes())["owner"]
    claim.write_text(json.dumps(data), encoding="utf-8")
    original = claim.read_bytes()
    with pytest.raises(ConfirmRefused):
        reserve_cohort(
            replace(freeze(tmp_path), marker_dir=tmp_path / "retry"), "retry", ["item"], backend, ["target"]
        )
    assert claim.read_bytes() == original


def test_cross_host_refusal_identifies_claim_owner_and_phase(tmp_path, monkeypatch):
    from curation.fit import vlm_confirm

    backend = PosixBackend(tmp_path / "data", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = freeze(tmp_path)
    reserve_cohort(first, "first", ["item"], backend, ["target"])
    claim = next((backend.root / "registry" / "confirm-reservations").iterdir())
    owner = json.loads(claim.read_bytes())["owner"]
    monkeypatch.setattr(vlm_confirm.socket, "gethostname", lambda: "another-host")
    with pytest.raises(ConfirmRefused) as exc:
        reserve_cohort(replace(first, marker_dir=tmp_path / "retry"), "retry", ["item"], backend, ["target"])
    assert claim.name in str(exc.value)
    assert owner in str(exc.value)
    assert str(Path(owner) / "answer-read") in str(exc.value)


def test_entire_selection_is_checked_before_decoding(tmp_path, monkeypatch):
    from curation.fit import cal_inputs, vlm_confirm
    from curation.storage import tables

    first_backend = PosixBackend(tmp_path / "first", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    second_backend = PosixBackend(tmp_path / "second", PosixSettings(0, 0.0, ACCEPTED_FS), Counters())
    first = SimpleNamespace(backend=first_backend, read_listed=lambda *args: b"first")
    second = SimpleNamespace(backend=second_backend, read_listed=lambda *args: b"second")
    state = SimpleNamespace(stage_hash="stage", files=[SimpleNamespace(key="vlm_calls.parquet")])
    selected = SimpleNamespace(extent=True, reached=True, states=[state])
    changed = SimpleNamespace(extent=False, reached=True, states=[state])
    monkeypatch.setattr(
        cal_inputs, "_run_chunks", lambda store, chunk_set: changed if store is second else selected
    )
    monkeypatch.setattr(tables, "read_table", lambda *args, **kwargs: pytest.fail("answer decoded"))
    first_key = (vlm_confirm._reservation_root_identity(first_backend), None)
    second_key = (vlm_confirm._reservation_root_identity(second_backend), None)
    token = vlm_confirm._ACTIVE_SELECTION.set({first_key: selected, second_key: selected})
    sources_token = vlm_confirm._ACTIVE_SELECTION_SOURCES.set({first_key: first, second_key: second})
    tables_token = vlm_confirm._ACTIVE_VERIFIED_TABLES.set({})
    try:
        with pytest.raises(ConfirmRefused, match="selection changed"):
            cal_inputs._vlm_calls(first)
    finally:
        vlm_confirm._ACTIVE_SELECTION.reset(token)
        vlm_confirm._ACTIVE_SELECTION_SOURCES.reset(sources_token)
        vlm_confirm._ACTIVE_VERIFIED_TABLES.reset(tables_token)
