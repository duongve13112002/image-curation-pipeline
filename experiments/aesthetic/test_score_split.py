"""`score --split {test,tune}`: split selection, tune output paths, shard identity, resume and refusals."""

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
import torch
from PIL import Image

from experiments.aesthetic.__main__ import main
from experiments.aesthetic.flag_fit_cli import fit_flag_profile, tune_score_table
from experiments.aesthetic.laion_head import LaionHead
from experiments.aesthetic.locking import shard_lock
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.test_flag_fit_cli import Project
from experiments.aesthetic.vlm_fit import ScoreKey
from experiments.aesthetic.vlm_pipeline import PipelineVlm

_STATE_KEYS = {"stage", "shard", "candidate", "profile_sha256", "artifacts", "input", "images"}


class World:
    """The flag-fit project fixture rewired to score real (synthetic) candidate-2 heads on CPU."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, candidate: int = 2) -> None:
        self.project = Project(root)
        self.root, self.profile_path, self.profile = root, self.project.profile_path, self.project.profile
        paths = self.profile["paths"]
        for stale in (paths["score_table"], tune_score_table(paths["score_table"])):
            stale.unlink()
        state = paths["dataset_table"].parent
        self.images = root / "images"
        self.images.mkdir()
        rows = pq.read_table(paths["dataset_table"]).to_pylist()
        for row in rows:
            Image.new("RGB", (4, 4)).save(self.images / row["relative_path"])
        paths.update(images=self.images, embedding_table=state / "emb.parquet")
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {"identity": r["identity"], "embedding": [index / 25.0] * 8}
                    for index, r in enumerate(rows)
                ],
                schema=pa.schema([("identity", pa.string()), ("embedding", pa.list_(pa.float32()))]),
            ),
            paths["embedding_table"],
        )
        monkeypatch.setattr("experiments.aesthetic.score_cli.embed_profile", lambda *args: None)
        models = root / "head-model"
        models.mkdir()
        artifact = models / "head.pth"
        torch.manual_seed(0)
        torch.save(LaionHead(8).state_dict(), artifact)
        self.profile["artifacts"] = [
            {
                "category": "model",
                "id": "head",
                "path": artifact,
                "filename": artifact.name,
                "size": artifact.stat().st_size,
                "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                "revision": "a" * 40,
            }
        ]
        pipeline = root / "pipeline.yaml"
        pipeline.write_text("fixture", encoding="utf-8")
        self.profile["runtime"].update(
            device="cpu", shard_size=5, batch_size=4, decode_workers=2, max_image_pixels=1000
        )
        self.profile["runtime"]["vram_budget_bytes"] = 4096
        self.profile["scoring"].update(
            candidate=candidate,
            embedding_table_sha256=None,
            head_artifact_id="head",
            pipeline_profile=pipeline,
            pipeline_role="scorer",
        )
        self.profile["vlm"].update(
            mode="generate",
            prompt="judge",
            score_key="score",
            fallback_prompt="choose",
            choice_letters=["A"],
            choice_scores_artifact=state / "vlm.parquet",
            work_dir=state / "vlm-work",
            rejection_stop_after=5,
            time_budget_seconds=3600.0,
            sample={"fit_items": 1, "tune_items": 12, "test_items": 3, "seed": 0, "strata": 1},
        )
        self.profile["metrics"]["flag_fit"]["max_flag_rate"] = 1.0  # synthetic scores: not a ceiling test
        self.shards = paths["score_shards"]
        self.tune_shards = self.shards.with_name(self.shards.name + ".tune")

    def score(self, split: str | None = None, **kwargs: Any) -> Path:
        extra: dict[str, Any] = {} if split is None else {"split": split}
        return score_profile(self.profile, self.profile_path, self.root, **extra, **kwargs)


def _states(directory: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("0*[0-9].json"))]


def test_default_split_is_test_and_keeps_shard_identity_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path, monkeypatch)
    explicit = world.score("test")
    explicit_rows = pq.read_table(explicit).to_pylist()
    explicit.unlink()
    for path in world.shards.iterdir():
        path.unlink()
    result = world.score()
    assert result == world.profile["paths"]["score_table"] and result.read_bytes()[:4] == b"PAR1"
    assert sorted(pq.read_table(result).column("identity").to_pylist()) == ["e0", "e1", "e2", "e3"]
    state = _states(world.shards)[0]
    assert "split" not in state and _STATE_KEYS <= set(state)  # existing shards and provenance stay valid
    assert not world.tune_shards.exists() and not tune_score_table(result).exists()
    assert pq.read_table(result).to_pylist() == explicit_rows  # same rows as the explicit `test`


def test_tune_split_writes_the_tune_table_and_shards_and_fit_flag_reads_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path, monkeypatch)
    paths = world.profile["paths"]
    result = world.score("tune")
    assert result == tune_score_table(paths["score_table"]) and result.name == "scores.tune.parquet"
    assert not paths["score_table"].exists() and not world.shards.exists()
    table = pq.read_table(result)
    assert sorted(table.column("identity").to_pylist()) == sorted(f"t{i}" for i in range(20))
    states = _states(world.tune_shards)
    assert len(states) == 4 and all(s["split"] == "tune" for s in states)
    report = fit_flag_profile(world.profile, world.root, world.profile_path)
    fit = json.loads(report.read_text(encoding="utf-8"))
    assert fit["fit_split"] == "tune" and fit["tune"]["flagged"] >= 1
    assert fit["score_table_sha256"] == hashlib.sha256(result.read_bytes()).hexdigest()
    world.score("test")  # both splits coexist in their own tables and directories
    assert paths["score_table"].exists() and world.shards.is_dir() and result.exists()


@pytest.mark.parametrize("value", ["train", "TEST", "", "all"])
def test_score_refuses_train_and_unknown_splits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    world = World(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="split must be one of"):
        world.score(value)
    assert not world.shards.exists() and not world.tune_shards.exists()


def _rewrite_dataset(world: "World", change: Any) -> None:
    path = world.profile["paths"]["dataset_table"]
    rows = pq.read_table(path).to_pylist()
    pq.write_table(pa.Table.from_pylist(change(rows)), path)


def _clone_into_other_split(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    test = next(r for r in rows if r["split"] == "test")
    return [*rows, {**test, "split": "tune"}]  # a tune row passing as the test row of the same image


def _clone_in_same_split(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [*rows, dict(rows[0])]


def _blank_identity(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**rows[0], "identity": ""}, *rows[1:]]


def _unknown_split(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**rows[0], "split": "holdout"}, *rows[1:]]


def _blank_group(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "group": ""} for r in rows]


def _extra_column(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "extra": 1} for r in rows]


@pytest.mark.parametrize("split", ["test", "tune"])
@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_clone_into_other_split, "dataset identities must be unique"),
        (_clone_in_same_split, "dataset identities must be unique"),
        (_blank_identity, "dataset identities must be unique"),
        (_unknown_split, "dataset split is invalid"),
        (_blank_group, "group labels are required"),
        (_extra_column, "dataset table columns are invalid"),
    ],
    ids=["dup-across-splits", "dup-in-split", "blank-identity", "unknown-split", "blank-group", "columns"],
)
def test_score_refuses_an_invalid_dataset_table_before_any_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, split: str, change: Any, message: str
) -> None:
    """F-3: the duplicate-identity check must fire first (`group` and `split` checks would not catch it)."""
    world = World(tmp_path, monkeypatch)
    _rewrite_dataset(world, change)
    with pytest.raises(ValueError, match=message):
        world.score(split)
    assert not any(world.shards.glob("*")) and not any(world.tune_shards.glob("*"))


def test_score_refuses_a_missing_or_linked_dataset_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path, monkeypatch)
    source: Path = world.profile["paths"]["dataset_table"]
    real = Path.is_symlink
    monkeypatch.setattr(
        Path, "is_symlink", lambda self: self == source or real(self)
    )  # privilege-free link double
    with pytest.raises(ValueError, match="missing or linked"):
        world.score("test")
    monkeypatch.setattr(Path, "is_symlink", real)
    source.unlink()
    with pytest.raises(ValueError, match="missing or linked"):
        world.score("test")


def test_cli_passes_the_split_and_refuses_train(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[str] = []

    def fake(profile: Any, path: Path, root: Path, *, split: str = "test") -> Path:
        seen.append(split)
        return Path("out.parquet")

    project = Project(tmp_path)
    monkeypatch.setattr("experiments.aesthetic.score_cli.score_with_profile", fake)
    base = ["aesthetic", "--project-root", str(tmp_path), "--profile", str(project.profile_path)]
    for extra, expected in (([], "test"), (["--split", "tune"], "tune"), (["--split", "test"], "test")):
        monkeypatch.setattr(sys, "argv", [*base, *extra, "score"])
        main()
        capsys.readouterr()
        assert seen[-1] == expected
    monkeypatch.setattr(sys, "argv", [*base, "--split", "train", "score"])
    with pytest.raises(SystemExit):
        main()


def test_linked_or_colliding_tune_paths_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(tmp_path, monkeypatch)
    target = tune_score_table(world.profile["paths"]["score_table"])
    linked: set[Path] = set()
    real = Path.is_symlink
    # Creating links needs a privilege on Windows: a labelled double marks chosen paths as links.
    monkeypatch.setattr(Path, "is_symlink", lambda self: self in linked or real(self))
    linked.add(world.tune_shards)
    with pytest.raises(ValueError, match="invalid parent"):
        world.score("tune")
    assert not world.tune_shards.exists()
    linked.clear()
    linked.add(target)
    with pytest.raises(ValueError, match="score output is linked"):
        world.score("tune")
    linked.clear()
    world.profile["paths"]["head_artifact"] = tune_score_table(world.profile["paths"]["score_table"])
    with pytest.raises(ValueError, match="collide"):
        world.score("tune")


def test_interrupted_tune_score_resumes_and_a_state_without_the_split_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(tmp_path, monkeypatch)
    result = world.score("tune")
    first = _states(world.tune_shards)[0]
    last = world.tune_shards / "00000003.json"
    last_bytes = last.read_bytes()
    saved = {key: first[key] for key in (*_STATE_KEYS, "split")}
    (world.tune_shards / "00000000.pending.json").write_text(json.dumps(saved), encoding="utf-8")
    (world.tune_shards / "00000000.json").unlink()
    result.unlink()
    assert world.score("tune") == result and last.read_bytes() == last_bytes
    assert not (world.tune_shards / "00000000.pending.json").exists()
    stale = json.loads((world.tune_shards / "00000001.json").read_text(encoding="utf-8"))
    del stale["split"]
    (world.tune_shards / "00000001.json").write_text(json.dumps(stale), encoding="utf-8")
    result.unlink()
    with pytest.raises(ValueError, match="state does not match"):
        world.score("tune")


def test_a_state_of_the_other_split_copied_into_a_shard_directory_is_refused_af_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AF-1. A tune state plus its table copied into the test directory (or the reverse) is refused: the test identity
    has no `split` key, so the key loop alone never saw it. A genuine test shard, with no key, stays valid."""
    world = World(tmp_path, monkeypatch)
    world.score("tune")
    test_table = world.score("test")
    test_state = (world.shards / "00000000.json").read_bytes()
    test_table.unlink()
    assert world.score("test") == test_table  # the genuine, key-less test shards are reused as before
    assert (world.shards / "00000000.json").read_bytes() == test_state
    shard = {
        directory: {s: (directory / f"00000000{s}").read_bytes() for s in (".json", ".parquet")}
        for directory in (world.shards, world.tune_shards)
    }
    for suffix, content in shard[world.tune_shards].items():  # a tune shard dropped over the test shard 0
        (world.shards / f"00000000{suffix}").write_bytes(content)
    test_table.unlink()
    with pytest.raises(ValueError, match="state does not match"):
        world.score("test")
    assert not test_table.exists()
    for suffix, content in shard[world.shards].items():  # the genuine test shard is back: valid again
        (world.shards / f"00000000{suffix}").write_bytes(content)
    assert world.score("test") == test_table
    assert (world.shards / "00000000.json").read_bytes() == test_state
    tune_table = tune_score_table(world.profile["paths"]["score_table"])
    tune_table.unlink()
    for suffix, content in shard[
        world.shards
    ].items():  # the reverse: a test shard dropped over the tune shard 0
        (world.tune_shards / f"00000000{suffix}").write_bytes(content)
    with pytest.raises(ValueError, match="state does not match"):
        world.score("tune")
    assert not tune_table.exists()


