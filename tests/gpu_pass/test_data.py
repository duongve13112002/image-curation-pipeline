"""Preprocessing, tables and the prefetch thread: shapes, dtypes, normalisation, fp16 vectors, unreadable thumbnails.

Platform note (Linux and Python 3.11): Pillow and numpy only (pinned in `requirements-base.txt`, installed by CI through `requirements-cpu.txt`); the
fp16 Parquet round trip uses the pinned pyarrow, which writes and reads `halffloat` on both systems (verified on Windows
with pyarrow 26.0.1; the Linux wheel is the same version); no OS call."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from curation.gpu_pass import tables as T
from curation.gpu_pass.preprocess import decode_thumbnail, prepare
from curation.gpu_pass.settings import InputSpec
from curation.gpu_pass.shard import Prefetcher
from gp_helpers import settings_of
from stage_helpers import MAX_IMAGE_PIXELS


def _image(w: int, h: int, color: tuple[int, int, int] = (10, 100, 200)) -> Image.Image:
    return Image.new("RGB", (w, h), color)


def _spec(
    resize: str, size: int | None, mean: tuple[float, ...] | None = None, std: tuple[float, ...] | None = None
) -> InputSpec:
    return InputSpec(resize, size, "BILINEAR", mean, std)  # type: ignore[arg-type]


def test_squash_resizes_to_a_square_and_normalises_channels_first() -> None:
    arr = prepare(_image(40, 20), _spec("squash", 8, (0.5, 0.5, 0.5), (0.25, 0.25, 0.25)))
    assert arr.shape == (3, 8, 8) and arr.dtype == np.float32
    assert arr[:, 0, 0] == pytest.approx(
        [(10 / 255 - 0.5) / 0.25, (100 / 255 - 0.5) / 0.25, (200 / 255 - 0.5) / 0.25], abs=1e-5
    )


def test_pad_keeps_the_aspect_ratio_and_fills_with_the_mean_colour() -> None:
    mean = (0.5, 0.5, 0.5)
    arr = prepare(_image(40, 20, (255, 0, 0)), _spec("pad", 8, mean, (1.0, 1.0, 1.0)))
    assert arr.shape == (3, 8, 8)
    assert arr[0, 4, 4] == pytest.approx(1.0 - 0.5, abs=1e-5)  # the image in the middle
    assert np.abs(arr[:, 0, 4]).max() == pytest.approx(
        0.0, abs=1e-2
    )  # the border row is padding: zero after normalising
    arr_black = prepare(_image(40, 20, (255, 255, 255)), _spec("pad", 8))
    assert arr_black[:, 0, 4].tolist() == [0.0, 0.0, 0.0] and arr_black[0, 4, 4] == pytest.approx(1.0)


def test_short_side_scales_the_shorter_side_and_none_keeps_the_size() -> None:
    assert prepare(_image(40, 20), _spec("short_side", 10)).shape == (3, 10, 20)
    assert prepare(_image(20, 40), _spec("short_side", 10)).shape == (3, 20, 10)
    arr = prepare(_image(40, 20), _spec("none", None))
    assert arr.shape == (3, 20, 40) and 0.0 <= float(arr.min()) and float(arr.max()) <= 1.0


@given(
    w=st.integers(1, 80),
    h=st.integers(1, 80),
    size=st.integers(1, 40),
    mode=st.sampled_from(["squash", "pad"]),
)
def test_square_modes_always_give_a_square_of_the_requested_size(
    w: int, h: int, size: int, mode: str
) -> None:
    arr = prepare(_image(w, h), _spec(mode, size, (0.5, 0.5, 0.5), (0.5, 0.5, 0.5)))
    assert arr.shape == (3, size, size) and np.isfinite(arr).all()


def test_decode_thumbnail_returns_rgb_and_refuses_bytes_that_are_no_image() -> None:
    out = io.BytesIO()
    Image.new("L", (6, 4), 9).save(out, "JPEG")
    img = decode_thumbnail(out.getvalue())
    assert img.mode == "RGB" and img.size == (6, 4)
    with pytest.raises((OSError, ValueError)):
        decode_thumbnail(b"not an image")


def test_l2_normalisation_drops_zero_and_non_finite_rows_never_guesses() -> None:
    raw = np.array([[3.0, 4.0], [0.0, 0.0], [np.nan, 1.0], [np.inf, 1.0], [1.0, 0.0]], dtype=np.float32)
    out, ok = T.l2_normalise(raw)
    assert ok.tolist() == [True, False, False, False, True]
    assert out[0].tolist() == pytest.approx([0.6, 0.8]) and out[4].tolist() == [1.0, 0.0]
    assert out[1].tolist() == [0.0, 0.0]


@given(st.lists(st.lists(st.floats(-1e3, 1e3, width=32), min_size=4, max_size=4), min_size=1, max_size=8))
def test_normalised_rows_have_unit_norm(rows: list[list[float]]) -> None:
    out, ok = T.l2_normalise(np.asarray(rows, dtype=np.float32))
    norms = np.linalg.norm(out[ok], axis=1)
    assert np.allclose(norms, 1.0, atol=1e-5)


def test_the_vector_table_stores_float16_and_survives_a_parquet_round_trip(tmp_path: Path) -> None:
    vectors = np.random.default_rng(0).standard_normal((3, 8)).astype(np.float32)
    normal, _ = T.l2_normalise(vectors)
    table = T.vector_table(["sha256:a", "sha256:b", "sha256:c"], normal, 8, "repo@rev:abc", "sha256:h")
    assert table.schema == T.vector_schema(8) and table["vector"].type.value_type == pa.float16()
    path = tmp_path / "v.parquet"
    pq.write_table(table, path)
    back = T.vectors_of(pq.read_table(path))
    assert back.dtype == np.float16 and np.array_equal(back, normal.astype(np.float16))


def test_an_empty_vector_table_keeps_the_schema_of_its_width() -> None:
    table = T.vector_table([], np.zeros((0, 8), np.float32), 8, "m", "h")
    assert table.num_rows == 0 and table.schema == T.vector_schema(8)
    with pytest.raises(ValueError, match="shape"):
        T.vector_table(["a"], np.zeros((2, 8), np.float32), 8, "m", "h")


def test_scores_and_index_tables_have_their_contract_columns() -> None:
    rows = [
        T.ScoreRow("sha256:a", "iqa", "m", 0.5, {"metric": "x"}),
        T.ScoreRow("sha256:a", "watermark_p", "m", 0.1),
    ]
    table = T.scores_table(rows, "sha256:h")
    assert table.schema == T.SCORES_SCHEMA and table["extra"].to_pylist() == ['{"metric":"x"}', None]
    assert T.scores_table([], "h").num_rows == 0
    index = T.index_table([("sha256:a", T.STATUS_OK, None), ("sha256:b", T.STATUS_UNREADABLE, "why")])
    assert index.schema == T.INDEX_SCHEMA and index["problem"].to_pylist() == [None, "why"]


def _jpeg(color: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (16, 12), (color, color, color)).save(out, "JPEG")
    return out.getvalue()


def test_the_prefetcher_yields_chunks_in_order_and_marks_an_undecodable_thumbnail(root: Path) -> None:
    models = settings_of(root).models()[:2]
    items = [(f"sha256:{i}", _jpeg(10 * i)) for i in range(5)]
    items[3] = ("sha256:3", b"damaged")
    with Prefetcher(items, models, 2, 2, 2, teardown_s=5.0, max_pixels=MAX_IMAGE_PIXELS) as chunks:
        got = list(chunks)
    assert [c.ids for c in got] == [["sha256:0", "sha256:1"], ["sha256:2", "sha256:3"], ["sha256:4"]]
    for chunk in got:
        for spec in models:
            arrays = chunk.inputs[spec.model_id]
            assert len(arrays) == len(chunk.ids)
    assert got[1].inputs[models[0].model_id][1] is None and got[1].inputs[models[0].model_id][0] is not None
    first = got[0].inputs[models[0].model_id][0]
    assert first is not None and first.shape == (3, 12, 12)


def test_leaving_the_prefetcher_early_stops_its_thread(root: Path) -> None:
    models = settings_of(root).models()[:1]
    items = [(f"sha256:{i}", _jpeg(i)) for i in range(40)]
    prefetcher = Prefetcher(items, models, 2, 2, 1, teardown_s=5.0, max_pixels=MAX_IMAGE_PIXELS)
    with prefetcher as chunks:
        first = next(iter(chunks))  # the consumer stops after one chunk
        assert first.ids == ["sha256:0", "sha256:1"]
    assert not prefetcher._thread.is_alive()  # noqa: SLF001 - the point of the test: no thread outlives its consumer
