"""S6 reads the representatives through a store the REAL S5 writer committed (the T-012 piece 3 add-on).

Root cause of the defect this guards: the router tests fed `reps_from_rows` plain rows and never went through a store written
by `run_dedup_rep`, so they could not see that the writer commits its state under `shard_id_for("dedup_rep", "all")` while
the reader looked under the bare name `"all"`. Here the decode pass (S0/S1) and the S5 stages are the real ones; the only
labelled double is `S5Memory`, which serves the S5 numeric inputs (its content ids are synthetic: S6 reads only the
occurrence keys and the `files` folders). No S3 chain is needed because the settings list no folder-mode source."""

from __future__ import annotations

from pathlib import Path

import pytest

from c_helpers import s3_settings
from curation.concepts import ConceptsSettings
from curation.decode import DecodeSettings
from curation.flags import rep_hash, run_s5
from curation.flags.tables import ALL_SHARD, REP_FILE, REP_STAGE, rep_shard_id
from curation.router.errors import RouterInputError
from curation.router.inputs import REP_SHARD, StorageInputs, digest_parts
from curation.storage import Storage, shard_id_for
from s5_helpers import S5Image, S5Memory, s5_inputs, s5_settings
from stage_helpers import jpeg, open_store, profile_values, run_inline, write_tree

CLUSTERS = {"hi": "X", "lo": "X", "solo": "solo"}


def committed_store(root: Path) -> Storage:
    """The real decode pass over three files in two folders, then the real S5 stages over them."""
    write_tree(
        root / "in", {"c1/hi.jpg": jpeg(seed=1), "c2/lo.jpg": jpeg(seed=2), "c1/solo.jpg": jpeg(seed=3)}
    )
    store = open_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    images = [
        S5Image("hi", width=900, height=900, files=(("main", "c1/hi.jpg", "ok"),)),
        S5Image("lo", width=400, height=400, files=(("main", "c2/lo.jpg", "ok"),)),
        S5Image("solo", width=300, height=300, files=(("main", "c1/solo.jpg", "ok"),)),
    ]
    summary = run_s5(
        open_store(root), s5_settings(root), provider=S5Memory(s5_inputs(images, clusters=CLUSTERS))
    )
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "done")]
    return open_store(root)


def reader(store: Storage, root: Path) -> StorageInputs:
    """Free-style only: S6 reads no S3 chain for it (the representative table is the thing under test)."""
    settings: ConceptsSettings = s3_settings(
        root,
        **{
            "input.sources": [
                {"id": "main", "root": str(root / "in"), "mode": "free_style", "info_root": None}
            ]
        },
    )
    return StorageInputs(store, settings, rep_hash(s5_settings(root)))


def test_s6_the_representative_state_is_found_under_the_id_the_writer_commits(root: Path) -> None:
    store = committed_store(root)
    assert REP_SHARD == rep_shard_id() == shard_id_for(REP_STAGE, ALL_SHARD) != ALL_SHARD
    assert store.read_state(REP_STAGE, ALL_SHARD) is None  # nothing is committed under the bare name
    assert store.read_state(REP_STAGE, shard_id_for(REP_STAGE, ALL_SHARD)) is not None


def test_s6_reads_the_representatives_the_s5_writer_committed(root: Path) -> None:
    reps = reader(committed_store(root), root).representatives().to_pylist()
    assert [r["relative_path"] for r in reps] == ["c1/hi.jpg", "c1/solo.jpg"]  # the larger image represents X
    assert [r["folder"] for r in reps] == ["c1", "c1"]
    assert [[m["folder"] for m in r["members"]] for r in reps] == [
        ["c1", "c2"],
        ["c1"],
    ]  # X sits in two folders


def test_s6_the_input_digest_follows_the_attempt_the_s5_writer_committed(root: Path) -> None:
    store = committed_store(root)
    state = store.read_state(REP_STAGE, shard_id_for(REP_STAGE, ALL_SHARD))
    assert state is not None and any(f.key.endswith("/" + REP_FILE) for f in state.files)
    assert reader(store, root).digest() == digest_parts("router.inputs.v1", state.attempt_id)


def test_s6_before_s5_has_committed_the_reader_refuses_both_ways(root: Path) -> None:
    store = open_store(root)
    with pytest.raises(RouterInputError, match="no committed shard"):
        reader(store, root).representatives()
    with pytest.raises(RouterInputError, match="no committed shard"):
        reader(store, root).digest()