def test_candidate_4_vlm_route_scores_the_tune_sample_with_a_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class VlmDouble:
        def run(self, requests: Any) -> list[Any]:
            return [
                SimpleNamespace(
                    request_id=request.request_id,
                    error=None,
                    result=SimpleNamespace(status="ok", parsed={"score": 3.0}, structured=None),
                )
                for request in requests
            ]

    world = World(tmp_path, monkeypatch, candidate=4)
    key = ScoreKey(("A",), "openai_compatible", "m", "p0", "p" * 64, "0" * 64, None)
    result = world.score("tune", vlm=PipelineVlm(VlmDouble(), "scorer", key))
    table = pq.read_table(result)
    assert result == tune_score_table(world.profile["paths"]["score_table"]) and table.num_rows == 12
    assert set(table.column("identity").to_pylist()) <= {f"t{i}" for i in range(20)}
    assert all(row["predicted"] == 3.0 for row in table.to_pylist())
    assert all(s["split"] == "tune" for s in _states(world.tune_shards))
    work = world.profile["vlm"]["work_dir"]
    assert not list(work.glob("test-*")) and not world.shards.exists()
    test_result = world.score("test", vlm=PipelineVlm(VlmDouble(), "scorer", key))
    assert pq.read_table(test_result).num_rows == 3
    assert "split" not in _states(world.shards)[0]


def test_vlm_diagnostics_and_locks_follow_the_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled doubles for the letter-mode diagnostics writer and the shard lock; names carry the split."""
    world = World(tmp_path, monkeypatch, candidate=4)
    written: list[str] = []
    locked: list[Path] = []
    labels: list[str] = []
    monkeypatch.setattr(
        "experiments.aesthetic.score_cli.score_vlm",
        lambda client, images, **kw: SimpleNamespace(
            scores={name: 2.0 for name in images}, vectors=list(images), warnings=()
        ),
    )
    monkeypatch.setattr(
        "experiments.aesthetic.score_cli.vectors_table",
        lambda items: labels.extend(label for _, label, _ in items),
    )
    monkeypatch.setattr(
        "experiments.aesthetic.score_cli.write_atomic", lambda path, table: written.append(path.name)
    )
    real_lock = shard_lock

    def recording(directory: Path) -> Any:
        locked.append(directory)
        return real_lock(directory)

    monkeypatch.setattr("experiments.aesthetic.score_cli.shard_lock", recording)
    key = ScoreKey(("A",), "openai_compatible", "m", "p0", "p" * 64, "0" * 64, None)
    world.score("tune", vlm=PipelineVlm(cast(Any, object()), "scorer", key))
    assert locked[0] == world.tune_shards and world.profile["vlm"]["work_dir"] in locked
    assert written and all(name.startswith("tune-") for name in written) and set(labels) == {"tune"}
    locked.clear()
    written.clear()
    labels.clear()
    world.score("test", vlm=PipelineVlm(cast(Any, object()), "scorer", key))
    assert locked[0] == world.shards
    assert written and all(name.startswith("test-") for name in written) and set(labels) == {"test"}
